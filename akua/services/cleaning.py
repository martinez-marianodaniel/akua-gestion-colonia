"""Lectura de formularios. No completa datos que la operadora dejó vacíos."""

from __future__ import annotations

import re
from datetime import date

from akua.services.labels import MODALITY_LABELS, RELATIONSHIP_LABELS, SHIFT_LABELS
from akua.text_norm import compact_alnum

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_EARLIEST_BIRTH = date(1990, 1, 1)
_RANGE_MODALITIES = frozenset({"semana", "quincena"})


def collapse(value: str) -> str:
    return " ".join(value.split())


def empty_to_none(value: str) -> str | None:
    cleaned = value.strip()
    return cleaned or None


def parse_money(raw: str, *, allow_zero: bool = False) -> int | None:
    """Lee un importe argentino en centavos.

    El punto separa miles y la coma, los centavos. `1.50` y `1,500` se
    rechazan porque no se puede saber si el separador es decimal o de miles.
    Vacío devuelve None. Cero solo se acepta si el acuerdo puede ser sin cargo.
    """

    text = raw.strip().replace("$", "").replace(" ", "").replace("\u00a0", "")
    if not text:
        return None
    if any(ch not in "0123456789.," for ch in text) or text.count(",") > 1:
        raise ValueError
    if "," in text and "." in text:
        if text.rfind(",") < text.rfind("."):
            raise ValueError
        pesos, cents = text.rsplit(",", 1)
        value = _with_cents(_thousands(pesos), cents)
    elif "," in text:
        pesos, cents = text.rsplit(",", 1)
        if not pesos.isdigit() or len(cents) == 3:
            raise ValueError
        value = _with_cents(pesos, cents)
    elif "." in text:
        if not _is_thousands(text):
            raise ValueError
        value = int(text.replace(".", "")) * 100
    else:
        if not text.isdigit():
            raise ValueError
        value = int(text) * 100
    if value < 0 or (value == 0 and not allow_zero):
        raise ValueError
    return value


def _with_cents(pesos: str, cents: str) -> int:
    if not pesos.isdigit() or not cents.isdigit() or not 1 <= len(cents) <= 2:
        raise ValueError
    return int(pesos) * 100 + int(cents.ljust(2, "0"))


def _is_thousands(text: str) -> bool:
    parts = text.split(".")
    if len(parts) < 2 or not parts[0].isdigit() or not 1 <= len(parts[0]) <= 3:
        return False
    return all(part.isdigit() and len(part) == 3 for part in parts[1:])


def _thousands(text: str) -> str:
    if "." not in text:
        if not text.isdigit():
            raise ValueError
        return text
    if not _is_thousands(text):
        raise ValueError
    return text.replace(".", "")


def parse_iso_date(raw: str) -> date | None:
    text = raw.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError from exc


def _optional_dni(raw: str) -> tuple[str | None, str | None]:
    if not raw.strip():
        return None, None
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) not in {7, 8}:
        return None, "El DNI tiene que tener 7 u 8 números."
    return digits, None


def _name(raw: str, limit: int) -> str:
    return collapse(raw)[:limit]


