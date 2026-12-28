"""Una vista por temporada. Las cuentas siguen siendo las unidades de cobro."""

import hashlib
import json
import secrets

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from akua.models import Enrollment, ImportCell, Payment, Period, Person
from akua.services.cleaning import parse_money
from akua.services.format import format_ars, format_date
from akua.services.import_finance import deposit_candidates
from akua.services.intake import ApplyConflict, _consolidate, consolidation_key
from akua.services.interpretation import pending_season, resolve_pending
from akua.services.labels import CONCEPT_LABELS, METHOD_LABELS
from akua.services.payments import confirmed_figures, register_payment, validate_payment


def active_accounts(session, person_id, season_id=None):
    query = select(Enrollment).filter_by(person_id=person_id, status="activa")
    if season_id is not None:
        query = query.filter_by(season_id=season_id)
    return list(session.scalars(query.options(
        selectinload(Enrollment.payments).selectinload(Payment.receipt),
        selectinload(Enrollment.season), selectinload(Enrollment.period)
    ).order_by(Enrollment.id)))


def months_only(accounts):
    return (bool(accounts) and all(e.modality == "mes" for e in accounts)
            and len(set(e.period_id for e in accounts)) == len(accounts))


def due(account):
    if account.agreed_total_cents is None:
        return None
    return account.agreed_total_cents - confirmed_figures(account)[0]


