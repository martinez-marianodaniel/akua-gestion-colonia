"""Lectura y decisiones sobre orígenes aprobados. Nunca se cobra una vista previa."""
import json
from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from akua.models import (Enrollment, ImportBatch, ImportCell, ImportFact, ImportRow,
                         Period, Person, PersonGuardian)
from akua.services.cleaning import parse_money
from akua.services.format import format_ars
from akua.services.payments import confirmed_figures

FIELDS = {"inscripcion": "Inscripción", "sena_1": "Seña 1", "sena_2": "Seña 2", "total": "Total"}
STATES = {"pendiente": "Pendiente", "revisado": "Revisado", "conflicto": "Conflicto"}
DECISIONS = {"acordado": "Importe acordado", "reconciliado": "Movimiento registrado",
             "anotacion": "Anotación administrativa"}


def review_items(session, person_id=None, fact_id=None):
    query = (select(ImportCell, ImportRow, ImportFact, Person)
             .join(ImportRow, ImportRow.id == ImportCell.row_id)
             .join(ImportBatch, ImportBatch.id == ImportRow.batch_id)
             .join(Person, Person.id == ImportRow.person_id)
             .outerjoin(ImportFact, ImportFact.id == ImportCell.fact_id)
             .where(ImportBatch.applied_at.is_not(None), ImportCell.kind != "vacio",
                    ImportRow.decision == "conservar", ImportCell.batch_id == ImportBatch.id,
                    ImportCell.person_id == ImportRow.person_id)
             .options(selectinload(Person.enrollments).selectinload(Enrollment.group),
                      selectinload(Person.enrollments).selectinload(Enrollment.payments),
                      selectinload(Person.enrollments).selectinload(Enrollment.season),
                      selectinload(Person.guardian_links).selectinload(PersonGuardian.guardian))
             .order_by(ImportCell.id))
    if person_id is not None:
        query = query.where(Person.id == person_id)
    if fact_id is not None:
        query = query.where(ImportCell.fact_id == fact_id)
    periods = {(p.season_id, p.code): p for p in session.scalars(select(Period))}
    sources = defaultdict(list)
    for cell, row, fact, person in session.execute(query):
        sources[cell.fact_id or -cell.id].append((cell, row, fact, person))
    result = []
    for origins in sources.values():
        # An unlinked repeat cannot displace an explicit, approved link.
        linked = [o for o in origins if o[0].enrollment_id or o[1].enrollment_id]
        cell, row, fact, person = (linked or origins)[-1]
        valid = bool(fact and fact.person_id == person.id and fact.status != "conflicto")
        account_id = cell.enrollment_id
        history = []
        for c, r, f, child in origins:
            data = json.loads(r.proposed_json)
            history.append((c, data.get("observation", "")))
            if not f or (child.id, r.group_code, r.period_code, c.field_code, c.column_letter, c.origin_key) != (
                    f.person_id, f.group_code, f.period_code, f.field_code, f.column_letter, f.origin_key):
                valid = False
            if c.status in ("cambio", "conflicto"):
                valid = False
            # Some 0.3c approvals recorded coverage without copying the account id.
            legacy = not c.enrollment_id and not r.enrollment_id and r.inscription_state == "cubierta"
            if not c.enrollment_id and not r.enrollment_id and not legacy:
                continue
            matches = []
            for e in child.enrollments:
                period = periods.get((e.season_id, r.period_code))
                if not period or e.status != "activa" or e.group.code != r.group_code or e.shift != data.get("shift"):
                    continue
                if e.period_id == period.id or (e.modality == "temporada" and
                        (e.starts_on or e.season.starts_on) <= period.ends_on and
                        (e.ends_on or e.season.ends_on) >= period.starts_on):
                    matches.append(e.id)
            if legacy and len(matches) == 1:
                season = next(e for e in child.enrollments if e.id == matches[0])
                if season.modality != "temporada" or account_id not in (None, season.id):
                    valid = False
                else:
                    account_id = season.id
            elif matches != [c.enrollment_id] or c.enrollment_id != r.enrollment_id or c.enrollment_id != account_id:
                valid = False
        account = next((e for e in person.enrollments if e.id == account_id and e.status == "activa"), None)
        if not linked and row.inscription_state != "cubierta":
            valid = False
        if not account or (fact and fact.payment_id and not any(
                p.id == fact.payment_id and p.status == "confirmado" for p in account.payments)):
            valid = False
        status = ("conflicto" if not valid else "revisado" if fact.status in DECISIONS else "pendiente")
        result.append(dict(cell=cell, fact=fact, person=person, row=row, account=account,
                           key=f"e{account.id}" if account else f"r{row.id}", history=history,
                           status=status, value=format_ars(cell.numeric_cents)[2:] if cell.kind == "numero"
                           and cell.numeric_cents is not None else ""))
    return result