def validate_person(form, *, require_dni: bool = True) -> tuple[dict, dict[str, str]]:
    errors: dict[str, str] = {}
    first = _name(form.get("first_name") or "", 80)
    last = _name(form.get("last_name") or "", 80)
    if not compact_alnum(first):
        errors["first_name"] = "El nombre es obligatorio."
    if not compact_alnum(last):
        errors["last_name"] = "El apellido es obligatorio."
    dni_raw = form.get("dni") or ""
    dni_digits = "".join(ch for ch in dni_raw if ch.isdigit())
    dni = None
    if require_dni and not dni_raw.strip():
        errors["dni"] = "El DNI es obligatorio."
    elif dni_raw.strip():
        if len(dni_digits) not in {7, 8}:
            errors["dni"] = "El DNI tiene que tener 7 u 8 números."
        else:
            dni = dni_digits
    birth = _optional_date(form.get("birth_date") or "", "birth_date", errors, birth=True)
    address = empty_to_none(form.get("address") or "")
    if address and len(address) > 160:
        errors["address"] = "El domicilio es demasiado largo."
        address = address[:160]
    notes = (form.get("notes") or "").strip()
    if len(notes) > 2000:
        errors["notes"] = "Las observaciones superan el máximo de 2000 caracteres."
        notes = notes[:2000]
    avatar_choice = None
    if "avatar_choice" in form:
        avatar_choice = (form.get("avatar_choice") or "").strip()
        if avatar_choice not in {"", "chico", "chica", "neutro"}:
            errors["avatar_choice"] = "Elegí chico, chica o neutro."
            avatar_choice = ""
    cleaned = {
        "first_name": first,
        "last_name": last,
        "dni": dni,
        "birth_date": birth,
        "address": address,
        "notes": notes,
    }
    if avatar_choice is not None:
        cleaned["avatar_choice"] = avatar_choice
    return cleaned, errors


_TUTOR_KEYS = (
    "name",
    "kinship",
    "occupation",
    "phone",
    "phone_2",
    "email",
    "dni",
    "primary",
    "guardian_id",
)


def tutor_prefixes(form) -> list[str]:
    indexes = set()
    for key in form.keys():
        match = re.match(r"^tutor_(\d+)_", key)
        if match:
            indexes.add(int(match.group(1)))
    return ["tutor_", *[f"tutor_{index}_" for index in sorted(indexes)]]


def blank_tutor_block(prefix: str = "tutor_") -> dict[str, str]:
    block = {"prefix": prefix}
    for key in _TUTOR_KEYS:
        block[f"{prefix}{key}"] = ""
    return block


def posted_tutor_blocks(form) -> list[dict[str, str]]:
    blocks: list[dict[str, str]] = []
    for prefix in tutor_prefixes(form):
        block = blank_tutor_block(prefix)
        for key in _TUTOR_KEYS:
            block[f"{prefix}{key}"] = form.get(f"{prefix}{key}") or ""
        filled = any(block[f"{prefix}{key}"] for key in _TUTOR_KEYS)
        if prefix != "tutor_" and not filled:
            continue
        blocks.append(block)
    return blocks or [blank_tutor_block()]


def primary_phone_error(value: str | None) -> str:
    """Solo para contactos manuales. Se guarda el formato ingresado."""
    raw = (value or "").strip()
    if not raw:
        return "Completá al menos un teléfono del tutor."
    number = re.split(r"(?:int\.?|ext\.?|x)", raw, maxsplit=1, flags=re.I)[0]
    digits = re.sub("[^0-9]", "", number)
    if (len(raw) > 40 or not re.fullmatch(r"\+?[0-9\s()./–-]+(?:\s*(?:int\.?|ext\.?|x)\s*[0-9]+)?", raw, re.I)
            or len(digits) < 6):
        return "Revisá el teléfono. Incluí al menos seis dígitos, con el prefijo si corresponde."
    if raw.startswith("+") or digits.startswith("00"):
        international = digits if raw.startswith("+") else digits[2:]
        minimum = 13 if international.startswith("549") else 12 if international.startswith("54") else 7
        if not minimum <= len(international) <= 15:
            return "Revisá el teléfono internacional. Indicá el número completo."
    return ""


