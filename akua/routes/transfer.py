"""Importación y exportación de Excel. El archivo original no se modifica."""

from __future__ import annotations

import json
from io import BytesIO

from flask import Blueprint, abort, current_app, redirect, render_template, request, send_file, url_for
from sqlalchemy import func, select

from akua.extensions import db_session
from akua.models import ImportBatch, ImportCell, ImportFact, ImportRow, Person
from akua.services.interpretation import proposals, save_drafts, outside_total
from akua.services.batch_review import bulk_groups
from akua.services.format import format_ars
from akua.services.excel_book import read_workbook
from akua.services.excel_export import build_workbook
from akua.services.intake import (
    CATEGORY_LABELS,
    GROUP_LABELS,
    PERIOD_LABELS,
    apply_batch,
    consolidation_key,
    reconcile_cell,
    remember_agreed_total,
    save_decisions,
    store_report,
)
from akua.services.labels import CONCEPT_LABELS, CONCEPT_OPTIONS, METHOD_OPTIONS, SHIFT_LABELS
from akua.text_norm import fold, person_label

bp = Blueprint("transfer", __name__)

_PAGE = 20
_STATUS = {
    "analizado": "Lista para importar",
    "parcial": "Importada con pendientes",
    "aplicado": "Completada",
    "fallido": "Fallida",
    "incompatible": "Incompatible",
}
_NOTICES = {
    "finanzas_guardadas": "Decisiones guardadas. No se emitieron recibos.",
    "formato": "Elegí un archivo Excel .xlsx. El archivo original no se modifica.",
    "vacio": "Elegí un archivo para analizar.",
    "ok": "El pago quedó registrado. Si volvés a importar el archivo, no se cobra otra vez.",
    "acuerdo": "El total quedó como importe acordado. No se creó un pago.",
    "error": "No se registró el cambio. Revisá el mensaje.",
}


@bp.get("/importar")
def index():
    batches = list(db_session.scalars(select(ImportBatch).order_by(ImportBatch.id.desc()).limit(12)))
    return render_template(
        "transfer/index.html",
        batches=batches,
        status_labels=_STATUS,
        notice="",
        error="",
    )


@bp.post("/importar")
def upload():
    upload_file = request.files.get("archivo")
    name = (upload_file.filename or "") if upload_file is not None else ""
    if not name:
        return _index_error(_NOTICES["vacio"])
    if not name.lower().endswith(".xlsx"):
        return _index_error(_NOTICES["formato"])
    payload = upload_file.read()
    report = read_workbook(payload, name)
    batch = store_report(db_session, report)
    db_session.commit()
    return redirect(url_for("transfer.preview", batch_id=batch.id))


@bp.get("/importar/<int:batch_id>")
def preview(batch_id: int):
    batch = db_session.get(ImportBatch, batch_id)
    if batch is None:
        abort(404)
    if batch.status == "aplicado":
        return redirect(url_for("transfer.result", batch_id=batch.id))
    return render_template("transfer/preview.html", **_view(batch))


def _in_batch(item, batch_id):
    return item["cell"].batch_id == batch_id or any(c.batch_id == batch_id for c, _ in item["history"])


@bp.get("/importar/<int:batch_id>/resultado")
def result(batch_id: int):
    batch = db_session.get(ImportBatch, batch_id)
    if batch is None:
        abort(404)
    payload = json.loads(batch.result_json or "{}")
    from akua.services.import_finance import deposit_candidates, review_items
    items = review_items(db_session, include_unconfirmed=True) if batch.applied_at else []
    count = sum(1 for _ in deposit_candidates(items, batch_id=batch_id))
    financial = sum(i["status"] != "revisado" and _in_batch(i, batch.id) for i in items)
    possible = db_session.scalar(select(func.count(ImportRow.cluster_key.distinct())).where(
        ImportRow.batch_id == batch.id, ImportRow.decision == "pendiente",
        ImportRow.category.in_(("duplicado", "conflicto_identidad"))))
    carried = db_session.scalar(select(func.count(ImportRow.issue_key.distinct())).where(
        ImportRow.batch_id==batch.id, ImportRow.decision=="enlazado", ImportRow.person_id.is_(None),
        ImportRow.issue_key!="")) if payload.get("pending_batches") else 0
    return render_template(
        "transfer/result.html", carried=carried, possible=possible, financial=financial, deposit_count=count, ars=format_ars,
        batch=batch,
        result=payload,
        status_label=_STATUS.get(batch.status, batch.status),
        accumulated=payload.get("accumulated") or payload,
    )


