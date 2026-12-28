"""Reglas de revisión por archivo. Los importes y orígenes siempre se recalculan en el servidor."""
from collections import defaultdict
import hashlib
import json
import re

from sqlalchemy import select

from akua.models import Enrollment, ImportCell, ImportFact, ImportRow, Payment, Period
from akua.services.cleaning import parse_money
from akua.services.format import format_ars
from akua.services.intake import ApplyConflict, _mark_registered, reconcile_cell
from akua.services.import_finance import mark_reviewed
from akua.services.payments import register_payment
from akua.text_norm import fold


RULES = {
    "con_sena": ("Seña con monto y posible pago del mes", "Si confirmás, el mes queda sin deuda y solo se suma la seña a la recaudación."),
    "completos": ("Posibles mensualidades pagadas", "TOTAL indica pago o transferencia. Confirmá el mes o elegí solo seña, sin registrar dinero."),
    "historicas": ("Señas con monto desconocido", "La columna INSCRIPCIÓN indica una seña. Falta saber cuánto se pagó para calcular el saldo."),
    "varios": ("Varios meses con marcas de pago", "Se mantienen los meses individuales. Podés elegir temporada si figuran los tres meses. Solo se suman las señas con monto."),
    "senas": ("Señas mensuales", "La columna INSCRIPCIÓN indica el monto de la seña del mes confirmado. Se descuenta una vez del saldo."),
    "parciales": ("Seña, pago parcial y saldo", "Confirmá que son dos pagos independientes. El saldo escrito se suma para calcular el precio, nunca como dinero recibido."),
    "temporadas": ("Temporadas con pago completo", "Una sola cuenta y un solo cobro por las referencias coincidentes. Sin dudas de identidad ni señas por separar."),
    "turnos": ("Meses con turno sugerido", "Se repite el único turno informado en los meses vacíos del mismo chico y grupo. Se mantienen cuentas mensuales."),
}


def remainder(text):
    match = re.fullmatch(r"(?:restan?|faltan?|saldo(?:\s+pendiente)?|queda(?:n)?(?:\s+por\s+pagar)?)"
                         r"\s*[:=–-]?\s*(?:ars\s*)?\$?\s*(\d[\d. ]*(?:,\d{1,2})?)\s*(?:pesos)?",
                         fold(text or "").strip())
    if match:
        try:
            return parse_money(match[1], allow_zero=True)
        except ValueError:
            pass
    return None


def unknown_deposit(cell):
    from akua.services.historical import signal
    return cell.field_code=="inscripcion" and cell.kind=="texto" and bool(signal(cell.raw_text))


def hints(data, cells):
    notes = []
    text = fold(" ".join([data.get("observation", "")] + [c.raw_text for c in cells]))
    if any(unknown_deposit(c) for c in cells):
        notes.append("Seña con monto desconocido. Verificá cuánto se recibió antes de calcular el saldo.")
    if re.search(r"\bpromo\w*\b", text) and re.search(r"\b(?:mes\w*|completo)\b", text):
        notes.append("Posible acuerdo de varios meses. Falta confirmar el alcance y el precio.")
    if re.search(r"\b(?:tramf|traf|tranf|tranfe|transf\w*)\b", text):
        notes.append("Posible transferencia. Verificá si las menciones se refieren al mismo pago.")
    if re.search(r"\b(?:dicimbre|pasgo|pago)\b", text) and not notes:
        notes.append("Anotación por verificar. El texto solo no acredita un pago.")
    return notes


def split_amounts(cells):
    if len(cells) != 3:
        return None
    h = next((c for c in cells if c.field_code == "inscripcion" and c.kind == "numero"), None)
    other = next((c for c in cells if c.field_code in {"sena_1", "sena_2"} and c.kind == "numero"), None)
    note = next((c for c in cells if c.kind == "texto" and remainder(c.raw_text) is not None), None)
    if not h or not other or not note or h.numeric_cents == other.numeric_cents:
        return None
    if min(h.numeric_cents or 0, other.numeric_cents or 0) <= 0:
        return None
    due = remainder(note.raw_text)
    paid = h.numeric_cents + other.numeric_cents
    if paid + due > 2**53-1:
        return None
    return dict(h=h, other=other, note=note, price=paid+due, due=due, paid=paid)


