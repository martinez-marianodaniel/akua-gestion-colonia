"""Recibo administrativo en PDF. Se arma en la PC, sin internet."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from akua.services.cleaning import parse_iso_date
from akua.services.format import format_ars, format_date

_BRAND = (6 / 255, 74 / 255, 131 / 255)
_INK = (12 / 255, 35 / 255, 64 / 255)
_MUTED = (62 / 255, 88 / 255, 112 / 255)
_LINE = (211 / 255, 227 / 255, 239 / 255)
_BAD = (155 / 255, 44 / 255, 44 / 255)
_SHIELD = Path(__file__).resolve().parents[1] / "static" / "marca-akua.png"


def build_receipt_pdf(document: dict) -> bytes:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4, pageCompression=0)
    pdf.setTitle(f"Recibo {int(document['number']):06d}")
    width, height = A4
    y = _header(pdf, width, height, bool(document.get("demo")))
    if document.get("voided"):
        y = _void_line(pdf, y)
    y = _title(pdf, width, y, document)
    for label, value in _rows(document):
        y = _row(pdf, y, label, value)
    y = _amount(pdf, width, y, document)
    _signature(pdf, y - 36, width)
    _footer(pdf, bool(document.get("voided")))
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def _header(pdf, width, height, demo: bool) -> float:
    pdf.setFillColorRGB(*_BRAND)
    pdf.rect(0, height - 8, width, 8, fill=1, stroke=0)
    if demo:
        pdf.setFillColorRGB(*_BAD)
        pdf.setFont("Helvetica-Bold", 11)
        pdf.drawRightString(width - 36, height - 28, _latin("PRUEBA — SIN VALIDEZ"))
    if _SHIELD.is_file():
        pdf.drawImage(
            ImageReader(str(_SHIELD)),
            36,
            height - 78,
            width=44,
            height=44,
            mask="auto",
            preserveAspectRatio=True,
            anchor="c",
        )
    pdf.setFillColorRGB(*_INK)
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(90, height - 48, "AKUA Centro Deportivo")
    pdf.setFillColorRGB(*_BRAND)
    pdf.setFont("Helvetica", 10)
    pdf.drawString(90, height - 64, "Colonia de verano")
    return height - 96


def _void_line(pdf, y: float) -> float:
    pdf.setFillColorRGB(*_BAD)
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(36, y, "ANULADO. Este recibo no es un comprobante vigente.")
    return y - 20


def _title(pdf, width, y, document: dict) -> float:
    number = f"{int(document['number']):06d}"
    pdf.setFillColorRGB(*_INK)
    pdf.setFont("Helvetica-Bold", 13)
    pdf.drawString(36, y, "Recibo administrativo")
    pdf.setFillColorRGB(*_BRAND)
    pdf.setFont("Helvetica-Bold", 13)
    pdf.drawRightString(width - 36, y, f"No. {number}")
    return y - 22


def _rows(document: dict) -> list[tuple[str, str]]:
    agreed = document.get("agreed_cents")
    dni = document.get("dni_label") or ""
    rows = [
        ("Fecha de emisión", _show_date(document.get("issued_on"))),
        ("Fecha del pago", _show_date(document.get("paid_on")) or "Sin informar"),
        ("Chico", document.get("child_name") or ""),
        ("DNI", dni or "Sin DNI"),
        ("Legajo", str(document.get("legajo") or "")),
        ("Temporada", document.get("season") or ""),
        ("Grupo", document.get("group") or ""),
        ("Período", document.get("period") or ""),
        ("Turno", document.get("shift") or ""),
        ("Modalidad", document.get("modality") or ""),
        ("Concepto", document.get("concept") or ""),
        ("Medio de pago", document.get("method") or ""),
        ("Importe acordado", "Sin definir" if agreed is None else format_ars(int(agreed))),
        ("Total abonado", format_ars(int(document["paid_cents"]))),
    ]
    notes = (document.get("notes") or "").strip()
    if notes:
        rows.append(("Observaciones", notes))
    return rows


def _row(pdf, y: float, label: str, value: str) -> float:
    pdf.setFillColorRGB(*_MUTED)
    pdf.setFont("Helvetica", 8)
    pdf.drawString(36, y, _latin(label))
    pdf.setFillColorRGB(*_INK)
    pdf.setFont("Helvetica", 10)
    pdf.drawString(160, y, _latin(value)[:78])
    pdf.setStrokeColorRGB(*_LINE)
    pdf.setLineWidth(0.4)
    pdf.line(36, y - 5, A4[0] - 36, y - 5)
    return y - 16


def _amount(pdf, width, y: float, document: dict) -> float:
    balance = document.get("balance_cents")
    y -= 8
    pdf.setFillColorRGB(*_MUTED)
    pdf.setFont("Helvetica", 9)
    pdf.drawString(36, y, "Importe recibido")
    pdf.setFillColorRGB(*_BRAND)
    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawString(160, y - 4, _latin(format_ars(int(document["amount_cents"]))))
    y -= 28
    pdf.setFillColorRGB(*_INK)
    pdf.setFont("Helvetica-Bold", 12)
    pending = "Sin calcular" if balance is None else format_ars(int(balance))
    pdf.drawString(36, y, _latin(f"Saldo pendiente  {pending}"))
    return y - 8


def _signature(pdf, y: float, width: float) -> None:
    pdf.setStrokeColorRGB(*_INK)
    pdf.setLineWidth(0.7)
    pdf.line(width - 250, y, width - 36, y)
    pdf.setFillColorRGB(*_MUTED)
    pdf.setFont("Helvetica", 9)
    pdf.drawRightString(width - 36, y - 14, "Firma y aclaración")


def _footer(pdf, voided: bool) -> None:
    pdf.setFillColorRGB(*_INK)
    pdf.setFont("Helvetica", 9)
    pdf.drawString(36, 42, _latin("Recibo administrativo. No válido como factura fiscal."))
    if voided:
        pdf.setFillColorRGB(*_BAD)
        pdf.setFont("Helvetica-Bold", 9)
        pdf.drawString(36, 28, "ANULADO. Este recibo no es un comprobante vigente.")


def _show_date(value) -> str:
    if not value:
        return ""
    try:
        return format_date(parse_iso_date(str(value))) or str(value)
    except ValueError:
        return str(value)


def _latin(value: str) -> str:
    return str(value).encode("cp1252", "replace").decode("cp1252")
