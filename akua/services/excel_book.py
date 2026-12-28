"""Lectura del Excel de inscripciones de AKUA. No ejecuta macros ni fórmulas."""

from __future__ import annotations

import hashlib
from decimal import Decimal
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime

from openpyxl import load_workbook

from akua.services.cleaning import parse_money
from akua.text_norm import fold

MAX_FILE_BYTES = 12 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 48 * 1024 * 1024
MAX_ZIP_PARTS = 200
MAX_SHEETS = 30
MAX_ROWS = 8_000
MAX_COLS = 16
MAX_TEXT = 300

_GROUP_MARKS = (
    ("10-11-12", "g1012"),
    ("10 11 12", "g1012"),
    ("8-9", "g89"),
    ("6-7", "g67"),
    ("4-5", "g45"),
)
_PERIOD_MARKS = (
    ("dici", "2026-12"),
    ("dic", "2026-12"),
    ("ener", "2027-01"),
    ("ene", "2027-01"),
    ("febr", "2027-02"),
    ("feb", "2027-02"),
)


@dataclass
class CellFact:
    column: str
    raw: str
    kind: str
    cents: int | None = None


@dataclass
class SheetInfo:
    name: str
    group_code: str = ""
    period_code: str = ""
    role: str = "ignorada"
    reason: str = ""
    header_row: int = 0
    data_rows: int = 0
    truncated: bool = False


@dataclass
class SourceRow:
    sheet: str
    excel_row: int
    group_code: str
    period_code: str
    child_name: str
    tutor_name: str
    phone_1: str
    phone_2: str
    shift_raw: str
    shift: str
    observation: str
    inscription: CellFact
    inscription_date: str
    sena_1: CellFact
    sena_2: CellFact
    total: CellFact
    health_raw: str
    dni: str
    birth_raw: str
    temporada: bool
    incomplete: bool
    warnings: list[str] = field(default_factory=list)
    deposit_header: bool = False


@dataclass
class WorkbookReport:
    filename: str
    fingerprint: str
    byte_size: int
    sheets: list[SheetInfo]
    rows: list[SourceRow]
    errors: list[str]
    empty_money_cells: int = 0
    ignored_blank_rows: int = 0
    incompatible: bool = False


def package_error(data: bytes) -> str | None:
    if len(data) > MAX_FILE_BYTES:
        return "El archivo supera el tamaño permitido de 12 MB."
    if len(data) < 4 or not data.startswith(b"PK"):
        return "El archivo no es un Excel .xlsx válido."
    try:
        package = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return "El archivo está dañado y no se puede leer."
    try:
        parts = package.infolist()
        if len(parts) > MAX_ZIP_PARTS:
            return "El archivo tiene demasiadas partes internas."
        expanded = 0
        for part in parts:
            if part.file_size < 0 or part.file_size > MAX_UNCOMPRESSED_BYTES:
                return "Una parte del archivo es demasiado grande."
            expanded += part.file_size
            if expanded > MAX_UNCOMPRESSED_BYTES:
                return "El archivo se expande demasiado y no se va a leer."
        names = package.namelist()
    finally:
        package.close()
    if not any(name.startswith("xl/") for name in names):
        return "El archivo no tiene la estructura de un Excel."
    return None


