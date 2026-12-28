"""Listado administrativo en Excel. No es el formato que lee el importador."""

from __future__ import annotations

from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import and_, func, select
from sqlalchemy import case
from sqlalchemy.orm import Session

from akua.models import AgeGroup, Enrollment, Guardian, HealthForm, Payment, Period, Person, PersonGuardian, Season
from akua.services.labels import MEDICAL_LABELS, MODALITY_LABELS, SHIFT_LABELS, STATUS_LABELS
from akua.services.payments import payment_status
from akua.services.roster import current_filters

_HEADERS = (
    "Legajo",
    "Apellido",
    "Nombre",
    "DNI",
    "Estado del legajo",
    "Grupo",
    "Período",
    "Turno",
    "Modalidad",
    "Estado de pago",
    "Importe acordado",
    "Importe abonado",
    "Saldo pendiente",
    "Ficha firmada",
    "Tutor",
    "Teléfono",
    "Teléfono alternativo",
    "Correo",
)
_WIDTHS = (12, 22, 22, 16, 18, 14, 18, 18, 20, 24, 18, 18, 18, 22, 28, 18, 20, 28)
_FILL = PatternFill("solid", fgColor="064A83")
_FONT = Font(color="FFFFFF", bold=True, name="Calibri")
_TEXT = {"DNI", "Teléfono", "Teléfono alternativo", "Correo"}
_MONEY = {"Importe acordado", "Importe abonado", "Saldo pendiente"}