def validate_tutor(form, *, prefix: str = "tutor_", manual: bool = False) -> tuple[dict | None, dict[str, str]]:
    """None significa que no se cargó un tutor. Un campo suelto sí es un error."""

    name = _name(form.get(f"{prefix}name") or "", 120)
    kinship = (form.get(f"{prefix}kinship") or "").strip()
    occupation = empty_to_none(form.get(f"{prefix}occupation") or "")
    phone = (form.get(f"{prefix}phone") or "").strip()
    phone_2 = (form.get(f"{prefix}phone_2") or "").strip()
    email_raw = form.get(f"{prefix}email") or ""
    dni_raw = form.get(f"{prefix}dni") or ""
    touched = any((name, kinship, occupation, phone, phone_2, email_raw.strip(), dni_raw.strip()))
    if not touched:
        return None, {}
    errors: dict[str, str] = {}
    if not compact_alnum(name):
        errors[f"{prefix}name"] = "El nombre del tutor es obligatorio."
    if kinship not in RELATIONSHIP_LABELS:
        errors[f"{prefix}kinship"] = "Elegí el parentesco."
    if occupation and len(occupation) > 80:
        errors[f"{prefix}occupation"] = "La ocupación es demasiado larga."
        occupation = occupation[:80]
    phone_clean = _phone(phone, f"{prefix}phone", errors)
    if manual:
        first_error, second_error = primary_phone_error(phone), primary_phone_error(phone_2)
        if first_error and second_error:
            errors[f"{prefix}phone"] = first_error if phone or not phone_2 else second_error
    phone_2_clean = _phone(phone_2, f"{prefix}phone_2", errors)
    email = _optional_email(email_raw, errors, key=f"{prefix}email")
    dni, dni_error = _optional_dni(dni_raw)
    if dni_error:
        errors[f"{prefix}dni"] = dni_error
    cleaned = {
        "full_name": name,
        "kinship": kinship,
        "occupation": occupation,
        "phone_1": phone_clean,
        "phone_2": phone_2_clean,
        "email": email,
        "dni": dni,
        "is_primary": (form.get(f"{prefix}primary") or "") == "1",
    }
    return cleaned, errors


def collect_tutors(form) -> tuple[list[dict], dict[str, str]]:
    """Lee todos los bloques del alta. Un bloque vacío no cuenta."""

    prepared: list[dict] = []
    errors: dict[str, str] = {}
    seen_dni: set[str] = set()
    seen_guardian: set[int] = set()
    primaries: list[dict] = []
    for prefix in tutor_prefixes(form):
        guardian_raw = (form.get(f"{prefix}guardian_id") or "").strip()
        if guardian_raw:
            if not guardian_raw.isascii() or not guardian_raw.isdigit() or len(guardian_raw) > 18:
                errors[f"{prefix}guardian_id"] = "Ese tutor no es válido."
                continue
            guardian_id = int(guardian_raw)
            if guardian_id in seen_guardian:
                errors[f"{prefix}guardian_id"] = "Ese tutor ya está en este formulario."
                continue
            seen_guardian.add(guardian_id)
            kinship = (form.get(f"{prefix}kinship") or "").strip()
            if kinship not in RELATIONSHIP_LABELS:
                errors[f"{prefix}kinship"] = "Elegí el parentesco."
            item = {
                "prefix": prefix,
                "guardian_id": guardian_id,
                "kinship": kinship,
                "is_primary": (form.get(f"{prefix}primary") or "") == "1",
            }
            prepared.append(item)
            if item["is_primary"]:
                primaries.append(item)
            continue
        cleaned, block_errors = validate_tutor(form, prefix=prefix, manual=True)
        errors.update(block_errors)
        if cleaned is None or block_errors:
            continue
        dni = cleaned.get("dni")
        if dni and dni in seen_dni:
            errors[f"{prefix}dni"] = "Ese DNI está repetido en este formulario."
            continue
        if dni:
            seen_dni.add(dni)
        item = {**cleaned, "prefix": prefix, "guardian_id": None}
        prepared.append(item)
        if item["is_primary"]:
            primaries.append(item)
    if len(primaries) > 1:
        for extra in primaries[1:]:
            errors[f"{extra['prefix']}primary"] = "Solo puede haber un contacto principal."
    return prepared, errors