def read_workbook(data: bytes, filename: str) -> WorkbookReport:
    fingerprint = hashlib.sha256(data).hexdigest()
    report = WorkbookReport(
        filename=_filename(filename),
        fingerprint=fingerprint,
        byte_size=len(data),
        sheets=[],
        rows=[],
        errors=[],
    )
    problem = package_error(data)
    if problem:
        report.errors.append(problem)
        report.incompatible = True
        return report
    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=False, keep_links=False)
    except Exception:
        report.errors.append("El archivo está dañado y no se puede leer.")
        report.incompatible = True
        return report
    try:
        if len(book.worksheets) > MAX_SHEETS:
            report.errors.append("El archivo tiene demasiadas hojas.")
            report.incompatible = True
            return report
        for sheet in book.worksheets:
            info, rows, blanks, empty_money = _read_sheet(sheet)
            report.sheets.append(info)
            report.rows.extend(rows)
            report.ignored_blank_rows += blanks
            report.empty_money_cells += empty_money
            if info.truncated:
                report.errors.append(
                    f"La hoja {info.name} tiene filas con datos después del máximo admitido. No se importa una parte del archivo."
                )
                report.incompatible = True
    finally:
        book.close()
    recognized = [item for item in report.sheets if item.role == "inscripciones"]
    if not recognized:
        report.errors.append("No reconocimos hojas de inscripciones de AKUA.")
        report.incompatible = True
    for item in report.sheets:
        if item.role == "desconocida":
            report.errors.append(f"Revisá la hoja «{item.name}». {item.reason} Queda fuera de esta carga.")
    if len(report.rows) > MAX_ROWS * 12:
        report.errors.append("El archivo tiene demasiadas filas para esta importación.")
        report.incompatible = True
    return report


def _filename(name: str) -> str:
    cleaned = (name or "inscripciones.xlsx").replace("\\", "/").split("/")[-1].strip()
    return (cleaned or "inscripciones.xlsx")[:180]


def _read_sheet(sheet) -> tuple[SheetInfo, list[SourceRow], int, int]:
    declared = int(sheet.max_row or 1)
    scan = min(declared, MAX_ROWS + 500)
    stored: list[tuple[int, list]] = []
    title = ""
    any_value = False
    truncated = False
    for index, values in enumerate(
        sheet.iter_rows(min_row=1, max_row=scan, max_col=MAX_COLS, values_only=False),
        start=1,
    ):
        row = list(values)
        if index > MAX_ROWS:
            if any(_text(cell) for cell in row):
                truncated = True
                break
            continue
        stored.append((index, row))
        if index == 1:
            title = " ".join(_text(cell) for cell in row if _text(cell))
        if not any_value and any(_text(cell) for cell in row):
            any_value = True
    group, period = _sheet_identity(sheet.title, title)
    folded = fold(sheet.title)
    if not group or not period:
        info = SheetInfo(name=sheet.title)
        _, hints = _headers(stored[:12])
        possible = ("chico" in hints or len(hints) >= 2 or "inscrip" in folded
                    or any(mark in folded for mark, _ in _GROUP_MARKS + _PERIOD_MARKS))
        if not any_value:
            info.reason = "Hoja vacía."
        elif possible:
            info.role = "desconocida"
            info.reason = "Puede contener inscripciones. Revisá el grupo, el mes y los encabezados."
        else:
            info.reason = "Sin encabezados de inscripciones."
        return info, [], 0, 0
    header_at, columns = _headers(stored[:6])
    info = SheetInfo(
        name=sheet.title,
        group_code=group,
        period_code=period,
        role="inscripciones",
        header_row=header_at,
    )
    if "chico" not in columns:
        info.role = "desconocida"
        info.reason = "La hoja no tiene la columna de nombre y apellido."
        return info, [], 0, 0
    # Solo la estructura de altas de AKUA. No extrapolar a otra columna financiera.
    header = stored[header_at - 1][1]
    deposit_header = (
        {"chico", "turno", "tutor", "tel1", "inscripcion"} <= columns.keys()
        and sum(_header_kind(_text(cell)) == "inscripcion" for cell in header) == 1
    )
    rows: list[SourceRow] = []
    blanks = 0
    empty_money = 0
    for excel_row, values in stored:
        if excel_row <= header_at:
            continue
        if _is_header(values):
            continue
        parsed, blank, money_gaps = _parse_row(sheet.title, excel_row, group, period, columns, values)
        empty_money += money_gaps
        if blank:
            blanks += 1
            continue
        parsed.deposit_header = deposit_header
        rows.append(parsed)
    info.data_rows = len(rows)
    info.truncated = truncated
    if not rows:
        info.reason = "Hoja de inscripciones sin chicos cargados."
    return info, rows, blanks, empty_money


