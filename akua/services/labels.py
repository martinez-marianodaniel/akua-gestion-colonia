"""Textos de la interfaz. Los códigos quedan en la base."""

from __future__ import annotations

SHIFT_OPTIONS: tuple[tuple[str, str], ...] = (
    ("manana", "Mañana"),
    ("tarde", "Tarde"),
    ("jornada", "Jornada completa"),
)

STATUS_OPTIONS: tuple[tuple[str, str], ...] = (
    ("sin_pagar", "Sin pagar"),
    ("senado", "Señado"),
    ("parcial", "Pago parcial"),
    ("pagado", "Pagado"),
    ("pagado_historico", "Pagado · Monto desconocido"),
    ("senado_historico", "Señado · Monto desconocido"),
    ("pendiente_revision", "Pendiente de revisión"),
    ("sin_inscripcion", "Sin inscripción"),
)

SHIFT_LABELS = dict(SHIFT_OPTIONS)
STATUS_LABELS = dict(STATUS_OPTIONS)

MODALITY_LABELS = {
    "dia": "Día",
    "semana": "Semana",
    "quincena": "Quincena",
    "mes": "Mes",
    "temporada": "Temporada completa",
}

MODALITY_OPTIONS = tuple(MODALITY_LABELS.items())

MODALITY_SHORT = {
    "dia": "Día",
    "semana": "Semana",
    "quincena": "Quincena",
    "mes": "Mes",
    "temporada": "Temporada",
}

PERIOD_SHORT = {
    "2026-12": "Dic 2026",
    "2027-01": "Ene 2027",
    "2027-02": "Feb 2027",
}

CONCEPT_LABELS = {
    "inscripcion": "Inscripción",
    "sena": "Seña",
    "parcial": "Pago parcial",
    "cuota": "Cuota",
    "saldo": "Pago del saldo",
    "otro": "Otro",
}

CONCEPT_OPTIONS = tuple(CONCEPT_LABELS.items())

METHOD_LABELS = {
    "efectivo": "Efectivo",
    "mercado_pago": "Mercado Pago",
    "debito": "Tarjeta de débito",
    "credito": "Tarjeta de crédito",
}

METHOD_OPTIONS = tuple(METHOD_LABELS.items())

PAYMENT_STATE_LABELS = {
    "confirmado": "Confirmado",
    "anulado": "Anulado",
}

RELATIONSHIP_LABELS = {
    "madre": "Madre",
    "padre": "Padre",
    "tia": "Tía",
    "tio": "Tío",
    "abuela": "Abuela",
    "abuelo": "Abuelo",
    "tutora": "Tutora",
    "tutor": "Tutor",
    "legal": "Tutor/a legal",
    "otro": "Otro responsable",
}

KINSHIP_OPTIONS = tuple(RELATIONSHIP_LABELS.items())

RECORD_LABELS = {
    "activo": "Activo",
    "baja": "De baja",
}

AVISOS = {
    "historico":"Se confirmó el pago con monto desconocido. La recaudación no cambió.",
    "revertida":"Se deshizo la confirmación. Se conservaron los pagos registrados.",
    "conciliada":"El monto del pago anterior quedó registrado. Podés verlo en el historial.",
    "parcial_excel": "Precio y pagos del mes confirmados desde el Excel.",
    "precios": "Se guardaron los precios acordados y se actualizaron los saldos.",
    "consolidada": "Temporada confirmada. Conservamos los pagos y recibos de cada mes.",
    "pago_temporada": "Pago de temporada confirmado. Revisá el total y los pagos en el historial.",
    "saldos": "Cobro registrado. Podés ver el pago de cada mes en el historial.",
    "senas_confirmadas": "Señas confirmadas. Ya se descontaron de los saldos definidos.",
    "guardado": "Guardamos el chico.",
    "actualizado": "Actualizamos los datos.",
    "baja": "El chico quedó dado de baja. El historial se conserva.",
    "reactivado": "El chico volvió al listado.",
    "foto": "Guardamos la fotografía.",
    "foto_quitada": "Quitamos la fotografía.",
    "inscripcion": "Guardamos la inscripción.",
    "sin_inscripcion": "El legajo quedó guardado, sin inscripción.",
    "tutor": "Guardamos el tutor.",
    "vinculo": "Vinculamos el tutor a este chico.",
    "desvinculado": "Desvinculamos el tutor. Los datos del adulto se conservan.",
    "pago": "Registramos el pago.",
    "pago_recibo": "Registramos el pago. El recibo quedó en el historial.",
    "anulado": "Anulamos el pago y actualizamos el saldo. El pago queda en el historial.",
    "ya_anulado": "Ese pago ya estaba anulado.",
    "duplicado": "Ese pago ya estaba registrado.",
    "recibo_sin_historia": "Faltan los datos originales del cobro. Para evitar un recibo incorrecto, el pago quedó para revisar y no se emitió el recibo.",
    "cuenta_ocupada": "Otra ventana está guardando esta cuenta. Esperá un momento y volvé a intentar.",
    "recepcion": "Confirmamos la recepción del documento firmado. Eso no certifica el control médico.",
    "documento_sin_recepcion": "Guardamos el archivo. La ficha no quedó como recibida: falta la confirmación.",
    "ficha": "Guardamos la ficha médica.",
    "documento": "Registramos el documento.",
    "documento_reemplazado": "Reemplazamos el documento. El anterior queda en el historial.",
    "documento_retirado": "Retiramos el documento. Queda guardado en el historial.",
}

FICHA_FILTER_OPTIONS: tuple[tuple[str, str], ...] = (
    ("sin_informar", "Sin informar"),
    ("no_entregada", "No entregada"),
    ("parcial", "Datos parciales"),
    ("cargada", "Datos cargados"),
    ("recibida", "Documento firmado recibido"),
)

MEDICAL_LABELS = {
    "sin_informar": "Sin informar",
    "recibida": "Recibida",
    "no_entregada": "No entregada",
}

MEDICAL_HELP = {
    "sin_informar": "Todavía no hay dato sobre la ficha firmada.",
    "recibida": "Consta que se recibió el documento firmado. Eso no certifica el control médico.",
    "no_entregada": "Consta que la ficha no fue entregada. Esto no reemplaza el control médico.",
}

SOURCE_LABELS = {
    "sintetico": "dato de demostración",
    "papel": "ficha en papel",
    "carga_manual": "carga manual",
}


def people_count_label(total: int) -> str:
    if total == 1:
        return "1 chico"
    return f"{total} chicos"


def schedule_line(modality: str, period_code: str | None, shift: str) -> str:
    shift_label = SHIFT_LABELS[shift]
    if modality == "temporada":
        return f"Temporada · {shift_label}"
    period = PERIOD_SHORT.get(period_code or "", period_code or "")
    return f"{MODALITY_SHORT[modality]} · {period} · {shift_label}"


def period_full(modality: str, period_label: str | None) -> str:
    if modality == "temporada" or not period_label:
        return "Temporada completa"
    return period_label