def validate_enrollment(form, catalog: dict) -> tuple[dict, dict[str, str]]:
    errors: dict[str, str] = {}
    season = _choice(form.get("season_id"), catalog["seasons"])
    group = _choice(form.get("group_id"), catalog["groups"])
    if season is None:
        errors["season_id"] = "Elegí la temporada."
    if group is None:
        errors["group_id"] = "Elegí el grupo."
    shift = (form.get("shift") or "").strip()
    modality = (form.get("modality") or "").strip()
    if shift not in SHIFT_LABELS:
        errors["shift"] = "Elegí el turno."
    if modality not in MODALITY_LABELS:
        errors["modality"] = "Elegí la modalidad."
    period = None
    if modality == "temporada":
        period = None
    elif modality in MODALITY_LABELS:
        period = _choice(form.get("period_id"), catalog["periods"])
        if period is None or (season is not None and period.season_id != season.id):
            errors["period_id"] = "Elegí el período de esa temporada."
    try:
        agreed = parse_money(form.get("agreed_total") or "", allow_zero=True)
    except ValueError:
        agreed = None
        errors["agreed_total"] = (
            "Usá un importe como 1.500,50. Dejalo vacío si todavía no está definido, o escribí 0 si el acuerdo es sin cargo."
        )
    starts = _optional_date(form.get("starts_on") or "", "starts_on", errors)
    ends = _optional_date(form.get("ends_on") or "", "ends_on", errors)
    if modality == "dia":
        errors.pop("ends_on", None)
        ends = starts
        if starts is None and "starts_on" not in errors:
            errors["starts_on"] = "Elegí la fecha."
        if starts and period is not None and "starts_on" not in errors:
            if starts < period.starts_on or starts > period.ends_on:
                errors["starts_on"] = "Esa fecha queda fuera del período elegido."
    elif modality in _RANGE_MODALITIES:
        if (starts is None or ends is None) and "starts_on" not in errors and "ends_on" not in errors:
            errors["starts_on"] = "Para semana o quincena hacen falta las dos fechas."
        if starts and ends and ends < starts and "ends_on" not in errors:
            errors["ends_on"] = "La fecha de fin no puede ser anterior a la de inicio."
        if (
            starts
            and ends
            and ends >= starts
            and period is not None
            and "starts_on" not in errors
            and "ends_on" not in errors
        ):
            if starts < period.starts_on or ends > period.ends_on:
                errors["starts_on"] = "Esas fechas quedan fuera del período elegido."
    elif modality in {"mes", "temporada"}:
        errors.pop("starts_on", None)
        errors.pop("ends_on", None)
        starts = None
        ends = None
    notes = (form.get("notes") or "").strip()
    if len(notes) > 500:
        errors["notes"] = "Las observaciones superan el máximo de 500 caracteres."
        notes = notes[:500]
    cleaned = {
        "season": season,
        "group": group,
        "period": period,
        "shift": shift,
        "modality": modality,
        "agreed_total_cents": agreed,
        "starts_on": starts,
        "ends_on": ends,
        "notes": notes,
    }
    return cleaned, errors


def _choice(raw, rows):
    text = (raw or "").strip()
    if not text.isdigit():
        return None
    wanted = int(text)
    for row in rows:
        if row.id == wanted:
            return row
    return None


def _optional_date(raw: str, key: str, errors: dict[str, str], *, birth: bool = False) -> date | None:
    try:
        value = parse_iso_date(raw)
    except ValueError:
        errors[key] = "La fecha no es válida."
        return None
    if value is None:
        return None
    if birth and (value > date.today() or value < _EARLIEST_BIRTH):
        errors[key] = "Revisá la fecha de nacimiento. Si todavía no está, dejala vacía."
        return None
    return value


def _optional_email(raw: str, errors: dict[str, str], *, key: str = "email") -> str | None:
    text = raw.strip().lower()
    if not text:
        return None
    if len(text) > 120 or _EMAIL.fullmatch(text) is None:
        errors[key] = "El correo no tiene un formato válido. Si no está, dejalo vacío."
        return None
    return text


def _phone(raw: str, key: str, errors: dict[str, str]) -> str | None:
    text = raw.strip()
    if not text:
        return None
    if len(text) > 40:
        errors[key] = "El teléfono es demasiado largo."
        return text[:40]
    return text
