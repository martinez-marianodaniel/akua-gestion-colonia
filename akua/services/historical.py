"""Una constancia administrativa no es un movimiento ni tiene importe o fecha de pago."""
import json
import re
from sqlalchemy import select, text

from akua.models import ImportCell, ImportFact, Payment
from akua.services.cleaning import parse_money
from akua.services.intake import ApplyConflict
from akua.services.import_finance import mark_reviewed
from akua.services.payments import confirmed_figures, register_payment
from akua.text_norm import fold


def signal(value):
    value = " ".join(fold(value or "").strip(" .").split())
    if re.fullmatch(r"(?:tranf|traf|tramf|tranfe|transf|transferencia|transfer)", value):
        return "transferencia"
    if value=="senado":
        return "sena"
    if re.fullmatch(r"(?:pago|pagado|pasgo|abonado|abono)(?: (?:la )?temporada(?: completa)?)?", value):
        return "pago"
    return ""


def events(session, person_id=None):
    query = """SELECT h.*, p.status AS payment_status, e.status AS account_status
               FROM historical_events h JOIN enrollments e ON e.id=h.enrollment_id
               LEFT JOIN payments p ON h.payment_id=p.id"""
    if person_id is not None:
        query += " WHERE e.person_id=:pid"
    return list(session.execute(text(query+" ORDER BY h.id"), {"pid":person_id}).mappings())


def latest(session, eid):
    return session.execute(text("""SELECT * FROM historical_events WHERE enrollment_id=:eid
                                ORDER BY id DESC LIMIT 1"""), {"eid":eid}).mappings().first()


def states(log):
    return {row["enrollment_id"]:row for row in log}


def code(event, ordinary, uncertain=False, *, only_deposit=False):
    """Estado administrativo. Una seña cuantificada no depende de conocer la tarifa."""
    if event and event["action"] == "confirmar":
        return "pagado_historico" if event["kind"]=="completo" else "senado_historico"
    if uncertain:
        return "pendiente_revision"
    if event and event["action"] == "conciliar":
        if event["payment_status"] != "confirmado":
            return "pendiente_revision"
        if ordinary == "pendiente_revision":
            return "pagado" if event["kind"]=="completo" else "senado"
    return "senado" if only_deposit else ordinary


def append(session, account, prior, action, kind, sources, reason, payment=None):
    session.execute(text("""INSERT INTO historical_events
        (enrollment_id,prior_id,action,kind,sources,reason,payment_id)
        VALUES (:eid,:prior,:action,:kind,:sources,:reason,:payment)"""),
        dict(eid=account.id, prior=prior["id"] if prior else None, action=action, kind=kind,
             sources=json.dumps(sources), reason=reason, payment=payment))


def confirm(session, account, kind, cells, reason, prior=None):
    if (account.status!="activa" or kind not in ("completo","sena")
            or (prior and prior["action"]!="revertir")):
        raise ApplyConflict("La cuenta ya tiene una confirmación. Revisá su historial.")
    if account.agreed_total_cents is not None and confirmed_figures(account)[0]>=account.agreed_total_cents:
        raise ApplyConflict("La cuenta ya está cubierta por importes registrados.")
    ids = []
    for cell in cells:
        fact = session.get(ImportFact,cell.fact_id) if cell.fact_id else None
        if (not fact or cell.enrollment_id!=account.id or cell.kind!="texto"
                or fact.person_id!=account.person_id or fact.payment_id or cell.payment_id
                or fact.status!="pendiente" or cell.status!="pendiente" or cell.origin_key!=fact.origin_key):
            raise ApplyConflict("El origen del pago cambió. Revisá la cuenta.")
        mark_reviewed(session, fact, "anotacion")
        ids.append(cell.id)
    append(session,account,prior,"confirmar",kind,ids,reason)


def context(session, account, items):
    """El origen y los pendientes se comprueban por inscripción, también al guardar."""
    related = [i for i in items if i["account"] is account]
    pending = [i for i in related if i["status"]!="revisado"]
    if pending and all(i["status"]=="pendiente" and i["cell"].kind=="texto"
                       and signal(i["cell"].raw_text) for i in pending):
        return "excel"
    return ""


def operate(session, account, form):
    prior = latest(session, account.id)
    action = form.get("accion")
    reason = " ".join(form.get("motivo","").split())
    if not reason or len(reason)>500 or str(prior["id"] if prior else 0)!=form.get("historial"):
        raise ApplyConflict("Indicá el motivo y verificá que la cuenta siga vigente.")
    if action=="historico":
        from akua.services.import_finance import review_items
        all_items = review_items(session, account.person_id)
        origin = context(session, account, all_items)
        if origin != "excel":
            raise ApplyConflict("No hay pagos anteriores para confirmar en esta cuenta. Revisá los datos originales.")
        items = [i for i in all_items if i["account"] is account
                 and i["status"]!="revisado"]
        confirm(session,account,form.get("tipo"),[i["cell"] for i in items],reason,prior)
        return account.id,"historico"
    if not prior or prior["action"]=="revertir":
        raise ApplyConflict("Ya se resolvió esta confirmación.")
    sources = json.loads(prior["sources"])
    if action=="revertir":
        for cid in sources:
            cell = session.get(ImportCell,cid)
            fact = session.get(ImportFact,cell.fact_id)
            if fact.status=="anotacion" and not fact.payment_id:
                mark_reviewed(session,fact,"pendiente")
        append(session,account,prior,"revertir",prior["kind"],sources,reason)
        return account.id,"revertida"
    if prior["action"]!="confirmar" or action!="cuantificar":
        raise ApplyConflict("No hay pagos anteriores con monto desconocido.")
    paid = confirmed_figures(account)[0]
    full = prior["kind"]=="completo"
    try:
        amount = parse_money(form.get("importe",""))
    except ValueError:
        amount = None
    if not amount or amount<=0 or amount>2**63-1:
        raise ApplyConflict("Ingresá un importe comprobado mayor que cero.")
    if full and account.agreed_total_cents not in (None,amount):
        raise ApplyConflict("El total recibido debe coincidir con el precio acordado. Revisá el precio o deshacé la confirmación del pago.")
    delta = amount-paid if full else amount
    if form.get("vinculo") not in (None,"","nuevo"):
        payment = next((p for p in account.payments if str(p.id)==form["vinculo"] and p.status=="confirmado"),None)
        if not payment or (full and delta!=0) or (not full and (payment.amount_cents!=amount or payment.concept!="sena")):
            raise ApplyConflict("El importe no coincide con lo registrado en esta cuenta.")
    else:
        if delta<=0 or (not full and any(p.status=="confirmado" and p.amount_cents==amount for p in account.payments)):
            raise ApplyConflict("Verificá si ya existe este pago y vinculalo sin volver a cobrar.")
        key = "historico-"+str(prior["id"])
        payment = register_payment(session, account, dict(amount_cents=delta,concept="saldo" if full else "sena",
            concept_detail="",paid_on=None,method=None,notes="Conciliación histórica · "+reason,
            client_key=key,operation_key=key,emitir=False), historical_id=prior["id"])
    for cid in sources:
        cell = session.get(ImportCell,cid)
        fact = session.get(ImportFact,cell.fact_id)
        if fact.status!="anotacion" or fact.payment_id or cell.enrollment_id!=account.id:
            raise ApplyConflict("El origen de la confirmación ya cambió.")
        from akua.services.intake import _mark_registered
        _mark_registered(session,fact,payment.id)
    append(session,account,prior,"conciliar",prior["kind"],sources,reason,payment.id)
    return account.id,"conciliada"