@bp.post("/importar/<int:batch_id>")
def update(batch_id: int):
    batch = db_session.get(ImportBatch, batch_id)
    if batch is None:
        abort(404)
    action = (request.form.get("accion") or "").strip()
    if batch.status == "incompatible":
        return redirect(url_for("transfer.preview", batch_id=batch.id))
    if action == "decisiones":
        if batch.status not in {"analizado", "parcial"}:
            return {"ok": False}, 409
        save_drafts(batch, request.form)
        save_decisions(db_session, batch.id, request.form)
        db_session.commit()
        if request.headers.get("X-Requested-With") == "fetch":
            return {"ok": True}
        return _back(batch.id)
    if action == "aplicar":
        if request.form.get("confirmo") != "1":
            return _back(batch.id)
        if batch.status not in {"analizado", "parcial"}:
            return redirect(url_for("transfer.result", batch_id=batch.id))
        save_drafts(batch, request.form)
        save_decisions(db_session, batch.id, request.form)
        batch.status = "aplicando"
        db_session.commit()
        apply_batch(db_session, batch.id, current_app.config["SETTINGS"].database_path,
                    review=request.form if request.form.get("integral") else None)
        return redirect(url_for("transfer.result", batch_id=batch.id))
    return redirect(url_for("transfer.preview", batch_id=batch.id))


