"""Lectura y decisiones sobre orígenes aprobados. Nunca se cobra una vista previa."""
import json
from collections import Counter, defaultdict
import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from akua.models import (Enrollment, ImportBatch, ImportCell, ImportFact, ImportRow,
                         Period, Person, PersonGuardian)
from akua.services.cleaning import parse_money
from akua.services.format import format_ars
from akua.services.payments import confirmed_figures
from akua.text_norm import fold

FIELDS = {"inscripcion": "Inscripción", "sena_1": "Seña 1", "sena_2": "Seña 2", "total": "Total"}
STATES = {"pendiente": "Pendiente", "revisado": "Revisado", "conflicto": "Conflicto",
          "sin_inscripcion": "Inscripción pendiente"}
DECISIONS = {"acordado": "Precio acordado", "reconciliado": "Pago registrado",
             "anotacion": "Nota sin pago"}


def matches_finance_search(query, *labels):
    # El nombre puede estar escrito en cualquier orden, con o sin coma o tildes.
    words = re.findall(r"[^\W_]+", fold(query or ""))
    haystack = fold(" ".join(labels))
    return all(word in haystack for word in words)


def review_items(session, person_id=None, fact_id=None, *, include_unconfirmed=False):
    query = (select(ImportCell, ImportRow, ImportFact, Person)
             .join(ImportRow, ImportRow.id == ImportCell.row_id)
             .join(ImportBatch, ImportBatch.id == ImportRow.batch_id)
             .join(Person, Person.id == ImportRow.person_id)
             .outerjoin(ImportFact, ImportFact.id == ImportCell.fact_id)
             .where(ImportBatch.applied_at.is_not(None), ImportCell.kind != "vacio",
                    ImportCell.batch_id == ImportBatch.id,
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
    for cell, row, fact, person in session.execute(query.where(ImportRow.decision == "conservar")):
        sources[cell.fact_id or -cell.id].append((cell, row, fact, person))
    result = []
    for origins in sources.values():
        # An unlinked repeat cannot displace an explicit, approved link.
        linked = [o for o in origins if o[0].enrollment_id or o[1].enrollment_id]
        cell, row, fact, person = (linked or origins)[-1]
        valid = bool(fact and fact.person_id == person.id and fact.status != "conflicto")
        account_id = cell.enrollment_id
        deposit_header = bool(linked) and all(json.loads(r.proposed_json).get("deposit_header")
                                              for c, r, _, _ in linked)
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
                           period_id=periods[account.season_id, row.period_code].id if valid else None,
                           deposit_header=deposit_header, status=status, value=format_ars(cell.numeric_cents)[2:] if cell.kind == "numero"
                           and cell.numeric_cents is not None else ""))
    # Solo para consulta: las filas de un legajo incorporado que todavía no
    # tienen inscripción confirmada no se mezclan con los orígenes aprobados.
    # Nunca habilitan decisiones financieras ni desplazan otra cuenta válida.
    if include_unconfirmed:
        for cell, row, fact, person in session.execute(query.where(
                ImportRow.decision == "pendiente", ImportRow.enrollment_id.is_(None),
                ImportCell.enrollment_id.is_(None))):
            result.append(dict(cell=cell, fact=fact, person=person, row=row, account=None,
                               key=f"r{row.id}", history=[(cell, json.loads(row.proposed_json).get("observation", ""))],
                               status="sin_inscripcion", value=format_ars(cell.numeric_cents)[2:]
                               if cell.kind == "numero" and cell.numeric_cents is not None else ""))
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
        elif action in {"vincular", "referencia"}:
            payment = next((p for p in account.payments if str(p.id) == values["payment"]
                            and p.status == "confirmado"), None)
            if not payment:
                return "Elegí un pago confirmado de esta cuenta."
            linked = session.scalar(select(ImportFact.id).filter_by(payment_id=payment.id))
            if action == "vincular" and linked:
                return "Ese pago ya está asociado a otra fila. Revisá si figura dos veces en el Excel."
            if action == "referencia" and (not linked or form.get(f"evidencia-{cid}") != "1"):
                return "Verificá que se trate del mismo pago."
            if cell.numeric_cents is not None and payment.amount_cents != cell.numeric_cents:
                return "El monto del pago no coincide con el Excel."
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


def deposit_candidates(items, *, batch_id=None, season_id=None):
    """Solo orígenes inequívocos. Un nuevo lote no autoriza cobrar otra vez."""
    from akua.services.intake import consolidation_key
    other_amounts = {(i["person"].id, i["row"].period_code, i["cell"].numeric_cents)
                     for i in items if i["cell"].field_code != "inscripcion" and i["cell"].numeric_cents}
    periods = Counter((i["person"].id, i["row"].period_code) for i in items
                      if i["cell"].field_code == "inscripcion")
    for i in items:
        row, cell, account = i["row"], i["cell"], i["account"]
        if json.loads(row.proposed_json).get("reviewed_as", {}).get("proposal"):
            continue
        if (not i.get("deposit_header") or i["status"] != "pendiente"
                or cell.field_code != "inscripcion" or not cell.numeric_cents
                or cell.kind != "numero" or not account or account.modality not in {"mes", "temporada"}
                or row.category in {"duplicado", "conflicto_identidad", "invalido", "modificado"}
                or i["person"].record_status != "activo" or json.loads(row.proposed_json).get("other_span")
                or (season_id and account.season_id != season_id)
                or (i["person"].id, row.period_code, cell.numeric_cents) in other_amounts
                or periods[i["person"].id, row.period_code] != 1):
            continue
        batches = [c.batch_id for c, _ in i["history"]]
        if len(batches) != len(set(batches)) or (batch_id and batch_id not in batches):
            continue
        paid = confirmed_figures(account)[0]
        if account.agreed_total_cents is not None and paid + cell.numeric_cents > account.agreed_total_cents:
            continue
        # Un pago manual indistinguible en el mismo período se revisa por separado.
        if any(p.status == "confirmado" and p.amount_cents == cell.numeric_cents
               and (not p.period_id or p.period_id == i["period_id"]) for p in account.payments):
            continue
        i["stamp"] = f"{account.id}-{cell.numeric_cents}-{consolidation_key([account])}"
        yield i


def confirm_deposits(session, candidates, form):
    from akua.services.intake import reconcile_cell
    options = {str(i["cell"].id): i for i in candidates}
    selected = form.getlist("origen")
    if form.get("confirmo") != "1" or not selected or len(set(selected)) != len(selected):
        return "Seleccioná las señas y confirmá que el dinero fue recibido."
    for key in selected:
        i = options.get(key)
        if not i or form.get("estado-" + key) != i["stamp"]:
            return "Cambió un origen o una cuenta. Revisá los importes antes de volver a confirmar."
        error = reconcile_cell(session, i["cell"].id, {
            "amount": i["value"], "concept": "sena",
            "paid_on": form.get("paid_on", ""), "method": form.get("method", ""),
        }, reviewed_deposit=(i["cell"], i["account"]))
        if error:
            return error
    return ""
