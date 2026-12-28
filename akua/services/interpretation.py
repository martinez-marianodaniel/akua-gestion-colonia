"""Interpretación local por chico. Solo las decisiones explícitas autorizan cobros."""
from collections import defaultdict
import json
import re

from sqlalchemy import select

from akua.models import Enrollment, ImportCell, ImportFact, ImportLink, ImportRow, Period
from akua.services.cleaning import parse_money
from akua.services.format import format_ars
from akua.services.intake import ApplyConflict, SHIFTS, _mark_registered, _source_keys
from akua.services.payments import register_payment
from akua.text_norm import fold


def proposals(session, batch):
    """Resolver componentes antes de filtrar o paginar. No confiar en totales del navegador."""
    rows = list(session.scalars(select(ImportRow).filter_by(batch_id=batch.id).order_by(ImportRow.id)))
    data = {r.id: json.loads(r.proposed_json) for r in rows}
    cells = defaultdict(list)
    for cell in session.scalars(select(ImportCell).where(
            ImportCell.batch_id == batch.id, ImportCell.kind != "vacio").order_by(ImportCell.id)):
        cells[cell.row_id].append(cell)
    by_key = defaultdict(list)
    for row in rows:
        by_key[row.cluster_key].append(row)
    drafts = json.loads(batch.summary_json).get("review", {})
    seen = set()
    for key in by_key:
        if key in seen:
            continue
        todo = [key]
        group = []
        while todo:
            other = todo.pop()
            if other not in seen:
                seen.add(other)
                for r in by_key[other]:
                    group.append(r)
                    todo.extend(rel["cluster"] for rel in data[r.id].get("relations", []) if rel["cluster"] in by_key)
        group.sort(key=lambda r: r.id)
        details = [data[r.id] for r in group]
        # Cambios sobre un legajo anterior, datos contradictorios y otras modalidades
        # conservan la revisión individual y todas sus verificaciones originales.
        if any(r.person_id or r.enrollment_id or r.decision == "enlazado"
               or r.category not in {"nuevo", "duplicado", "conflicto_identidad"}
               or not r.group_code or not r.period_code or json.loads(r.baseline_json).get("person_id")
               for r in group) or any(d.get("candidates") or d.get("other_span")
                   or any("Verificá la identidad" in w for w in d.get("warnings", [])) for d in details):
            continue
        shifts = {d["shift"] for d in details if d["shift"]}
        identity = len({r.cluster_key for r in group}) > 1 or any(r.category != "nuevo" for r in group)
        season = any(d["temporada"] for d in details)
        if not (season or identity):
            continue
        if (len({r.group_code for r in group}) != 1 or len(group) != len({r.period_code for r in group})
                or len(shifts) > 1 or not shifts.issubset(SHIFTS)
                or any(len({fold(d.get(k) or "") for d in details if d.get(k)}) > 1
                       for k in ("dni", "birth_raw", "tutor_name"))):
            continue
        phones = [{d.get("phone_1"), d.get("phone_2")} - {"", None} for d in details]
        if any(a and b and a.isdisjoint(b) for a in phones for b in phones):
            continue
        if identity and (len(group) < 2 or len({r.cluster_key for r in group}) == 1
                         and not any(d.get("relations") for d in details)):
            continue
        main = max(group, key=lambda r: (bool(data[r.id]["phone_1"]), bool(data[r.id]["tutor_name"]),
                                         bool(data[r.id]["shift"]), len(data[r.id]["child_name"])))
        sources = [c for r in group for c in cells[r.id]]
        deposit = [c for c in sources if c.field_code == "inscripcion" and data[c.row_id].get("deposit_header")
                   and c.kind == "numero" and (c.numeric_cents or 0) > 0]
        refs = [c for c in sources if c.field_code != "inscripcion" and c.kind == "numero" and (c.numeric_cents or 0) > 0]
        amounts = {c.numeric_cents for c in refs}
        amount = next(iter(amounts)) if season and len(amounts) == 1 else None
        paid = False
        short = []
        ambiguous = False
        evidence = []
        for c in sources:
            if c in deposit or c in refs:
                continue
            text = " ".join(fold(c.raw_text).split()).strip(" .")
            abbreviation = re.fullmatch(r"\$?\s*(\d{1,9})\s*(?:temp[.\s-]*orada|temp\.?)(?: completa)?", text)
            if abbreviation and amount and int(abbreviation[1]) * 100000 == amount:
                short.append(c.raw_text)
            elif re.fullmatch(r"(?:pago|abonado|pagado|abono)(?: (?:la )?(?:temporada|temp)(?: completa)?)?", text):
                paid = True
                evidence.append(c.raw_text)
            elif text not in {"temporada", "temporada completa"}:
                ambiguous = True
        notes = " ".join(fold(d["observation"] or "") for d in details)
        if re.search(r"\b(?:resta\w*|debe|no|pendiente|parcial|falta\w*|saldo|adeuda|futur\w*|proxim\w*|pagara|abonara|contratara|previst\w*)\b", notes):
            ambiguous = True
        if re.search(r"\b(?:pago|pagado|abono) (?:la )?temporada\b", notes):
            paid = True
            evidence.append("pago de temporada en Observación")
        repeated = len({c.row_id for c in refs}) > 1 and len({c.row_id for c in refs}) == len(refs)
        clear = (amount and paid and (repeated or short) and not ambiguous and len(deposit) <= 1
                 and (not deposit or deposit[0].numeric_cents < amount)
                 and all(not c.payment_id and c.status in {"pendiente", "conflicto"} for c in sources))
        from akua.services.historical import signal
        historical = season and paid and not ambiguous and bool(sources) and all(
            c.kind=="texto" and signal(c.raw_text) in {"pago","transferencia"} and c.status=="pendiente" and c.fact_id
            and not c.payment_id for c in sources)
        head = str(group[0].id)
        yield dict(id=head, historical=historical, rows=group, data=data, cells=cells, primary=main.id, identity=identity,
                   shift=next(iter(shifts), ""), season=season, price=amount if repeated or short else None,
                   amount=amount if clear else None, deposit=deposit[0].numeric_cents if len(deposit)==1 else None,
                   refs=refs, deposits=deposit, sources=sources, short=short, evidence=evidence,
                   draft=drafts.get(head, {}), group=data[main.id]["group_label"],
                   names=list(dict.fromkeys(d["child_name"] for d in details)),
                   periods=[d["period_label"] for d in details])