def _headers(preview: list[tuple[int, list]]) -> tuple[int, dict[str, int]]:
    best_row = 1
    best_score = -1
    best: dict[str, int] = {}
    for excel_row, values in preview:
        found: dict[str, int] = {}
        score = 0
        sena_seen = 0
        for index, cell in enumerate(values):
            kind = _header_kind(_text(cell))
            if not kind:
                continue
            score += 1
            if kind == "sena":
                sena_seen += 1
                key = "sena_1" if sena_seen == 1 else "sena_2" if sena_seen == 2 else ""
                if key and key not in found:
                    found[key] = index
                continue
            if kind == "nombre":
                kind = "tutor" if "chico" in found else "chico"
            if kind not in found:
                found[kind] = index
        if score > best_score:
            best_score = score
            best_row = excel_row
            best = found
    if best_score < 2:
        return 0, {}
    return best_row, best


def _header_kind(value: str) -> str:
    key = " ".join(fold(value).replace("º", " ").replace("°", " ").split())
    key = "".join(ch if ch.isalnum() or ch == " " else " " for ch in key)
    key = " ".join(key.split())
    if key in {"n", "no", "nro", "numero"}:
        return "numero"
    if "nombre" in key and "apellido" in key:
        return "chico"
    if "madre" in key or "padre" in key:
        return "tutor"
    if key == "nombre":
        return "nombre"
    if key.startswith("telefono 1") or key in {"telefono", "tel 1", "celular"}:
        return "tel1"
    if key.startswith("telefono 2") or key in {"tel 2"}:
        return "tel2"
    if key.startswith("observ"):
        return "obs"
    if key in {"inscripcion", "inscri", "inscrip", "inscripc"}:
        return "inscripcion"
    if "fecha" in key and "inscrip" in key:
        return "fecha"
    if "sena" in key:
        return "sena"
    if key == "total":
        return "total"
    if "ficha" in key:
        return "ficha"
    if key.startswith("turno"):
        return "turno"
    if key in {"dni", "documento"}:
        return "dni"
    if "nacimiento" in key:
        return "nacimiento"
    return ""


def _is_header(values) -> bool:
    hits = 0
    for cell in values:
        if _header_kind(_text(cell)) in {"chico", "tel1", "tutor", "turno"}:
            hits += 1
    return hits >= 2


def _parse_row(sheet, excel_row, group, period, columns, values) -> tuple[SourceRow, bool, int]:
    def take(name: str) -> str:
        index = columns.get(name)
        if index is None or index >= len(values):
            return ""
        return _plain(values[index])

    child = take("chico")
    tutor = take("tutor")
    phone_1 = take("tel1")
    phone_2 = take("tel2")
    shift_raw = take("turno")
    observation = take("obs")
    health = take("ficha")
    dni = "".join(ch for ch in take("dni") if ch.isdigit())
    birth = take("nacimiento")
    inscription = _money(values, columns.get("inscripcion"))
    sena_1 = _money(values, columns.get("sena_1"))
    sena_2 = _money(values, columns.get("sena_2"))
    total = _money(values, columns.get("total"))
    inscription_date = take("fecha")
    gaps = sum(item.kind == "vacio" for item in (inscription, sena_1, sena_2, total) if item.column)
    filled = any(
        (
            child,
            tutor,
            phone_1,
            phone_2,
            shift_raw,
            observation,
            health,
            inscription.raw,
            sena_1.raw,
            sena_2.raw,
            total.raw,
            inscription_date,
        )
    )
    if not filled:
        return _empty_row(sheet, excel_row, group, period), True, gaps
    warnings: list[str] = []
    if not child:
        warnings.append("La fila no tiene nombre y tiene otros datos.")
    if inscription.kind == "formula" or sena_1.kind == "formula" or sena_2.kind == "formula" or total.kind == "formula":
        warnings.append("Hay una fórmula. No se toma el resultado como un dato confirmado.")
    notes = fold(" ".join((observation, inscription.raw, sena_1.raw, sena_2.raw, total.raw, health)))
    temporada = bool(re.search(r"\btemp[.\s-]*(?:orada|orda|oradaa|oroda|rada|oraada)\b|\btemp\.", notes))
    return (
        SourceRow(
            sheet=sheet,
            excel_row=excel_row,
            group_code=group,
            period_code=period,
            child_name=child,
            tutor_name=tutor,
            phone_1=phone_1,
            phone_2=phone_2,
            shift_raw=shift_raw,
            shift=parse_shift(shift_raw),
            observation=observation,
            inscription=inscription,
            inscription_date=inscription_date,
            sena_1=sena_1,
            sena_2=sena_2,
            total=total,
            health_raw=health,
            dni=dni if len(dni) in {7, 8} else "",
            birth_raw=birth,
            temporada=temporada,
            incomplete=not child,
            warnings=warnings,
        ),
        False,
        gaps,
    )


