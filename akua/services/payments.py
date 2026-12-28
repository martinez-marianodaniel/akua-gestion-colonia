"""Estado de cuenta y registro de pagos. No calcula promociones ni recargos."""

from __future__ import annotations

import json
import secrets
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from akua.models import Enrollment, Payment, Receipt, ReceiptCounter
from akua.services.cleaning import parse_iso_date, parse_money
from akua.services.format import format_dni
from akua.services.labels import (
    CONCEPT_LABELS,
    METHOD_LABELS,
    MODALITY_LABELS,
    SHIFT_LABELS,
    period_full,
)


def payment_status(
    *,
    agreed_cents: int | None,
    paid_cents: int,
    sena_count: int,
    other_count: int,
) -> str:
    """El acuerdo en cero queda pagado. Un importe sin definir queda pendiente.

    Si lo abonado supera el acuerdo, hay una inconsistencia y el estado es
    pendiente de revisión. Los pagos anulados no entran en estos conteos.
    Señado es una seña confirmada, sin otros conceptos, que no cubre el total.
    """

    if agreed_cents is None:
        return "pendiente_revision"
    agreed = int(agreed_cents)
    paid = int(paid_cents)
    if paid > agreed:
        return "pendiente_revision"
    if paid >= agreed:
        return "pagado"
    if paid <= 0:
        return "sin_pagar"
    if sena_count > 0 and other_count == 0:
        return "senado"
    return "parcial"


def balance_cents(agreed_cents: int | None, paid_cents: int) -> int | None:
    if agreed_cents is None:
        return None
    return int(agreed_cents) - int(paid_cents)


class PaymentRejected(Exception):
    def __init__(self, errors: dict[str, str]):
        self.errors = errors


class MissingSnapshot(Exception):
    """El pago no tiene la foto tomada al confirmarlo. No se reconstruye con datos actuales."""


write_pause = None


def chosen_enrollment_id(kid, raw) -> int | None:
    ids = [item.id for item in kid.enrollments]
    text = str(raw or "").strip()
    if text.isdigit() and int(text) in ids:
        return int(text)
    return ids[0] if ids else None


def blank_payment_form(enrollment_id: int | None) -> dict[str, str]:
    return {
        "enrollment_id": "" if enrollment_id is None else str(enrollment_id),
        "amount": "",
        "paid_on": date.today().isoformat(),
        "method": "",
        "concept": "",
        "concept_detail": "",
        "notes": "",
        "emitir": "",
        "client_key": secrets.token_urlsafe(18),
    }


def posted_payment_form(form) -> dict[str, str]:
    return {
        "enrollment_id": (form.get("enrollment_id") or "").strip(),
        "amount": form.get("amount") or "",
        "paid_on": (form.get("paid_on") or "").strip(),
        "method": (form.get("method") or "").strip(),
        "concept": (form.get("concept") or "").strip(),
        "concept_detail": form.get("concept_detail") or "",
        "notes": form.get("notes") or "",
        "emitir": form.get("emitir") or "",
        "client_key": (form.get("client_key") or "").strip(),
    }


def load_enrollment(session, person_id: int, enrollment_id: int) -> Enrollment | None:
    return session.scalar(
        select(Enrollment)
        .where(
            Enrollment.id == enrollment_id,
            Enrollment.person_id == person_id,
            Enrollment.status == "activa",
        )
        .options(
            selectinload(Enrollment.payments).selectinload(Payment.receipt),
            selectinload(Enrollment.group),
            selectinload(Enrollment.period),
            selectinload(Enrollment.season),
            selectinload(Enrollment.person),
        )
    )


