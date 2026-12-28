"""Ficha médica de la temporada. No inventa respuestas ni reemplaza la firma."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from akua.models import Guardian, HealthForm, HealthRevision, MedicalSheet, PersonGuardian, Season, StoredDocument
from akua.services.cleaning import parse_iso_date
from akua.services.format import format_date

DECLARATION = (
    "DEJO CONSTANCIA QUE CONOZCO Y ACEPTO LAS ACTIVIDADES QUE REALIZA MI HIJO/A "
    "EN LAS INSTALACIONES DE AKUA. Y DEJO CONSTANCIA DE HABERLE REALIZADO LOS "
    "CONTROLES MEDICOS QUE LE PERMITEN REALIZAR DICHA ACTIVIDAD."
)

CONDITIONS: tuple[tuple[str, str], ...] = (
    ("sarampion", "Sarampión"),
    ("tos", "Tos compulsiva"),
    ("paperas", "Paperas"),
    ("escarlatina", "Escarlatinas"),
    ("escoliosis", "Escoliosis"),
    ("varicela", "Varicela"),
    ("bronquitis", "Bronquitis"),
    ("hernias", "Hernias"),
    ("diabetes", "Diabetes"),
    ("rubeola", "Rubéola"),
    ("otitis", "Otitis"),
    ("meningitis", "Meningitis"),
    ("asma", "Asma"),
    ("reumatismo", "Reumatismo"),
    ("neurologicos", "Problemas neurológicos"),
    ("celiaquia", "Celiaquía"),
    ("epilepsia", "Epilepsia"),
    ("cardiopatia", "Cardiopatía"),
    ("sinusitis", "Sinusitis"),
    ("hepatitis", "Hepatitis"),
    ("otras", "Otras enfermedades"),
)

TRI = ("sin_informar", "no", "si")
TRI_LABELS = {"sin_informar": "Sin informar", "no": "No", "si": "Sí"}
COVERAGE = ("sin_informar", "no_tiene", "informada")
COVERAGE_LABELS = {
    "sin_informar": "Sin informar",
    "no_tiene": "No posee",
    "informada": "Informada",
}
DELIVERY = ("sin_informar", "no_entregada", "recibida")
RECEPTION_LABELS = {
    "": "Sin informar",
    "papel": "Original firmado en papel",
    "copia_digital": "Copia digital de un documento firmado",
    "papel_y_copia": "Original físico y copia digital",
}
BLOOD_GROUPS = ("", "A", "B", "AB", "O")
RH_VALUES = ("", "positivo", "negativo")
RH_LABELS = {"": "Sin informar", "positivo": "Positivo", "negativo": "Negativo"}
CONTENT_LABELS = {
    "sin_cargar": "Sin cargar",
    "parcial": "Datos parciales",
    "cargada": "Datos cargados",
}

_TEXT_LIMITS = {
    "coverage_name": 160,
    "coverage_number": 80,
    "coverage_phone": 40,
    "coverage_address": 200,
    "conditions_notes": 500,
    "surgeries": 500,
    "traumas": 500,
    "fractures": 500,
    "relevant_history": 500,
    "history_notes": 500,
    "allergy_detail": 500,
    "allergy_avoidance": 500,
    "medication_detail": 500,
    "treatment_detail": 500,
    "missing_vaccines": 500,
    "vaccine_notes": 500,
}
_TRI_FIELDS = ("allergies", "coagulation", "medication", "treatment", "vaccines")
_DETAIL_FIELDS = (
    "coverage_name",
    "coverage_number",
    "coverage_phone",
    "coverage_address",
    "conditions_notes",
    "surgeries",
    "traumas",
    "fractures",
    "relevant_history",
    "history_notes",
    "allergy_detail",
    "allergy_avoidance",
    "medication_detail",
    "treatment_detail",
    "missing_vaccines",
    "vaccine_notes",
)


@dataclass
class HealthPage:
    ready: bool
    season_id: int | None
    season_name: str
    values: dict
    revisions: list[str] = field(default_factory=list)
    conditions: tuple[tuple[str, str], ...] = CONDITIONS
    errors: dict[str, str] = field(default_factory=dict)
    reception_review: str = ""
    editing: bool = False
    summary: tuple[tuple[str, str], ...] = ()
    pending_label: str = ""
    sheet_review: str = ""
    full_answers: tuple[tuple[str, str], ...] = ()
    signed_copies: tuple[tuple[int, str], ...] = ()


def load_health_page(session: Session, person_id: int, posted=None, errors=None) -> HealthPage:
    season = _season(session, (posted.get("season_id") if posted is not None else "") or "")
    if season is None:
        season = session.scalar(select(Season).where(Season.is_current.is_(True)))
    if season is None:
        return HealthPage(False, None, "", _blank_values(None))
    row = _row_for(session, person_id, season.id)
    sheet = session.scalar(select(MedicalSheet).where(MedicalSheet.person_id == person_id))
    values = _values_from(row, season.id)
    review = _reception_review(row)
    sheet_review = _sheet_review(session, person_id, row, sheet)
    if posted is not None:
        kept_reception = {
            key: values[key]
            for key in (
                "delivery_status",
                "recorded_on",
                "reception_kind",
                "reception_kind_label",
                "support_document_id",
                "recorded_label",
            )
        }
        values.update(_posted_values(posted, season.id))
        values.update(kept_reception)
    if values["delivery_status"] != "recibida":
        values["recorded_on"] = ""
    revisions = []
    if row is not None:
        stamps = session.scalars(
            select(HealthRevision.saved_at)
            .where(HealthRevision.health_form_id == row.id)
            .order_by(HealthRevision.id.desc())
        )
        revisions = [_stamp(item) for item in stamps]
    page = HealthPage(
        True,
        season.id,
        season.name,
        values,
        revisions,
        CONDITIONS,
        errors or {},
        review,
    )
    page.summary = _summary(values)
    page.pending_label = _pending(values)
    page.signed_copies = _signed_copies(session, person_id, season.id)
    page.sheet_review = sheet_review
    page.full_answers = tuple(
        (label, answer_label(values["conditions"].get(code, "sin_informar"))) for code, label in CONDITIONS
    )
    page.full_answers += tuple((label, values.get(k) or "Sin informar") for k,label in (
        ("coverage_name","Cobertura"),("coverage_number","N.º de afiliado"),("coverage_phone","Teléfono de cobertura"),
        ("coverage_address","Domicilio de cobertura"),("surgeries","Cirugías"),("traumas","Traumatismos"),
        ("fractures","Fracturas"),("missing_vaccines","Vacunas faltantes"),("vaccine_notes","Notas sobre vacunas"),
        ("history_notes","Notas de antecedentes y observaciones"),("conditions_notes","Notas sobre enfermedades")
    ))
    return page


def save_health(session: Session, person_id: int, form, *, change_kind="edicion") -> dict[str, str]:
    season_raw = (form.get("season_id") or "").strip()
    season = _season(session, season_raw) if season_raw else session.scalar(
        select(Season).where(Season.is_current.is_(True))
    )
    if season is None:
        return {"season_id": "No hay una temporada para esta ficha."}
    values, conditions, errors = _clean(form, season.id)
    row = _row_for(session, person_id, season.id)
    locked_signer = row is not None and row.delivery_status == "recibida"
    if locked_signer:
        signer = row.signer_guardian_id
    else:
        signer = _signer(session, person_id, form.get("signer_id") or "")
        if signer is False:
            errors["signer_id"] = "Elegí un tutor vinculado a este chico."
    if errors:
        return errors
    _clear_hidden(values)
    now = datetime.now(timezone.utc)
    if row is None:
        row = HealthForm(
            person_id=person_id,
            season_id=season.id,
            created_at=now,
            updated_at=now,
            source="carga_manual",
            delivery_status="sin_informar",
            content_state="sin_cargar",
        )
        session.add(row)
    kept_delivery = row.delivery_status
    kept_recorded = row.recorded_on
    kept_kind = row.reception_kind or ""
    kept_support = row.support_document_id
    values["delivery_status"] = kept_delivery
    _apply(row, values, conditions, signer, kept_recorded, now)
    row.delivery_status = kept_delivery
    row.recorded_on = kept_recorded
    row.reception_kind = kept_kind
    row.support_document_id = kept_support
    if locked_signer:
        row.signer_guardian_id = signer
    row.content_state = _content_state(form.get("guardar") or "", values, conditions)
    row.updated_at = now
    if row.source == "sintetico":
        row.source = "carga_manual"
    session.flush()
    _remember(session, row, conditions, now, change_kind)
    return {}


def answer_label(code: str) -> str:
    return TRI_LABELS.get(code, "Sin informar")


def _season(session: Session, raw: str) -> Season | None:
    text = (raw or "").strip()
    if not text.isdigit():
        return None
    return session.get(Season, int(text))


def _signed_copies(session: Session, person_id: int, season_id: int) -> tuple[tuple[int, str], ...]:
    rows = session.scalars(
        select(StoredDocument)
        .where(
            StoredDocument.person_id == person_id,
            StoredDocument.season_id == season_id,
            StoredDocument.kind == "ficha_firmada",
            StoredDocument.status == "activo",
        )
        .order_by(StoredDocument.id)
    )
    return tuple((item.id, item.label) for item in rows)


def _row_for(session: Session, person_id: int, season_id: int) -> HealthForm | None:
    return session.scalar(
        select(HealthForm).where(
            HealthForm.person_id == person_id,
            HealthForm.season_id == season_id,
        )
    )


def _blank_values(season_id: int | None) -> dict:
    values = {
        "season_id": "" if season_id is None else str(season_id),
        "delivery_status": "sin_informar",
        "recorded_on": "",
        "source": "carga_manual",
        "coverage_status": "sin_informar",
        "blood_group": "",
        "blood_rh": "",
        "signer_id": "",
        "content_state": "sin_cargar",
        "reception_kind": "",
        "reception_kind_label": "Sin informar",
        "support_document_id": "",
        "recorded_label": "",
        "conditions": {code: "sin_informar" for code, _label in CONDITIONS},
    }
    for key in _TRI_FIELDS:
        values[key] = "sin_informar"
    for key in _DETAIL_FIELDS:
        values[key] = ""
    return values


def _values_from(row: HealthForm | None, season_id: int) -> dict:
    values = _blank_values(season_id)
    if row is None:
        return values
    stored = {}
    try:
        parsed = json.loads(row.conditions_json or "{}")
        if isinstance(parsed, dict):
            stored = parsed
    except json.JSONDecodeError:
        stored = {}
    values.update(
        {
            "delivery_status": row.delivery_status,
            "recorded_on": row.recorded_on.isoformat() if row.recorded_on else "",
            "source": row.source,
            "coverage_status": row.coverage_status,
            "coverage_name": row.coverage_name,
            "coverage_number": row.coverage_number,
            "coverage_phone": row.coverage_phone,
            "coverage_address": row.coverage_address,
            "conditions_notes": row.conditions_notes,
            "surgeries": row.surgeries,
            "traumas": row.traumas,
            "fractures": row.fractures,
            "relevant_history": row.relevant_history,
            "history_notes": row.history_notes,
            "allergies": row.allergies,
            "allergy_detail": row.allergy_detail,
            "allergy_avoidance": row.allergy_avoidance,
            "coagulation": row.coagulation,
            "medication": row.medication,
            "medication_detail": row.medication_detail,
            "treatment": row.treatment,
            "treatment_detail": row.treatment_detail,
            "blood_group": row.blood_group,
            "blood_rh": row.blood_rh,
            "vaccines": row.vaccines,
            "missing_vaccines": row.missing_vaccines,
            "vaccine_notes": row.vaccine_notes,
            "signer_id": "" if row.signer_guardian_id is None else str(row.signer_guardian_id),
            "content_state": row.content_state,
            "reception_kind": row.reception_kind or "",
            "reception_kind_label": RECEPTION_LABELS.get(row.reception_kind or "", "Sin informar"),
            "support_document_id": "" if row.support_document_id is None else str(row.support_document_id),
            "recorded_label": (format_date(row.recorded_on) or "") if row.delivery_status == "recibida" else "",
            "conditions": {
                code: stored.get(code) if stored.get(code) in TRI else "sin_informar"
                for code, _label in CONDITIONS
            },
        }
    )
    return values


def _posted_values(form, season_id: int) -> dict:
    values = _blank_values(season_id)
    values["season_id"] = str(season_id)
    delivery = (form.get("delivery_status") or "").strip()
    values["delivery_status"] = delivery if delivery in DELIVERY else "sin_informar"
    values["recorded_on"] = (form.get("recorded_on") or "").strip()
    source = (form.get("source") or "").strip()
    values["source"] = source if source in {"papel", "carga_manual", "sintetico"} else "carga_manual"
    coverage = (form.get("coverage_status") or "").strip()
    values["coverage_status"] = coverage if coverage in COVERAGE else "sin_informar"
    for key in _TRI_FIELDS:
        raw = (form.get(key) or "").strip()
        values[key] = raw if raw in TRI else "sin_informar"
    for key in _DETAIL_FIELDS:
        values[key] = (form.get(key) or "").strip()
    group = (form.get("blood_group") or "").strip().upper()
    values["blood_group"] = group
    rh = (form.get("blood_rh") or "").strip()
    values["blood_rh"] = rh
    values["signer_id"] = (form.get("signer_id") or "").strip()
    values["conditions"] = {
        code: (form.get(f"condicion_{code}") or "").strip() or "sin_informar" for code, _label in CONDITIONS
    }
    return values


def _clean(form, season_id: int) -> tuple[dict, dict, dict[str, str]]:
    values = _posted_values(form, season_id)
    errors: dict[str, str] = {}
    if values["delivery_status"] not in DELIVERY:
        errors["delivery_status"] = "Elegí el estado del documento."
    if values["coverage_status"] not in COVERAGE:
        errors["coverage_status"] = "Elegí la cobertura."
    for key in _TRI_FIELDS:
        if values[key] not in TRI:
            errors[key] = "Elegí Sí, No o Sin informar."
    if values["blood_group"] not in BLOOD_GROUPS:
        errors["blood_group"] = "Elegí un grupo o dejalo sin informar."
    if values["blood_rh"] not in RH_VALUES:
        errors["blood_rh"] = "Elegí el factor o dejalo sin informar."
    conditions = {}
    for code, _label in CONDITIONS:
        raw = values["conditions"].get(code) or "sin_informar"
        if raw not in TRI:
            raw = "sin_informar"
        conditions[code] = raw
    for key, limit in _TEXT_LIMITS.items():
        if len(values[key]) > limit:
            errors[key] = "El texto es demasiado largo."
            values[key] = values[key][:limit]
    return values, conditions, errors


def _signer(session: Session, person_id: int, raw: str):
    text = (raw or "").strip()
    if not text:
        return None
    if not text.isdigit():
        return False
    guardian_id = int(text)
    link = session.scalar(
        select(PersonGuardian).where(
            PersonGuardian.person_id == person_id,
            PersonGuardian.guardian_id == guardian_id,
        )
    )
    if link is None or session.get(Guardian, guardian_id) is None:
        return False
    return guardian_id


def _recorded(raw: str) -> tuple[object, str]:
    text = (raw or "").strip()
    if not text:
        return None, "Indicá la fecha en que se recibió el documento firmado."
    try:
        return parse_iso_date(text), ""
    except ValueError:
        return None, "La fecha no es válida."


def _reception_review(row: HealthForm | None) -> str:
    if row is None:
        return ""
    delivery = row.delivery_status
    recorded = row.recorded_on
    if delivery == "recibida" or recorded is None:
        return ""
    shown = format_date(recorded)
    if not shown:
        return ""
    return (
        f"Hay una fecha guardada ({shown}) que no se toma como recepción, "
        "porque el documento no figura como recibido. Quedó para revisión."
    )


def _clear_hidden(values: dict) -> None:
    if values["coverage_status"] != "informada":
        values["coverage_name"] = ""
        values["coverage_number"] = ""
        values["coverage_phone"] = ""
        values["coverage_address"] = ""
    if values["allergies"] != "si":
        values["allergy_detail"] = ""
        values["allergy_avoidance"] = ""
    if values["medication"] != "si":
        values["medication_detail"] = ""
    if values["treatment"] != "si":
        values["treatment_detail"] = ""
    if values["vaccines"] != "no":
        values["missing_vaccines"] = ""


def _content_state(mode: str, values: dict, conditions: dict) -> str:
    if (mode or "").strip() == "completa":
        return "cargada"
    if values["coverage_status"] != "sin_informar":
        return "parcial"
    if any(values[key] != "sin_informar" for key in _TRI_FIELDS):
        return "parcial"
    if any(conditions[code] != "sin_informar" for code, _label in CONDITIONS):
        return "parcial"
    if values["blood_group"] or values["blood_rh"]:
        return "parcial"
    if any(values[key].strip() for key in _DETAIL_FIELDS):
        return "parcial"
    return "sin_cargar"


def _apply(row: HealthForm, values: dict, conditions: dict, signer, recorded, now: datetime) -> None:
    row.delivery_status = values["delivery_status"]
    row.coverage_status = values["coverage_status"]
    row.coverage_name = values["coverage_name"]
    row.coverage_number = values["coverage_number"]
    row.coverage_phone = values["coverage_phone"]
    row.coverage_address = values["coverage_address"]
    row.conditions_json = json.dumps(conditions, ensure_ascii=False)
    row.conditions_notes = values["conditions_notes"]
    row.surgeries = values["surgeries"]
    row.traumas = values["traumas"]
    row.fractures = values["fractures"]
    row.relevant_history = values["relevant_history"]
    row.history_notes = values["history_notes"]
    row.allergies = values["allergies"]
    row.allergy_detail = values["allergy_detail"]
    row.allergy_avoidance = values["allergy_avoidance"]
    row.coagulation = values["coagulation"]
    row.medication = values["medication"]
    row.medication_detail = values["medication_detail"]
    row.treatment = values["treatment"]
    row.treatment_detail = values["treatment_detail"]
    row.blood_group = values["blood_group"]
    row.blood_rh = values["blood_rh"]
    row.vaccines = values["vaccines"]
    row.missing_vaccines = values["missing_vaccines"]
    row.vaccine_notes = values["vaccine_notes"]
    row.signer_guardian_id = signer
    row.recorded_on = recorded
    source = values["source"]
    if source in {"papel", "carga_manual"}:
        row.source = source
    if row.created_at is None:
        row.created_at = now


def confirm_reception(session: Session, person_id: int, form, upload, data_dir) -> tuple[str, object]:
    """Guarda una copia si viene y solo marca la recepción cuando la operadora lo confirma."""

    from akua.services.documents import add_document

    season_raw = (form.get("season_id") or "").strip()
    season = _season(session, season_raw) if season_raw else session.scalar(
        select(Season).where(Season.is_current.is_(True))
    )
    if season is None:
        return "No hay una temporada para esta ficha.", None
    action = (form.get("accion") or "guardar").strip()
    origin = (form.get("origen_archivo") or "").strip()
    path = None
    stored = None
    has_file = upload is not None and bool(getattr(upload, "filename", ""))
    if "modo" in form:
        mode=form.get("modo")
        if (not season.is_current or not season_raw or mode not in ("papel","digital","existente")
            or action not in ("guardar","confirmar") or form.get("kind")!="ficha_firmada"):
            return "Revisá la temporada y el tipo de recepción.",None
        if mode=="existente" and (has_file or action!="confirmar"):
            return "Elegí una ficha que ya esté guardada.",None
        if not has_file and (mode=="digital" or action=="guardar"):
            return "Elegí la copia firmada que querés adjuntar.",None
        form=dict(form)
        origin="existente" if mode=="existente" else "nuevo"
        form["reception_kind"]=("papel_y_copia" if has_file else "papel") if mode=="papel" else "copia_digital"
        if action=="confirmar":
            if form.get("confirmo_recepcion")!="1":
                return "Confirmá el chico, la temporada y la firma requerida.",None
            for key in ("confirma_chico","confirma_temporada","confirma_firma"):
                form[key]="1"
            _,error=_recorded(form.get("recorded_on",""))
            if error:
                return error,None
            if form.get("signer_id") and _signer(session,person_id,form["signer_id"]) is False:
                return "Elegí un tutor vinculado a este chico.",None
    if origin == "existente":
        has_file = False
    if has_file:
        message, path, stored = add_document(session, data_dir, person_id, form, upload)
        if message:
            return message, path
    if action != "confirmar":
        return "", path
    checks = all(form.get(key) == "1" for key in ("confirma_chico", "confirma_temporada", "confirma_firma"))
    if not checks:
        return (
            "Para confirmar la recepción hay que verificar el chico, la temporada y la firma. "
            "El archivo, si lo había, quedó guardado sin marcar la ficha como recibida.",
            path,
        )
    posted_signer = (form.get("signer_id") or "").strip()
    resolved_signer = None
    if posted_signer:
        resolved_signer = _signer(session, person_id, posted_signer)
        if resolved_signer is False:
            return "Elegí un tutor vinculado a este chico.", path
    kind = (form.get("reception_kind") or "").strip()
    if kind not in RECEPTION_LABELS or not kind:
        return "Elegí si es un original en papel, una copia digital o ambos.", path
    recorded, date_error = _recorded(form.get("recorded_on") or "")
    if date_error:
        return date_error, path
    support_id = stored.id if stored is not None else None
    use_existing = origin == "existente" or (origin != "nuevo" and support_id is None)
    if use_existing and kind in {"copia_digital", "papel_y_copia"}:
        raw_doc = (form.get("document_id") or "").strip()
        support_id = int(raw_doc) if raw_doc.isdigit() else None
    if kind in {"copia_digital", "papel_y_copia"}:
        from akua.models import StoredDocument

        document = session.get(StoredDocument, support_id) if support_id else None
        if (
            document is None
            or document.person_id != person_id
            or document.season_id != season.id
            or document.status != "activo"
            or document.kind != "ficha_firmada"
        ):
            return "La copia tiene que ser una ficha firmada de este chico y de esta temporada.", path
        support_id = document.id
    else:
        support_id = None
    now = datetime.now(timezone.utc)
    row = _row_for(session, person_id, season.id)
    if row is None:
        row = HealthForm(
            person_id=person_id,
            season_id=season.id,
            created_at=now,
            updated_at=now,
            source="papel",
            delivery_status="sin_informar",
            content_state="sin_cargar",
        )
        session.add(row)
        session.flush()
    row.delivery_status = "recibida"
    row.recorded_on = recorded
    row.reception_kind = kind
    row.support_document_id = support_id
    if resolved_signer:
        row.signer_guardian_id = resolved_signer
    row.updated_at = now
    _remember(session, row, _stored_conditions(row), now, "recepcion")
    return "", path


def release_support(session: Session, document, *, replaced: bool) -> None:
    """Un archivo nuevo no queda verificado. El papel ya confirmado se conserva."""

    forms = list(
        session.scalars(select(HealthForm).where(HealthForm.support_document_id == document.id))
    )
    now = datetime.now(timezone.utc)
    for row in forms:
        if row.season_id != document.season_id:
            row.support_document_id = None
        elif row.reception_kind == "papel_y_copia":
            row.reception_kind = "papel"
            row.support_document_id = None
        elif row.reception_kind == "copia_digital" and row.delivery_status == "recibida":
            row.delivery_status = "no_entregada"
            row.reception_kind = ""
            row.support_document_id = None
        else:
            row.support_document_id = None
        row.updated_at = now
        _remember(session, row, _stored_conditions(row), now, "reemplazo" if replaced else "retiro")


def _snapshot(row: HealthForm, conditions: dict, change_kind: str) -> dict:
    return {
        "snapshot_version": 2,
        "change_kind": change_kind,
        "health_form_id": row.id,
        "season_id": row.season_id,
        "delivery_status": row.delivery_status,
        "reception_kind": row.reception_kind or "",
        "support_document_id": row.support_document_id,
        "content_state": row.content_state,
        "coverage_status": row.coverage_status,
        "coverage_name": row.coverage_name,
        "coverage_number": row.coverage_number,
        "coverage_phone": row.coverage_phone,
        "coverage_address": row.coverage_address,
        "conditions": conditions,
        "conditions_notes": row.conditions_notes,
        "surgeries": row.surgeries,
        "traumas": row.traumas,
        "fractures": row.fractures,
        "relevant_history": row.relevant_history,
        "history_notes": row.history_notes,
        "allergies": row.allergies,
        "allergy_detail": row.allergy_detail,
        "allergy_avoidance": row.allergy_avoidance,
        "coagulation": row.coagulation,
        "medication": row.medication,
        "medication_detail": row.medication_detail,
        "treatment": row.treatment,
        "treatment_detail": row.treatment_detail,
        "blood_group": row.blood_group,
        "blood_rh": row.blood_rh,
        "vaccines": row.vaccines,
        "missing_vaccines": row.missing_vaccines,
        "vaccine_notes": row.vaccine_notes,
        "signer_guardian_id": row.signer_guardian_id,
        "recorded_on": row.recorded_on.isoformat() if row.recorded_on else "",
        "source": row.source,
    }


def _remember(session: Session, row: HealthForm, conditions: dict, now: datetime, change_kind: str) -> None:
    session.add(
        HealthRevision(
            health_form_id=row.id,
            saved_at=now,
            snapshot=json.dumps(_snapshot(row, conditions, change_kind), ensure_ascii=False),
        )
    )


def _stored_conditions(row: HealthForm) -> dict:
    try:
        parsed = json.loads(row.conditions_json or "{}")
    except json.JSONDecodeError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return parsed


def _summary(values: dict) -> tuple[tuple[str, str], ...]:
    rows = [
        ("Cobertura", COVERAGE_LABELS.get(values.get("coverage_status", ""), "Sin informar")),
        ("Alergias", _declared(values, "allergies", "allergy_detail", "allergy_avoidance")),
        ("Medicación", _declared(values, "medication", "medication_detail")),
        ("Tratamiento", _declared(values, "treatment", "treatment_detail")),
        ("Coagulación", answer_label(values.get("coagulation", "sin_informar"))),
        ("Vacunas completas", _declared(values, "vaccines", "missing_vaccines")),
        ("Grupo sanguíneo", values.get("blood_group") or "Sin informar"),
        ("Factor Rh", RH_LABELS.get(values.get("blood_rh") or "", "Sin informar")),
    ]
    if values.get("coverage_status") == "informada":
        rows.insert(1, ("Obra social", values.get("coverage_name") or "Sin informar"))
    history = (values.get("relevant_history") or "").strip()
    rows.append(("Antecedentes relevantes", history or "Sin informar"))
    reported=[label for key,label in CONDITIONS if values["conditions"].get(key)=="si"]
    if reported:
        rows.append(("Enfermedades declaradas",", ".join(reported)))
    if values.get("vaccines")=="no" and values.get("missing_vaccines"):
        rows.append(("Vacunas faltantes",values["missing_vaccines"]))
    return tuple(rows)


def _declared(values: dict, key: str, *details: str) -> str:
    code = values.get(key) or "sin_informar"
    if code != "si":
        return answer_label(code)
    extra = [values.get(item, "").strip() for item in details if (values.get(item) or "").strip()]
    if extra:
        return "Sí · " + " · ".join(extra)
    return "Sí"


def _pending(values: dict) -> str:
    pending = sum(1 for code, _label in CONDITIONS if values["conditions"].get(code, "sin_informar") == "sin_informar")
    pending += sum(1 for key in _TRI_FIELDS if values.get(key, "sin_informar") == "sin_informar")
    if values.get("coverage_status", "sin_informar") == "sin_informar":
        pending += 1
    if not pending:
        return ""
    if pending == 1:
        return "Queda una respuesta sin informar."
    return f"Quedan {pending} respuestas sin informar."


def _sheet_review(session: Session, person_id: int, row: HealthForm | None, sheet: MedicalSheet | None) -> str:
    if row is not None or sheet is None:
        return ""
    if sheet.delivery_status in ("", "sin_informar") and sheet.recorded_on is None:
        return ""
    other = session.scalar(select(HealthForm.id).where(HealthForm.person_id == person_id))
    if other is not None:
        return ""
    return (
        "Hay un estado médico guardado sin una temporada identificada. "
        "No se aplica a esta ficha y quedó para revisión."
    )


def _stamp(value: datetime) -> str:
    if value is None:
        return ""
    try:
        return value.strftime("%d/%m/%Y %H:%M")
    except (AttributeError, ValueError):
        return format_date(value) or ""
