"""Ficha médica en PDF. Se arma en la PC, sin internet."""

from __future__ import annotations

from datetime import date
from io import BytesIO
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from akua.services.format import format_date, format_dni
from akua.services.health import (
    CONDITIONS,
    COVERAGE_LABELS,
    DECLARATION,
    RH_LABELS,
    answer_label,
)
from akua.services.labels import RELATIONSHIP_LABELS
from akua.services.labels import SOURCE_LABELS

_BRAND = (6 / 255, 74 / 255, 131 / 255)
_INK = (12 / 255, 35 / 255, 64 / 255)
_MUTED = (62 / 255, 88 / 255, 112 / 255)
_BAD = (155 / 255, 44 / 255, 44 / 255)
_SHIELD = Path(__file__).resolve().parents[1] / "static" / "marca-akua.png"


def build_health_pdf(person, guardians, form, season, *, blank: bool, demo: bool) -> bytes:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4, pageCompression=0)
    title = "Ficha médica en blanco" if blank else "Ficha médica"
    pdf.setTitle(title)
    identity = None if blank or person is None else _identity(person, season)
    page = _Sheet(pdf, demo=demo, identity=identity)
    page.masthead(title, season.name if season is not None else "")
    if blank:
        _blank_body(page)
    else:
        _filled_body(page, person, guardians, form)
    page.declaration()
    page.finish()
    pdf.save()
    return buffer.getvalue()


def _identity(person, season) -> dict:
    return {
        "name": f"{person.last_name}, {person.first_name}",
        "dni": format_dni(person.dni) if person.dni else "",
        "legajo": str(person.id),
        "season": season.name if season is not None else "",
    }


def _blank_body(page: _Sheet) -> None:
    page.section("Datos personales")
    for label in ("Apellido y nombre", "DNI", "Fecha de nacimiento", "Edad", "Domicilio"):
        page.line_field(label)
    page.section("Datos familiares")
    for title in ("Responsable 1", "Responsable 2 (opcional)"):
        page.ensure(8 * 15)
        page.paragraph(title)
        for label in (
            "Nombre y apellido",
            "Parentesco",
            "DNI",
            "Teléfono",
            "Teléfono alternativo",
            "Correo",
            "Ocupación u oficio",
        ):
            page.line_field(label)
    page.section("Cobertura médica")
    page.paragraph("Obra social, seguro o prepaga. Si no posee, indicarlo.")
    page.line_field("Nombre")
    page.line_field("Número de afiliado")
    page.line_field("Teléfono")
    page.line_field("Dirección")
    page.section("Enfermedades que padece o padeció")
    page.paragraph("Marcar Sí o No. Si no hay dato, dejar en blanco. Un espacio vacío no significa que no la tuvo.")
    page.choice_columns([label for _code, label in CONDITIONS])
    page.line_field("Otras observaciones")
    page.section("Antecedentes de interés")
    for label in ("Operaciones", "Traumatismos", "Fracturas", "Antecedentes relevantes", "Observaciones"):
        page.line_field(label, 22)
    page.section("Alergias y tratamientos")
    page.choice_line("Presenta alergias")
    page.line_field("A qué", 22)
    page.line_field("Cómo las evita", 22)
    page.choice_line("Problemas de coagulación")
    page.choice_line("Toma medicación")
    page.line_field("Cuál", 22)
    page.choice_line("Tratamiento médico actual")
    page.line_field("Detalle", 22)
    page.section("Grupo sanguíneo y vacunas")
    page.line_field("Grupo")
    page.line_field("Factor Rh")
    page.choice_line("Vacunas completas")
    page.line_field("Vacunas faltantes")
    page.line_field("Observaciones")