def validate_payment(form, enrollment: Enrollment) -> tuple[dict, dict[str, str]]:
    posted = posted_payment_form(form)
    errors: dict[str, str] = {}
    key = posted["client_key"]
    if not 8 <= len(key) <= 64:
        errors["client_key"] = "Volvé a abrir la cuenta e intentá de nuevo."
    try:
        amount = parse_money(posted["amount"], allow_zero=True)
    except ValueError:
        amount = None
        errors["amount"] = "Usá un importe como 1.500,50. El punto es de miles y la coma, de centavos."
    else:
        if amount is None:
            errors["amount"] = "Indicá el importe recibido."
        elif amount <= 0:
            errors["amount"] = "El importe tiene que ser mayor que cero."
        else:
            paid, _sena, _other = confirmed_figures(enrollment)
            ceiling = balance_cents(enrollment.agreed_total_cents, paid)
            if ceiling is not None and ceiling < 0:
                errors["amount"] = (
                    "Lo abonado supera el precio acordado. Anulá el pago de más antes de cargar otro."
                )
            elif ceiling is not None and amount > ceiling:
                from akua.services.format import format_ars

                errors["amount"] = f"Supera el saldo pendiente de {format_ars(ceiling)}."
    paid_on = None
    if not posted["paid_on"]:
        errors["paid_on"] = "Indicá la fecha del pago."
    else:
        try:
            paid_on = parse_iso_date(posted["paid_on"])
        except ValueError:
            errors["paid_on"] = "La fecha no es válida."
        if paid_on is None and "paid_on" not in errors:
            errors["paid_on"] = "Indicá la fecha del pago."
    method = posted["method"]
    if method == "debito":
        errors["method"] = "El débito todavía no está habilitado."
    elif method not in METHOD_LABELS:
        errors["method"] = "Elegí efectivo o Mercado Pago."
    concept = posted["concept"]
    detail = " ".join(posted["concept_detail"].split())
    if concept not in CONCEPT_LABELS:
        errors["concept"] = "Elegí el concepto."
    elif concept == "otro" and not detail:
        errors["concept_detail"] = "Describí el otro concepto."
    elif concept != "otro":
        detail = ""
    notes = posted["notes"].strip()
    if len(notes) > 500:
        errors["notes"] = "Las observaciones son demasiado largas."
    if len(detail) > 120:
        errors["concept_detail"] = "La descripción es demasiado larga."
    cleaned = {
        "amount_cents": amount or 0,
        "paid_on": paid_on or date.today(),
        "method": method if method in METHOD_LABELS else "",
        "concept": concept if concept in CONCEPT_LABELS else "",
        "concept_detail": detail,
        "notes": notes,
        "emitir": posted["emitir"] == "1",
        "client_key": key,
    }
    return cleaned, errors


def find_payment_by_key(session, client_key: str) -> Payment | None:
    if not client_key:
        return None
    return session.scalar(select(Payment).where(Payment.client_key == client_key))


def register_payment(session, enrollment: Enrollment, cleaned: dict, *, additional_deposit=False, historical_id=None) -> Payment:
    from akua.services.historical import latest
    event = latest(session, enrollment.id)
    if event and event["action"]=="conciliar" and event["kind"]=="completo" and enrollment.agreed_total_cents is None:
        prior = session.get(Payment,event["payment_id"])
        if prior and prior.status=="confirmado":
            raise PaymentRejected({"amount":"El pago completo ya está registrado. Revisá el precio acordado antes de cobrar."})
    if event and event["action"]=="confirmar" and historical_id!=event["id"]:
        raise PaymentRejected({"amount":"Hay un pago anterior con monto desconocido. Revisalo antes de cobrar."})
    session.refresh(enrollment)
    session.expire(enrollment, ["payments"])
    paid, _sena, _other = confirmed_figures(enrollment)
    ceiling = balance_cents(enrollment.agreed_total_cents, paid)
    extra = (additional_deposit and ceiling == 0 and enrollment.modality == "temporada"
             and cleaned["concept"] == "sena" and cleaned.get("period_id")
             and (cleaned.get("operation_key") or "").startswith("excel-temporada-"))
    if ceiling is not None and cleaned["amount_cents"] > ceiling and not extra:
        from akua.services.format import format_ars

        if ceiling < 0:
            message = "Lo abonado supera el precio acordado. Anulá el pago de más antes de cargar otro."
        else:
            message = f"Supera el saldo pendiente de {format_ars(ceiling)}."
        raise PaymentRejected({"amount": message})
    if write_pause is not None:
        write_pause()
    payment = Payment(
        enrollment_id=enrollment.id,
        amount_cents=cleaned["amount_cents"],
        paid_on=cleaned["paid_on"],
        period_id=cleaned.get("period_id") or enrollment.period_id,
        operation_key=cleaned.get("operation_key"),
        concept=cleaned["concept"],
        concept_detail=cleaned["concept_detail"],
        method=cleaned["method"],
        notes=cleaned["notes"],
        status="confirmado",
        void_reason=None,
        voided_at=None,
        client_key=cleaned["client_key"],
        created_at=datetime.now(timezone.utc),
    )
    payment.enrollment = enrollment
    session.add(payment)
    session.flush()
    payment.account_snapshot = json.dumps(_account_snapshot(session, payment), ensure_ascii=False)
    session.flush()
    if cleaned["emitir"]:
        issue_receipt(session, payment)
    return payment