def entry(origin, data, value, detail, **kw):
    return dict(id=str(origin.id), label=data["child_name"], period=data["period_label"],
                value=value, detail=detail, **kw)


def administrative_options(records, money):
    """Señales compatibles de altas mensuales. Una mención de mes remite a otra fila."""
    from akua.services.historical import signal
    month = {"diciembre":"12", "dicimbre":"12", "diciemre":"12", "dic":"12",
             "enero":"01","ene":"01","febrero":"02","feb":"02"}
    parsed = []
    promo = False
    for row, data in records:
        cells = money[row.id]
        note = " ".join(fold(data.get("observation") or "").split())
        if note and not re.fullmatch(r"promo(?:cion)? (?:mes 3|3 meses)(?: completo[s]?)?",note):
            return []
        promo |= bool(note)
        if not (data.get("deposit_header") and data.get("shift") in {"jornada","manana","tarde"}
                and row.modality_choice=="mes" and cells and all(
                    c.field_code in {"inscripcion","total"} and c.status=="pendiente" and c.fact_id
                    and not c.payment_id for c in cells)):
            return []
        h = next((c for c in cells if c.field_code=="inscripcion"),None)
        total = next((c for c in cells if c.field_code=="total"),None)
        if total and (total.kind!="texto" or signal(total.raw_text) not in {"pago","transferencia"}):
            return []
        ref = month.get(fold(h.raw_text).strip(" .")) if h and h.kind=="texto" else None
        advance = h if h and h.kind=="numero" and (h.numeric_cents or 0)>0 else None
        if h and not advance and not ref and not (h.kind=="texto" and signal(h.raw_text)):
            return []
        if not total and (advance or ref or not h):
            return []
        parsed.append(dict(row=row, data=data, advance=advance, ref=ref, total=total,
                           texts=[c for c in cells if c.kind=="texto"]))
    periods = {x["row"].period_code[-2:] for x in parsed}
    for part in parsed:
        ref = part["ref"]
        if ref and not any(x["row"].period_code.endswith("-"+ref) and x["advance"]
                           and x["row"] is not part["row"] for x in parsed):
            return []
    if promo and periods!={"12","01","02"}:
        return []
    if len(parsed)>1 and all(x["total"] for x in parsed):
        bundles = [parsed]
    elif promo or any(x["ref"] for x in parsed):
        return []
    else:
        bundles = [[x] for x in parsed]
    options = []
    for parts in bundles:
        value = sum(x["advance"].numeric_cents for x in parts if x["advance"])
        multiple = len(parts)>1
        if multiple and sum(bool(x["advance"]) for x in parts)>1:
            return []
        kind = ("varios" if multiple else "con_sena" if value else
                "completos" if parts[0]["total"] else "historicas")
        modes = {"mes":"Pagó los meses completos" if multiple else "Pagó el mes completo"}
        if not multiple and not value:
            modes["sena"] = "Pagó solamente la seña"
        if kind=="historicas":
            modes.pop("mes")
        if multiple and periods=={"12","01","02"}:
            modes["temporada"] = "Temporada completa abonada"
        detail = []
        if promo:
            detail.append("Posible promoción por los tres meses")
        if value:
            detail.append("Se registra solo la seña de "+format_ars(value))
        if any(x["ref"] for x in parts):
            detail.append("La seña del otro mes se cuenta una sola vez")
        if any(signal(c.raw_text)=="transferencia" for x in parts for c in x["texts"]):
            detail.append("Posible transferencia. Las menciones no se suman")
        detail.append(" · ".join(x["data"]["period_label"]+" "+", ".join(
            ("Inscripción " if c.field_code=="inscripcion" else "Total ")+c.raw_text for c in x["texts"]) for x in parts))
        item = entry(parts[0]["row"],parts[0]["data"],value," · ".join(detail), historical=parts,modes=modes)
        item["period"] = " / ".join(x["data"]["period_label"] for x in parts)
        options.append((kind,item))
    return options


