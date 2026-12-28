"""Registro, anulación y recibo. El pago se confirma antes de armar el PDF."""

from __future__ import annotations

from flask import Blueprint, Response, abort, current_app, redirect, render_template, request, url_for
from sqlalchemy.exc import IntegrityError, OperationalError

from akua.extensions import db_session
from akua.routes.kids import present_legajo
from akua.services.payments import (
    MissingSnapshot,
    PaymentRejected,
    find_payment_by_key,
    issue_receipt,
    load_enrollment,
    posted_payment_form,
    receipt_document,
    register_payment,
    validate_payment,
    void_payment,
)
from akua.services.profile import is_demonstration
from akua.services.receipt_pdf import build_receipt_pdf
from akua.services.roster import current_filters

bp = Blueprint("payments", __name__)


@bp.post("/chicos/<int:person_id>/pagos")
def create_payment(person_id: int):
    posted = posted_payment_form(request.form)
    enrollment_id = int(posted["enrollment_id"]) if posted["enrollment_id"].isdigit() else 0
    enrollment = load_enrollment(db_session, person_id, enrollment_id)
    if enrollment is None:
        abort(404)
    existing = find_payment_by_key(db_session, posted["client_key"])
    if existing is not None:
        return redirect(_account_url(existing.enrollment.person_id, existing.enrollment_id, "duplicado"))
    cleaned, errors = validate_payment(request.form, enrollment)
    if errors:
        return present_legajo(
            person_id,
            cuenta_id=enrollment.id,
            payment_form=posted,
            payment_errors=errors,
        )
    try:
        payment = register_payment(db_session, enrollment, cleaned)
        db_session.commit()
    except PaymentRejected as exc:
        db_session.rollback()
        return present_legajo(
            person_id,
            cuenta_id=enrollment.id,
            payment_form=posted,
            payment_errors=exc.errors,
        )
    except IntegrityError:
        db_session.rollback()
        again = find_payment_by_key(db_session, posted["client_key"])
        if again is not None:
            return redirect(_account_url(person_id, again.enrollment_id, "duplicado"))
        raise
    except OperationalError:
        db_session.rollback()
        return present_legajo(
            person_id,
            cuenta_id=enrollment.id,
            payment_form=posted,
            payment_errors={"amount": "Otra ventana está guardando esta cuenta. Esperá un momento y volvé a intentar."},
        )
    aviso = "pago_recibo" if cleaned["emitir"] else "pago"
    return redirect(_account_url(person_id, enrollment.id, aviso))


@bp.post("/chicos/<int:person_id>/pagos/<int:payment_id>/anular")
def void_movement(person_id: int, payment_id: int):
    payment = _payment_or_404(person_id, payment_id)
    if request.form.get("confirmo") != "1":
        return present_legajo(
            person_id,
            cuenta_id=payment.enrollment_id,
            void_form={
                "payment_id": payment.id,
                "reason": request.form.get("void_reason") or "",
                "error": "Confirmá la anulación para continuar.",
            },
        )
    try:
        error = void_payment(payment, request.form.get("void_reason") or "")
    except OperationalError:
        db_session.rollback()
        return redirect(_account_url(person_id, payment.enrollment_id, "cuenta_ocupada"))
    if error:
        if payment.status == "anulado" and error.startswith("Ese movimiento ya"):
            return redirect(_account_url(person_id, payment.enrollment_id, "ya_anulado"))
        return present_legajo(
            person_id,
            cuenta_id=payment.enrollment_id,
            void_form={"payment_id": payment.id, "reason": request.form.get("void_reason") or "", "error": error},
        )
    db_session.commit()
    return redirect(_account_url(person_id, payment.enrollment_id, "anulado"))


@bp.post("/chicos/<int:person_id>/pagos/<int:payment_id>/recibo")
def create_receipt(person_id: int, payment_id: int):
    payment = _payment_or_404(person_id, payment_id)
    try:
        issue_receipt(db_session, payment)
        db_session.commit()
    except MissingSnapshot:
        db_session.rollback()
        return redirect(_account_url(person_id, payment.enrollment_id, "recibo_sin_historia"))
    except OperationalError:
        db_session.rollback()
        return redirect(_account_url(person_id, payment.enrollment_id, "cuenta_ocupada"))
    return redirect(url_for("payments.show_receipt", person_id=person_id, payment_id=payment.id))


@bp.get("/chicos/<int:person_id>/pagos/<int:payment_id>/recibo")
def show_receipt(person_id: int, payment_id: int):
    payment = _payment_or_404(person_id, payment_id)
    if payment.receipt is None:
        abort(404)
    try:
        payload = build_receipt_pdf(receipt_document(payment.receipt, demo=is_demonstration(db_session)))
    except Exception:
        current_app.logger.error("No se pudo armar el PDF del recibo")
        return render_template(
            "kids/receipt_error.html",
            person_id=person_id,
            enrollment_id=payment.enrollment_id,
        )
    number = f"{payment.receipt.number:06d}"
    download = request.args.get("descarga") == "1"
    disposition = "attachment" if download else "inline"
    response = Response(payload, mimetype="application/pdf")
    response.headers["Content-Disposition"] = f'{disposition}; filename="recibo-{number}.pdf"'
    response.headers["Cache-Control"] = "no-store"
    return response


def _payment_or_404(person_id: int, payment_id: int):
    from akua.models import Payment

    payment = db_session.get(Payment, payment_id)
    if payment is None or payment.enrollment.person_id != person_id or payment.enrollment.status != "activa":
        abort(404)
    return payment


def _account_url(person_id: int, enrollment_id: int, aviso: str) -> str:
    source = request.form if request.method == "POST" and request.form else request.args
    filters = current_filters(db_session, source)
    return (
        url_for(
            "kids.detail",
            person_id=person_id,
            aviso=aviso,
            inscripcion=enrollment_id,
            **filters.query(),
        )
        + "#pagos"
    )


@bp.post("/chicos/<int:person_id>/temporada")
def season_operation(person_id):
    from akua.services.intake import ApplyConflict
    from akua.services.season_accounts import perform

    try:
        eid, notice = perform(db_session, person_id, request.form)
        db_session.commit()
    except (ApplyConflict, PaymentRejected, IntegrityError, OperationalError) as exc:
        db_session.rollback()
        message = str(exc) if isinstance(exc, ApplyConflict) else "Revisá las cuentas y volvé a intentar."
        return present_legajo(person_id, cuenta_id=request.form.get("cuenta", type=int),
                              season_error=message), 409
    target=_account_url(person_id, eid, notice)
    if notice=="precios" and request.form.get("desde")=="inscripciones":
        target=target.replace("#pagos","#inscripciones")
    return redirect(target)