def void_payment(payment: Payment, reason: str) -> str | None:
    text = " ".join(reason.split())
    if payment.status == "anulado":
        return "Ese pago ya estaba anulado."
    if not text:
        return "Escribí el motivo de la anulación."
    if len(text) > 500:
        return "El motivo es demasiado largo."
    if write_pause is not None:
        write_pause()
    payment.status = "anulado"
    payment.void_reason = text
    payment.voided_at = datetime.now(timezone.utc)
    return None


def issue_receipt(session, payment: Payment) -> Receipt:
    if payment.receipt is not None:
        return payment.receipt
    existing = session.scalar(select(Receipt).where(Receipt.payment_id == payment.id))
    if existing is not None:
        return existing
    if write_pause is not None:
        write_pause()
    frozen = _frozen_account(payment)
    number = _next_receipt_number(session)
    frozen["number"] = number
    frozen["issued_on"] = datetime.now().astimezone().date().isoformat()
    receipt = Receipt(
        payment_id=payment.id,
        number=number,
        issued_at=datetime.now(timezone.utc),
        snapshot=json.dumps(frozen, ensure_ascii=False),
    )
    session.add(receipt)
    session.flush()
    return receipt


def _frozen_account(payment: Payment) -> dict:
    raw = (payment.account_snapshot or "").strip()
    if not raw:
        raise MissingSnapshot()
    try:
        frozen = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise MissingSnapshot() from exc
    if not isinstance(frozen, dict) or "amount_cents" not in frozen or "child_name" not in frozen:
        raise MissingSnapshot()
    return dict(frozen)


def receipt_document(receipt: Receipt, *, demo: bool = False) -> dict:
    data = json.loads(receipt.snapshot)
    data["number"] = receipt.number
    data["voided"] = receipt.payment.status == "anulado"
    data["demo"] = demo
    return data


def confirmed_figures(enrollment: Enrollment) -> tuple[int, int, int]:
    confirmed = [item for item in enrollment.payments if item.status == "confirmado"]
    paid = sum(item.amount_cents for item in confirmed)
    sena = sum(1 for item in confirmed if item.concept == "sena")
    other = sum(1 for item in confirmed if item.concept != "sena")
    return paid, sena, other


def _next_receipt_number(session) -> int:
    counter = session.get(ReceiptCounter, 1)
    if counter is None:
        raise RuntimeError("Falta el contador de recibos.")
    number = int(counter.next_number)
    counter.next_number = number + 1
    session.flush()
    return number


def _as_utc(value: datetime | None) -> datetime | None:
    """SQLite devuelve fechas sin zona. Las que escribimos son UTC."""

    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _counts_toward(item: Payment, moment: Payment) -> bool:
    if item.id == moment.id:
        return item.status == "confirmado"
    if item.id > moment.id:
        return False
    if item.status == "confirmado":
        return True
    voided = _as_utc(item.voided_at)
    created = _as_utc(moment.created_at)
    return bool(item.status == "anulado" and voided is not None and created is not None and voided > created)


def _account_snapshot(session, payment: Payment) -> dict:
    enrollment = payment.enrollment
    person = enrollment.person
    paid = sum(
        item.amount_cents
        for item in session.scalars(select(Payment).where(Payment.enrollment_id == enrollment.id))
        if _counts_toward(item, payment)
    )
    agreed = enrollment.agreed_total_cents
    detail = payment.concept_detail.strip()
    concept = CONCEPT_LABELS.get(payment.concept, payment.concept)
    if payment.concept == "otro" and detail:
        concept = f"{concept}: {detail}"
    dni = "".join(ch for ch in (person.dni or "") if ch.isdigit())
    period_label = period_full(enrollment.modality, enrollment.period.label if enrollment.period else None)
    if payment.period_id and enrollment.modality == "temporada":
        from akua.models import Period
        period_label = session.get(Period, payment.period_id).label
    return {
        "captured": "confirmacion",
        "enrollment_id": enrollment.id,
        "paid_on": payment.paid_on.isoformat() if payment.paid_on else None,
        "child_name": f"{person.last_name}, {person.first_name}",
        "dni": dni or None,
        "dni_label": format_dni(dni) if dni else "",
        "legajo": person.id,
        "season": enrollment.season.name,
        "group": enrollment.group.label,
        "period": period_label,
        "shift": SHIFT_LABELS.get(enrollment.shift, enrollment.shift),
        "modality": MODALITY_LABELS.get(enrollment.modality, enrollment.modality),
        "concept": concept,
        "method": METHOD_LABELS.get(payment.method, "Sin informar"),
        "amount_cents": payment.amount_cents,
        "agreed_cents": agreed,
        "paid_cents": paid,
        "balance_cents": None if agreed is None else agreed - paid,
        "notes": payment.notes or "",
    }
