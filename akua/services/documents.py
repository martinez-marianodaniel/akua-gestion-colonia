"""Copia privada de documentos. El nombre del archivo no sale del usuario."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from akua.models import HealthForm, Season, StoredDocument
from akua.services.file_check import check_upload
from akua.services.format import format_date

KINDS: tuple[tuple[str, str], ...] = (
    ("ficha_firmada", "Ficha médica firmada"),
    ("certificado", "Certificado médico"),
    ("autorizacion", "Autorización"),
    ("otro", "Otro documento"),
)
KIND_LABELS = dict(KINDS)
STATUS_LABELS = {
    "activo": "Vigente",
    "retirado": "Retirado",
    "reemplazado": "Reemplazado",
}
_SAFE_NAME = re.compile(r"^[0-9a-f]{32}\.(pdf|jpg|png)$")
_MAX_BYTES = 8 * 1024 * 1024


class DocumentError(Exception):
    pass


@dataclass(frozen=True)
class DocumentRow:
    id: int
    kind: str
    kind_label: str
    description: str
    notes: str
    label: str
    added_label: str
    status: str
    status_label: str
    current: bool
    media_type: str | None
    physical: bool
    received: str
    signer: str
    signature: str
    attached: str
    season_id: int
    season_label: str
    supports_reception: bool


def list_documents(session: Session, person_id: int) -> list[DocumentRow]:
    rows = list(
        session.scalars(
            select(StoredDocument)
            .where(StoredDocument.person_id == person_id)
            .order_by(StoredDocument.id.desc())
        )
    )
    seasons = dict(session.execute(select(Season.id, Season.name)).all())
    support_ids = {
        item
        for item in session.scalars(
            select(HealthForm.support_document_id).where(
                HealthForm.person_id == person_id,
                HealthForm.support_document_id.is_not(None),
                HealthForm.delivery_status == "recibida",
            )
        )
        if item is not None
    }
    return [
        _view(row, seasons.get(row.season_id, ""), row.id in support_ids)
        for row in rows
    ]


def add_document(session: Session, data_dir: Path, person_id: int, form, upload) -> tuple[str, Path | None, StoredDocument | None]:
    season, season_error = _season_for(session, form)
    if season_error:
        return season_error, None, None
    kind = (form.get("kind") or "").strip()
    if kind not in KIND_LABELS:
        return "Elegí el tipo de documento.", None, None
    description = _clip(form.get("description") or "", 200)
    notes = _clip(form.get("notes") or "", 500)
    if description is None or notes is None:
        return "La descripción o las observaciones son demasiado largas.", None, None
    medium = form.get("medium", "digital")
    if medium not in ("papel", "digital", "ambos"):
        return "Elegí cómo se recibió el documento.", None, None
    if kind=="ficha_firmada" and "medium" in form:
        return "Registrá la ficha firmada desde Ficha médica para verificar la recepción.", None, None
    received = (form.get("received_on") or "").strip()
    signer = _clip(form.get("signer") or "", 120)
    signature = form.get("signature", "sin_informar")
    if signer is None or signature not in ("sin_informar", "pendiente", "verificada"):
        return "Revisá quién firmó y el estado de la firma.", None, None
    if not received and (medium!="digital" or signature!="sin_informar" or signer):
        return "Indicá la fecha de recepción del documento.", None, None
    try:
        day = date.fromisoformat(received) if received else None
    except ValueError:
        return "Revisá la fecha de recepción.", None, None
    if day and day>date.today():
        return "La fecha de recepción no puede ser posterior a hoy.", None, None
    if kind=="ficha_firmada" and (day or signer or signature!="sin_informar"):
        return "La firma se verifica desde Ficha médica.", None, None
    if medium=="papel" and getattr(upload, "filename", ""):
        return "Para adjuntar el archivo, elegí Documento físico con copia digital.", None, None
    now = datetime.now(timezone.utc)
    row = StoredDocument(person_id=person_id, season_id=season.id, kind=kind,
        description=description, notes=notes, physical=int(medium!="digital"),
        received_on=day, signer=signer, signature=signature, status="activo",
        created_at=now, updated_at=now)
    path = None
    if medium!="papel":
        error, path = _save_copy(data_dir, row, upload)
        if error:
            return error, None, None
    session.add(row)
    try:
        session.flush()
    except Exception:
        discard_file(path)
        raise
    return "", path, row


def _save_copy(data_dir, row, upload):
    read = _read_upload(upload)
    if isinstance(read, str):
        return read, None
    payload, suffix, media = read
    name = f"{uuid4().hex}.{suffix}"
    folder = _folder(data_dir, row.person_id)
    path = folder / name
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if folder.resolve()!=folder.absolute():
            return "Revisá la carpeta de documentos.", None
        if path.exists():
            raise FileExistsError
        path.write_bytes(payload)
    except FileExistsError:
        return "No se pudo reservar el archivo.", None
    except OSError:
        discard_file(path)
        return "No se pudo guardar el archivo.", None
    row.stored_name, row.media_type, row.byte_size = name, media, len(payload)
    row.label = _label(upload)
    row.updated_at = row.attached_at = datetime.now(timezone.utc)
    return "", path


def attach_copy(session, data_dir, person_id, document_id, upload):
    row = _owned(session, person_id, document_id)
    if (not row or row.status!="activo" or not row.physical
            or row.stored_name or row.kind=="ficha_firmada"):
        return "Este documento no admite agregar una copia.", None
    return _save_copy(data_dir, row, upload)


def replace_document(
    session: Session, data_dir: Path, person_id: int, document_id: int, form, upload
) -> tuple[str, Path | None]:
    if form.get("confirmo") != "1":
        return "Confirmá el reemplazo para continuar.", None
    current = _owned(session, person_id, document_id)
    if current is None or current.status != "activo" or not current.stored_name:
        return "Ese documento no se puede reemplazar.", None
    posted = {
        "kind": (form.get("kind") or current.kind).strip(),
        "description": form.get("description") or "",
        "notes": form.get("notes") or "",
        "season_id": (form.get("season_id") or str(current.season_id)).strip(),
    }
    if posted["kind"]!=current.kind or posted["season_id"]!=str(current.season_id):
        return "El reemplazo debe conservar el tipo y la temporada.", None
    message, path, newer = add_document(session, data_dir, person_id, posted, upload)
    if message:
        return message, path
    if newer is None or newer.id == current.id:
        return "No se pudo reemplazar el documento.", path
    if not (form.get("description") or "").strip():
        newer.description = current.description
    if not (form.get("notes") or "").strip():
        newer.notes = current.notes
    now = datetime.now(timezone.utc)
    if current.physical:
        newer.physical, newer.received_on = 1, current.received_on
        newer.signer, newer.signature = current.signer, current.signature
    current.status = "reemplazado"
    current.replaced_by_id = newer.id
    current.withdraw_reason = _clip(form.get("withdraw_reason") or "", 500) or ""
    current.updated_at = now
    from akua.services.health import release_support

    release_support(session, current, replaced=True)
    return "", path


def withdraw_document(session: Session, person_id: int, document_id: int, form) -> str:
    if form.get("confirmo") != "1":
        return "Confirmá el retiro para continuar."
    reason = " ".join((form.get("withdraw_reason") or "").split())
    if not reason:
        return "Escribí el motivo del retiro."
    if len(reason) > 500:
        return "El motivo es demasiado largo."
    current = _owned(session, person_id, document_id)
    if current is None or current.status != "activo":
        return "Ese documento no está vigente."
    current.status = "retirado"
    current.withdraw_reason = reason
    current.updated_at = datetime.now(timezone.utc)
    from akua.services.health import release_support

    release_support(session, current, replaced=False)
    return ""


def open_document(session: Session, data_dir: Path, person_id: int, document_id: int) -> tuple[StoredDocument, Path]:
    row = _owned(session, person_id, document_id)
    if row is None:
        raise DocumentError
    return row, document_path(data_dir, person_id, row.stored_name)


def document_path(data_dir: Path, person_id: int, stored_name: str) -> Path:
    if not _SAFE_NAME.fullmatch(stored_name or ""):
        raise DocumentError
    root = (Path(data_dir) / "documentos" / str(int(person_id))).resolve()
    path = (root / stored_name).resolve()
    if path.parent != root or not path.is_file():
        raise DocumentError
    return path


def discard_file(path: Path | None) -> None:
    if path is None:
        return
    try:
        if path.is_file():
            path.unlink()
    except OSError:
        return


def _owned(session: Session, person_id: int, document_id: int) -> StoredDocument | None:
    row = session.get(StoredDocument, document_id)
    if row is None or row.person_id != person_id:
        return None
    return row


def _read_upload(upload) -> tuple[bytes, str, str] | str:
    if upload is None or not getattr(upload, "filename", ""):
        return "Elegí un archivo PDF, JPG o PNG."
    data = upload.read()
    if hasattr(upload, "stream"):
        try:
            upload.stream.seek(0)
        except Exception:
            pass
    if not data:
        return "El archivo está vacío."
    if len(data) > _MAX_BYTES:
        return "El archivo supera el máximo de 8 MB."
    checked = check_upload(str(getattr(upload, "filename", "") or ""), data)
    if isinstance(checked, str):
        return checked
    suffix, media = checked
    return data, suffix, media


def _season_for(session: Session, form) -> tuple[Season | None, str]:
    raw = (form.get("season_id") or "").strip()
    if raw:
        if not raw.isdigit():
            return None, "La temporada no es válida."
        season = session.get(Season, int(raw))
        if season is None:
            return None, "Esa temporada no existe."
        return season, ""
    season = session.scalar(select(Season).where(Season.is_current.is_(True)))
    if season is None:
        return None, "No hay una temporada para asociar el documento."
    return season, ""


def _folder(data_dir: Path, person_id: int) -> Path:
    return Path(data_dir) / "documentos" / str(int(person_id))


def _label(upload) -> str:
    raw = Path(str(getattr(upload, "filename", "") or "")).name
    cleaned = " ".join(raw.replace("\x00", "").split())
    if not cleaned:
        return "Documento"
    return cleaned[:120]


def _clip(raw: str, limit: int) -> str | None:
    text = " ".join((raw or "").split())
    if len(text) > limit:
        return None
    return text


def _added(row: StoredDocument) -> str:
    stamp = row.created_at
    if stamp is None:
        return ""
    try:
        return format_date(stamp.date()) or ""
    except AttributeError:
        return ""


def _view(row: StoredDocument, season_label: str, supports_reception: bool) -> DocumentRow:
    return DocumentRow(
        id=row.id,
        kind=row.kind,
        kind_label=KIND_LABELS.get(row.kind, row.kind),
        description=row.description,
        notes=row.notes,
        label=row.label,
        added_label=_added(row),
        status=row.status,
        status_label=STATUS_LABELS.get(row.status, row.status),
        current=row.status == "activo",
        media_type=row.media_type,
        season_id=row.season_id,
        season_label=season_label,
        supports_reception=supports_reception,
        physical=bool(row.physical),
        received=format_date(row.received_on) if row.received_on else "",
        signer=row.signer,
        signature=row.signature,
        attached=format_date(row.attached_at.date()) if row.attached_at else "",
    )
