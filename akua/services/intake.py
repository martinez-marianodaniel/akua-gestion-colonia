"""Análisis y aplicación de un Excel de inscripciones. No inventa pagos ni borra datos."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from akua.models import (
    AgeGroup,
    Enrollment,
    Guardian,
    ImportApply,
    ImportBatch,
    ImportCell,
    ImportFact,
    ImportLink,
    ImportRow,
    MedicalSheet,
    Payment,
    Period,
    Person,
    PersonGuardian,
    Season,
)
from akua.services.faces import name_lists
from akua.services.excel_book import CellFact, SourceRow, WorkbookReport
from akua.services.payments import PaymentRejected, find_payment_by_key, register_payment
from akua.services.tutors import add_link, other_kid_names
from akua.text_norm import compact_alnum, fold, person_label, guardian_search_text, person_search_text, person_sort_name

GROUP_LABELS = {"g45": "4–5", "g67": "6–7", "g89": "8–9", "g1012": "10–11–12"}
PERIOD_LABELS = {"2026-12": "Diciembre 2026", "2027-01": "Enero 2027", "2027-02": "Febrero 2027"}
CATEGORY_LABELS = {
    "nuevo": "Nuevo",
    "sin_cambios": "Existente sin cambios",
    "completar": "Puede completarse",
    "modificado": "Información modificada",
    "duplicado": "Posible duplicado",
    "conflicto_identidad": "Verificar si es el mismo chico",
    "conflicto_inscripcion": "Revisar inscripción",
    "invalido": "Datos incorrectos",
}
DECISIONS = {"pendiente", "conservar", "usar_excel", "asociar", "crear", "omitir", "enlazado"}
SHIFTS = {"manana", "tarde", "jornada"}
_NAME_PARTICLES = {"de", "del", "la", "las", "los", "da", "do", "dos", "van", "von", "di"}
MONEY_FIELDS = (
    ("inscripcion", "inscription"),
    ("sena_1", "sena_1"),
    ("sena_2", "sena_2"),
    ("total", "total"),
)


class BackupError(Exception):
    pass


class ApplyConflict(Exception):
    pass


@dataclass
class _Prepared:
    row: SourceRow
    name_key: str
    tutor_key: str
    phones: set[str]
    first_name: str
    last_name: str
    name_note: str


@dataclass
class _Cluster:
    key: str
    rows: list[SourceRow]
    name_key: str
    first_name: str
    last_name: str
    name_note: str
    tutor_name: str
    phones: list[str]
    phone_keys: set[str]
    dni: str
    keys: list[str]
    token_key: str = ""
    homonym: bool = False
    incomplete: bool = False
    relations: list = field(default_factory=list)
    within_file_lead: bool | None = None
    shift_hint: str = ""
    season_in_group: bool = False


@dataclass
class _Match:
    kind: str
    person_ids: list[int] = field(default_factory=list)


@dataclass
class _Directory:
    people: dict[int, Person]
    by_name: dict[str, list[int]]
    by_dni: dict[str, list[int]]
    links: dict[str, int]
    names: list[tuple[str, int]]
    by_prefix: dict[str, list[tuple[str, int]]]
    phones: dict[str, set[int]]
    guardians: dict[int, list[tuple[Guardian, str, bool]]]
    by_token: dict[str, list[int]] = field(default_factory=dict)
    token_index: dict[str, set[str]] = field(default_factory=dict)
    covers: dict[int, list[tuple[str, str, str, str]]] = field(default_factory=dict)
    confirmed: set[tuple] = field(default_factory=set)
    approved_months: set[tuple] = field(default_factory=set)


def store_report(session: Session, report: WorkbookReport) -> ImportBatch:
    now = datetime.now(timezone.utc)
    batch = ImportBatch(
        created_at=now,
        applied_at=None,
        filename=report.filename,
        fingerprint=report.fingerprint,
        byte_size=report.byte_size,
        status="incompatible" if report.incompatible else "analizado",
        backup_name="",
        summary_json="{}",
        result_json="{}",
    )
    session.add(batch)
    session.flush()
    directory = _directory(session)
    clusters = _clusters(report.rows)
    counts = {key: 0 for key in CATEGORY_LABELS}
    finance_rows = 0
    open_issues = set(
        session.scalars(
            select(ImportRow.issue_key).where(
                ImportRow.issue_key != "",
                ImportRow.decision == "pendiente",
            )
        )
    )
    for cluster in clusters:
        match = _match_cluster(cluster, directory)
        person = directory.people.get(match.person_ids[0]) if len(match.person_ids) == 1 else None
        baseline = _baseline(person, directory) if person is not None else {}
        plan = _plan(cluster, match, person, directory)
        for source in cluster.rows:
            # Una variante ya confirmada puede volver sin turno. Recuperar solo
            # la cobertura de una temporada activa del mismo grupo y origen.
            if (person and match.kind == "enlace" and not source.shift and not _source_other_span(source)
                    and _approved_variant(cluster, person.id, directory)):
                covered = [shift for mode, shift, code, _ in directory.covers.get(person.id, [])
                           if mode == "temporada" and code == source.group_code]
                if len(covered) == 1 and cluster.keys and directory.links.get(cluster.keys[0]) == person.id:
                    from dataclasses import replace
                    source = replace(source, shift=covered[0])
            # La primera aprobación puede haber elegido meses aunque se mencionara temporada.
            accepted_month = False
            if (person and match.kind=="enlace" and plan["decision"]=="conservar"
                    and not plan["changes"] and not _source_other_span(source) and cluster.keys):
                accepted = {shift for mode,shift,group,period in directory.covers.get(person.id, [])
                            if mode=="mes" and period==source.period_code and group==source.group_code
                            and (person.id, period, group, cluster.keys[0], source.shift_raw,
                                 bool(source.temporada), shift) in directory.approved_months
                            and (not source.shift or source.shift==shift)}
                if len(accepted)==1:
                    from dataclasses import replace
                    source = replace(source, shift=next(iter(accepted)))
                    accepted_month = True
            category = plan["category"]
            cells = _cell_facts(source)
            modality, inscription_state = _offer_enrollment(source, plan, person, directory)
            if accepted_month:
                category, modality, inscription_state = "sin_cambios", "mes", "propuesta"
            if (inscription_state == "cubierta" and match.kind == "enlace"
                    and category == "conflicto_inscripcion"):
                category = "sin_cambios"
            counts[category] = counts.get(category, 0) + 1
            issue_key = _issue_key(cluster, category)
            decision = plan["decision"]
            if issue_key and issue_key in open_issues and decision == "pendiente":
                decision = "enlazado"
            row = ImportRow(
                batch_id=batch.id,
                sheet_name=source.sheet[:80],
                excel_row=source.excel_row,
                group_code=source.group_code,
                period_code=source.period_code,
                category=category,
                decision=decision,
                issue_key=issue_key,
                modality_choice=modality,
                cluster_key=cluster.key,
                safe=plan["safe"],
                has_finance=any(item.kind != "vacio" for item in cells),
                inscription_state=inscription_state,
                chosen_person_id=None,
                person_id=None,
                enrollment_id=None,
                proposed_json=json.dumps(_proposed(cluster, source, plan), ensure_ascii=False),
                baseline_json=json.dumps(baseline, ensure_ascii=False),
            )
            session.add(row)
            session.flush()
            if row.has_finance:
                finance_rows += 1
            known_person = person.id if person is not None and match.kind in {"unico", "enlace"} else None
            ambiguous = match.kind in {"homonimo", "difuso", "debil", "telefono", "orden"} or cluster.homonym
            for field_code, fact in zip(("inscripcion", "sena_1", "sena_2", "total"), cells, strict=True):
                if fact.kind == "ausente":
                    continue
                cell = ImportCell(
                    batch_id=batch.id,
                    row_id=row.id,
                    person_id=known_person,
                    enrollment_id=None,
                    field_code=field_code,
                    sheet_name=source.sheet[:80],
                    excel_row=source.excel_row,
                    column_letter=fact.column or "?",
                    raw_text=fact.raw,
                    numeric_cents=fact.cents,
                    kind=fact.kind,
                    status="vacio" if fact.kind == "vacio" else "pendiente",
                    payment_id=None,
                    origin_key="",
                    fact_id=None,
                )
                session.add(cell)
                _bind_money(
                    session,
                    cell,
                    person_id=known_person,
                    name_key=cluster.name_key,
                    ambiguous=ambiguous,
                )
    _attach_related_rows(session, batch.id)
    named = {cluster.key for cluster in clusters if cluster.name_key}
    batch.summary_json = json.dumps(
        {
            "filename": report.filename,
            "fingerprint": report.fingerprint,
            "sheets": [
                {
                    "name": item.name,
                    "role": item.role,
                    "reason": item.reason,
                    "group": GROUP_LABELS.get(item.group_code, ""),
                    "period": PERIOD_LABELS.get(item.period_code, ""),
                    "rows": item.data_rows,
                }
                for item in report.sheets
            ],
            "errors": report.errors,
            "rows": len(report.rows),
            "people": len(named),
            "blank_rows": report.ignored_blank_rows,
            "empty_money_cells": report.empty_money_cells,
            "categories": counts,
            "finance_rows": finance_rows,
            "incompatible": report.incompatible,
        },
        ensure_ascii=False,
    )
    session.flush()
    return batch


def save_decisions(session: Session, batch_id: int, form) -> None:
    batch = session.get(ImportBatch, batch_id)
    if batch is not None and batch.status not in {"analizado", "parcial"}:
        return
    rows = list(session.scalars(select(ImportRow).where(ImportRow.batch_id == batch_id)))
    clusters: dict[str, list[ImportRow]] = {}
    for row in rows:
        clusters.setdefault(row.cluster_key, []).append(row)
    chosen_decision: dict[str, str] = {}
    for row in rows:
        if f"turno-{row.id}" in form and not row.enrollment_id:
            shift = (form.get(f"turno-{row.id}") or "").strip()
            if shift in SHIFTS or not shift:
                proposed = json.loads(row.proposed_json or "{}")
                proposed["shift"] = shift
                row.proposed_json = json.dumps(proposed, ensure_ascii=False)
        if f"modalidad-{row.id}" in form and not row.enrollment_id:
            posted_modality = [item.strip() for item in form.getlist(f"modalidad-{row.id}")]
            modality = posted_modality[-1] if posted_modality else ""
            if modality in {"", "mes", "temporada"} and _modality_allowed(row, modality):
                row.modality_choice = modality
        if f"persona-{row.id}" in form and not row.person_id:
            raw = (form.get(f"persona-{row.id}") or "").strip()
            if raw.isdigit():
                proposed = json.loads(row.proposed_json)
                proposed.pop("link_row", None)
                row.proposed_json = json.dumps(proposed, ensure_ascii=False)
                person = session.get(Person, int(raw))
                row.chosen_person_id = person.id if person is not None else None
            elif raw.startswith("fila-") and raw[5:].isdigit():
                proposed = json.loads(row.proposed_json or "{}")
                proposed["link_row"] = int(raw[5:])
                row.proposed_json = json.dumps(proposed, ensure_ascii=False)
                row.chosen_person_id = None
            elif raw == "":
                proposed = json.loads(row.proposed_json or "{}")
                proposed.pop("link_row", None)
                row.proposed_json = json.dumps(proposed, ensure_ascii=False)
                row.chosen_person_id = None
        if f"decision-{row.id}" in form:
            posted = [item.strip() for item in form.getlist(f"decision-{row.id}") if (item or "").strip()]
            decision = posted[-1] if posted else ""
            if decision in DECISIONS:
                locked = any(member.person_id for member in clusters.get(row.cluster_key, []))
                if locked and decision == "crear":
                    decision = "conservar"
                chosen_decision[row.cluster_key] = decision
    for key, decision in chosen_decision.items():
        members = clusters.get(key, [])
        if any(member.person_id for member in members) and decision == "crear":
            decision = "conservar"
        for row in members:
            if row.enrollment_id:
                continue
            row.decision = decision
            if form.get(f"identidad-{members[0].id}")=="1":
                proposal = json.loads(row.proposed_json)
                proposal["separate_confirmed"] = decision=="crear"
                row.proposed_json = json.dumps(proposal,ensure_ascii=False)
            if row.modality_choice == "temporada":
                data = json.loads(row.proposed_json)
                head = members[0].id
                data["extend"] = form.get(f"ampliar-{head}","")
                data["consolidate"] = form.get(f"consolidar-{head}", "")
                data["new_total"] = form.get(f"acuerdo-{head}", "")
                row.proposed_json = json.dumps(data, ensure_ascii=False)


def approve_safe(session: Session, batch_id: int) -> int:
    rows = list(
        session.scalars(select(ImportRow).where(ImportRow.batch_id == batch_id, ImportRow.safe.is_(True)))
    )
    changed = 0
    for row in rows:
        if row.category == "nuevo" and row.decision == "pendiente":
            row.decision = "crear"
            changed += 1
        elif row.category == "completar" and row.decision == "pendiente":
            row.decision = "usar_excel"
            changed += 1
    return changed


def approve_known_shifts(session: Session, batch_id: int) -> int:
    rows = list(session.scalars(select(ImportRow).where(ImportRow.batch_id == batch_id)))
    changed = 0
    for row in rows:
        if row.decision in {"omitir", "pendiente", "enlazado"} or row.inscription_state in {"cubierta", "existente"}:
            continue
        proposed = json.loads(row.proposed_json)
        if (
            proposed.get("temporada")
            or proposed.get("season_mentioned")
            or proposed.get("other_span")
            or proposed.get("shift") not in SHIFTS
        ):
            continue
        if row.modality_choice != "mes":
            row.modality_choice = "mes"
            changed += 1
    return changed


def mark_season(session: Session, batch_id: int, cluster_key: str) -> str:
    rows = list(
        session.scalars(
            select(ImportRow).where(ImportRow.batch_id == batch_id, ImportRow.cluster_key == cluster_key)
        )
    )
    if not rows:
        return "No encontramos ese grupo de filas."
    groups = {row.group_code for row in rows if row.group_code}
    if len(groups) != 1:
        return "La temporada completa queda pendiente porque las filas no son del mismo grupo."
    rows.sort(key=lambda item: item.id)
    rows[0].modality_choice = "temporada"
    for row in rows[1:]:
        row.modality_choice = ""
        row.inscription_state = "cubierta"
    return ""


def apply_batch(session: Session, batch_id: int, database_path: Path, *, review=None) -> tuple[bool, str]:
    batch = session.get(ImportBatch, batch_id)
    if batch is None:
        return False, "No encontramos esa importación."
    if batch.status == "aplicado":
        return True, "Esa importación ya estaba aplicada."
    if batch.status not in {"analizado", "parcial", "aplicando"}:
        return False, "Este archivo no se puede aplicar. Revisá los errores de formato."
    session.commit()
    for obj in list(session.identity_map.values()):
        if isinstance(obj, (ImportRow, ImportCell)):
            session.expunge(obj)
    previous_applies = session.scalar(
        select(func.count(ImportApply.id)).where(ImportApply.batch_id == batch_id)
    ) or 0
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    backup = database_path.parent / "respaldos" / f"akua-antes-importacion-{batch_id}-{previous_applies + 1}-{stamp}.sqlite3"
    try:
        backup_database(database_path, backup)
    except BackupError as exc:
        batch = session.get(ImportBatch, batch_id)
        if batch is not None:
            if batch.status == "aplicando":
                earlier = session.scalar(
                    select(func.count(ImportApply.id)).where(ImportApply.batch_id == batch_id)
                ) or 0
                batch.status = "parcial" if earlier else "analizado"
            batch.result_json = json.dumps({"error": str(exc)}, ensure_ascii=False)
            session.commit()
        return False, str(exc)
    batch = session.get(ImportBatch, batch_id)
    batch.backup_name = backup.name
    try:
        from akua.services.interpretation import prepare, settle
        last_payment = session.scalar(select(func.max(Payment.id))) or 0
        selected = prepare(session, batch, review) if review is not None else []
        result = _write(session, batch)
        if selected:
            settle(session, batch, selected, result)
        info=json.loads(batch.summary_json)
        info.pop("bulk",None)
        batch.summary_json=json.dumps(info,ensure_ascii=False)
        registered = (result.get("numeric_history",0) + result.get("monthly_total",0) + result.get("partial_total",0)
                      + sum(i["received"] or 0 for i in result.get("interpretations",[])))
        if review is not None and "total_confirmado" in review and str(registered)!=review.get("total_confirmado"):
            raise ApplyConflict("El total cambió desde la vista previa. No se guardó ningún cobro.")
        if review is not None and "sin_importe" in review and review.get("sin_importe")!=str(result.get("administrative",0)):
            raise ApplyConflict("Cambió la cantidad de pagos confirmados con monto desconocido. Revisá la selección.")
        session.flush()
        new_concepts = list(session.scalars(select(Payment.concept).where(Payment.id > last_payment)))
        result["advances"] = new_concepts.count("sena")
        result["payments"] = len(new_concepts) - result["advances"]
        result["received"] = registered
        pending_left = session.scalar(
            select(func.count(ImportRow.id)).where(
                ImportRow.batch_id == batch.id,
                ImportRow.decision == "pendiente",
            )
        ) or 0
        prior = json.loads(batch.result_json or "{}")
        accumulated = dict(prior.get("accumulated") or {})
        for key in ("administrative", "received", "payments", "advances", "created_people", "updated_people", "created_enrollments", "created_guardians", "unchanged", "omitted"):
            accumulated[key] = int(accumulated.get(key) or 0) + int(result.get(key) or 0)
        result["accumulated"] = accumulated
        carried_rows = list(
            session.scalars(
                select(ImportRow).where(
                    ImportRow.batch_id == batch.id,
                    ImportRow.decision == "enlazado",
                    ImportRow.person_id.is_(None),
                    ImportRow.issue_key != "",
                )
            )
        )
        origins = []
        carried = 0
        for carried_row in carried_rows:
            origin = _pending_origin(session, carried_row)
            if origin:
                carried += 1
                origins.append(origin)
        result["pending"] = pending_left + carried
        result["pending_batches"] = sorted(set(origins))
        result["backup"] = backup.name
        worked = any(int(result.get(key) or 0) for key in ("created_people", "updated_people", "created_enrollments"))
        open_pending = pending_left + carried
        if open_pending and (worked or previous_applies):
            batch.status = "parcial"
        elif open_pending:
            batch.status = "analizado"
        else:
            batch.status = "aplicado"
        batch.applied_at = datetime.now(timezone.utc)
        batch.result_json = json.dumps(result, ensure_ascii=False)
        session.add(
            ImportApply(
                batch_id=batch.id,
                applied_at=batch.applied_at,
                backup_name=backup.name,
                result_json=batch.result_json,
            )
        )
        session.commit()
    except ApplyConflict as exc:
        session.rollback()
        failed = session.get(ImportBatch, batch_id)
        if failed is not None:
            if failed.status == "aplicando":
                earlier = session.scalar(
                    select(func.count(ImportApply.id)).where(ImportApply.batch_id == batch_id)
                ) or 0
                failed.status = "parcial" if earlier else "analizado"
            if failed.status in {"analizado", "parcial"}:
                failed.result_json = json.dumps({"error": str(exc)}, ensure_ascii=False)
                session.commit()
        return False, str(exc)
    except Exception:
        session.rollback()
        failed = session.get(ImportBatch, batch_id)
        if failed is not None:
            failed.status = "fallido"
            failed.result_json = json.dumps(
                {"error": "No se aplicó ningún cambio. Tus datos siguen como estaban."},
                ensure_ascii=False,
            )
            session.commit()
        return False, "No se aplicó ningún cambio. Tus datos siguen como estaban."
    return True, ""


def reconcile_cell(session: Session, cell_id: int, form, *, reviewed_deposit=None) -> str:
    cell = session.get(ImportCell, cell_id)
    if cell is None:
        return "No encontramos ese dato financiero."
    if cell.status == "cambio":
        return "Ese dato cambió después de un cobro ya registrado. El pago original se conserva."
    if cell.status == "conflicto" or not cell.origin_key:
        return "No se pudo comprobar si este pago ya se registró. El pago original se conserva y no se registra otro pago."
    fact = session.get(ImportFact, cell.fact_id) if cell.fact_id else None
    if fact is not None and fact.status == "conflicto":
        return "No se pudo comprobar si este pago ya se registró. El pago original se conserva y no se registra otro pago."
    if fact is None:
        return "No se pudo comprobar si este pago ya se registró. No se registra otro pago."
    if fact.payment_id or fact.status == "reconciliado" or cell.payment_id or cell.status == "reconciliado":
        _mark_registered(session, fact, fact.payment_id or cell.payment_id)
        return ""
    if fact.status == "acordado":
        return "Ese dato ya se usó como precio acordado. No es un cobro nuevo."
    if cell.kind == "vacio" or not (cell.raw_text or "").strip():
        return "Una celda vacía no es un pago ni un saldo en cero."
    from akua.services.import_finance import approved_cell
    approved = reviewed_deposit or approved_cell(session, cell)
    if not approved:
        return "Revisá el origen y la inscripción confirmada. No se registra otro pago."
    cell, enrollment = approved
    if enrollment is None or enrollment.status != "activa":
        return "No encontramos la inscripción activa de esa fila."
    from akua.services.cleaning import parse_money
    from akua.services.labels import CONCEPT_LABELS, METHOD_LABELS

    try:
        amount = parse_money(form.get("amount") or "")
    except ValueError:
        return "El importe no se entiende. Usá un número como 150000 o 150.000."
    if amount is None or amount <= 0 or amount > 2**63-1:
        return "Indicá el importe recibido. No se inventa desde el texto del Excel."
    raw_date = (form.get("paid_on") or "").strip()
    if not raw_date and not reviewed_deposit:
        return "Indicá la fecha del pago. La fecha de inscripción no se usa sola."
    try:
        paid_on = datetime.strptime(raw_date, "%Y-%m-%d").date() if raw_date else None
    except ValueError:
        return "La fecha del pago no es válida."
    method = (form.get("method") or "").strip()
    if method not in METHOD_LABELS and (method or not reviewed_deposit):
        return "Elegí un medio de pago válido. Una transferencia no se asume sola."
    concept = (form.get("concept") or "").strip()
    detail = " ".join((form.get("concept_detail") or "").split())
    if concept not in CONCEPT_LABELS:
        return "Elegí el concepto del pago."
    if concept == "otro" and not detail:
        detail = cell.raw_text[:120]
    if reviewed_deposit and (amount != cell.numeric_cents or concept != "sena" or cell.field_code != "inscripcion"):
        return "Revisá la seña propuesta."
    period = session.scalar(select(Period).filter_by(season_id=enrollment.season_id, code=fact.period_code))
    if not period:
        return "El período indicado en el Excel no corresponde a esta temporada."
    key = fact.origin_key
    existing = find_payment_by_key(session, key)
    if existing is not None:
        if existing.enrollment_id != enrollment.id or existing.status != "confirmado":
            return "Revisá el pago original."
        _mark_registered(session, fact, existing.id)
        return ""
    try:
        payment = register_payment(
            session,
            enrollment,
            {
                "amount_cents": amount,
                "paid_on": paid_on,
                "method": method or None,
                "period_id": period.id,
                "concept": concept,
                "concept_detail": detail if concept == "otro" else "",
                "notes": (
                    f"Importación {cell.batch_id}, hoja {cell.sheet_name}, "
                    f"fila {cell.excel_row}, campo {cell.field_code}."
                ),
                "emitir": False,
                "client_key": key,
            },
        )
    except IntegrityError:
        session.rollback()
        return "Ese cobro ya se estaba registrando. Volvé a abrir la revisión."
    except PaymentRejected as exc:
        return next(iter(exc.errors.values()), "No se pudo registrar el pago.")
    _mark_registered(session, fact, payment.id)
    cell.person_id = enrollment.person_id
    return ""


def remember_agreed_total(session: Session, cell_id: int) -> str:
    """Usa un total numérico como importe acordado, sin crear un pago."""

    cell = session.get(ImportCell, cell_id)
    if cell is None or cell.field_code != "total" or cell.kind != "numero" or cell.numeric_cents is None:
        return "Para usar el total como precio acordado, tiene que ser un número."
    from akua.services.import_finance import approved_cell, agree_amount
    approved = approved_cell(session, cell)
    if not approved:
        return "Revisá el origen y la inscripción confirmada."
    cell, account = approved
    return agree_amount(session, cell, account, cell.numeric_cents)


def backup_database(source: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    temporary = dest.with_suffix(".parcial")
    if temporary.exists():
        temporary.unlink()
    origin = sqlite3.connect(source)
    target = sqlite3.connect(temporary)
    try:
        origin.execute("PRAGMA busy_timeout=5000")
        origin.backup(target)
    except sqlite3.Error as exc:
        raise BackupError("No se pudo crear la copia de seguridad. No se modificó ningún legajo.") from exc
    finally:
        target.close()
        origin.close()
    check = sqlite3.connect(temporary)
    try:
        status = check.execute("PRAGMA integrity_check").fetchone()
        names = {row[0] for row in check.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    finally:
        check.close()
    if status is None or status[0] != "ok" or "persons" not in names:
        temporary.unlink(missing_ok=True)
        raise BackupError("No se pudo verificar la copia de seguridad. No se modificó ningún legajo.")
    temporary.replace(dest)


def _after_first_write() -> None:
    return None


def _release_written(session: Session, person: Person) -> None:
    """Saca de la memoria lo ya guardado para que el lote no se vuelva cada vez más lento."""

    session.flush()
    for link in list(person.guardian_links):
        guardian = link.guardian
        session.expunge(link)
        if guardian is not None and guardian in session:
            session.expunge(guardian)
    medical = person.medical
    if medical is not None and medical in session:
        session.expunge(medical)
    for enrollment in list(person.enrollments):
        if enrollment in session:
            session.expunge(enrollment)
    if person in session:
        session.expunge(person)


def _release_rows(session: Session, members: list[ImportRow]) -> None:
    for row in members:
        if row in session:
            session.expunge(row)


def _write(session: Session, batch: ImportBatch) -> dict:
    guardians_before = session.scalar(select(func.count(Guardian.id))) or 0
    season = session.scalar(select(Season).where(Season.is_current.is_(True)))
    if season is None:
        raise ApplyConflict("No hay una temporada vigente. No se importó nada.")
    groups = {item.code: item for item in session.scalars(select(AgeGroup))}
    periods = {
        item.code: item
        for item in session.scalars(select(Period).where(Period.season_id == season.id))
    }
    rows = list(
        session.scalars(select(ImportRow).where(ImportRow.batch_id == batch.id).order_by(ImportRow.id))
    )
    clusters: dict[str, list[ImportRow]] = {}
    for row in rows:
        clusters.setdefault(row.cluster_key, []).append(row)
    created_people = 0
    updated_people = 0
    created_enrollments = 0
    pending = 0
    omitted = 0
    unchanged = 0
    resolved = {}
    wrote = False
    ordered = sorted(clusters.values(), key=lambda members: _link_rank(members))
    for members in ordered:
        actionable = [row for row in members if row.decision in {"crear", "usar_excel", "asociar"}]
        wants_enrollment = any(
            not row.enrollment_id and (row.inscription_state == "cubierta" or
            row.modality_choice in {"mes", "temporada"}) and row.decision not in {"omitir", "pendiente", "enlazado"}
            for row in members
        )
        if not actionable and not wants_enrollment:
            for row in members:
                if row.decision == "omitir":
                    omitted += 1
                elif row.decision == "enlazado" and _pending_origin(session, row):
                    pending += 1
                elif row.decision == "conservar" and not row.enrollment_id and row.inscription_state in {"pendiente", "conflicto"}:
                    row.decision = "pendiente"
                    session.flush()
                    pending += 1
                elif row.decision in {"conservar", "enlazado"}:
                    unchanged += 1
                else:
                    pending += 1
            _release_rows(session, members)
            continue
        if actionable:
            person, created = _resolve_person(session, members, actionable)
        else:
            person, created = _person_from_baseline(session, members)
        if not wrote:
            wrote = True
            _after_first_write()
        if created:
            created_people += 1
        elif actionable and _touch_person(session, person, actionable):
            updated_people += 1
        _remember_links(session, person, members)
        _reuse_issue(session, members, person)
        # Resolve the season first, independently of worksheet order.
        seasons = {}
        for row in sorted(members, key=lambda r: r.modality_choice != "temporada"):
            if row.enrollment_id:
                continue
            row.person_id = person.id
            if row.decision in {"omitir", "pendiente"}:
                if row.decision == "omitir":
                    omitted += 1
                else:
                    pending += 1
                _attach_cells(session, row, person.id, None)
                continue
            chosen = row.decision
            covered = seasons.get(row.group_code)
            if covered:
                data = json.loads(row.proposed_json)
                if data.get("shift") in SHIFTS and data["shift"] != covered.shift or data.get("other_span"):
                    raise ApplyConflict("Hay turnos o modalidades diferentes. Revisá cada mes antes de unificar los meses.")
                if row.period_code not in periods:
                    raise ApplyConflict("El período no pertenece a la temporada.")
                data["shift"] = covered.shift
                row.proposed_json = json.dumps(data, ensure_ascii=False)
                row.inscription_state = "cubierta"
                enrollment, made = covered, False
            else:
                enrollment, made = _apply_enrollment(session, person, row, season, groups, periods)
            if enrollment and enrollment.modality == "temporada" and row.modality_choice == "mes":
                row.inscription_state = "cubierta"
            if enrollment and enrollment.modality == "temporada" and row.modality_choice == "temporada":
                seasons[row.group_code] = enrollment
            if enrollment and (chosen == "asociar" or row.inscription_state == "pendiente" or row.modality_choice == "temporada" or row.category in {"duplicado","conflicto_inscripcion"}):
                resolved[str(person.id)] = person_label(person.last_name, person.first_name) + " · " + ("Temporada completa" if enrollment.modality == "temporada" else "Meses individuales")
            if enrollment is not None:
                row.enrollment_id = enrollment.id
                if row.inscription_state != "cubierta":
                    row.inscription_state = "incorporada"
            if made:
                created_enrollments += 1
            elif chosen == "conservar":
                unchanged += 1
            if chosen == "conservar" and not enrollment and row.group_code and row.period_code:
                row.decision = "pendiente"
                row.inscription_state = "pendiente"
            if chosen in {"crear", "usar_excel", "asociar"}:
                if enrollment is not None:
                    row.decision = "conservar"
                elif row.group_code or row.period_code:
                    row.decision = "pendiente"
                    if row.inscription_state != "conflicto":
                        row.inscription_state = "pendiente"
                else:
                    row.decision = "conservar"
            _attach_cells(session, row, person.id, enrollment.id if enrollment is not None else None)
        _release_written(session, person)
        _release_rows(session, members)
    return {
        "resolved": resolved,
        "created_people": created_people,
        "updated_people": updated_people,
        "created_enrollments": created_enrollments,
        "unchanged": unchanged,
        "omitted": omitted,
        "pending": pending,
        "created_guardians": max(0, (session.scalar(select(func.count(Guardian.id))) or 0) - guardians_before),
        "finance_pending": session.scalar(
            select(func.count(ImportFact.id))
            .join(ImportCell, ImportCell.fact_id == ImportFact.id)
            .where(ImportCell.batch_id == batch.id, ImportFact.status == "pendiente")
        )
        or 0,
    }


def _link_rank(members: list[ImportRow]) -> int:
    for row in members:
        if json.loads(row.proposed_json or "{}").get("link_row"):
            return 1
    return 0


def _person_from_baseline(session: Session, members: list[ImportRow]) -> tuple[Person, bool]:
    baseline = json.loads(members[0].baseline_json or "{}")
    person_id = next((row.person_id for row in members if row.person_id), None) or baseline.get("person_id")
    person = session.get(Person, int(person_id)) if person_id else None
    if person is None:
        raise ApplyConflict("Falta el legajo para anotar la inscripción. No se importó nada.")
    if baseline.get("person_id") == person.id:
        _check_baseline(person, baseline)
    return person, False


def _resolve_person(session: Session, members: list[ImportRow], actionable: list[ImportRow]) -> tuple[Person, bool]:
    locked = next((row.person_id for row in members if row.person_id), None)
    if locked:
        person = session.get(Person, locked)
        if person is None:
            raise ApplyConflict("No se encontró el legajo importado anteriormente. No se creó otro.")
        return person, False
    sample = next((r for r in actionable if json.loads(r.proposed_json).get("primary")), actionable[0])
    proposed = json.loads(sample.proposed_json)
    baseline = json.loads(sample.baseline_json or "{}")
    if sample.decision == "asociar":
        link_row = next(
            (
                json.loads(row.proposed_json or "{}").get("link_row")
                for row in members
                if json.loads(row.proposed_json or "{}").get("link_row")
            ),
            None,
        )
        if link_row:
            target = session.get(ImportRow, int(link_row))
            person = session.get(Person, target.person_id) if target is not None and target.batch_id == sample.batch_id and target.person_id else None
            if person is None:
                raise ApplyConflict("Primero incorporá el otro registro de ese chico, o dejalo para revisar.")
            return person, False
        chosen = next((row.chosen_person_id for row in members if row.chosen_person_id), None)
        person = session.get(Person, chosen) if chosen else None
        if person is None:
            raise ApplyConflict("Falta elegir el legajo de una asociación. No se importó nada.")
        if baseline.get("person_id") == person.id:
            _check_baseline(person, baseline)
        return person, False
    if sample.decision == "crear" or not baseline.get("person_id"):
        return _create_imported(session, proposed), True
    person = session.get(Person, int(baseline["person_id"]))
    if person is None:
        raise ApplyConflict("Un legajo de la vista previa ya no está. Volvé a analizar el archivo.")
    _check_baseline(person, baseline)
    return person, False


def _create_imported(session: Session, proposed: dict) -> Person:
    dni = proposed.get("dni") or None
    if dni and _dni_taken(session, dni, None):
        raise ApplyConflict("Ese DNI ya está en otro legajo. No se importó nada.")
    now = datetime.now(timezone.utc)
    first = proposed.get("first_name") or "Sin nombre"
    last = proposed.get("last_name") or "Sin apellido"
    original = " ".join((proposed.get("child_name") or "").split())
    if proposed.get("name_note") and " " in original and not proposed.get("confirmed_name"):
        last = original[:80]
        first = original[:80]
    person = Person(
        first_name=first[:80],
        last_name=last[:80],
        dni=dni,
        birth_date=_birth(proposed.get("birth_raw") or ""),
        address=None,
        notes="",
        has_example_photo=False,
        photo_kind="ninguna",
        avatar_choice="neutro" if proposed.get("name_note") else "",
        record_status="activo",
        search_text=person_search_text(last, first, dni),
        sort_name=person_sort_name(last, first),
        origin="importacion",
        created_at=now,
        updated_at=now,
    )
    session.add(person)
    session.flush()
    session.add(
        MedicalSheet(
            person_id=person.id,
            delivery_status="sin_informar",
            recorded_on=None,
            source="carga_manual",
        )
    )
    _sync_guardian(session, person, proposed, overwrite=False, allow_shared=False)
    return person


def _touch_person(session: Session, person: Person, actionable: list[ImportRow]) -> bool:
    if person.record_status == "baja":
        return False
    proposed = json.loads(actionable[0].proposed_json)
    overwrite = actionable[0].category == "modificado" and actionable[0].decision == "usar_excel"
    changed = False
    # Una corrección de identidad se hace en el legajo. Aceptar el teléfono
    # de una nueva planilla no debe deshacer esa corrección.
    if not person.dni and proposed.get("dni"):
        if _dni_taken(session, proposed["dni"], person.id):
            raise ApplyConflict("Ese DNI ya está en otro legajo. No se importó nada.")
        person.dni = proposed["dni"]
        changed = True
    if person.birth_date is None:
        birth = _birth(proposed.get("birth_raw") or "")
        if birth is not None:
            person.birth_date = birth
            changed = True
    if _sync_guardian(session, person, proposed, overwrite=overwrite, allow_shared=overwrite):
        changed = True
    if changed:
        person.search_text = person_search_text(person.last_name, person.first_name, person.dni)
        person.sort_name = person_sort_name(person.last_name, person.first_name)
        person.updated_at = datetime.now(timezone.utc)
    return changed


def _sync_guardian(session: Session, person: Person, proposed: dict, *, overwrite: bool, allow_shared: bool) -> bool:
    tutor = (proposed.get("tutor_name") or "").strip()
    phone_1 = (proposed.get("phone_1") or "").strip()
    phone_2 = (proposed.get("phone_2") or "").strip()
    if not tutor and not phone_1 and not phone_2:
        return False
    current = _linked_guardian(person, tutor) if tutor else None
    if current is None and tutor and phone_1:
        current = _guardian_by_name_and_phone(session, tutor, phone_1, phone_2)
    changed = False
    if current is None:
        if not tutor:
            return False
        add_link(
            session,
            person,
            {
                "full_name": tutor[:120],
                "dni": None,
                "phone_1": phone_1 or None,
                "phone_2": phone_2 or None,
                "occupation": None,
                "email": None,
                "kinship": "otro",
                "is_primary": not any(link.is_primary for link in person.guardian_links),
            },
        )
        return True
    if current.id not in {link.guardian_id for link in person.guardian_links}:
        shared = bool(other_kid_names(session, current.id, person.id))
        add_link(
            session,
            person,
            {
                "full_name": current.full_name,
                "dni": current.dni,
                "phone_1": current.phone_1,
                "phone_2": current.phone_2,
                "occupation": current.occupation,
                "email": current.email,
                "kinship": "otro",
                "is_primary": not any(link.is_primary for link in person.guardian_links),
            },
            guardian=current,
        )
        if shared and (phone_1 or phone_2) and not allow_shared:
            return True
        changed = True
    shared = bool(other_kid_names(session, current.id, person.id))
    if shared and not allow_shared:
        return changed
    if phone_1 and not current.phone_1:
        current.phone_1 = phone_1
        changed = True
    elif overwrite and phone_1 and phone_1 != (current.phone_1 or ""):
        current.phone_1 = phone_1
        changed = True
    if phone_2 and not current.phone_2:
        current.phone_2 = phone_2
        changed = True
    elif overwrite and phone_2 and phone_2 != (current.phone_2 or ""):
        current.phone_2 = phone_2
        changed = True
    if changed:
        current.search_text = guardian_search_text(current.full_name, current.dni, current.phone_1, current.phone_2, current.email)
    return changed


def _apply_enrollment(session, person: Person, row: ImportRow, season, groups, periods):
    if person.record_status == "baja":
        return None, False
    if row.inscription_state == "cubierta" and not row.modality_choice:
        # A stale suggested season must not turn into an unapproved month.
        if not any(e.status == "activa" and e.season_id == season.id and e.modality == "temporada"
                   for e in person.enrollments):
            return None, False
        row.modality_choice = "mes"
    if row.modality_choice not in {"mes", "temporada"}:
        return None, False
    proposed = json.loads(row.proposed_json)
    shift = proposed.get("shift") or ""
    if shift not in SHIFTS:
        raise ApplyConflict("Elegí el turno de la inscripción antes de aplicar.")
    group = groups.get(row.group_code)
    if group is None:
        raise ApplyConflict("Falta un grupo del catálogo. No se importó nada.")
    if row.period_code not in periods:
        raise ApplyConflict("Revisá el período de la inscripción.")
    if row.modality_choice == "temporada":
        return _consolidate(session, person, season, group, shift, proposed, row, periods)
    period = periods[row.period_code]
    possible = list(session.scalars(select(Enrollment).where(
        Enrollment.person_id == person.id, Enrollment.season_id == season.id,
        Enrollment.status == "activa",
        or_(Enrollment.modality == "temporada", Enrollment.period_id == period.id),
    )))
    existing = possible[0] if len(possible) == 1 else None
    if possible and (not existing or existing.group_id != group.id or existing.shift != shift
                     or existing.modality not in {"mes", "temporada"}):
        row.inscription_state = "conflicto"
        return None, False
    if existing is not None:
        observation = (proposed.get("observation") or "").strip()
        if observation and not existing.notes and row.decision == "usar_excel":
            existing.notes = observation[:2000]
        return existing, False
    now = datetime.now(timezone.utc)
    enrollment = Enrollment(
        person_id=person.id,
        season_id=season.id,
        group_id=group.id,
        period_id=None if period is None else period.id,
        modality=row.modality_choice,
        shift=shift,
        agreed_total_cents=None,
        notes=(proposed.get("observation") or "")[:2000],
        starts_on=None,
        ends_on=None,
        status="activa",
        created_at=now,
    )
    session.add(enrollment)
    session.flush()
    return enrollment, True


def _remember_links(session: Session, person: Person, members: list[ImportRow]) -> None:
    now = datetime.now(timezone.utc)
    seen: set[str] = set()
    for row in members:
        proposed = json.loads(row.proposed_json)
        for key in set(_source_keys(proposed) + ([proposed["original_key"]] if proposed.get("original_key") else [])):
            if key in seen:
                continue
            seen.add(key)
            current = session.scalar(select(ImportLink).where(ImportLink.source_key == key))
            if current is None:
                session.add(ImportLink(source_key=key, person_id=person.id, confirmed_at=now))
            elif current.person_id != person.id:
                continue


def _attach_cells(session: Session, row: ImportRow, person_id: int, enrollment_id: int | None) -> None:
    proposed = json.loads(row.proposed_json or "{}")
    name_key = compact_alnum(proposed.get("child_name") or "")
    ambiguous = row.decision in {"pendiente", "omitir"} and row.category in {
        "conflicto_identidad",
        "duplicado",
        "invalido",
    }
    for cell in session.scalars(select(ImportCell).where(ImportCell.row_id == row.id)):
        cell.person_id = person_id
        cell.enrollment_id = enrollment_id
        _promote_money(session, cell, person_id, name_key, ambiguous)


def _check_baseline(person: Person, baseline: dict) -> None:
    if not baseline:
        return
    if person.record_status != baseline.get("record_status"):
        raise ApplyConflict("El estado de un legajo cambió después del análisis. Volvé a analizar el archivo.")
    if person.first_name != baseline.get("first_name") or person.last_name != baseline.get("last_name"):
        raise ApplyConflict("Un nombre cambió después del análisis. Volvé a analizar el archivo.")
    if (person.dni or "") != (baseline.get("dni") or ""):
        raise ApplyConflict("Un DNI cambió después del análisis. Volvé a analizar el archivo.")
    guardian = _primary(person)
    if (guardian.full_name if guardian else "") != baseline.get("tutor_name", ""):
        raise ApplyConflict("Un tutor cambió después del análisis. Volvé a analizar el archivo.")
    if ((guardian.phone_1 or "") if guardian else "") != (baseline.get("phone_1") or ""):
        raise ApplyConflict("Un teléfono cambió después del análisis. Volvé a analizar el archivo.")
    if "phone_2" in baseline and ((guardian.phone_2 or "") if guardian else "") != (baseline.get("phone_2") or ""):
        raise ApplyConflict("Un teléfono cambió después del análisis. Volvé a analizar el archivo.")


def _clusters(rows: list[SourceRow]) -> list[_Cluster]:
    named = [row for row in rows if row.child_name]
    prepared = [_prepare(row) for row in named]
    parent = list(range(len(prepared)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for left in range(len(prepared)):
        for right in range(left + 1, len(prepared)):
            if not _compatible(prepared[left], prepared[right]):
                continue
            ra, rb = find(left), find(right)
            if ra == rb:
                continue
            group_a = [index for index in range(len(prepared)) if find(index) == ra]
            group_b = [index for index in range(len(prepared)) if find(index) == rb]
            if all(_compatible(prepared[one], prepared[other]) for one in group_a for other in group_b):
                parent[rb] = ra
    grouped: dict[int, list[_Prepared]] = {}
    for index, item in enumerate(prepared):
        grouped.setdefault(find(index), []).append(item)
    clusters = [_build_cluster(items) for items in grouped.values()]
    by_name: dict[str, list[_Cluster]] = {}
    for cluster in clusters:
        if cluster.name_key:
            by_name.setdefault(cluster.name_key, []).append(cluster)
    for group in by_name.values():
        if len(group) > 1:
            for cluster in group:
                cluster.homonym = True
    for row in rows:
        if not row.child_name:
            clusters.append(_build_cluster([_prepare(row)], incomplete=True))
    # Una identidad de contacto no puede agrupar dos documentos distintos.
    for group in by_name.values():
        if len({c.dni for c in group if c.dni}) > 1:
            for cluster in group:
                cluster.key = hashlib.sha256(f"{cluster.key}|{cluster.dni}".encode()).hexdigest()
                for source in cluster.rows:
                    source.warnings.append("Hay documentos distintos para el mismo nombre. Verificá la identidad.")
    _annotate_relations(clusters)
    return clusters


def _prepare(row: SourceRow) -> _Prepared:
    first, last, note = _split_name(row.child_name)
    return _Prepared(
        row=row,
        name_key=compact_alnum(row.child_name),
        tutor_key=compact_alnum(row.tutor_name),
        phones={item for item in (_phone_key(row.phone_1), _phone_key(row.phone_2)) if item},
        first_name=first,
        last_name=last,
        name_note=note,
    )


def _compatible(left: _Prepared, right: _Prepared) -> bool:
    if not left.name_key or left.name_key != right.name_key:
        return False
    if left.row.dni and right.row.dni and left.row.dni != right.row.dni:
        return False
    if left.phones and right.phones and left.phones.isdisjoint(right.phones):
        return False
    if left.tutor_key and right.tutor_key and left.tutor_key != right.tutor_key:
        return False
    if left.phones and right.phones:
        return True
    if left.tutor_key and left.tutor_key == right.tutor_key:
        return True
    if not left.phones and not right.phones and not left.tutor_key and not right.tutor_key:
        return False
    return True


def _build_cluster(items: list[_Prepared], *, incomplete: bool = False) -> _Cluster:
    first = items[0]
    phones: list[str] = []
    phone_keys: set[str] = set()
    tutor = ""
    dni = ""
    for item in items:
        for raw in (item.row.phone_1, item.row.phone_2):
            key = _phone_key(raw)
            if raw and key not in phone_keys:
                phones.append(raw)
                if key:
                    phone_keys.add(key)
        if item.row.tutor_name and not tutor:
            tutor = item.row.tutor_name
        if item.row.dni and not dni:
            dni = item.row.dni
    anchor = first.row
    key = anchor.sheet + ":" + str(anchor.excel_row) if incomplete else _cluster_key(first.name_key, tutor, phone_keys)
    return _Cluster(
        key=key[:80],
        rows=[item.row for item in items],
        name_key=first.name_key,
        first_name=first.first_name,
        last_name=first.last_name,
        name_note=first.name_note,
        tutor_name=tutor,
        phones=phones,
        phone_keys=phone_keys,
        dni=dni,
        keys=_source_keys(
            {
                "child_name": anchor.child_name or f"{first.last_name} {first.first_name}",
                "tutor_name": tutor,
                "phone_1": phones[0] if phones else "",
                "phone_2": phones[1] if len(phones) > 1 else "",
            }
        ),
        token_key=_token_key(anchor.child_name),
        incomplete=incomplete,
    )


def _later_candidates(cluster, directory):
    # A later workbook may contain only the inverted January/February spelling.
    if not cluster.phone_keys and not cluster.tutor_name and not cluster.dni:
        tokens = _name_tokens(cluster)
        possible = set()
        for token in tokens:
            for key in directory.token_index.get(token, ()):
                parts = key.split("|")
                if len(parts) == len(tokens) >= 2 and _pair_tokens(tokens, parts)[0]:
                    possible.update(directory.by_token[key])
        if possible:
            return sorted(possible)
    return []


def _match_cluster(cluster: _Cluster, directory: _Directory) -> _Match:
    if cluster.incomplete:
        return _Match("invalido")
    if cluster.homonym:
        linked = directory.links.get(cluster.keys[0]) if cluster.keys else None
        if linked and _approved_variant(cluster, linked, directory):
            return _Match("enlace", [linked])
        return _Match("homonimo", directory.by_name.get(cluster.name_key) or _later_candidates(cluster, directory))
    if cluster.dni:
        owners = directory.by_dni.get(cluster.dni, [])
        if len(owners) == 1:
            return _Match("unico", owners)
        if len(owners) > 1:
            return _Match("homonimo", owners)
    linked = []
    for key in cluster.keys:
        person_id = directory.links.get(key)
        if person_id and person_id not in linked:
            linked.append(person_id)
    if len(linked) == 1:
        return _Match("enlace", linked)
    if len(linked) > 1:
        return _Match("homonimo", linked)
    same = directory.by_name.get(cluster.name_key, [])
    if len(same) > 1:
        return _Match("homonimo", same)
    if len(same) == 1:
        if _contact_agrees(cluster, same[0], directory):
            return _Match("unico", same)
        if _contact_contradicts(cluster, same[0], directory):
            return _Match("homonimo", same)
        return _Match("debil", same)
    ordered = directory.by_token.get(cluster.token_key, [])
    if len(ordered) == 1:
        return _Match("orden", ordered)
    if len(ordered) > 1:
        return _Match("homonimo", ordered)
    fuzzy = _fuzzy(cluster, directory)
    if fuzzy:
        return _Match("difuso", fuzzy)
    possible = _later_candidates(cluster, directory)
    if possible:
        return _Match("difuso", possible)
    shared = []
    for phone in cluster.phone_keys:
        for person_id in directory.phones.get(phone, ()):
            if person_id not in shared:
                shared.append(person_id)
    if shared:
        return _Match("telefono", shared)
    return _Match("nuevo")


def _approved_variant(cluster, pid, directory):
    return bool(cluster.keys) and all(
        (pid, r.period_code, r.group_code, cluster.keys[0]) in directory.confirmed for r in cluster.rows)


def _plan(cluster: _Cluster, match: _Match, person: Person | None, directory: _Directory) -> dict:
    inscription = _inscription_state(cluster, person)
    changes = _changes(cluster, person, directory) if person is not None else []
    if person and match.kind == "enlace" and _approved_variant(cluster, person.id, directory):
        changes = [item for item in changes if item["field"] != "Nombre"]
    contradictory = any(item["kind"] == "contradictorio" for item in changes)
    fills = any(item["kind"] == "completar" for item in changes)
    shared = bool(person is not None and _shared_edit(cluster, person, directory))
    baja = person is not None and person.record_status == "baja"
    if cluster.incomplete or match.kind == "invalido":
        category, decision, safe = "invalido", "omitir", False
    elif match.kind == "homonimo":
        category, decision, safe = "conflicto_identidad", "pendiente", False
    elif match.kind in {"difuso", "debil", "telefono", "orden"}:
        category, decision, safe = "duplicado", "pendiente", False
    elif contradictory or (shared and fills):
        category, decision, safe = "modificado" if contradictory else "completar", "pendiente", False
    elif baja:
        category, decision, safe = "sin_cambios", "pendiente", False
    elif inscription == "pendiente" and person is not None and not fills:
        category, decision, safe = "conflicto_inscripcion", "conservar", False
    elif fills:
        category, decision, safe = "completar", "usar_excel", not shared and not baja
    elif person is None:
        category, decision, safe = "nuevo", "crear", True
    else:
        category, decision, safe = "sin_cambios", "conservar", True
    if cluster.within_file_lead is False and category == "nuevo":
        category, decision, safe = "duplicado", "pendiente", False
    if inscription == "pendiente" and category == "nuevo":
        category = "nuevo"
    candidates = []
    for person_id in match.person_ids:
        found = directory.people.get(person_id)
        if found is not None:
            candidates.append({"id": found.id, "label": f"{person_label(found.last_name, found.first_name)} · legajo {found.id}"})
    return {
        "category": category,
        "decision": decision,
        "safe": safe,
        "inscription_state": inscription,
        "changes": changes,
        "candidates": candidates,
        "shared_guardian": shared,
        "baja": baja,
        "season_mentioned": any(row.temporada for row in cluster.rows) or cluster.season_in_group,
    }


def _inscription_state(cluster: _Cluster, person: Person | None) -> str:
    if any(row.temporada for row in cluster.rows):
        return "pendiente"
    if any(row.shift == "desconocido" or not row.shift for row in cluster.rows):
        return "pendiente"
    if person is None:
        return "nueva"
    return "nueva"


def _changes(cluster: _Cluster, person: Person, directory: _Directory) -> list[dict]:
    changes = []
    full = person_label(person.last_name, person.first_name)
    excel_name = person_label(cluster.last_name, cluster.first_name)
    if compact_alnum(full) != compact_alnum(excel_name) and excel_name:
        changes.append({"field": "Nombre", "actual": full, "excel": excel_name, "kind": "contradictorio"})
    if cluster.dni and not person.dni:
        changes.append({"field": "DNI", "actual": "", "excel": cluster.dni, "kind": "completar"})
    elif cluster.dni and person.dni and cluster.dni != person.dni:
        changes.append({"field": "DNI", "actual": person.dni, "excel": cluster.dni, "kind": "contradictorio"})
    guardians = directory.guardians.get(person.id, [])
    primary = next((item for item in guardians if item[2]), guardians[0] if guardians else None)
    actual_tutor = primary[0].full_name if primary else ""
    if cluster.tutor_name and not actual_tutor:
        changes.append({"field": "Tutor", "actual": "", "excel": cluster.tutor_name, "kind": "completar"})
    elif cluster.tutor_name and actual_tutor and compact_alnum(cluster.tutor_name) != compact_alnum(actual_tutor):
        changes.append({"field": "Tutor", "actual": actual_tutor, "excel": cluster.tutor_name, "kind": "contradictorio"})
    actual_phone = primary[0].phone_1 or "" if primary else ""
    excel_phone = cluster.phones[0] if cluster.phones else ""
    if excel_phone and not actual_phone:
        changes.append({"field": "Teléfono", "actual": "", "excel": excel_phone, "kind": "completar"})
    elif excel_phone and actual_phone and _phone_key(excel_phone) != _phone_key(actual_phone):
        changes.append({"field": "Teléfono", "actual": actual_phone, "excel": excel_phone, "kind": "contradictorio"})
    actual_alt = primary[0].phone_2 or "" if primary else ""
    excel_alt = cluster.phones[1] if len(cluster.phones) > 1 else ""
    if excel_alt and not actual_alt:
        changes.append({"field": "Teléfono alternativo", "actual": "", "excel": excel_alt, "kind": "completar"})
    elif excel_alt and actual_alt and _phone_key(excel_alt) != _phone_key(actual_alt):
        changes.append(
            {"field": "Teléfono alternativo", "actual": actual_alt, "excel": excel_alt, "kind": "contradictorio"}
        )
    return changes


def _shared_edit(cluster: _Cluster, person: Person, directory: _Directory) -> bool:
    if len(cluster.phones) < 2 and not any(True for _row in cluster.rows):
        return False
    guardians = directory.guardians.get(person.id, [])
    if not guardians:
        return False
    guardian = guardians[0][0]
    for other_id, items in directory.guardians.items():
        if other_id == person.id:
            continue
        if any(item[0].id == guardian.id for item in items):
            return True
    return False


def _proposed(cluster: _Cluster, source: SourceRow, plan: dict) -> dict:
    return {
        "child_name": source.child_name,
        "first_name": cluster.first_name,
        "last_name": cluster.last_name,
        "name_note": cluster.name_note,
        "tutor_name": source.tutor_name or cluster.tutor_name,
        "phone_1": source.phone_1,
        "phone_2": source.phone_2,
        "shift": source.shift,
        "shift_raw": source.shift_raw,
        "group_code": source.group_code,
        "group_label": GROUP_LABELS.get(source.group_code, source.group_code),
        "period_code": source.period_code,
        "period_label": PERIOD_LABELS.get(source.period_code, source.period_code),
        "observation": source.observation,
        "health_raw": source.health_raw,
        "dni": source.dni,
        "birth_raw": source.birth_raw,
        "temporada": source.temporada,
        "season_mentioned": any(item.temporada for item in cluster.rows) or cluster.season_in_group,
        "other_span": _source_other_span(source),
        "relations": [{"cluster": key, "reason": reason} for key, reason in cluster.relations],
        "shift_hint": cluster.shift_hint,
        "warnings": list(source.warnings),
        "changes": plan["changes"],
        "candidates": plan["candidates"],
        "shared_guardian": plan["shared_guardian"],
        "baja": plan["baja"],
        "deposit_header": source.deposit_header,
        "sheet": source.sheet,
        "excel_row": source.excel_row,
    }


def _baseline(person: Person, directory: _Directory) -> dict:
    guardians = directory.guardians.get(person.id, [])
    primary = next((item for item in guardians if item[2]), guardians[0] if guardians else None)
    guardian = primary[0] if primary else None
    return {
        "person_id": person.id,
        "first_name": person.first_name,
        "last_name": person.last_name,
        "dni": person.dni or "",
        "record_status": person.record_status,
        "tutor_name": guardian.full_name if guardian else "",
        "phone_1": (guardian.phone_1 or "") if guardian else "",
        "phone_2": (guardian.phone_2 or "") if guardian else "",
    }


def _cell_facts(source: SourceRow) -> list[CellFact]:
    return [source.inscription, source.sena_1, source.sena_2, source.total]


def _directory(session: Session) -> _Directory:
    people = {person.id: person for person in session.scalars(select(Person))}
    by_name: dict[str, list[int]] = {}
    by_dni: dict[str, list[int]] = {}
    names: list[tuple[str, int]] = []
    for person in people.values():
        key = compact_alnum(f"{person.last_name} {person.first_name}")
        if key:
            by_name.setdefault(key, []).append(person.id)
            names.append((key, person.id))
        if person.dni:
            by_dni.setdefault(person.dni, []).append(person.id)
    links = {
        item.source_key: item.person_id
        for item in session.scalars(select(ImportLink))
    }
    guardians: dict[int, list[tuple[Guardian, str, bool]]] = {}
    phones: dict[str, set[int]] = {}
    rows = session.execute(select(PersonGuardian, Guardian).join(Guardian, Guardian.id == PersonGuardian.guardian_id))
    for link, guardian in rows:
        guardians.setdefault(link.person_id, []).append((guardian, link.kinship, link.is_primary))
        for raw in (guardian.phone_1, guardian.phone_2):
            key = _phone_key(raw or "")
            if key:
                phones.setdefault(key, set()).add(link.person_id)
    by_prefix: dict[str, list[tuple[str, int]]] = {}
    for name, person_id in names:
        by_prefix.setdefault(name[:4], []).append((name, person_id))
    by_token: dict[str, list[int]] = {}
    for person in people.values():
        token = _token_key(person_label(person.last_name, person.first_name))
        if token and person.id not in by_token.setdefault(token, []):
            by_token[token].append(person.id)
    covers: dict[int, list[tuple[str, str, str, str]]] = {}
    enrollment_rows = session.execute(
        select(Enrollment.person_id, Enrollment.modality, Enrollment.shift, AgeGroup.code, Period.code)
        .join(AgeGroup, AgeGroup.id == Enrollment.group_id)
        .outerjoin(Period, Period.id == Enrollment.period_id)
        .where(Enrollment.status == "activa")
    )
    for person_id, modality, shift, group_code, period_code in enrollment_rows:
        covers.setdefault(person_id, []).append((modality, shift or "", group_code or "", period_code or ""))
    directory = _Directory(people, by_name, by_dni, links, names, by_prefix, phones, guardians)
    for pid, period, group, payload in session.execute(select(
            ImportRow.person_id, ImportRow.period_code, ImportRow.group_code, ImportRow.proposed_json
    ).where(ImportRow.enrollment_id.is_not(None), ImportRow.proposed_json.contains('"reviewed_as"'))):
        data = json.loads(payload)
        if data.get("confirmed_name") and data.get("reviewed_as"):
            directory.confirmed.add((pid, period, group, data["original_key"]))
    # Solo se reutiliza un turno aprobado para esa misma fila y una cuenta aún activa.
    for pid, period, group, payload, shift in session.execute(
            select(ImportRow.person_id, ImportRow.period_code, ImportRow.group_code,
                   ImportRow.proposed_json, Enrollment.shift)
            .join(Enrollment, Enrollment.id == ImportRow.enrollment_id)
            .where(Enrollment.status=="activa", Enrollment.modality=="mes",
                   Enrollment.person_id==ImportRow.person_id)):
        old = json.loads(payload)
        keys = _source_keys(old)
        if keys and old.get("shift")==shift:
            directory.approved_months.add((pid, period, group, keys[0], old.get("shift_raw",""),
                                           bool(old.get("temporada")), shift))
    directory.by_token = by_token
    for key in by_token:
        for token in key.split("|"):
            directory.token_index.setdefault(token, set()).add(key)
    directory.covers = covers
    return directory


def _contact_agrees(cluster: _Cluster, person_id: int, directory: _Directory) -> bool:
    guardians = directory.guardians.get(person_id, [])
    tutor_keys = {compact_alnum(item[0].full_name) for item in guardians}
    phone_keys = set()
    for item in guardians:
        phone_keys.add(_phone_key(item[0].phone_1 or ""))
        phone_keys.add(_phone_key(item[0].phone_2 or ""))
    phone_keys.discard("")
    if cluster.phone_keys and phone_keys and not cluster.phone_keys.isdisjoint(phone_keys):
        return True
    if cluster.tutor_name and compact_alnum(cluster.tutor_name) in tutor_keys:
        return True
    return False


def _contact_contradicts(cluster: _Cluster, person_id: int, directory: _Directory) -> bool:
    guardians = directory.guardians.get(person_id, [])
    if not guardians or not cluster.phone_keys or not cluster.tutor_name:
        return False
    phone_keys = set()
    tutor_keys = set()
    for item in guardians:
        phone_keys.add(_phone_key(item[0].phone_1 or ""))
        phone_keys.add(_phone_key(item[0].phone_2 or ""))
        tutor_keys.add(compact_alnum(item[0].full_name))
    phone_keys.discard("")
    tutor_keys.discard("")
    if not phone_keys or not tutor_keys:
        return False
    return cluster.phone_keys.isdisjoint(phone_keys) and compact_alnum(cluster.tutor_name) not in tutor_keys


def _fuzzy(cluster: _Cluster, directory: _Directory) -> list[int]:
    key = cluster.name_key
    if len(key) < 8:
        return []
    hits = []
    seen = set()
    for other, person_id in directory.by_prefix.get(key[:4], ()):
        if person_id in seen or abs(len(other) - len(key)) > 2 or other[:2] != key[:2]:
            continue
        if other != key and _distance(key, other) <= 2:
            hits.append(person_id)
            seen.add(person_id)
        if len(hits) == 3:
            break
    return hits


def _distance(left: str, right: str) -> int:
    if left == right:
        return 0
    previous = list(range(len(right) + 1))
    for index, char in enumerate(left, start=1):
        current = [index]
        for other_index, other in enumerate(right, start=1):
            current.append(min(current[-1] + 1, previous[other_index] + 1, previous[other_index - 1] + (char != other)))
        previous = current
    return previous[-1]


def _split_name(raw: str) -> tuple[str, str, str]:
    text = " ".join((raw or "").split())
    if not text:
        return "", "", ""
    shown = _present_name(text)
    if "," in shown:
        last, first = shown.split(",", 1)
        return (first.strip() or "Sin nombre")[:80], (last.strip() or "Sin apellido")[:80], ""
    parts = shown.split(" ")
    folded = [fold(part) for part in parts]
    if len(parts) == 1:
        return "Sin nombre", parts[0][:80], "El Excel trae una sola palabra. Revisá el nombre y el apellido."
    # Nombre seguido de apellido, o apellido compuesto seguido de nombres.
    # Una partícula después de un nombre puede pertenecer a cualquiera de los dos.
    given = [_is_given(token) for token in folded]
    if given[0] and not given[-1] and not any(t in _NAME_PARTICLES for t in folded):
        if len(parts) == 2 or (len(parts) == 3 and given[1]):
            return " ".join(parts[:-1]), parts[-1], ""
    if not given[0]:
        start = next((i for i, known in enumerate(given) if known), None)
        if start and all(given[start:]) and folded[start-1] not in _NAME_PARTICLES:
            return " ".join(parts[start:]), " ".join(parts[:start]), ""
    return text[:80], text[:80], "Revisá cómo se separan el nombre y el apellido."


def _source_keys(proposed: dict) -> list[str]:
    name = compact_alnum(proposed.get("child_name") or f"{proposed.get('last_name', '')} {proposed.get('first_name', '')}")
    tutor = compact_alnum(proposed.get("tutor_name") or "")
    phones = [item for item in (_phone_key(proposed.get("phone_1") or ""), _phone_key(proposed.get("phone_2") or "")) if item]
    keys = [f"b|{name}|{tutor}|{','.join(sorted(set(phones)))}"]
    if tutor:
        keys.append(f"t|{name}|{tutor}")
    for phone in sorted(set(phones)):
        keys.append(f"p|{name}|{phone}")
    return [key[:180] for key in keys if name]


def _pending_origin(session: Session, row: ImportRow) -> int | None:
    if not row.issue_key or row.person_id:
        return None
    return session.scalar(
        select(ImportRow.batch_id).where(
            ImportRow.issue_key == row.issue_key,
            ImportRow.decision == "pendiente",
            ImportRow.person_id.is_(None),
            ImportRow.batch_id != row.batch_id,
        )
    )


def consolidation_key(accounts):
    state = [(e.id, e.person_id, e.season_id, e.group_id, e.period_id, e.shift, e.modality, e.agreed_total_cents,
              sorted((p.id, p.amount_cents, p.status) for p in e.payments))
             for e in sorted(accounts, key=lambda e: e.id)]
    return hashlib.sha256(json.dumps(state).encode()).hexdigest()


def _consolidate(session, person, season, group, shift, proposed, row, periods):
    from akua.services.cleaning import parse_money

    accounts = list(session.scalars(select(Enrollment).filter_by(
        person_id=person.id, season_id=season.id, status="activa")))
    if any(e.group_id != group.id or e.shift != shift or e.modality not in {"mes", "temporada"}
           for e in accounts) or len({e.period_id for e in accounts}) != len(accounts):
        raise ApplyConflict(f"Legajo {person.id}: hay cuentas superpuestas o de otro grupo, turno o modalidad. Revisá las inscripciones.")
    current = next((e for e in accounts if e.modality == "temporada"), None)
    months = [e for e in accounts if e.modality == "mes"]
    total = current.agreed_total_cents if current else None
    paid = [p for e in accounts for p in e.payments if p.status == "confirmado"]
    if months:
        if proposed.get("consolidate") != consolidation_key(accounts):
            raise ApplyConflict(f"Legajo {person.id}: revisá las cuentas actuales y confirmá que querés unificar los meses en la vista previa.")
        missing = [p.label for p in periods.values() if p.id not in {e.period_id for e in months}]
        if len(months)>=2 and missing and not current and proposed.get("extend")!="1":
            raise ApplyConflict("Confirmá expresamente la ampliación a "+", ".join(missing)+".")
        from akua.services.historical import latest
        if any((latest(session,e.id) or {}).get("action")=="confirmar" for e in months):
            raise ApplyConflict("Antes de unificar los meses, completá los montos desconocidos o deshacé las confirmaciones de pago.")
        if any(e.period.code not in periods or e.period.id != periods[e.period.code].id for e in months):
            raise ApplyConflict("Hay un período incompatible. Revisá las cuentas por separado.")
        if any(e.agreed_total_cents is not None and
               sum(p.amount_cents for p in e.payments if p.status == "confirmado") > e.agreed_total_cents
               for e in accounts):
            raise ApplyConflict("Revisá los excedentes de cada cuenta antes de unificar los meses.")
        if any(e.starts_on or e.ends_on for e in accounts):
            raise ApplyConflict("Hay fechas particulares incompatibles. Revisá los períodos antes de unificar los meses.")
        if paid or any(e.agreed_total_cents is not None for e in accounts):
            try:
                total = parse_money(proposed.get("new_total", ""), allow_zero=True)
            except ValueError:
                total = None
            if total is None or total > 2**63-1 or total < sum(p.amount_cents for p in paid) or any(not p.account_snapshot for p in paid):
                raise ApplyConflict("Revisá el precio de la temporada. Debe cubrir lo ya cobrado. También se necesitan los datos originales de cada pago.")
            if current and current.agreed_total_cents not in (None, total):
                raise ApplyConflict("El acuerdo no coincide con el de la temporada activa. Revisá la cuenta antes de unificar los meses.")
    account = current or Enrollment(person_id=person.id, season_id=season.id, group_id=group.id,
        modality="temporada", shift=shift, status="activa", starts_on=None,
        ends_on=None, notes=(proposed.get("observation") or "")[:2000],
        created_at=datetime.now(timezone.utc))
    account.agreed_total_cents = total
    session.add(account)
    session.flush()
    for old in months:
        old.status = "baja"
        via = f"importación {row.batch_id}" if row else "confirmación en el legajo"
        old.notes += f"\nReemplazada por temporada #{account.id} · {via}."
        for payment in list(old.payments):
            old.notes += f" Movimiento #{payment.id}."
            if payment.period_id not in (None, old.period_id):
                raise ApplyConflict("El mes del pago no coincide con el de la inscripción.")
            payment.period_id = old.period_id
            payment.enrollment = account
        for source in session.scalars(select(ImportRow).filter_by(enrollment_id=old.id)):
            if source.person_id != person.id or source.group_code != group.code or source.period_code != old.period.code:
                raise ApplyConflict("El origen de una cuenta no coincide. Revisá sus inscripciones.")
            source.enrollment_id = account.id
            source.inscription_state = "cubierta"
        session.execute(update(ImportCell).where(ImportCell.enrollment_id == old.id).values(enrollment_id=account.id))
    session.flush()
    return account, current is None


def _attach_related_rows(session: Session, batch_id: int) -> None:
    rows = list(session.scalars(select(ImportRow).where(ImportRow.batch_id == batch_id).order_by(ImportRow.id)))
    heads: dict[str, ImportRow] = {}
    for row in rows:
        heads.setdefault(row.cluster_key, row)
    for row in rows:
        proposed = json.loads(row.proposed_json or "{}")
        relations = proposed.get("relations") or []
        if not relations:
            continue
        linked = []
        reasons = []
        seen = set()
        for item in relations:
            reason = item.get("reason") or ""
            if reason and reason not in reasons:
                reasons.append(reason)
            other = heads.get(item.get("cluster") or "")
            if other is None or other.cluster_key == row.cluster_key or other.id in seen:
                continue
            if (other.decision == "enlazado" and other.issue_key and row.decision == "crear"
                    and row.category == "nuevo" and not row.person_id):
                # Mantener las dos grafías pendientes al volver a analizar el archivo.
                # De otro modo la variante principal se convertiría en alta independiente.
                row.decision = "enlazado"
                row.issue_key = other.issue_key
                row.safe = False
            seen.add(other.id)
            other_proposed = json.loads(other.proposed_json or "{}")
            name = other_proposed.get("child_name") or "Sin nombre"
            period = other_proposed.get("period_label") or ""
            linked.append({"id": other.id, "label": f"{name} · {period} · {other.sheet_name}, fila {other.excel_row}"})
        proposed["related"] = linked
        proposed["reasons"] = reasons
        row.proposed_json = json.dumps(proposed, ensure_ascii=False)


def _annotate_relations(clusters: list[_Cluster]) -> None:
    usable = [cluster for cluster in clusters if not cluster.incomplete and cluster.name_key]
    parent = {id(cluster): id(cluster) for cluster in usable}

    def find(item: int) -> int:
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    buckets: dict[str, list[_Cluster]] = {}
    for cluster in usable:
        seen_tokens = set()
        for token in _name_tokens(cluster):
            key = token[:4]
            if key and key not in seen_tokens:
                buckets.setdefault(key, []).append(cluster)
                seen_tokens.add(key)
        buckets.setdefault("name:" + cluster.name_key, []).append(cluster)
    seen_pairs: set[tuple[int, int]] = set()
    for group in buckets.values():
        unique: list[_Cluster] = []
        for cluster in group:
            if cluster not in unique:
                unique.append(cluster)
        if len(unique) > 40:
            continue
        for index, left in enumerate(unique):
            for right in unique[index + 1 :]:
                pair = (id(left), id(right)) if id(left) < id(right) else (id(right), id(left))
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                reason = _possible_same_child(left, right)
                if not reason:
                    if ((_contacts_block(left, right) or (left.dni and right.dni and left.dni != right.dni))
                            and (left.token_key == right.token_key or
                                 (left.dni and right.dni and _name_similarity(left, right)))):
                        for candidate in (left, right):
                            candidate.homonym = True
                            for source in candidate.rows:
                                source.warnings.append("Hay un nombre similar con otro teléfono, tutor o DNI. Verificá la identidad.")
                    continue
                _add_relation(left, right.key, reason)
                _add_relation(right, left.key, reason)
                parent[find(id(right))] = find(id(left))
    components: dict[int, list[_Cluster]] = {}
    for cluster in usable:
        if cluster.relations:
            components.setdefault(find(id(cluster)), []).append(cluster)
    by_key = {cluster.key: cluster for cluster in clusters}
    for component in components.values():
        best = max(_clarity(item) for item in component)
        leaders = [item for item in component if _clarity(item) == best]
        single = len(leaders) == 1
        mentioned = any(any(row.temporada for row in item.rows) for item in component)
        for item in component:
            item.within_file_lead = single and item in leaders
            item.season_in_group = mentioned
    for cluster in clusters:
        if cluster.homonym and cluster.relations and not any(
                "Verificá la identidad" in warning for item in cluster.rows for warning in item.warnings):
            cluster.homonym = False
        cluster.shift_hint = _shift_hint(cluster, by_key)


def _add_relation(cluster: _Cluster, key: str, reason: str) -> None:
    if key == cluster.key or any(existing == key for existing, _reason in cluster.relations):
        return
    cluster.relations.append((key, reason))


def _possible_same_child(left: _Cluster, right: _Cluster) -> str:
    if (left.dni and right.dni and left.dni != right.dni) or _contacts_block(left, right):
        return ""
    groups_left = {row.group_code for row in left.rows if row.group_code}
    groups_right = {row.group_code for row in right.rows if row.group_code}
    if groups_left and groups_right and groups_left.isdisjoint(groups_right):
        return ""
    if not (groups_left & groups_right):
        return ""
    reason = _name_similarity(left, right)
    if not reason:
        return ""
    periods_left = {row.period_code for row in left.rows if row.period_code}
    periods_right = {row.period_code for row in right.rows if row.period_code}
    extra = ""
    if periods_left and periods_right and periods_left.isdisjoint(periods_right):
        extra += " Comparten grupo y están en períodos distintos."
    if not (left.phone_keys or left.tutor_name) or not (right.phone_keys or right.tutor_name):
        extra += " En una de las filas falta el contacto."
    return reason + extra


def _contacts_block(left: _Cluster, right: _Cluster) -> bool:
    if left.phone_keys and right.phone_keys and left.phone_keys.isdisjoint(right.phone_keys):
        return True
    left_tutor = compact_alnum(left.tutor_name)
    right_tutor = compact_alnum(right.tutor_name)
    if left_tutor and right_tutor and left_tutor != right_tutor:
        shared_phone = left.phone_keys and right.phone_keys and not left.phone_keys.isdisjoint(right.phone_keys)
        if not shared_phone:
            return True
    return False


def _name_tokens(cluster: _Cluster) -> list[str]:
    raw = cluster.rows[0].child_name if cluster.rows else ""
    return [compact_alnum(part) for part in raw.split() if compact_alnum(part)]


def _name_similarity(left: _Cluster, right: _Cluster) -> str:
    first = _name_tokens(left)
    second = _name_tokens(right)
    if len(first) < 2 or len(second) < 2:
        return ""
    if left.name_key and left.name_key == right.name_key:
        return "El nombre coincide."
    if set(first) == set(second):
        return "El nombre y el apellido están en otro orden."
    if len(first) == len(second) == 2:
        for a, b in (second, second[::-1]):
            for x, y, u, v in ((first[0], a, first[1], b), (first[1], b, first[0], a)):
                if x == y and u != v and min(len(u), len(v)) >= 4 and (u.startswith(v) or v.startswith(u)):
                    return "Coincide una parte del nombre y la otra parece abreviada."
    if len(first) == len(second):
        close, reordered, changed = _pair_tokens(first, second)
        if close and reordered and changed:
            return "El nombre está en otro orden y hay una diferencia chica de escritura."
        if close and reordered:
            return "El nombre y el apellido están en otro orden."
        if close and changed:
            return "Hay una diferencia chica de escritura."
    short, long = (first, second) if len(first) <= len(second) else (second, first)
    if _subset_close(short, long):
        return "Parte del nombre compuesto coincide y el resto es casi igual."
    return ""


def _token_close(left: str, right: str) -> bool:
    if left == right:
        return True
    if len(left) < 5 or len(right) < 5 or abs(len(left) - len(right)) > 1:
        return False
    return _distance(left, right) <= 1


def _pair_tokens(left: list[str], right: list[str]) -> tuple[bool, bool, bool]:
    used = [False] * len(right)
    reordered = False
    changed = False
    for index, token in enumerate(left):
        found = None
        for other_index, other in enumerate(right):
            if used[other_index] or not _token_close(token, other):
                continue
            found = other_index
            if token != other:
                changed = True
            if other_index != index:
                reordered = True
            break
        if found is None:
            return False, False, False
        used[found] = True
    return True, reordered, changed


def _subset_close(short: list[str], long: list[str]) -> bool:
    if len(long) - len(short) != 1:
        return False
    used = [False] * len(long)
    for token in short:
        found = False
        for index, other in enumerate(long):
            if used[index] or not _token_close(token, other):
                continue
            used[index] = True
            found = True
            break
        if not found:
            return False
    return True


def _clarity(cluster: _Cluster) -> int:
    score = 0
    if cluster.tutor_name or cluster.phone_keys:
        score += 4
    if any(row.shift in SHIFTS for row in cluster.rows):
        score += 2
    if not cluster.name_note:
        score += 1
    return score


def _shift_hint(cluster: _Cluster, by_key: dict[str, _Cluster]) -> str:
    labels = {"manana": "Mañana", "tarde": "Tarde", "jornada": "Jornada completa"}
    if any(row.shift in SHIFTS for row in cluster.rows):
        return ""
    found: list[str] = []
    for key, _reason in cluster.relations:
        other = by_key.get(key)
        if other is None:
            continue
        for row in other.rows:
            if row.shift in SHIFTS and row.shift not in found:
                found.append(row.shift)
    if len(found) == 1:
        return labels[found[0]]
    return ""


def _issue_key(cluster: _Cluster, category: str) -> str:
    if category not in {"conflicto_identidad", "duplicado", "conflicto_inscripcion"}:
        return ""
    if not cluster.name_key:
        return ""
    phones = ",".join(sorted(cluster.phone_keys))
    material = f"{category}|{cluster.name_key}|{compact_alnum(cluster.tutor_name)}|{phones}"
    return hashlib.sha256(material.encode()).hexdigest()[:32]


def _reuse_issue(session: Session, members: list[ImportRow], person: Person) -> None:
    keys = {row.issue_key for row in members if row.issue_key}
    if not keys:
        return
    own = {row.id for row in members}
    for key in keys:
        others = session.scalars(
            select(ImportRow).where(ImportRow.issue_key == key, ImportRow.decision == "enlazado")
        )
        for other in others:
            if other.id in own:
                continue
            other.person_id = person.id
            other.decision = "conservar"


def _cluster_key(name_key: str, tutor: str, phones: set[str]) -> str:
    return f"{name_key}|{compact_alnum(tutor)}|{','.join(sorted(phones))}"


def _phone_key(value: str) -> str:
    digits = "".join(ch for ch in value or "" if ch.isdigit())
    if len(digits) > 10:
        return digits[-10:]
    return digits


def _birth(raw: str):
    text = (raw or "").strip()
    if not text:
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _dni_taken(session: Session, dni: str, person_id: int | None) -> bool:
    found = session.scalar(select(Person.id).where(Person.dni == dni))
    return found is not None and found != person_id


def _linked_guardian(person: Person, tutor: str) -> Guardian | None:
    key = compact_alnum(tutor)
    for link in person.guardian_links:
        if compact_alnum(link.guardian.full_name) == key:
            return link.guardian
    return None


def _guardian_by_name_and_phone(session: Session, tutor: str, phone_1: str, phone_2: str) -> Guardian | None:
    wanted = compact_alnum(tutor)
    phones = {_phone_key(phone_1), _phone_key(phone_2)} - {""}
    if not wanted or not phones:
        return None
    statement = select(Guardian).where(Guardian.search_text.contains(wanted, autoescape=True))
    statement = statement.where(or_(*(Guardian.search_text.contains(phone, autoescape=True) for phone in phones)))
    rows = session.scalars(statement.limit(15))
    for guardian in rows:
        if compact_alnum(guardian.full_name) != wanted:
            continue
        owned = {_phone_key(guardian.phone_1 or ""), _phone_key(guardian.phone_2 or "")} - {""}
        if owned and not owned.isdisjoint(phones):
            return guardian
    return None


def _primary(person: Person) -> Guardian | None:
    primary = next((link.guardian for link in person.guardian_links if link.is_primary), None)
    if primary is not None:
        return primary
    if person.guardian_links:
        return person.guardian_links[0].guardian
    return None


def _present_name(text: str) -> str:
    shown = []
    for token in text.split():
        if shown and fold(token) in _NAME_PARTICLES:
            shown.append(token.lower())
            continue
        if token.isupper() or token.islower():
            shown.append(token[:1].upper() + token[1:].lower())
        else:
            shown.append(token)
    return " ".join(shown)


def _is_given(token: str) -> bool:
    lists = name_lists()
    return token in lists["chico"] or token in lists["chica"]


def _token_key(raw: str) -> str:
    tokens = [compact_alnum(part) for part in (raw or "").split() if compact_alnum(part)]
    return "|".join(sorted(tokens))


def _modality_allowed(row: ImportRow, modality: str) -> bool:
    if modality == "":
        return True
    proposed = json.loads(row.proposed_json or "{}")
    if proposed.get("other_span") or _other_span(proposed):
        return modality == ""
    return modality in {"mes", "temporada"}


def _other_span(proposed: dict) -> bool:
    text = fold(
        " ".join(
            str(proposed.get(key) or "")
            for key in ("observation", "shift_raw")
        )
    )
    tokens = set(text.replace("/", " ").split())
    return bool(tokens & {"quincena", "semana", "dia"})


def _offer_enrollment(source: SourceRow, plan: dict, person: Person | None, directory: _Directory) -> tuple[str, str]:
    state = plan["inscription_state"]
    if (person and plan["decision"] == "conservar" and plan["category"] == "conflicto_inscripcion"
            and _season_covers(person.id, source, directory) and not _source_other_span(source)):
        return "", "cubierta"
    if plan["category"] in {"invalido", "conflicto_identidad", "duplicado", "conflicto_inscripcion"}:
        return "", state
    if plan["decision"] in {"omitir", "pendiente"}:
        return "", state
    if person is not None and _season_covers(person.id, source, directory) and not _source_other_span(source):
        return "", "cubierta"
    if plan.get("season_mentioned") or source.temporada or _source_other_span(source):
        return "", "pendiente"
    if source.shift not in SHIFTS or not source.period_code or not source.group_code:
        return "", "pendiente"
    if person is not None and _month_conflicts(person.id, source, directory):
        return "", "conflicto"
    return "mes", "propuesta"


def _source_other_span(source: SourceRow) -> bool:
    text = fold(
        " ".join(
            (
                source.observation,
                source.shift_raw,
                source.inscription.raw,
                source.sena_1.raw,
                source.sena_2.raw,
                source.total.raw,
            )
        )
    )
    tokens = set(text.replace("/", " ").split())
    return bool(tokens & {"quincena", "semana", "dia"})


def _season_covers(person_id: int, source: SourceRow, directory: _Directory) -> bool:
    for modality, shift, group_code, _period in directory.covers.get(person_id, []):
        if modality == "temporada" and group_code == source.group_code and shift == source.shift:
            return True
    return False


def _month_conflicts(person_id: int, source: SourceRow, directory: _Directory) -> bool:
    for modality, shift, group_code, period in directory.covers.get(person_id, []):
        if modality == "temporada" and (group_code != source.group_code or shift != source.shift):
            return True
        if modality == "mes" and period == source.period_code and (group_code != source.group_code or shift != source.shift):
            return True
    return False


def _origin_material(person_id: int | None, name_key: str, period: str, group: str, field_code: str, column: str) -> str:
    if person_id:
        return f"p|{person_id}|{period}|{group}|{field_code}|{column}"
    return f"n|{name_key}|{period}|{group}|{field_code}|{column}"


def _money_same(fact: ImportFact, cell: ImportCell) -> bool:
    if fact.kind == "numero" and cell.kind == "numero":
        return fact.numeric_cents == cell.numeric_cents
    return (fact.raw_text or "").strip() == (cell.raw_text or "").strip()


def _bind_money(session: Session, cell: ImportCell, *, person_id: int | None, name_key: str, ambiguous: bool) -> None:
    if cell.kind == "vacio":
        return
    column = cell.column_letter if cell.column_letter and cell.column_letter != "?" else ""
    if not column or ambiguous or (person_id is None and not name_key):
        cell.status = "conflicto"
        return
    period_code, group_code = _place(session, cell)
    material = _origin_material(person_id, name_key, period_code, group_code, cell.field_code, column)
    key = hashlib.sha256(material.encode()).hexdigest()
    fact = session.scalar(select(ImportFact).where(ImportFact.origin_key == key))
    now = datetime.now(timezone.utc)
    if fact is None:
        fact = ImportFact(
            origin_key=key,
            person_id=person_id,
            period_code=period_code,
            group_code=group_code,
            field_code=cell.field_code,
            column_letter=column,
            raw_text=cell.raw_text or "",
            numeric_cents=cell.numeric_cents,
            kind=cell.kind,
            status="pendiente",
            payment_id=None,
            created_at=now,
            updated_at=now,
        )
        session.add(fact)
        session.flush()
    elif fact.status == "reconciliado" and fact.payment_id:
        cell.status = "reconciliado" if _money_same(fact, cell) else "cambio"
        cell.payment_id = fact.payment_id
    elif fact.status in {"acordado", "anotacion"}:
        cell.status = fact.status if _money_same(fact, cell) else "cambio"
    elif fact.status == "conflicto":
        cell.status = "conflicto"
        cell.payment_id = fact.payment_id
    elif not _money_same(fact, cell):
        cell.status = "cambio"
    cell.origin_key = key
    cell.fact_id = fact.id
    if person_id and fact.person_id is None:
        fact.person_id = person_id


def _promote_money(session: Session, cell: ImportCell, person_id: int, name_key: str, ambiguous: bool) -> None:
    if cell.kind == "vacio":
        return
    if cell.fact_id is None:
        if not ambiguous and not cell.payment_id and not cell.origin_key:
            cell.status = "pendiente"
        _bind_money(session, cell, person_id=person_id, name_key=name_key, ambiguous=ambiguous)
        return
    fact = session.get(ImportFact, cell.fact_id)
    if fact is None:
        return
    column = fact.column_letter
    material = _origin_material(person_id, name_key, fact.period_code, fact.group_code, fact.field_code, column)
    durable = hashlib.sha256(material.encode()).hexdigest()
    if fact.person_id and fact.person_id != person_id:
        # A provisional origin cannot change ownership upon manual identification.
        cell.fact_id = None
        cell.origin_key = ""
        cell.payment_id = None
        cell.status = "pendiente"
        _bind_money(session, cell, person_id=person_id, name_key=name_key, ambiguous=ambiguous)
        return
    if fact.origin_key == durable:
        fact.person_id = person_id
        cell.origin_key = durable
        return
    other = session.scalar(select(ImportFact).where(ImportFact.origin_key == durable))
    if other is None:
        fact.origin_key = durable
        fact.person_id = person_id
        cell.origin_key = durable
        return
    if not _money_same(other, cell):
        cell.status = "cambio"
    elif other.status in {"acordado", "anotacion", "conflicto"}:
        cell.status = other.status
    if other.payment_id:
        cell.status = "reconciliado" if _money_same(other, cell) else "cambio"
        cell.payment_id = other.payment_id
    cell.fact_id = other.id
    cell.origin_key = other.origin_key


def _place(session: Session, cell: ImportCell) -> tuple[str, str]:
    row = session.get(ImportRow, cell.row_id)
    if row is None:
        return "", ""
    return row.period_code or "", row.group_code or ""


def _mark_registered(session: Session, fact: ImportFact, payment_id: int | None) -> None:
    if payment_id is None:
        return
    fact.payment_id = payment_id
    fact.status = "reconciliado"
    fact.updated_at = datetime.now(timezone.utc)
    for cell in session.scalars(select(ImportCell).where(ImportCell.fact_id == fact.id)):
        cell.payment_id = payment_id
        if cell.status != "cambio":
            cell.status = "reconciliado"