@bp.route("/importar/finanzas", methods=["GET", "POST"])
def finance():
    from collections import Counter
    from akua.services.import_finance import review_items, save_review, FIELDS, STATES, DECISIONS, matches_finance_search
    from akua.services.format import format_ars
    from akua.services.labels import METHOD_LABELS
    from akua.services.payments import confirmed_figures

    from akua.routes.return_context import payment_origin

    context, back, back_title = payment_origin()
    pid = context.get("chico")
    args = {k: v for k, v in request.args.items()
            if k in {"q", "grupo", "periodo", "estado", "pagina", "cuenta", "prev_pagina"}}
    args.update(context)
    if context.get("lote") and request.args.get("solo_lote") == "1":
        args["solo_lote"] = "1"

    def link(**changes):
        return url_for("transfer.finance", **(args | changes))

    items = review_items(db_session, pid, include_unconfirmed=True)
    key = args.get("cuenta")
    selected = [i for i in items if i["key"] == key]
    if key and not selected:
        abort(404)
    error = request.args.get("detalle", "")[:200]
    if request.method == "POST":
        if not selected:
            abort(400)
        error = save_review(db_session, selected, request.form)
        if error:
            db_session.rollback()
        else:
            db_session.commit()
            return redirect(link(aviso="finanzas_guardadas"))
    account = selected[0]["account"] if selected else None
    payments = [p for p in account.payments if p.status == "confirmado"] if account else []
    linked = set(db_session.scalars(select(ImportFact.payment_id).where(ImportFact.payment_id.is_not(None))))
    paid = confirmed_figures(account)[0] if account else 0
    groups = {}
    for item in items:
        if args.get("solo_lote") and (not _in_batch(item, int(context["lote"])) or item["status"] == "revisado"):
            continue
        person, row = item["person"], item["row"]
        label = person_label(person.last_name, person.first_name)
        tutors = " ".join(g.guardian.full_name for g in person.guardian_links)
        if not matches_finance_search(args.get("q", ""), label, tutors):
            continue
        if args.get("grupo") and args["grupo"] != row.group_code:
            continue
        if args.get("periodo") and args["periodo"] != row.period_code:
            continue
        group = groups.setdefault((item["key"], row.group_code, row.period_code), dict(
            key=item["key"], name=label, group=GROUP_LABELS.get(row.group_code, row.group_code),
            period=PERIOD_LABELS.get(row.period_code, row.period_code), fields={}, states=set()))
        shown_value = item["value"].removesuffix(",00") or item["cell"].raw_text
        group["fields"].setdefault(item["cell"].field_code, []).append(shown_value)
        group["states"].add(item["status"])
    for group in groups.values():
        group["status"] = next(x for x in ("conflicto", "sin_inscripcion", "pendiente", "revisado") if x in group["states"])
    counts = Counter(g["status"] for g in groups.values())
    shown = [g for g in groups.values() if not args.get("estado") or args["estado"] == g["status"]]
    pages = max(1, (len(shown) + _PAGE - 1) // _PAGE)
    page = min(pages, max(1, request.args.get("pagina", 1, type=int)))
    # Vista de solo lectura del Excel que todavía no se aplicó. No pertenece
    # a la lista de decisiones financieras ni admite un POST de conciliación.
    preview_groups = {}
    if not selected and context.get("origen") == "analisis":
        preview_batch = db_session.get(ImportBatch, context["lote"])
        if preview_batch.applied_at is None:
            raw_query = (select(ImportCell, ImportRow).join(ImportRow, ImportRow.id == ImportCell.row_id)
                         .where(ImportRow.batch_id == preview_batch.id, ImportCell.batch_id == preview_batch.id,
                                ImportCell.kind != "vacio").order_by(ImportRow.id, ImportCell.id))
            for cell, row in db_session.execute(raw_query):
                data = json.loads(row.proposed_json or "{}")
                name = data.get("child_name") or "Sin nombre"
                if not matches_finance_search(args.get("q", ""), name, data.get("tutor_name") or ""):
                    continue
                if args.get("grupo") and args["grupo"] != row.group_code:
                    continue
                if args.get("periodo") and args["periodo"] != row.period_code:
                    continue
                entry = preview_groups.setdefault(row.id, dict(name=name,
                    group=GROUP_LABELS.get(row.group_code, row.group_code),
                    period=PERIOD_LABELS.get(row.period_code, row.period_code), fields={}))
                value = format_ars(cell.numeric_cents) if cell.kind == "numero" and cell.numeric_cents is not None else cell.raw_text
                entry["fields"].setdefault(cell.field_code, []).append(value)
    preview_total = len(preview_groups)
    preview_pages = max(1, (preview_total + _PAGE - 1) // _PAGE)
    preview_page = min(preview_pages, max(1, request.args.get("prev_pagina", 1, type=int)))
    return render_template("transfer/finance.html", args=args, back=back, back_title=back_title, context=context, link=link, counts=counts,
        preview_groups=list(preview_groups.values())[(preview_page-1)*_PAGE:preview_page*_PAGE],
        preview_total=preview_total, preview_page=preview_page, preview_pages=preview_pages,
        groups=shown[(page-1)*_PAGE:page*_PAGE], total=len(shown), pages=pages, page=page,
        person_label=person_label, fields=FIELDS, states=STATES, decisions=DECISIONS, group_labels=GROUP_LABELS,
        period_labels=PERIOD_LABELS, methods=METHOD_OPTIONS, concepts=CONCEPT_OPTIONS,
        method_labels=METHOD_LABELS, concept_labels=CONCEPT_LABELS, ars=format_ars, paid=paid,
        payments=payments, linked=linked, selected=selected, account=account, error=error,
        notice=_NOTICES.get(request.args.get("aviso"), ""))


@bp.post("/importar/finanzas/<int:cell_id>")
def reconcile(cell_id: int):
    message = reconcile_cell(db_session, cell_id, request.form)
    db_session.commit()
    if message:
        return redirect(url_for("transfer.finance", aviso="error", detalle=message))
    return redirect(url_for("transfer.finance", aviso="ok"))


@bp.post("/importar/finanzas/<int:cell_id>/acuerdo")
def agree(cell_id: int):
    message = remember_agreed_total(db_session, cell_id)
    db_session.commit()
    if message:
        return redirect(url_for("transfer.finance", aviso="error", detalle=message))
    return redirect(url_for("transfer.finance", aviso="acuerdo"))


@bp.get("/exportar.xlsx")
def export_book():
    payload = build_workbook(db_session, request.args)
    return send_file(
        BytesIO(payload),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name="listado-akua.xlsx",
    )


def _index_error(message: str):
    batches = list(db_session.scalars(select(ImportBatch).order_by(ImportBatch.id.desc()).limit(12)))
    return render_template(
        "transfer/index.html",
        batches=batches,
        status_labels=_STATUS,
        notice="",
        error=message,
    ), 400


def _back(batch_id: int):
    args = {
        key: request.form.get(key) or request.args.get(key) or ""
        for key in ("vista", "q", "pagina")
    }
    clean = {key: value for key, value in args.items() if value}
    return redirect(url_for("transfer.preview", batch_id=batch_id, **clean))


def _view(batch: ImportBatch) -> dict:
    summary = json.loads(batch.summary_json or "{}")
    result = json.loads(batch.result_json or "{}")
    view = (request.args.get("vista") or "").strip()
    query = (request.args.get("q") or "").strip()[:500]
    try:
        page = max(1, int(request.args.get("pagina") or "1"))
    except ValueError:
        page = 1
    clusters = _clusters(batch.id)
    cards = _cards(clusters, batch.id)
    cases = list(proposals(db_session, batch))
    for c in cases:
        c["additional"] = [label for period,label in PERIOD_LABELS.items()
                           if period not in {r.period_code for r in c["rows"]}]
    bulk, alerts = bulk_groups(db_session,batch,cases)
    for group in bulk.values():
        for k in ("price","due"):
            group[k]=sum(i["parts"][k] for i in group["options"] if "parts" in i)
    heads = {int(c["id"]): c for c in cases}
    grouped = {r.id for c in cases for r in c["rows"]}
    suggested = {int(x["id"]) for x in bulk.get("turnos", {}).get("options", [])}
    entries = []
    # Agrupar solo en la vista. Se conservan todas las filas, decisiones y referencias originales.
    seen = {}
    for item in clusters:
        if item["id"] in heads:
            case = heads[item["id"]]
            item.update(case=case, needs_review=True, original=" ".join(case["names"]))
        elif item["id"] in grouped:
            continue
        item["alerts"]=list(dict.fromkeys(w for row in item["rows"] for w in alerts.get(row["id"],[])))
        item["turn_group"] = any(row["id"] in suggested for row in item["rows"])
        item["attention"] = bool(item["alerts"] or (item["needs_review"] and not item["turn_group"]))
        if item.get("case",{}).get("bulk"):
            continue
        pid = item["person_id"] or item["baseline"].get("person_id")
        item["known"] = pid if item["decision"] in {"conservar","usar_excel"} else None
        item["identity"] = bool(item["case"]["identity"] if "case" in item else
                                item["category"] in {"duplicado","conflicto_identidad"} or item["origin_batch"])
        key = None
        if item["known"] and item["category"]=="sin_cambios" and not item["needs_review"]:
            key = ("legajo", pid)
            # Una referencia de dinero sin confirmar no es una duda sobre la persona.
            item["attention"] = False
        elif item["origin_batch"] and item["issue_key"]:
            key = ("anterior", item["origin_batch"], item["issue_key"])
            item.update(needs_review=True, attention=True)
        if key is not None:
            if key in seen:
                prior = seen[key]
                for field in ("rows","period_lines","group_lines","shift_lines","alerts"):
                    prior[field].extend(item[field])
                prior["original"] += " / " + item["original"]
                continue
            seen[key] = item
        entries.append(item)
    entries.sort(key=lambda p: (not p["attention"], not p["needs_review"]))
    grouped_count=len(bulk.get("temporadas",{}).get("options",[]))
    cards.update(listos=sum(not p["attention"] and not p["turn_group"] for p in entries),
                 temporadas=sum(c["season"] for c in cases),
                 pagos=sum(bool(c["amount"]) for c in cases)+len(bulk.get("parciales",{}).get("options",[])),
                 meses=sum(r["modality"] == "mes" for p in entries if "case" not in p for r in p["rows"]))
    cards["coincidencias"] = sum(p["identity"] for p in entries)
    cards["temporadas"] += len({(p["known"],r["proposed"]["group_code"]) for p in entries
                                for r in p["rows"] if p["known"] and r["state"]=="cubierta"})
    shown = [item for item in entries if _matches(item, view, query)]
    total = len(shown)
    pages = max(1, (total + _PAGE - 1) // _PAGE)
    page = min(page, pages)
    start = (page - 1) * _PAGE
    # Mostrar el valor original antes de confirmar, sin convertirlo en pago.
    visible = shown[start : start + _PAGE]
    from collections import defaultdict
    from akua.services.import_finance import FIELDS
    money_by_row = defaultdict(list)
    cards["senas"] = len(bulk.get("senas",{}).get("options",[])) + len(bulk.get("parciales",{}).get("options",[])) + sum(len(c["deposits"]) for c in cases)
    cards["senas"] += sum(1 for g in bulk.values() for x in g["options"] if "historical" in x
                          for p in x["historical"] if p["advance"] or not p["total"])
    cards["pagos"] += sum(1 for g in bulk.values() for x in g["options"] if "historical" in x
                          for p in x["historical"] if p["total"])
    existing = {p["known"] for p in entries if p["known"]}
    cards["existentes_reales"] = len(existing)
    cards["nuevos"] = sum(p["category"]=="nuevo" and not p.get("case") and not p["known"]
                           and not p["attention"] and p["decision"]=="crear" for p in entries)
    cards["personas"] = cards["existentes_reales"] + grouped_count + sum(not p["known"] for p in entries)
    visible_set = {p["id"] for p in visible}
    cards["pendientes"] = sum(p["attention"] for p in entries)
    cards["otros_pendientes"] = cards["otras_identidades"] = cards["otros_pagos"] = 0
    cards["otras_altas"] = cards["otras_variantes"] = cards["otros_meses"] = 0
    cards["otros_cambios"] = 0
    linked = set()
    cards["avisos_pago"] = sum(bool(p["alerts"]) for p in entries)
    # Guardar solo cantidades fuera de la página. Las selecciones de grupos abarcan el libro entero.
    for p in entries:
        case = p.get("case")
        if case:
            p["variants"] = len({r.cluster_key for r in case["rows"]})
            p["pay_choice"] = bool(case["amount"] or case["historical"])
        if p["id"] in visible_set:
            continue
        if case:
            d = case["draft"]
            separate = d.get("identity")=="different"
            same = d.get("identity")=="same" if case["identity"] else d.get("approve")=="1"
            ready = bool(same and d.get("shift") and (not case["additional"] or
                         d.get("mode")!="temporada" or d.get("extend")=="1"))
            cards["otras_altas"] += p["variants"] if separate else int(ready)
            cards["otras_variantes"] += p["variants"]-1 if separate else 0
            cards["otros_pagos"] += int(p["pay_choice"] and not (ready and d.get("mode")=="temporada"
                    and (d.get("money") in ("full","included","extra") or d.get("historic")=="1")))
            if case["season"] and (d.get("mode")=="mes" or separate):
                cards["otros_meses"] += len(case["rows"])
                cards["otros_cambios"] -= 1
            elif d.get("mode")=="temporada" and not case["season"] and not separate:
                cards["otros_meses"] -= len(case["rows"])
                cards["otros_cambios"] += 1
            cards["otras_identidades"] += int(case["identity"] and not (same or separate))
            cards["otros_pendientes"] += int(not (ready or separate))
        elif p["attention"]:
            decision = p["decision"]
            separate = decision=="crear" and (p["separate_confirmed"] or not p["identity"])
            associated = decision=="asociar" and p["chosen"]
            identified = decision=="omitir" or associated or separate or (
                p["known"] and decision in ("usar_excel","conservar"))
            incomplete = p["pending_enrollment"] and any(not r["locked"] and
                (not r["proposed"].get("shift") or not r["modality"]) for r in p["rows"])
            cards["otras_identidades"] += int(p["identity"] and not identified)
            cards["otros_pendientes"] += int(not identified or (incomplete and decision!="omitir"))
            cards["otras_altas"] += int(bool(separate))
            if associated:
                cards["otras_variantes"] -= 1
                if p["chosen"].isdigit():
                    linked.add(p["chosen"])
    cards["otras_variantes"] += len(linked - {str(pid) for pid in existing})
    cards["meses"] += sum(len(c["rows"]) for c in cases if not c["season"])
    from akua.services.historical import events, states
    from akua.models import Enrollment
    cards["known_ids"] = sorted({str(pid) for pid in existing} | linked)
    accounts = {(p["known"],r["proposed"]["group_code"],r["proposed"]["period_code"])
                for p in entries if p["known"] for r in p["rows"]}
    cards["previos"] = 0
    if existing:
        active = [eid for eid,h in states(events(db_session)).items()
                  if h["action"]=="confirmar" and h["account_status"]=="activa"]
        if active:
            from akua.models import AgeGroup, Period
            covered_groups = {a[:2] for a in accounts}
            cards["previos"] = sum(
                (pid,group,period) in accounts if period else (pid,group) in covered_groups
                for pid,group,period in db_session.execute(select(Enrollment.person_id,AgeGroup.code,Period.code)
                    .join(AgeGroup,AgeGroup.id==Enrollment.group_id).outerjoin(Period,Period.id==Enrollment.period_id)
                    .where(Enrollment.id.in_(active),Enrollment.person_id.in_(existing))))
    visible_ids = [r["id"] for person in visible for r in person["rows"]]
    standard = {r["id"] for person in visible for r in person["rows"] if r["proposed"].get("deposit_header")}
    if visible_ids:
        for cell in db_session.scalars(select(ImportCell).where(
                ImportCell.batch_id == batch.id, ImportCell.row_id.in_(visible_ids),
                ImportCell.kind != "vacio").order_by(ImportCell.id)):
            value = format_ars(cell.numeric_cents) if cell.kind == "numero" and cell.numeric_cents is not None else cell.raw_text
            title = FIELDS[cell.field_code]
            if cell.row_id in standard and cell.field_code == "inscripcion" and (cell.numeric_cents or 0) > 0:
                title += " · Seña del mes propuesta"
            money_by_row[cell.row_id].append(f"{title}: {value}")
    for person in visible:
        for row in person["rows"]:
            row["money"] = money_by_row[row["id"]]
    return {
        "batch": batch,
        "summary": summary,
        "result": result,
        "cards": cards,
        "people": visible, "ars": format_ars,
        "bulk": bulk,
        "previous_admin": sum(1 for c in cases if c["historical"] and int(c["id"]) not in {p["id"] for p in visible}
                              and c["draft"].get("mode")=="temporada" and c["draft"].get("historic")=="1"
                              and (c["draft"].get("identity")=="same" or c["draft"].get("approve")=="1")),
        "previous": outside_total(cases, {p["id"] for p in visible}),
        "filters": {"vista": view, "q": query},
        "page": page,
        "pages": pages,
        "total": total,
        "status_label": _STATUS.get(batch.status, batch.status),
        "recognized": sum(1 for item in summary.get("sheets") or [] if item.get("role") == "inscripciones"),
        "ignored": sum(1 for item in summary.get("sheets") or [] if item.get("role") == "ignorada"),
        "issues": sum(1 for item in summary.get("sheets") or [] if item.get("role") == "desconocida"),
    }


def _clusters(batch_id: int) -> list[dict]:
    rows = list(
        db_session.scalars(
            select(ImportRow).where(ImportRow.batch_id == batch_id).order_by(ImportRow.id)
        )
    )
    grouped: dict[str, list[ImportRow]] = {}
    order: list[str] = []
    for row in rows:
        if row.cluster_key not in grouped:
            order.append(row.cluster_key)
            grouped[row.cluster_key] = []
        grouped[row.cluster_key].append(row)
    people = [_person(grouped[key]) for key in order]
    waiting = {p["issue_key"] for p in people if p["decision"]=="enlazado" and p["issue_key"]}
    origins = {}
    if waiting:
        origins = dict(db_session.execute(
            select(ImportRow.issue_key, func.min(ImportRow.batch_id)).where(
                ImportRow.issue_key.in_(waiting), ImportRow.decision=="pendiente",
                ImportRow.person_id.is_(None), ImportRow.batch_id!=batch_id
            ).group_by(ImportRow.issue_key)).all())
    for item in people:
        item["origin_batch"] = origins.get(item["issue_key"]) if item["decision"]=="enlazado" else None
    by_name: dict[str, list[dict]] = {}
    for item in people:
        if item["original"]:
            by_name.setdefault(item["original"], []).append(item)
    for item in people:
        item["siblings"] = [
            {
                "id": other["id"],
                "label": f"{other['name']} · {other['tutor'] or 'sin contacto'} · {other['periods'] or other['groups']}",
            }
            for other in by_name.get(item["original"], [])
            if other["id"] != item["id"]
        ]
    from akua.services.format import format_ars
    from akua.models import Season, Period

    season = db_session.scalar(select(Season).filter_by(is_current=True))
    periods = list(db_session.scalars(select(Period).filter_by(season_id=season.id).order_by(Period.sort_order)))
    by_id = {item["id"]: item for item in people}
    for item in people:
        if not item["needs_review"]:
            continue
        candidates = {c["id"]: c for c in item["candidates"]}
        for link in item["related"] + item["siblings"]:
            other = by_id.get(link["id"])
            if other:
                for candidate in other["candidates"]:
                    candidates[candidate["id"]] = candidate
                if other["person_id"]:
                    link["label"] += f" · legajo {other['person_id']}"
        if item["person_id"]:
            candidates = {item["person_id"]: {"id": item["person_id"]}}
        item["candidates"] = list(candidates.values())
        item["coverage"] = ", ".join(p.label for p in periods)
        item["accounts"] = []
        for pid in candidates:
            person = db_session.get(Person, pid)
            active = [e for e in person.enrollments if e.status == "activa" and e.season_id == season.id]
            lines = []
            for e in active:
                amount = format_ars(e.agreed_total_cents) if e.agreed_total_cents is not None else "sin definir"
                paid = sum(p.amount_cents for p in e.payments if p.status == "confirmado")
                lines.append(f"{e.period.label if e.period else 'Temporada'} · {e.group.label} · {SHIFT_LABELS[e.shift]} · acuerdo {amount} · cobrado {format_ars(paid)}")
            item["accounts"].append(dict(label=f"Legajo {pid} · {person_label(person.last_name, person.first_name)}",
                missing=[p.label for p in periods if p.id not in {e.period_id for e in active}]
                        if len(active)>=2 and all(e.modality=="mes" for e in active) else [],
                lines=lines, key=consolidation_key(active) if any(e.modality == "mes" for e in active) else "",
                money=any(e.agreed_total_cents is not None or any(p.status=="confirmado" for p in e.payments) for e in active)))
    return people


def _person(members: list[ImportRow]) -> dict:
    head = members[0]
    pending = next((row for row in members if not row.enrollment_id), head)
    proposed = json.loads(head.proposed_json or "{}")
    baseline = json.loads(head.baseline_json or "{}")
    periods = []
    groups = []
    shifts = []
    for row in members:
        item = json.loads(row.proposed_json or "{}")
        label = item.get("period_label") or ""
        group = item.get("group_label") or ""
        shift = SHIFT_LABELS.get(item.get("shift") or "", "Turno a revisar" if item.get("shift") else "Sin turno")
        if label and label not in periods:
            periods.append(label)
        if group and group not in groups:
            groups.append(group)
        if shift not in shifts:
            shifts.append(shift)
    pending_enrollment = any(
        row.inscription_state in {"pendiente", "conflicto"} and row.enrollment_id is None
        for row in members
    )
    needs_review = head.category in {
        "duplicado",
        "conflicto_identidad",
        "conflicto_inscripcion",
        "invalido",
        "modificado",
    } or (head.decision == "pendiente" and head.category != "nuevo") or pending_enrollment
    draft = next((json.loads(r.proposed_json) for r in members if r.modality_choice == "temporada" and not r.enrollment_id), {})
    group_lines = []
    period_lines = []
    shift_lines = []
    for row in members:
        item = json.loads(row.proposed_json or "{}")
        group_lines.append(item.get("group_label") or "Sin grupo")
        period_lines.append(item.get("period_label") or "Sin período")
        shift = item.get("shift") or ""
        shift_lines.append(
            SHIFT_LABELS.get(shift, "Turno a revisar")
            + (" · pendiente" if row.inscription_state == "pendiente" and row.enrollment_id is None else "")
        )
    return {
        "id": head.id,
        "draft": draft,
        "chosen": str(head.chosen_person_id or ("fila-" + str(proposed["link_row"]) if proposed.get("link_row") else "")),
        "person_id": head.person_id,
        "cluster": head.cluster_key,
        "name": _name(proposed),
        "original": proposed.get("child_name") or "",
        "name_note": proposed.get("name_note") or "",
        "tutor": proposed.get("tutor_name") or "",
        "groups": ", ".join(groups),
        "periods": ", ".join(periods),
        "shifts": ", ".join(shifts),
        "group_lines": group_lines,
        "period_lines": period_lines,
        "shift_lines": shift_lines,
        "category": head.category,
        "category_label": (
            "Inscripción pendiente de completar"
            if pending_enrollment
            else "Ya incorporado"
            if head.person_id and head.decision == "conservar"
            else CATEGORY_LABELS.get(head.category, head.category)
        ),
        "decision": pending.decision,
        "separate_confirmed": proposed.get("separate_confirmed",False),
        "issue_key": head.issue_key,
        "needs_review": needs_review,
        "pending_enrollment": pending_enrollment,
        "rows": [
            {
                "id": row.id,
                "locked": bool(row.enrollment_id),
                "sheet": row.sheet_name,
                "excel_row": row.excel_row,
                "modality": row.modality_choice,
                "state": row.inscription_state,
                "proposed": json.loads(row.proposed_json or "{}"),
            }
            for row in members
        ],
        "changes": proposed.get("changes") or [],
        "candidates": proposed.get("candidates") or [],
        "related": proposed.get("related") or [],
        "reasons": proposed.get("reasons") or [],
        "shift_hint": proposed.get("shift_hint") or "",
        "season_mentioned": bool(proposed.get("season_mentioned") or proposed.get("temporada")),
        "baseline": baseline,
        "safe": (
            head.safe
            and head.category == "nuevo"
            and not head.person_id
            and head.decision == "crear"
            and not pending_enrollment
        ),
    }


def _name(proposed: dict) -> str:
    if proposed.get("name_note"):
        return proposed.get("child_name") or "Sin nombre"
    return person_label(proposed.get("last_name"), proposed.get("first_name"))


def _matches(person: dict, view: str, query: str) -> bool:
    if query and fold(query) not in fold(f"{person['name']} {person['original']} {person['tutor']}"):
        return False
    category = person["category"]
    if view == "listos":
        return not person["attention"] and not person["turn_group"]
    if view == "nuevos":
        return category == "nuevo"
    if view == "sin_cambios":
        return category == "sin_cambios"
    if view == "actualizaciones":
        return category in {"completar", "modificado"}
    if view == "revision":
        return person["attention"]
    return True


def _cards(clusters: list[dict], batch_id: int) -> dict:
    def count(predicate) -> int:
        return sum(1 for item in clusters if predicate(item))

    proposals = 0
    for item in clusters:
        proposals += sum(1 for row in item["rows"] if row["modality"] in {"mes", "temporada"})
    finance = db_session.scalar(
        select(func.count(func.distinct(ImportFact.id)))
        .join(ImportCell, ImportCell.fact_id == ImportFact.id)
        .where(ImportCell.batch_id == batch_id, ImportFact.status == "pendiente")
    ) or 0
    return {
        "nuevos": count(
            lambda item: item["category"] == "nuevo"
            and item["category_label"] not in {"Ya incorporado", "Inscripción pendiente de completar"}
        ),
        "existentes": count(
            lambda item: item["baseline"].get("person_id")
            or item["category_label"] in {"Ya incorporado", "Inscripción pendiente de completar"}
        ),
        "propuestas": proposals,
        "completar": count(lambda item: item["category"] == "completar"),
        "revision": count(lambda item: item["needs_review"] or item["category"] in {"duplicado", "conflicto_identidad", "conflicto_inscripcion", "invalido"}),
        "conflictos": count(
            lambda item: item["category"] in {"duplicado", "conflicto_identidad", "conflicto_inscripcion", "invalido"}
            and not item.get("pending_enrollment")
        ),
        "inscripciones": count(lambda item: item.get("pending_enrollment")),
        "finanzas": finance,
        "personas": len([item for item in clusters if item["original"]]),
        "filas": sum(len(item["rows"]) for item in clusters),
    }


@bp.route("/importar/senas", methods=["GET", "POST"])
def deposits():
    from sqlalchemy.exc import IntegrityError, OperationalError
    from akua.services.import_finance import review_items, deposit_candidates, confirm_deposits
    from akua.services.format import format_ars

    pid = request.args.get("chico", type=int)
    batch = request.args.get("lote", type=int)
    sid = request.args.get("temporada", type=int)
    if not ((pid and sid and not batch) or (batch and not pid and not sid)):
        abort(400)
    if batch:
        source = db_session.get(ImportBatch, batch)
        if not source or not source.applied_at:
            abort(404)
        back = url_for("transfer.result", batch_id=batch)
    else:
        back = url_for("kids.detail", person_id=pid, inscripcion=request.args.get("inscripcion", type=int),
                       _anchor="pagos")
    def options():
        return list(deposit_candidates(review_items(db_session, pid, include_unconfirmed=True),
                                       batch_id=batch, season_id=sid))
    proposals = options()
    error = ""
    if request.method == "POST":
        try:
            error = confirm_deposits(db_session, proposals, request.form)
            if not error:
                db_session.commit()
                if batch:
                    return redirect(url_for("transfer.result", batch_id=batch, aviso="senas_confirmadas"))
                return redirect(url_for("kids.detail", person_id=pid, aviso="senas_confirmadas",
                                         inscripcion=request.args.get("inscripcion", type=int), _anchor="pagos"))
        except (IntegrityError, OperationalError):
            error = "No se guardaron los cambios. Revisá los pagos y volvé a intentar."
        db_session.rollback()
        proposals = options()
    return render_template("transfer/deposits.html", proposals=proposals, back=back,
                           error=error, ars=format_ars, periods=PERIOD_LABELS,
                           person_label=person_label, methods=METHOD_OPTIONS)