FIELDS = ("identity", "primary", "first", "last", "shift", "mode", "price", "money", "split", "approve", "extend", "historic")


def save_drafts(batch, form):
    info = json.loads(batch.summary_json)
    if "grupos" in form:
        try:
            data = json.loads(form["grupos"])
            if isinstance(data, dict):
                info["bulk"] = {k:v for k,v in data.items() if isinstance(v,dict) and
                                isinstance(v.get("ids"),list) and all(isinstance(x,str) for x in v["ids"])}
        except ValueError:
            info.pop("bulk", None)
    drafts = info.setdefault("review", {})
    for key in form.getlist("caso"):
        if key.isdigit():
            drafts[key] = {k: form.get(f"caso-{key}-{k}", "").strip()[:100] for k in FIELDS}
    batch.summary_json = json.dumps(info, ensure_ascii=False)


def prepare(session, batch, review):
    actions = []
    from akua.services.batch_review import bulk_groups, choices
    cases = list(proposals(session,batch))
    groups,_ = bulk_groups(session,batch,cases)
    for kind, item in choices(groups,review.get("grupos")):
        if "historical" in item:
            if item["mode"]=="temporada":
                for p in item["historical"]:
                    p["row"].modality_choice = "temporada"
            actions.append((None,"historico",item))
        elif kind == "turnos":
            row=item["row"]
            data=json.loads(row.proposed_json)
            data.update(original_shift=data["shift"],shift=item["shift"],turno_confirmado=True)
            row.proposed_json=json.dumps(data,ensure_ascii=False)
            row.modality_choice="mes"
        elif kind in ("temporadas", "contratos"):
            c=item["case"]
            d=c["data"][c["primary"]]
            c["draft"]=dict(approve="1",mode="temporada",money="full" if kind=="temporadas" else "unknown",shift=c["shift"],primary=str(c["primary"]),
                            first=d["first_name"],last=d["last_name"],price=format_ars(c["price"]))
        elif kind=="senas":
            actions.append((None,kind,[item["cell"].id]))
        else:
            actions.append((None,kind,[item["parts"][k].id for k in ("h","other","note")]))
    for case in cases:
        rows, draft = case["rows"], case["draft"]
        identity = draft.get("identity") if case["identity"] else "same"
        if identity != "same" or (not case["identity"] and draft.get("approve") != "1"):
            for r in rows:
                r.decision = "crear" if identity == "different" else "pendiente"
                r.modality_choice = ""
                if identity == "different":
                    d = case["data"][r.id]
                    if d["shift"] in SHIFTS and not d["temporada"]:
                        r.modality_choice = "mes"
            continue
        mode = draft.get("mode")
        shift = draft.get("shift")
        if mode not in {"mes", "temporada"} or shift not in SHIFTS:
            raise ApplyConflict("Elegí turno y modalidad para el caso confirmado o dejalo para más adelante.")
        main = next((r for r in rows if str(r.id) == draft.get("primary")), None)
        if not main:
            raise ApplyConflict("Elegí la fila principal.")
        try:
            price = parse_money(draft.get("price", "")) if mode == "temporada" else None
        except ValueError:
            raise ApplyConflict("Revisá el precio de temporada.")
        if price and price > 2**63-1:
            raise ApplyConflict("El precio de temporada es demasiado alto.")
        decision = draft.get("money") or "unknown"
        if mode != "temporada":
            decision = "unknown"
        if mode=="temporada" and len(rows)==2 and draft.get("extend")!="1":
            raise ApplyConflict("Confirmá el mes adicional antes de contratar la temporada completa.")
        if mode=="temporada" and draft.get("historic")=="1":
            if not case["historical"] or decision!="unknown":
                raise ApplyConflict("Revisá el origen del pago de temporada.")
            decision="historico"
        if decision not in {"unknown","historico"} and (not case["amount"] or price != case["amount"] or
                decision not in ({"included", "extra"} if case["deposit"] else {"full"})):
            raise ApplyConflict("El cobro no coincide con la propuesta. Dejá el pago sin determinar para revisarlo.")
        primary = case["data"][main.id]
        names = (draft.get("first"), draft.get("last"))
        if not all(names) or max(map(len, names)) > 80:
            raise ApplyConflict("Revisá el nombre y el apellido del registro principal.")
        for r in rows:
            d = case["data"][r.id]
            if any(session.scalar(select(ImportLink.person_id).filter_by(source_key=k)) for k in _source_keys(d)):
                raise ApplyConflict("Ya se vinculó esta identidad. Volvé a analizar el archivo.")
            d["original_key"] = _source_keys(d)[0]
            d["original_shift"] = d["shift"]
            d["original_name"] = [d["first_name"], d["last_name"]]
            d["shift"] = shift
            d["primary"] = r.id == main.id
            d["confirmed_name"] = True
            d["first_name"], d["last_name"] = names
            d["reviewed_as"] = {"primary": main.id, "mode": mode, "price": price, "money": decision,
                                "deposit": case["deposit"], "proposal": case["amount"], "head": case["id"],
                                "sources": [c.id for c in case["sources"]],
                                "refs": [c.id for c in case["refs"]], "deposits": [c.id for c in case["deposits"]]}
            r.cluster_key = main.cluster_key
            r.modality_choice = mode
            r.decision = "crear"
        # Conservar la escritura original de cada fila y el contacto disponible.
        primary["original_contact"] = [primary.get(k) for k in ("tutor_name", "phone_1", "phone_2")]
        for k in ("tutor_name", "phone_1", "phone_2", "dni", "birth_raw"):
            primary[k] = primary.get(k) or next((case["data"][r.id][k] for r in rows if case["data"][r.id].get(k)), "")
        for r in rows:
            r.proposed_json = json.dumps(case["data"][r.id], ensure_ascii=False)
        if mode == "temporada":
            actions.append((case, price, decision))
    session.flush()
    return actions