def approved_cell(session, cell):
    if not cell or not cell.fact_id:
        return None
    items = review_items(session, fact_id=cell.fact_id)
    if len(items) != 1 or items[0]["status"] != "pendiente":
        return None
    approved = items[0]["cell"]
    if (cell.origin_key, cell.field_code, cell.column_letter) != (
            approved.origin_key, approved.field_code, approved.column_letter):
        return None
    return approved, items[0]["account"]


def mark_reviewed(session, fact, decision):
    fact.status = decision
    fact.updated_at = datetime.now(timezone.utc)
    for cell in session.scalars(select(ImportCell).filter_by(fact_id=fact.id)):
        if cell.status not in {"cambio", "conflicto"}:
            cell.status = decision


def agree_amount(session, cell, account, amount):
    if amount is None or amount < 0 or amount > 2**63-1:
        return "Indicá el importe acordado."
    if amount < confirmed_figures(account)[0]:
        return "El acuerdo no puede ser menor que lo cobrado."
    if account.agreed_total_cents not in (None, amount):
        return "Ya hay un importe acordado distinto. Revisalo desde el legajo."
    account.agreed_total_cents = amount
    mark_reviewed(session, session.get(ImportFact, cell.fact_id), "acordado")
    return ""


def save_review(session, items, form):
    from akua.services.intake import reconcile_cell, _mark_registered

    pending = {str(i["cell"].id): i for i in items if i["status"] == "pendiente"}
    actions = [(key[5:], value) for key, value in form.items() if key.startswith("usar-") and value]
    if not actions:
        return "No elegiste cambios. Los datos siguen pendientes."
    # Apply agreements first so the payment snapshots contain the final terms.
    for cid, action in sorted(actions, key=lambda pair: pair[1] != "acuerdo"):
        if cid not in pending:
            return "Los datos cambiaron o pertenecen a otra cuenta. Volvé a revisar."
        item = pending[cid]
        cell, fact, account = item["cell"], item["fact"], item["account"]
        values = {key: form.get(f"{key}-{cid}", "") for key in
                  ("amount", "paid_on", "concept", "concept_detail", "method", "payment")}
        error = ""
        if action == "nota":
            mark_reviewed(session, fact, "anotacion")
        elif action == "vincular":
            payment = next((p for p in account.payments if str(p.id) == values["payment"]
                            and p.status == "confirmado"), None)
            if not payment or session.scalar(select(ImportFact.id).filter_by(payment_id=payment.id)):
                return "Elegí un movimiento confirmado de esta cuenta que todavía no esté vinculado."
            if cell.numeric_cents is not None and payment.amount_cents != cell.numeric_cents:
                return "El importe del movimiento no coincide con el Excel."
            _mark_registered(session, fact, payment.id)
        elif action == "acuerdo":
            try:
                error = agree_amount(session, cell, account, parse_money(values["amount"], allow_zero=True))
            except ValueError:
                return "Revisá el importe acordado."
        elif action == "cobro":
            error = reconcile_cell(session, cell.id, values)
        else:
            return "Decisión desconocida."
        if error:
            return error
        session.flush()
    return ""