def summary(session, kid, chosen, items):
    all_accounts = active_accounts(session, kid.id)
    current = next((e for e in all_accounts if e.id == chosen), None)
    if not current:
        return None
    accounts = [e for e in all_accounts if e.season_id == current.season_id]
    periods = {p.id: p for p in session.scalars(
        select(Period).filter_by(season_id=current.season_id).order_by(Period.sort_order))}
    sources = {}
    ids = [p.id for e in accounts for p in e.payments]
    if ids:
        for c in session.scalars(select(ImportCell).where(ImportCell.payment_id.in_(ids)).order_by(ImportCell.id)):
            sources.setdefault(c.payment_id, []).append(
                f"Lote {c.batch_id} · {c.sheet_name} · {c.column_letter}{c.excel_row} · {c.raw_text}")
    from akua.services.batch_review import unknown_deposit, pending_parts
    unknown = {i["account"].id for i in items if i["account"] in accounts
               and i["status"]!="revisado" and unknown_deposit(i["cell"])}
    from akua.services.historical import events, states, signal, context
    log = events(session,kid.id)
    history = states(log)
    current_state = history.get(chosen)
    if current_state and current_state["action"]=="revertir":
        current_state = None
    affected = {e.id for e in accounts}
    recent = [dict(h) for h in reversed(log) if h["enrollment_id"] in affected]
    labels = {e.id:e.period.label if e.period else "Temporada completa" for e in accounts}
    for change in recent:
        change["period"] = labels[change["enrollment_id"]]
        change["origins"] = []
        for cid in json.loads(change["sources"]):
            source = session.get(ImportCell,cid)
            if source:
                change["origins"].append(f"Lote {source.batch_id} · {source.sheet_name} {source.column_letter}{source.excel_row} · {source.raw_text}")
    confirmed = {eid for eid,h in history.items() if eid in affected and h["action"]=="confirmar"}
    fully_paid = {e.id for e in kid.enrollments if e.id in affected
                  and e.status_code in ("pagado_historico","pagado")}
    pending = {i["account"].id for i in items if i["account"] in accounts and i["status"]!="revisado"
               and i["cell"].field_code in {"inscripcion","total"} and signal(i["cell"].raw_text)}
    pending -= confirmed
    pending |= {k for k,h in history.items() if k in affected and h["action"]=="conciliar" and h["payment_status"]!="confirmado"}
    missing = [p.label for p in periods.values() if p.id not in {e.period_id for e in accounts}]
    partial = pending_parts(items,current)
    deferred = pending_season(session, current)
    uncertain = any(i["status"] != "revisado" and i["account"] in accounts
                    and json.loads(i["row"].proposed_json).get("reviewed_as", {}).get("money") == "unknown"
                    and i["account"].modality == "temporada" for i in items)
    included = 0
    moves = []
    deposits = other = 0
    by_period = {k: 0 for k in periods}
    for e in accounts:
        for p in e.payments:
            original = periods.get(p.period_id or e.period_id)
            label = original.label if original else "Temporada completa"
            if not original and p.account_snapshot:
                try:
                    label = json.loads(p.account_snapshot).get("period") or label
                except (ValueError, AttributeError):
                    pass
            if p.status == "confirmado":
                if p.concept == "sena":
                    deposits += p.amount_cents
                else:
                    other += p.amount_cents
                if original:
                    by_period[original.id] += p.amount_cents
            concept = CONCEPT_LABELS[p.concept]
            if (p.operation_key or "").startswith("excel-temporada-") and p.concept == "saldo":
                concept = "Pago de temporada" if p.amount_cents == e.agreed_total_cents else "Saldo de temporada"
                if p.status == "confirmado":
                    included = session.scalar(select(ImportCell.numeric_cents).where(
                        ImportCell.payment_id == p.id, ImportCell.field_code == "inscripcion",
                        ImportCell.status == "reconciliado").order_by(ImportCell.id)) or 0
            moves.append(dict(payment=p, period=label, concept=concept,
                              date=format_date(p.paid_on) or "Sin informar",
                              method=METHOD_LABELS.get(p.method, "Sin informar"),
                              sources=sources.get(p.id, [])))
    known = all(e.agreed_total_cents is not None for e in accounts)
    total = sum(e.agreed_total_cents for e in accounts) if known else None
    balances = {e.id: due(e) for e in accounts}
    # No netear un excedente contra la deuda de otra cuenta.
    owed = sum(max(0, b) for b in balances.values()) if known else None
    credit = sum(-b for b in balances.values() if b is not None and b < 0)
    monthly = months_only(accounts)
    compatible = monthly and len({(e.group_id, e.shift) for e in accounts}) == 1
    seasons = {e.season_id: (e.season.name, e.id) for e in all_accounts}
    visible = [v for v in kid.enrollments if v.id in balances]
    estimated = owed
    if confirmed or pending or fully_paid and not known:
        remainder = [b for eid,b in balances.items() if eid not in fully_paid]
        owed = None if pending or confirmed-fully_paid or None in remainder else sum(max(0,b) for b in remainder)
    blocked = confirmed | pending
    return dict(history_origin=context(session,current,items) if not current_state else "",
                historical=current_state, last_event=history[chosen]["id"] if chosen in history else 0,
                administrative=recent, active_confirmations={history[eid]["id"] for eid in confirmed},
                unpriced=confirmed, unpriced_deposit=any(history[eid]["kind"]=="sena" for eid in confirmed),
                pending=pending, blocked=blocked, missing=missing,
                movement_views={p.id:p for e in visible for p in e.movements}, unknown=unknown,partial=partial,calculated=estimated, advances={
        e.id:sum(p.amount_cents for p in e.payments if p.status=="confirmado" and p.concept=="sena")
        for e in accounts}, id=current.season_id, name=current.season.name, seasons=seasons, rows=visible,
                total=total, deposits=deposits, other=other, paid=deposits + other,
                deferred=deferred, included=included, owed=None if deferred or uncertain else owed, credit=credit, balances=balances, monthly=monthly,
                moves=sorted(moves, key=lambda m: m["payment"].id, reverse=True),
                periods=[(p.label, by_period[p.id]) for p in periods.values()],
                annual=any(e.modality == "temporada" for e in accounts),
                proposals=list(deposit_candidates(items, season_id=current.season_id)),
                can_merge=compatible and len(accounts)>1 and not credit and not blocked,
                requires_total=any(e.agreed_total_cents is not None or confirmed_figures(e)[0] for e in accounts),
                can_charge=monthly and any((b or 0) > 0 and k not in blocked for k,b in balances.items()),
                stamp=consolidation_key(accounts), operation=secrets.token_hex(16))