def apply_history(session, planned, result):
    from akua.services.historical import confirm, latest
    processed = set()
    for part in planned["historical"]:
        row = session.get(ImportRow,part["row"].id)
        account = session.get(Enrollment,row.enrollment_id) if row.enrollment_id else None
        if (not account or account.person_id!=row.person_id or account.status!="activa"
                or account.agreed_total_cents is not None or row.decision!="conservar"
                or account.modality!=("temporada" if planned["mode"]=="temporada" else "mes")
                or (account.id not in processed and (account.payments or latest(session,account.id)))):
            raise ApplyConflict("La cuenta cambió. Revisá el origen antes de confirmar el pago anterior.")
        processed.add(account.id)
        if part["advance"]:
            cell = session.get(ImportCell,part["advance"].id)
            if cell.enrollment_id!=account.id or cell.payment_id or cell.status!="pendiente":
                raise ApplyConflict("La seña ya se registró o cambió de cuenta.")
            confirm_advance(session,cell,account)
            result["numeric_history"] = result.get("numeric_history",0)+cell.numeric_cents
        part["account"] = account
    if len(processed)!=(1 if planned["mode"]=="temporada" else len(planned["historical"])):
        raise ApplyConflict("No coinciden los períodos del contrato.")
    for eid in sorted(processed):
        cells = [session.get(ImportCell,c.id) for x in planned["historical"] if x["account"].id==eid for c in x["texts"]]
        kind = "sena" if planned["mode"]=="sena" else "completo"
        confirm(session,session.get(Enrollment,eid),kind,cells,
                "Archivo · "+planned["modes"][planned["mode"]]+" · "+planned["detail"])
        result["administrative"] = result.get("administrative",0)+1