def _filled_body(page: _Sheet, person, guardians, form) -> None:
    page.section("Datos personales")
    page.pair("Apellido y nombre", f"{person.last_name}, {person.first_name}")
    page.pair("DNI", format_dni(person.dni) or "Sin informar")
    page.pair("Fecha de nacimiento", format_date(person.birth_date) or "Sin informar")
    page.pair("Edad", _age(person) or "Sin informar")
    page.pair("Domicilio", person.address or "Sin informar")
    page.section("Datos familiares")
    if not guardians:
        page.paragraph("Sin tutores cargados.")
    for link in guardians:
        _guardian_block(page, link, form)
    page.section("Cobertura médica")
    if form is None:
        page.paragraph("Sin informar")
    else:
        page.pair("Cobertura", COVERAGE_LABELS.get(form.coverage_status, "Sin informar"))
        if form.coverage_status == "informada":
            page.pair("Nombre", form.coverage_name or "Sin informar")
            page.pair("Número de afiliado", form.coverage_number or "Sin informar")
            page.pair("Teléfono", form.coverage_phone or "Sin informar")
            page.pair("Dirección", form.coverage_address or "Sin informar")
    page.section("Enfermedades que padece o padeció")
    conditions = _conditions(form)
    page.answer_columns(
        [(label, answer_label(conditions.get(code, "sin_informar"))) for code, label in CONDITIONS]
    )
    notes = "" if form is None else (form.conditions_notes or "")
    if notes:
        page.pair("Observaciones", notes)
    page.section("Antecedentes de interés")
    page.pair("Operaciones", _text(form, "surgeries"))
    page.pair("Traumatismos", _text(form, "traumas"))
    page.pair("Fracturas", _text(form, "fractures"))
    page.pair("Antecedentes relevantes", _text(form, "relevant_history"))
    page.pair("Observaciones", _text(form, "history_notes"))
    page.section("Alergias y tratamientos")
    page.pair("Presenta alergias", answer_label(_code(form, "allergies")))
    if form is not None and form.allergies == "si":
        page.pair("A qué", form.allergy_detail or "Sin informar")
        page.pair("Cómo las evita", form.allergy_avoidance or "Sin informar")
    page.pair("Problemas de coagulación", answer_label(_code(form, "coagulation")))
    page.pair("Toma medicación", answer_label(_code(form, "medication")))
    if form is not None and form.medication == "si":
        page.pair("Cuál", form.medication_detail or "Sin informar")
    page.pair("Tratamiento médico actual", answer_label(_code(form, "treatment")))
    if form is not None and form.treatment == "si":
        page.pair("Detalle", form.treatment_detail or "Sin informar")
    page.section("Grupo sanguíneo y vacunas")
    group = "" if form is None else (form.blood_group or "")
    rh = "" if form is None else (form.blood_rh or "")
    page.pair("Grupo", group or "Sin informar")
    page.pair("Factor Rh", RH_LABELS.get(rh, "Sin informar"))
    page.pair("Vacunas completas", answer_label(_code(form, "vaccines")))
    if form is not None and form.vaccines == "no":
        page.pair("Vacunas faltantes", form.missing_vaccines or "Sin informar")
    extra = "" if form is None else (form.vaccine_notes or "")
    if extra:
        page.pair("Observaciones", extra)
    signer = _signer_line(guardians, form)
    page.section("Documento")
    if form is None:
        page.pair("Documento firmado", "Sin informar")
    else:
        from akua.services.labels import MEDICAL_LABELS

        page.pair("Documento firmado", MEDICAL_LABELS.get(form.delivery_status, "Sin informar"))
        received = form.recorded_on if form.delivery_status == "recibida" else None
        page.pair("Fecha de recepción", format_date(received) or "Sin informar")
        page.pair("Procedencia", SOURCE_LABELS.get(form.source, form.source))
    page.pair("Adulto que firma", signer)