def settle(session, batch, actions, result):
    """Aplicar después de vincular los orígenes y antes del commit de la importación."""
    result["interpretations"] = []
    for case, price, decision in actions:
        if case is None and price=="historico":
            from akua.services.batch_review import apply_history
            apply_history(session,decision,result)
            continue
        if case is None:
            from akua.services.batch_review import apply_parts, confirm_advance, split_amounts
            cells=[session.get(ImportCell, cid) for cid in decision]
            cell=cells[0]
            account=session.get(Enrollment,cell.enrollment_id) if cell.enrollment_id else None
            if (not account or account.modality!="mes" or account.payments or cell.status!="pendiente"
                    or cell.person_id!=account.person_id or not cell.fact_id or cell.payment_id):
                raise ApplyConflict("Cambió la cuenta o la seña. Revisá el origen antes de volver a confirmar.")
            if price=="parciales":
                parts=split_amounts(cells)
                if not parts:
                    raise ApplyConflict("Cambiaron los importes del mes.")
                apply_parts(session,account,parts)
                result["partial_total"]=result.get("partial_total",0)+parts["paid"]
            else:
                confirm_advance(session,cell,account)
                result["monthly_total"]=result.get("monthly_total",0)+cell.numeric_cents
            continue
        rows = [session.get(ImportRow, r.id) for r in case["rows"]]
        account = session.get(Enrollment, rows[0].enrollment_id)
        if (not account or account.modality != "temporada" or account.agreed_total_cents is not None
                or account.payments or any(r.enrollment_id != account.id for r in rows)):
            raise ApplyConflict("La cuenta cambió. Revisá los datos antes de confirmar la temporada.")
        account.agreed_total_cents = price
        session.flush()
        total = None
        if decision=="historico":
            from akua.services.historical import confirm
            confirm(session,account,"completo",[session.get(ImportCell,c.id) for c in case["sources"]],
                    "Pago de temporada verificado al importar")
            result["administrative"]=result.get("administrative",0)+1
        elif decision != "unknown":
            total = pay_season(session, account, case, decision, case["draft"].get("split") == "1")
        result["interpretations"].append(dict(person=account.person_id, price=price, received=total,
                                                decision=decision))
    session.flush()
    result["finance_pending"] = len(set(session.scalars(select(ImportCell.fact_id).where(
        ImportCell.batch_id == batch.id, ImportCell.status == "pendiente"))))


def pay_season(session, account, case, decision, split):
    amount, deposit = case["amount"], case["deposit"]
    separate = decision == "extra" or (decision == "included" and split)
    operation = "excel-temporada-" + str(case["id"])
    facts = {}
    for cell in case["sources"]:
        session.refresh(cell)
        fact = session.get(ImportFact, cell.fact_id) if cell.fact_id else None
        if (not fact or fact.payment_id or fact.status != "pendiente" or cell.status != "pendiente"
                or fact.person_id != account.person_id or cell.enrollment_id != account.id or cell.payment_id
                or fact.id in facts):
            raise ApplyConflict("Ya hay un movimiento o una duda sobre este origen. Revisá el pago antes de confirmar.")
        facts[fact.id] = cell

    def record(value, concept, key, period=None):
        return register_payment(session, account, dict(amount_cents=value, paid_on=None, method=None,
            period_id=period, concept=concept, concept_detail="", notes=f"Excel · Temporada · {description}",
            emitir=False, operation_key=operation, client_key=key),
            additional_deposit=decision == "extra" and concept == "sena")

    description = {"included": "seña incluida" if not separate else "seña y saldo por separado",
                   "full": "pago completo", "extra": "seña adicional confirmada"}[decision]
    main = record(amount - deposit if separate and decision == "included" else amount,
                  "saldo", case["refs"][0].origin_key)
    if separate:
        source = case["deposits"][0]
        period = session.scalar(select(Period).filter_by(season_id=account.season_id,
            code=session.get(ImportRow, source.row_id).period_code))
        if not period:
            raise ApplyConflict("No se pudo comprobar el período de la seña.")
        advance = record(deposit, "sena", source.origin_key, period.id)
    for fid, cell in facts.items():
        movement = advance if separate and cell in case["deposits"] else main
        _mark_registered(session, session.get(ImportFact, fid), movement.id)
    return amount + (deposit if decision == "extra" else 0)


