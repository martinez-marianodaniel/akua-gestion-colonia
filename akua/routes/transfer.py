"""Importación y exportación de Excel. El archivo original no se modifica."""

from __future__ import annotations

import json
from io import BytesIO

from flask import Blueprint, abort, current_app, redirect, render_template, request, send_file, url_for
from sqlalchemy import func, select

from akua.extensions import db_session
from akua.models import ImportBatch, ImportCell, ImportFact, ImportRow, Person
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
    "ok": "El movimiento quedó registrado y no se vuelve a cobrar si se importa de nuevo.",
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


@bp.get("/importar/<int:batch_id>/resultado")
def result(batch_id: int):
    batch = db_session.get(ImportBatch, batch_id)
    if batch is None:
        abort(404)
    payload = json.loads(batch.result_json or "{}")
    return render_template(
        "transfer/result.html",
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
        save_decisions(db_session, batch.id, request.form)
        batch.status = "aplicando"
        db_session.commit()
        apply_batch(db_session, batch.id, current_app.config["SETTINGS"].database_path)
        return redirect(url_for("transfer.result", batch_id=batch.id))
    return redirect(url_for("transfer.preview", batch_id=batch.id))


@bp.route("/importar/finanzas", methods=["GET", "POST"])
def finance():
    from collections import Counter
    from akua.services.import_finance import review_items, save_review, FIELDS, STATES, DECISIONS
    from akua.services.format import format_ars
    from akua.services.labels import METHOD_LABELS
    from akua.services.payments import confirmed_figures

    from akua.routes.return_context import payment_origin

    context, back, back_title = payment_origin()
    pid = context.get("chico")
    args = {k: v for k, v in request.args.items()
            if k in {"q", "grupo", "periodo", "estado", "pagina", "cuenta"}}
    args.update(context)

    def link(**changes):
        return url_for("transfer.finance", **(args | changes))

    items = review_items(db_session, pid)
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
        person, row = item["person"], item["row"]
        label = person_label(person.last_name, person.first_name)
        tutors = " ".join(g.guardian.full_name for g in person.guardian_links)
        if fold(args.get("q", "").strip()) not in fold(label + " " + tutors):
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
        group["status"] = next(x for x in ("conflicto", "pendiente", "revisado") if x in group["states"])
    counts = Counter(g["status"] for g in groups.values())
    shown = [g for g in groups.values() if not args.get("estado") or args["estado"] == g["status"]]
    pages = max(1, (len(shown) + _PAGE - 1) // _PAGE)
    page = min(pages, max(1, request.args.get("pagina", 1, type=int)))
    return render_template("transfer/finance.html", args=args, back=back, back_title=back_title, context=context, link=link, counts=counts,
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
    shown = [item for item in clusters if _matches(item, view, query)]
    total = len(shown)
    pages = max(1, (total + _PAGE - 1) // _PAGE)
    page = min(page, pages)
    start = (page - 1) * _PAGE
    return {
        "batch": batch,
        "summary": summary,
        "result": result,
        "cards": cards,
        "people": shown[start : start + _PAGE],
        "filters": {"vista": view, "q": query},
        "page": page,
        "pages": pages,
        "total": total,
        "status_label": _STATUS.get(batch.status, batch.status),
        "recognized": sum(1 for item in summary.get("sheets") or [] if item.get("role") == "inscripciones"),
        "ignored": sum(1 for item in summary.get("sheets") or [] if item.get("role") != "inscripciones"),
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
    for item in people:
        item["origin_batch"] = None
        if item["decision"] == "enlazado" and item["issue_key"]:
            item["origin_batch"] = db_session.scalar(
                select(ImportRow.batch_id).where(
                    ImportRow.issue_key == item["issue_key"],
                    ImportRow.decision == "pendiente",
                    ImportRow.person_id.is_(None),
                    ImportRow.batch_id != batch_id,
                )
            )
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
    if view == "nuevos":
        return category == "nuevo"
    if view == "sin_cambios":
        return category == "sin_cambios"
    if view == "actualizaciones":
        return category in {"completar", "modificado"}
    if view == "revision":
        return person["needs_review"] or category in {"duplicado", "conflicto_identidad", "conflicto_inscripcion", "invalido"}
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