def build_workbook(session: Session, args) -> bytes:
    filters = current_filters(session, args)
    book = Workbook()
    sheet = book.active
    sheet.title = "Listado"
    sheet.append(list(_HEADERS))
    for cell in sheet[1]:
        cell.fill = _FILL
        cell.font = _FONT
        cell.alignment = Alignment(vertical="center")
    for line in _lines(session, filters):
        sheet.append(line)
        row = sheet.max_row
        for index, header in enumerate(_HEADERS, start=1):
            cell = sheet.cell(row, index)
            if header in _TEXT:
                cell.number_format = "@"
                cell.value = _plain(cell.value)
            elif header in _MONEY and cell.value not in (None, ""):
                cell.number_format = '#,##0.00'
            elif isinstance(cell.value, str):
                cell.value = _plain(cell.value)
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(_HEADERS))}{sheet.max_row}"
    sheet.freeze_panes = "A2"
    for index, width in enumerate(_WIDTHS, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.row_dimensions[1].height = 22
    note = book.create_sheet("Aclaracion")
    note["A1"] = (
        "Este archivo es un listado de AKUA Gestión de Colonia. "
        "No es el Excel de inscripciones del club y no está preparado para volver a importarse."
    )
    note["A2"] = "Un importe vacío no es cero: falta el dato o sigue pendiente de revisión."
    note["A3"] = "La ficha indica solo si el documento firmado fue recibido. No incluye datos clínicos."
    note.column_dimensions["A"].width = 110
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _plain(value) -> str | None:
    if value is None:
        return None
    text = str(value)
    if text[:1] in {"=", "+", "-", "@", "\t", "\r"}:
        return "'" + text
    return text


def _money(cents) -> Decimal | None:
    if cents is None:
        return None
    return (Decimal(int(cents)) / Decimal(100)).quantize(Decimal("0.01"))


def _lines(session: Session, filters) -> list[list]:
    season_id = session.scalar(select(Season.id).where(Season.is_current.is_(True)))
    confirmed = Payment.status == "confirmado"
    paid = (
        select(
            Payment.enrollment_id.label("enrollment_id"),
            func.coalesce(func.sum(case((confirmed, Payment.amount_cents), else_=0)), 0).label("paid"),
            func.coalesce(func.sum(case((and_(confirmed, Payment.concept == "sena"), 1), else_=0)), 0).label("sena_n"),
            func.coalesce(func.sum(case((and_(confirmed, Payment.concept != "sena"), 1), else_=0)), 0).label("other_n"),
        )
        .group_by(Payment.enrollment_id)
        .subquery()
    )
    primary = (
        select(
            PersonGuardian.person_id.label("person_id"),
            Guardian.full_name.label("tutor"),
            Guardian.phone_1.label("phone_1"),
            Guardian.phone_2.label("phone_2"),
            Guardian.email.label("email"),
        )
        .join(Guardian, Guardian.id == PersonGuardian.guardian_id)
        .where(PersonGuardian.is_primary.is_(True))
        .subquery()
    )
    statement = (
        select(
            Person.id,
            Person.last_name,
            Person.first_name,
            Person.dni,
            Person.record_status,
            AgeGroup.label,
            Period.code,
            Enrollment.shift,
            Enrollment.modality,
            Enrollment.agreed_total_cents,
            func.coalesce(paid.c.paid, 0),
            func.coalesce(paid.c.sena_n, 0),
            func.coalesce(paid.c.other_n, 0),
            HealthForm.delivery_status,
            HealthForm.content_state,
            primary.c.tutor,
            primary.c.phone_1,
            primary.c.phone_2,
            primary.c.email, Enrollment.id,
        )
        .join(Enrollment, Enrollment.person_id == Person.id)
        .join(AgeGroup, AgeGroup.id == Enrollment.group_id)
        .outerjoin(Period, Period.id == Enrollment.period_id)
        .outerjoin(paid, paid.c.enrollment_id == Enrollment.id)
        .outerjoin(primary, primary.c.person_id == Person.id)
        .outerjoin(
            HealthForm,
            and_(HealthForm.person_id == Person.id, HealthForm.season_id == season_id),
        )
        .where(Enrollment.status == "activa")
        .order_by(Person.sort_name, Person.id, Enrollment.id)
    )
    if filters.situacion == "baja":
        statement = statement.where(Person.record_status == "baja")
    elif filters.situacion != "incompleto":
        statement = statement.where(Person.record_status == "activo")
    if filters.situacion == "incompleto":
        statement = statement.where(Person.dni.is_(None) | (Person.dni == ""))
    if filters.grupo:
        statement = statement.where(AgeGroup.code == filters.grupo)
    if filters.turno:
        statement = statement.where(Enrollment.shift == filters.turno)
    if filters.periodo:
            statement = statement.where(
            (Period.code == filters.periodo)
            | and_(Enrollment.modality == "temporada", Enrollment.period_id.is_(None))
        )
    if filters.q or filters.buscar in {"tutores", "todos"}:
        from akua.services.roster import _where_query

        statement = _where_query(statement, filters.q, filters.buscar)
    lines: list[list] = []
    from akua.services.historical import code as historical_code, states, events
    from akua.services.interpretation import uncertain_accounts
    administrative = states(events(session))
    uncertain = uncertain_accounts(session)
    seen: set[int] = set()
    for row in session.execute(statement):
        seen.add(int(row[0]))
        status = payment_status(
            agreed_cents=row[9],
            paid_cents=int(row[10] or 0),
            sena_count=int(row[11] or 0),
            other_count=int(row[12] or 0),
        )
        status = historical_code(administrative.get(row[-1]), status, row[-1] in uncertain,
                                 only_deposit=row[9] is None and row[11] and not row[12])
        if filters.estado and status != filters.estado:
            continue
        if filters.ficha and not _ficha(row[13], row[14], filters.ficha):
            continue
        agreed = row[9]
        paid_cents = int(row[10] or 0) if agreed is not None or row[10] else None
        balance = None if agreed is None else int(agreed) - int(row[10] or 0)
        if row[-1] in administrative or row[-1] in uncertain:
            paid_cents = int(row[10]) if row[10] else None
            if status=="pagado_historico" or status=="pagado":
                balance = 0
            elif status=="senado_historico" or row[-1] in uncertain:
                balance = None
        medical = row[13] or "sin_informar"
        lines.append(
            [
                int(row[0]),
                row[1],
                row[2],
                row[3] or "",
                "De baja" if row[4] == "baja" else "Activo",
                row[5],
                _period(row[6], row[8]),
                SHIFT_LABELS.get(row[7], "Pendiente de revisión"),
                MODALITY_LABELS.get(row[8], row[8]),
                STATUS_LABELS.get(status, status),
                _money(agreed),
                _money(paid_cents),
                _money(balance),
                MEDICAL_LABELS.get(medical, "Sin informar"),
                row[15] or "",
                row[16] or "",
                row[17] or "",
                row[18] or "",
            ]
        )
    if not any((filters.grupo, filters.periodo, filters.turno, filters.estado)):
        lines.extend(_without(session, filters, season_id, seen))
    return lines


def _without(session: Session, filters, season_id: int | None, seen: set[int]) -> list[list]:
    from akua.services.roster import _where_query

    wanted = "baja" if filters.situacion == "baja" else "activo"
    statement = (
        select(
            Person.id,
            Person.last_name,
            Person.first_name,
            Person.dni,
            Person.record_status,
            HealthForm.delivery_status,
            HealthForm.content_state,
            Guardian.full_name,
            Guardian.phone_1,
            Guardian.phone_2,
            Guardian.email,
        )
        .outerjoin(
            HealthForm,
            and_(HealthForm.person_id == Person.id, HealthForm.season_id == season_id),
        )
        .outerjoin(
            PersonGuardian,
            and_(PersonGuardian.person_id == Person.id, PersonGuardian.is_primary.is_(True)),
        )
        .outerjoin(Guardian, Guardian.id == PersonGuardian.guardian_id)
        .where(Person.record_status == wanted)
        .order_by(Person.sort_name, Person.id)
    )
    if filters.situacion == "incompleto":
        statement = statement.where(Person.dni.is_(None) | (Person.dni == ""))
    if filters.q:
        statement = _where_query(statement, filters.q, filters.buscar)
    lines = []
    for row in session.execute(statement):
        if int(row[0]) in seen:
            continue
        if filters.ficha and not _ficha(row[5], row[6], filters.ficha):
            continue
        if wanted == "activo" and session.scalar(
            select(Enrollment.id).where(Enrollment.person_id == row[0], Enrollment.status == "activa")
        ):
            continue
        medical = row[5] or "sin_informar"
        lines.append(
            [
                int(row[0]),
                row[1],
                row[2],
                row[3] or "",
                "De baja" if row[4] == "baja" else "Activo",
                "",
                "",
                "",
                "",
                "Sin inscripción" if wanted == "activo" else "De baja",
                None,
                None,
                None,
                MEDICAL_LABELS.get(medical, "Sin informar"),
                row[7] or "",
                row[8] or "",
                row[9] or "",
                row[10] or "",
            ]
        )
    return lines


def _period(code: str | None, modality: str) -> str:
    if modality == "temporada" or not code:
        return "Temporada completa" if modality == "temporada" else ""
    names = {"2026-12": "Diciembre 2026", "2027-01": "Enero 2027", "2027-02": "Febrero 2027"}
    return names.get(code, code)


def _ficha(delivery: str | None, content: str | None, wanted: str) -> bool:
    from akua.services.roster import _ficha_ok

    return _ficha_ok(delivery, content, wanted)