def outside_total(cases, visible):
    total = 0
    for case in cases:
        d = case["draft"]
        if int(case["id"]) in visible or d.get("mode") != "temporada" or not case["amount"]:
            continue
        if d.get("identity") == "same" or d.get("approve") == "1":
            if d.get("money") in {"included", "full", "extra"}:
                total += case["amount"] + (case["deposit"] if d["money"] == "extra" else 0)
    return total



def pending_season(session, account):
    """Retomar una propuesta sin duplicar referencias ni cambiar una cuenta ya utilizada."""
    if account.modality != "temporada" or account.status != "activa" or account.payments:
        return None
    rows = session.scalars(select(ImportRow).filter_by(enrollment_id=account.id, decision="conservar"))
    for row in rows:
        d = json.loads(row.proposed_json).get("reviewed_as", {})
        if (d.get("money") != "unknown" or not d.get("proposal") or str(row.id) != d.get("head")
                or d["proposal"] != account.agreed_total_cents or d.get("mode") != "temporada"):
            continue
        cells = {c.id: c for c in session.scalars(select(ImportCell).where(
            ImportCell.enrollment_id == account.id, ImportCell.id.in_(d["sources"])))}
        if len(cells) != len(d["sources"]) or any(c.status != "pendiente" for c in cells.values()):
            continue
        changed = session.scalar(select(ImportCell.id).where(
            ImportCell.fact_id.in_([c.fact_id for c in cells.values()]),
            ImportCell.status.in_(("cambio", "conflicto"))))
        if changed:
            continue
        return dict(id=d["head"], amount=d["proposal"], deposit=d["deposit"], sources=list(cells.values()),
                    deposits=[cells[i] for i in d["deposits"]], refs=[cells[i] for i in d["refs"]])
    return None


def resolve_pending(session, accounts, form):
    if len(accounts) != 1:
        raise ApplyConflict("Revisá la temporada activa.")
    account = accounts[0]
    case = pending_season(session, account)
    decision = form.get("money")
    if (not case or case["id"] != form.get("origen")
            or decision not in ({"included", "extra"} if case["deposit"] else {"full"})):
        raise ApplyConflict("El origen ya cambió o falta confirmar el pago.")
    pay_season(session, account, case, decision, form.get("split") == "1")
    return account.id, "pago_temporada"


def uncertain_accounts(session, person_id=None):
    """Un pago importado sin verificar no equivale a una deuda impaga."""
    query = (select(ImportRow.enrollment_id, ImportRow.proposed_json)
             .join(ImportCell, ImportCell.row_id == ImportRow.id)
             .where(ImportRow.enrollment_id.is_not(None), ImportRow.decision == "conservar",
                    ImportCell.status.in_(("pendiente", "conflicto", "cambio")),
                    ImportRow.proposed_json.contains('"reviewed_as"')))
    if person_id is not None:
        query = query.where(ImportRow.person_id == person_id)
    from akua.services.historical import signal
    signals = select(ImportCell).where(ImportCell.field_code.in_(("inscripcion","total")), ImportCell.kind=="texto",
        ImportCell.status.in_(("pendiente","conflicto","cambio")), ImportCell.enrollment_id.is_not(None))
    if person_id is not None:
        signals=signals.where(ImportCell.person_id==person_id)
    result = {c.enrollment_id for c in session.scalars(signals) if signal(c.raw_text)}
    for eid, payload in session.execute(query):
        d = json.loads(payload).get("reviewed_as", {})
        if d.get("money") == "unknown" and d.get("mode") == "temporada":
            result.add(eid)
    return result