def _guardian_block(page: _Sheet, link, form) -> None:
    adult = link.guardian
    kinship = RELATIONSHIP_LABELS.get(link.kinship, link.kinship)
    marks = []
    if link.is_primary:
        marks.append("Contacto principal")
    if form is not None and form.signer_guardian_id == link.guardian_id:
        marks.append("Adulto que firma")
    title = kinship if not marks else f"{kinship} · {' · '.join(marks)}"
    page.ensure(7 * 14)
    page.paragraph(title)
    page.pair("Nombre", adult.full_name or "Sin informar")
    page.pair("Parentesco", kinship)
    page.pair("DNI", format_dni(adult.dni) if adult.dni else "Sin informar")
    page.pair("Teléfono", adult.phone_1 or "Sin informar")
    page.pair("Teléfono alternativo", adult.phone_2 or "Sin informar")
    page.pair("Correo", adult.email or "Sin informar")
    page.pair("Ocupación u oficio", adult.occupation or "Sin informar")


def _conditions(form) -> dict:
    if form is None:
        return {}
    import json

    try:
        parsed = json.loads(form.conditions_json or "{}")
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _text(form, name: str) -> str:
    if form is None:
        return "Sin informar"
    value = (getattr(form, name, "") or "").strip()
    return value or "Sin informar"


def _code(form, name: str) -> str:
    if form is None:
        return "sin_informar"
    return getattr(form, name, "sin_informar") or "sin_informar"


def _age(person) -> str:
    from akua.services.format import age_label

    return age_label(person.birth_date) or ""


def _signer_line(guardians, form) -> str:
    if form is None or form.signer_guardian_id is None:
        return "Sin informar"
    for link in guardians:
        if link.guardian_id == form.signer_guardian_id:
            dni = format_dni(link.guardian.dni) if link.guardian.dni else "sin DNI"
            return f"{link.guardian.full_name} · {dni}"
    return "Sin informar"