def bulk_groups(session, batch, cases):
    items = defaultdict(list)
    warnings = defaultdict(list)
    rows = defaultdict(list)
    money = defaultdict(list)
    for row, cell in session.execute(select(ImportRow, ImportCell)
            .outerjoin(ImportCell, (ImportCell.row_id == ImportRow.id) & (ImportCell.kind != "vacio"))
            .where(ImportRow.batch_id == batch.id).order_by(ImportRow.id, ImportCell.id)):
        if not rows[row.cluster_key] or rows[row.cluster_key][-1].id != row.id:
            rows[row.cluster_key].append(row)
        if cell:
            money[row.id].append(cell)
    reserved = {row.id for c in cases for row in c["rows"]}
    for c in cases:
        if (c["season"] and len(c["rows"])==3 and not c["identity"] and c["amount"] and not c["deposit"] and c["shift"]
                and all(x.status=="pendiente" and x.fact_id for x in c["sources"])
                and all(r.category == "nuevo" and r.safe for r in c["rows"])):
            row = c["rows"][0]
            items["temporadas"].append(entry(row,c["data"][c["primary"]],c["amount"],
                "Turno " + {"jornada":"Jornada completa","manana":"Mañana","tarde":"Tarde"}.get(c["shift"], c["shift"])
                + " · Grupo " + c["group"] + " · " + ", ".join(c["periods"]), case=c))
            c["bulk"] = True
    for members in rows.values():
        records = [(r, json.loads(r.proposed_json)) for r in members]
        turns = {d["shift"] for r,d in records if d["shift"]}
        simple = all(r.id not in reserved and not r.person_id and not r.enrollment_id and r.category=="nuevo"
                     and r.safe and r.decision=="crear" and not d.get("relations")
                     and not d.get("season_mentioned") and not d.get("other_span") for r,d in records)
        complete = (simple and len(turns)==1 and turns <= {"manana","tarde","jornada"}
                    and len({r.group_code for r in members})==1
                    and len({r.period_code for r in members})==len(members)
                    and all(r.group_code and r.period_code for r in members))
        proposals = administrative_options(records,money) if complete else []
        if proposals:
            for kind,item in proposals:
                items[kind].append(item)
            continue
        for r,d in records:
            if r.id in reserved or r.enrollment_id:
                continue
            cells = money[r.id]
            if complete and not d["shift"] and not d["shift_raw"]:
                turn = next(iter(turns))
                label = {"manana":"Mañana", "tarde":"Tarde", "jornada":"Jornada completa"}[turn]
                items["turnos"].append(entry(r,d,0,label, row=r,shift=turn))
            if not cells:
                if d.get("observation"):
                    warnings[r.id].extend(hints(d,[]))
                continue
            candidate = (simple and r.modality_choice=="mes" and d.get("deposit_header")
                         and d["shift"] in {"manana","tarde","jornada"}
                         and len([x for x in members if x.period_code==r.period_code]) == 1
                         and all(c.status=="pendiente" and c.fact_id and not c.payment_id for c in cells))
            advance = next((c for c in cells if c.field_code=="inscripcion" and c.kind=="numero"
                            and (c.numeric_cents or 0)>0),None)
            parts = split_amounts(cells) if candidate else None
            if parts and not d.get("observation","").strip():
                summary = (f"Seña {format_ars(parts['h'].numeric_cents)} + parcial {format_ars(parts['other'].numeric_cents)}"
                           f" · Saldo {format_ars(parts['due'])} · Precio {format_ars(parts['price'])}")
                items["parciales"].append(entry(r,d,parts["paid"],summary,parts=parts))
                continue
            if (candidate and advance and not re.search(
                    r"\b(?:no|resta\w*|saldo|debe|devol\w*|anulad\w*|pendiente|promo\w*|falta\w*)\b",
                    fold(d.get("observation") or "")) and all(c is advance or (c.kind=="texto" and
                    re.fullmatch(r"(?:tramf|traf|tranf|tranfe|transf|transferencia)\.?",fold(c.raw_text).strip()))
                    for c in cells)):
                items["senas"].append(entry(r,d,advance.numeric_cents,"Seña del mes",cell=advance))
                if len(cells)==1:
                    continue
            if all(c.status in ("reconciliado","anotacion","acordado") for c in cells):
                continue
            warnings[r.id].extend(hints(d,cells))
            if advance and not candidate:
                warnings[r.id].append("Revisá esta seña por separado. Verificá el chico, el turno, la inscripción y los pagos anteriores.")
            elif advance and not any(i["id"]==str(r.id) for i in items["senas"]):
                warnings[r.id].append("Hay importes u observaciones que requieren verificar la seña. Revisalos juntos.")
            elif not warnings[r.id]:
                warnings[r.id].append("Importe por clasificar. Se conservará para verificación.")
    saved = json.loads(batch.summary_json).get("bulk", {})
    groups = {}
    for kind,(title,rule) in RULES.items():
        options = items[kind]
        if not options:
            continue
        state = [(x["id"],x["value"],x["detail"],x["label"],x["period"],[(p["row"].id, [c.id for c in p["texts"]],p["data"]["shift"]) for p in x.get("historical",[])]) for x in options]
        stamp = hashlib.sha256(json.dumps(state).encode()).hexdigest()
        prior = saved.get(kind,{})
        checked = set(prior.get("ids",[])) if prior.get("stamp")==stamp else set()
        for item in options:
            if "historical" in item:
                modes = prior.get("modes") if prior.get("stamp")==stamp else {}
                item["mode"] = (modes.get(item["id"]) if isinstance(modes,dict) else None) or next(iter(item["modes"]))
        groups[kind] = dict(title=title,rule=rule,options=options,stamp=stamp,checked=checked,
                            contracts=bool(prior.get("stamp")==stamp and prior.get("contracts") is True),
                            total=sum(x["value"] for x in options))
    return groups, warnings