def perform(session, person_id, form):
    sid = form.get("temporada", type=int)
    person = session.get(Person, person_id)
    if not person or not sid or person.record_status != "activo":
        raise ApplyConflict("Revisá el legajo y la temporada.")
    accounts = active_accounts(session, person_id, sid)
    if not accounts or form.get("estado") != consolidation_key(accounts):
        raise ApplyConflict("Las cuentas cambiaron o se superponen. Revisalas antes de continuar.")
    from_enrollment = (form.get("accion")=="precios" and form.get("desde")=="inscripciones"
                       and form.get("guardar")=="1")
    if not from_enrollment and form.get("confirmo") != "1":
        raise ApplyConflict("Confirmá la operación antes de continuar.")
    from akua.services.historical import operate, events, states
    if form.get("accion") in {"historico","revertir","cuantificar"}:
        account = next((e for e in accounts if e.id==form.get("cuenta", type=int)),None)
        if not account:
            raise ApplyConflict("Revisá la inscripción seleccionada.")
        return operate(session, account, form)
    if form.get("accion") == "resolver":
        return resolve_pending(session, accounts, form)
    from akua.services.interpretation import uncertain_accounts
    unresolved=uncertain_accounts(session,person_id)
    unresolved.update(eid for eid,h in states(events(session,person_id)).items() if h["action"]=="confirmar")
    if form.get("accion")=="parcial_excel":
        from akua.services.batch_review import pending_parts,apply_parts
        from akua.services.import_finance import review_items
        account=next((e for e in accounts if e.id==form.get("cuenta",type=int)),None)
        parts=pending_parts(review_items(session,person_id),account) if account else None
        if not parts or form.get("origen")!=str(parts["note"].id):
            raise ApplyConflict("Cambió el origen. Revisá los importes antes de confirmar.")
        apply_parts(session,account,parts)
        return account.id,"parcial_excel"
    if form.get("accion") == "precios":
        changed = False
        for e in accounts:
            value = form.get(f"acordado-{e.id}" if from_enrollment else f"precio-{e.id}", "").strip()
            if not value:
                continue
            try:
                price = parse_money(value, allow_zero=True)
            except ValueError:
                price = None
            if price is not None and price == e.agreed_total_cents:
                continue
            if (price is None or price > 2**63 - 1
                    or price < confirmed_figures(e)[0]):
                raise ApplyConflict("Revisá el precio de " + (e.period.label if e.period else "temporada") + ". Debe cubrir lo abonado.")
            e.agreed_total_cents = price
            changed = True
        if not changed:
            raise ApplyConflict("Completá al menos un precio acordado.")
        return accounts[0].id, "precios"
    if not months_only(accounts):
        raise ApplyConflict("Revisá los meses antes de continuar.")
    if form.get("accion") == "consolidar":
        if len(accounts)<2 or any(e.id in unresolved for e in accounts):
            raise ApplyConflict("Se necesitan al menos dos meses compatibles sin pagos por verificar.")
        first = accounts[0]
        if any((due(e) or 0) < 0 for e in accounts):
            raise ApplyConflict("Antes de unificar los meses, revisá el saldo a favor.")
        periods = {p.code: p for p in session.scalars(select(Period).filter_by(season_id=sid))}
        account, _ = _consolidate(session, person, first.season, first.group, first.shift, {
            "consolidate": form["estado"], "extend":form.get("ampliar"), "new_total": form.get("precio", ""),
            "observation": "Temporada confirmada desde el legajo."
        }, None, periods)
        if form.get("precio","").strip() and account.agreed_total_cents is None:
            try:
                amount = parse_money(form["precio"],allow_zero=True)
                if amount is None or amount>2**63-1:
                    raise ValueError
            except ValueError:
                raise ApplyConflict("Revisá el precio acordado de temporada.")
            account.agreed_total_cents = amount
        return account.id, "consolidada"
    if form.get("accion") != "cobrar":
        raise ApplyConflict("Operación desconocida.")
    chosen = form.getlist("mes")
    selected = [e for e in accounts if str(e.id) in chosen]
    operation = form.get("operacion", "")
    if (not selected or len(selected) != len(chosen) or len(operation) != 32
            or session.scalar(select(Payment.id).filter_by(operation_key=operation))):
        raise ApplyConflict("Revisá la selección de meses y los cobros anteriores.")
    prepared = []
    for account in selected:
        amount = due(account)
        if account.id in unresolved or not amount or amount < 0:
            raise ApplyConflict("Elegí solo meses con precio y saldo pendiente.")
        key = hashlib.sha256(f"saldo:{person_id}:{operation}:{account.id}".encode()).hexdigest()
        cleaned, errors = validate_payment({
            "amount": format_ars(amount), "paid_on": form.get("fecha"),
            "method": form.get("medio"), "concept": "saldo", "emitir": form.get("recibos"),
            "notes": "Cobro de saldos · " + operation[:8], "client_key": key,
        }, account)
        if errors:
            raise ApplyConflict(next(iter(errors.values())))
        prepared.append((account, dict(cleaned, operation_key=operation)))
    for account, values in prepared:
        register_payment(session, account, values)
    return selected[0].id, "saldos"