class _Sheet:
    def __init__(self, pdf: canvas.Canvas, *, demo: bool, identity: dict | None = None):
        self.pdf = pdf
        self.demo = demo
        self.identity = identity
        self.width, self.height = A4
        self.page_no = 1
        self.y = 0
        self._open()

    def _open(self) -> None:
        self.pdf.setFillColorRGB(*_BRAND)
        self.pdf.rect(0, self.height - 8, self.width, 8, fill=1, stroke=0)
        if self.demo:
            self.pdf.setFillColorRGB(*_BAD)
            self.pdf.setFont("Helvetica-Bold", 9)
            self.pdf.drawRightString(self.width - 36, self.height - 22, _latin("PRUEBA — SIN VALIDEZ"))
        if self.page_no > 1:
            self._running_header()
            return
        self.y = self.height - 36

    def _running_header(self) -> None:
        self.pdf.setFillColorRGB(*_INK)
        self.pdf.setFont("Helvetica", 8)
        if self.identity:
            bits = [self.identity["name"], f"Legajo {self.identity['legajo']}"]
            if self.identity["dni"]:
                bits.insert(1, f"DNI {self.identity['dni']}")
            if self.identity["season"]:
                bits.append(self.identity["season"])
            self.pdf.drawString(36, self.height - 24, _latin(" · ".join(bits))[:78])
            self.y = self.height - 40
            return
        self.pdf.drawString(36, self.height - 22, "Ficha médica en blanco")
        self.pdf.drawString(36, self.height - 38, "Apellido y nombre")
        self.pdf.setStrokeColorRGB(*_INK)
        self.pdf.setLineWidth(0.4)
        self.pdf.line(128, self.height - 40, 330, self.height - 40)
        self.pdf.drawString(348, self.height - 38, "DNI")
        self.pdf.line(372, self.height - 40, self.width - 36, self.height - 40)
        self.y = self.height - 54

    def masthead(self, title: str, season: str) -> None:
        if _SHIELD.is_file():
            self.pdf.drawImage(
                ImageReader(str(_SHIELD)),
                36,
                self.y - 46,
                width=42,
                height=42,
                mask="auto",
                preserveAspectRatio=True,
                anchor="c",
            )
        self.pdf.setFillColorRGB(*_INK)
        self.pdf.setFont("Helvetica-Bold", 14)
        self.pdf.drawString(88, self.y - 16, "AKUA Centro Deportivo")
        self.pdf.setFillColorRGB(*_BRAND)
        self.pdf.setFont("Helvetica-Bold", 12)
        self.pdf.drawString(88, self.y - 34, _latin(title))
        self.pdf.setFillColorRGB(*_MUTED)
        self.pdf.setFont("Helvetica", 9)
        self.pdf.drawString(88, self.y - 48, _latin(season or "Temporada"))
        self.pdf.drawRightString(self.width - 36, self.y - 48, _latin(f"Impresión {format_date(date.today()) or ''}"))
        self.y -= 62
        if self.identity:
            bits = [self.identity["name"], f"Legajo {self.identity['legajo']}"]
            if self.identity["dni"]:
                bits.insert(1, f"DNI {self.identity['dni']}")
            self.pdf.setFillColorRGB(*_INK)
            self.pdf.setFont("Helvetica-Bold", 10)
            self.pdf.drawString(88, self.y, _latin(" · ".join(bits)))
            self.y -= 16

    def section(self, title: str) -> None:
        self.ensure(40)
        self.y -= 8
        self.pdf.setFillColorRGB(*_BRAND)
        self.pdf.setFont("Helvetica-Bold", 11)
        self.pdf.drawString(36, self.y, _latin(title))
        self.pdf.setStrokeColorRGB(*_BRAND)
        self.pdf.setLineWidth(0.6)
        self.pdf.line(36, self.y - 4, self.width - 36, self.y - 4)
        self.y -= 18

    def pair(self, label: str, value: str) -> None:
        self._wrapped(label, value or "Sin informar", bold_value=False)

    def line_field(self, label: str, span: int = 16) -> None:
        self._room(span + 2)
        self.pdf.setFillColorRGB(*_MUTED)
        self.pdf.setFont("Helvetica", 9)
        self.pdf.drawString(36, self.y, _latin(label))
        self.pdf.setStrokeColorRGB(*_INK)
        self.pdf.setLineWidth(0.4)
        self.pdf.line(170, self.y - 1, self.width - 36, self.y - 1)
        self.y -= span

    def choice_line(self, label: str) -> None:
        self._room(16)
        self._choice_at(36, self.width - 72, label, "")
        self.y -= 14

    def choice_columns(self, labels: list[str]) -> None:
        self._columns(labels, blank=True)

    def answer_columns(self, rows: list[tuple[str, str]]) -> None:
        self._columns(rows, blank=False)

    def _columns(self, rows, *, blank: bool) -> None:
        count = (len(rows) + 1) // 2
        self.ensure(count * 13 + 4)
        gap = 16
        col_w = (self.width - 72 - gap) / 2
        for index in range(0, len(rows), 2):
            self._room(14)
            left = rows[index]
            right = rows[index + 1] if index + 1 < len(rows) else None
            if blank:
                self._choice_at(36, col_w, left, "")
                if right:
                    self._choice_at(36 + col_w + gap, col_w, right, "")
            else:
                self._choice_at(36, col_w, left[0], left[1])
                if right:
                    self._choice_at(36 + col_w + gap, col_w, right[0], right[1])
            self.y -= 13

    def _choice_at(self, x: float, width: float, label: str, answer: str) -> None:
        self.pdf.setFillColorRGB(*_INK)
        self.pdf.setFont("Helvetica", 8)
        self.pdf.drawString(x, self.y, _latin(label)[:28])
        if answer:
            self.pdf.drawRightString(x + width, self.y, _latin(answer))
            return
        self._boxes(x + width)

    def paragraph(self, text: str) -> None:
        self._wrapped("", text, bold_value=False)

    def _boxes(self, right: float) -> None:
        self.pdf.setStrokeColorRGB(*_INK)
        self.pdf.setLineWidth(0.8)
        self.pdf.rect(right - 64, self.y - 1, 8, 8, stroke=1, fill=0)
        self.pdf.setFillColorRGB(*_INK)
        self.pdf.setFont("Helvetica", 8)
        self.pdf.drawString(right - 54, self.y, _latin("Sí"))
        self.pdf.rect(right - 24, self.y - 1, 8, 8, stroke=1, fill=0)
        self.pdf.drawString(right - 14, self.y, "No")

    def declaration(self) -> None:
        self.ensure(168)
        self.section("Declaración")
        self._room(110)
        for line in _wrap(self.pdf, DECLARATION, "Helvetica", 9, self.width - 72):
            self.pdf.setFillColorRGB(*_INK)
            self.pdf.setFont("Helvetica", 9)
            self.pdf.drawString(36, self.y, _latin(line))
            self.y -= 12
        self.y -= 14
        self.pdf.setStrokeColorRGB(*_INK)
        self.pdf.setLineWidth(0.6)
        self.pdf.drawString(36, self.y, "Fecha de firma")
        self.pdf.line(120, self.y - 1, 250, self.y - 1)
        self.y -= 28
        self.pdf.line(36, self.y, 240, self.y)
        self.pdf.line(260, self.y, 430, self.y)
        self.pdf.line(450, self.y, self.width - 36, self.y)
        self.pdf.setFillColorRGB(*_MUTED)
        self.pdf.setFont("Helvetica", 8)
        self.y -= 12
        self.pdf.drawString(36, self.y, "Firma")
        self.pdf.drawString(260, self.y, "Aclaración")
        self.pdf.drawString(450, self.y, "DNI")
        self.y -= 16
        self.pdf.setFont("Helvetica", 8)
        self.pdf.drawString(36, self.y, "La firma es del padre, madre o tutor. El sistema no la genera.")

    def finish(self) -> None:
        self._footer()
        self.pdf.showPage()

    def _wrapped(self, label: str, value: str, *, bold_value: bool) -> None:
        lines = _wrap(self.pdf, value, "Helvetica", 9, self.width - 210)
        self._room(14 * max(1, len(lines)))
        self.pdf.setFillColorRGB(*_MUTED)
        self.pdf.setFont("Helvetica", 8)
        if label:
            self.pdf.drawString(36, self.y, _latin(label)[:42])
        self.pdf.setFillColorRGB(*_INK)
        self.pdf.setFont("Helvetica-Bold" if bold_value else "Helvetica", 9)
        x = 190 if label else 36
        for line in lines:
            self.pdf.drawString(x, self.y, _latin(line))
            self.y -= 12
        self.y -= 2

    def ensure(self, need: float) -> None:
        usable = self.height - 120
        if need < usable and self.y - need < 64:
            self._break()

    def _room(self, need: float) -> None:
        if self.y - need >= 64:
            return
        self._break()

    def _break(self) -> None:
        self._footer()
        self.pdf.showPage()
        self.page_no += 1
        self._open()

    def _footer(self) -> None:
        self.pdf.setFillColorRGB(*_MUTED)
        self.pdf.setFont("Helvetica", 8)
        self.pdf.drawString(36, 28, "AKUA Centro Deportivo. Ficha médica. No reemplaza la firma ni el control médico.")
        self.pdf.drawRightString(self.width - 36, 28, str(self.page_no))


def _wrap(pdf, text: str, font: str, size: int, width: float) -> list[str]:
    words = str(text or "").split()
    if not words:
        return [""]
    lines: list[str] = []
    current = ""
    for word in words:
        trial = word if not current else f"{current} {word}"
        if pdf.stringWidth(_latin(trial), font, size) <= width:
            current = trial
            continue
        if current:
            lines.append(current)
        current = word
    if current:
        lines.append(current)
    return lines


def _latin(value: str) -> str:
    return str(value).encode("cp1252", "replace").decode("cp1252")