def choices(groups, raw):
    try:
        data = json.loads(raw or "{}")
        if not isinstance(data,dict):
            raise ValueError
        for kind, state in data.items():
            if not isinstance(state,dict) or kind not in groups or groups[kind]["stamp"]!=state.get("stamp"):
                raise ValueError
            ids=state["ids"]
            if not isinstance(ids,list) or len(set(ids))!=len(ids):
                raise ValueError
            by_id={x["id"]:x for x in groups[kind]["options"]}
            for key in ids:
                item = by_id[key]
                if "historical" in item:
                    modes = state.get("modes",{})
                    if not isinstance(modes,dict):
                        raise ValueError
                    item["mode"] = modes.get(key,next(iter(item["modes"])))
                    if item["mode"] not in item["modes"]:
                        raise ValueError
                yield kind,item
            if kind=="temporadas" and state.get("contracts") is True:
                for key in sorted(by_id.keys() - set(ids)):
                    yield "contratos",by_id[key]
    except (ValueError, TypeError, KeyError):
        raise ApplyConflict("Cambió la selección del archivo. Revisá los grupos y volvé a confirmar.")


def apply_parts(session, account, parts):
    """Solo reutilizar una seña confirmada con exactamente el mismo origen."""
    if account.status!="activa" or account.modality!="mes" or account.agreed_total_cents not in (None,parts["price"]):
        raise ApplyConflict("La inscripción o el precio ya cambiaron.")
    h, other, note = (parts[k] for k in ("h","other","note"))
    for cell in (h,other,note):
        fact = session.get(ImportFact,cell.fact_id) if cell.fact_id else None
        allowed = "reconciliado" if cell is h and h.payment_id else "pendiente"
        if (not fact or cell.enrollment_id!=account.id or fact.person_id!=account.person_id
                or cell.status!=allowed or fact.status!=allowed or fact.payment_id!=cell.payment_id
                or fact.origin_key!=cell.origin_key or fact.period_code!=account.period.code
                or fact.group_code!=account.group.code or (cell is not h and cell.payment_id)):
            raise ApplyConflict("Hay cambios o pagos en este origen. Revisá la cuenta.")
    if not valid_payments(account,h):
        raise ApplyConflict("Hay otros pagos en el mes. Verificá si son los mismos.")
    account.agreed_total_cents=parts["price"]
    session.flush()
    if not h.payment_id:
        confirm_advance(session,h,account)
    payment = register_payment(session,account,dict(amount_cents=other.numeric_cents, paid_on=None,
        period_id=account.period_id, method=None, concept="parcial", concept_detail="", emitir=False,
        notes=f"Excel · Segundo pago confirmado · Lote {other.batch_id} · {other.sheet_name} {other.column_letter}{other.excel_row}",
        operation_key=f"excel-parcial-{other.id}",client_key=other.origin_key))
    _mark_registered(session,session.get(ImportFact,other.fact_id),payment.id)
    mark_reviewed(session,session.get(ImportFact,note.fact_id),"anotacion")


def valid_payments(account, h):
    if not h.payment_id:
        return not account.payments
    return (len(account.payments)==1 and any(p.id==h.payment_id and p.status=="confirmado" and
            p.concept=="sena" and p.amount_cents==h.numeric_cents and p.period_id==account.period_id
            for p in account.payments))


def confirm_advance(session,cell,account):
    error=reconcile_cell(session,cell.id,{"concept":"sena","amount":format_ars(cell.numeric_cents)},
                         reviewed_deposit=(cell,account))
    if error:
        raise ApplyConflict(error)


def pending_parts(items,account):
    if account.modality!="mes":
        return None
    subset=[i for i in items if i["account"] is account and i["status"]!="conflicto"]
    if len(subset)!=3 or not all(i["deposit_header"] for i in subset) or len({i["row"].id for i in subset})!=1:
        return None
    parts=split_amounts([i["cell"] for i in subset])
    if (not parts or not valid_payments(account,parts["h"])
            or account.agreed_total_cents not in (None,parts["price"])
            or any(parts[k].status!="pendiente" for k in ("other","note"))
            or parts["h"].status not in ("pendiente","reconciliado")):
        return None
    return parts