def _empty_row(sheet, excel_row, group, period) -> SourceRow:
    blank = CellFact("", "", "vacio")
    return SourceRow(
        sheet,
        excel_row,
        group,
        period,
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        blank,
        "",
        blank,
        blank,
        blank,
        "",
        "",
        "",
        False,
        False,
    )


def _money(values, index: int | None) -> CellFact:
    if index is None or index >= len(values):
        return CellFact("", "", "ausente")
    cell = values[index]
    column = _column_letter(index + 1)
    if getattr(cell, "data_type", "") == "f" or (isinstance(cell.value, str) and cell.value.startswith("=")):
        return CellFact(column, _clip(str(cell.value)), "formula")
    value = cell.value
    if value is None or (isinstance(value, str) and not value.strip()):
        return CellFact(column, "", "vacio")
    if isinstance(value, datetime):
        return CellFact(column, value.date().strftime("%d/%m/%Y"), "texto")
    if isinstance(value, date):
        return CellFact(column, value.strftime("%d/%m/%Y"), "texto")
    if isinstance(value, bool):
        return CellFact(column, "si" if value else "no", "texto")
    if isinstance(value, (int, float)):
        if value < 0 or value != value or value in {float("inf"), float("-inf")}:
            return CellFact(column, _clip(str(value)), "texto")
        number = Decimal(str(value))
        raw = format(number, "f")
        scaled = number * 100
        if scaled != scaled.to_integral_value() or scaled > 2**63 - 1:
            return CellFact(column, _clip(raw), "texto")
        cents = int(scaled)
        return CellFact(column, raw, "numero", cents)
    text = _clip(str(value).strip())
    if any(ch.isalpha() for ch in fold(text)):
        return CellFact(column, text, "texto")
    try:
        cents = parse_money(text, allow_zero=True)
    except ValueError:
        cents = None
    if cents is None or cents > 2**63 - 1:
        return CellFact(column, text, "texto")
    return CellFact(column, text, "numero", cents)


def parse_shift(raw: str) -> str:
    key = "".join(ch for ch in fold(raw) if ch.isalnum())
    if key in {"m", "manana"}:
        return "manana"
    if key in {"t", "tarde"}:
        return "tarde"
    if key in {"jc", "jornada", "jornadacompleta", "completa", "c"}:
        return "jornada"
    if not key:
        return ""
    return "desconocido"


def _sheet_identity(name: str, title: str) -> tuple[str, str]:
    blob = f"{fold(name)} {fold(title)}"
    if "sueldo" in blob:
        return "", ""
    group = ""
    for mark, code in _GROUP_MARKS:
        if mark in blob:
            group = code
            break
    period = ""
    for mark, code in _PERIOD_MARKS:
        if mark in blob:
            period = code
            break
    if group and period:
        return group, period
    return "", ""


def _compact_sheet(value: str) -> str:
    return "".join(ch for ch in value if ch.isalnum())


def _text(cell) -> str:
    if cell is None or cell.value is None:
        return ""
    return str(cell.value).strip()


def _plain(cell) -> str:
    if cell is None or cell.value is None:
        return ""
    value = cell.value
    if isinstance(value, bool):
        return "si" if value else "no"
    if isinstance(value, datetime):
        return value.date().strftime("%d/%m/%Y")
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    if isinstance(value, float) and float(value).is_integer():
        return str(int(value))
    if isinstance(value, int):
        return str(value)
    return _clip(str(value).strip())


def _clip(value: str) -> str:
    return value[:MAX_TEXT]


def _column_letter(index: int) -> str:
    letters = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters
