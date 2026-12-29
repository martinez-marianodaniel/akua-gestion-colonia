"""Destinos externos. Solo las invitaciones médicas llevan un mensaje."""

import re
import webbrowser
from urllib.parse import quote, urlencode

import phonenumbers as phones
from sqlalchemy import text


def whatsapp_number(raw, *, allow_international=False):
    if not raw or not re.fullmatch(r"[0-9 +().-]+", raw):
        return ""
    digits = re.sub("[^0-9]", "", raw)
    if not raw.strip().startswith("+") and digits.startswith("54") and len(digits) in (12, 13):
        raw = "+" + digits
    try:
        number = phones.parse(raw, "AR")
        if number.country_code != 54:
            # Contacto directo fuera de Argentina solo con prefijo internacional
            # explícito y todos los dígitos ya presentes en el campo elegido.
            if not allow_international or not (raw.startswith("+") or digits.startswith("00")):
                return ""
            canonical = phones.format_number(number, phones.PhoneNumberFormat.E164)[1:]
            if (digits.removeprefix("00") != canonical or not phones.is_valid_number(number)
                    or phones.number_type(number) not in (phones.PhoneNumberType.MOBILE,
                                                          phones.PhoneNumberType.FIXED_LINE_OR_MOBILE)):
                return ""
            return canonical
        if len(digits) < 10 or not phones.is_valid_number_for_region(number, "AR"):
            return ""
        # Con diez dígitos locales la biblioteca supone una línea fija.
        # Proponer el formato de celular para WhatsApp sin editar al tutor.
        national = str(number.national_number)
        if len(national) == 10:
            number = phones.parse("+549" + national, None)
        if not phones.is_valid_number_for_region(number, "AR") or phones.number_type(number) not in (
            phones.PhoneNumberType.MOBILE,
            phones.PhoneNumberType.FIXED_LINE_OR_MOBILE,
        ):
            return ""
        return phones.format_number(number, phones.PhoneNumberFormat.E164)[1:]
    except phones.NumberParseException:
        return ""


def direct_channels(guardian):
    """Un destino por campo, sin cambiar los valores que se muestran o guardan."""
    result = {}
    for field in ("phone_1", "phone_2"):
        raw = (getattr(guardian, field) or "").strip()
        # Exigir el número nacional completo. No inferir el área ni el abonado.
        if re.fullmatch(r"\+?[0-9 ().-]+", raw):
            number = whatsapp_number(raw, allow_international=True)
            if number:
                # Una clave vacía identifica el duplicado sin habilitar otra acción.
                result[field] = "" if number == result.get("phone_1") else number

    email = guardian.email or ""
    local, _, domain = email.partition("@")
    if (len(email) <= 120 and len(local) <= 64 and not local.startswith(".")
            and not local.endswith(".") and ".." not in local
            and re.fullmatch(r"[a-zA-Z0-9.!$'*+_~=-]+", local)
            and re.fullmatch(r"(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}", domain)):
        result["email"] = email
    return result


def direct_url(guardian, field, expected):
    """Revalidar el destino seleccionado. Nunca sustituirlo por otro disponible."""
    address = direct_channels(guardian).get(field)
    if not address or expected != address:
        raise ValueError("El contacto cambió o ya no está disponible. Actualizá la vista.")
    if field == "email":
        return "https://mail.google.com/mail/?" + urlencode(dict(view="cm", fs="1", to=address))
    return "https://wa.me/" + address


def open_external(link):
    try:
        return webbrowser.open_new_tab(link)
    except (webbrowser.Error, OSError):
        return False


def contacts(person):
    result = []
    for link in sorted(person.guardian_links, key=lambda l: not l.is_primary):
        g = link.guardian
        email = (
            g.email
            if g.email and re.fullmatch(r"[^\s@,;<>?&#]+@[^\s@,;<>?&#]+\.[a-zA-Z]{2,}", g.email)
            else ""
        )
        for n, raw in enumerate([g.phone_1, g.phone_2]):
            if n and not raw:
                continue
            result.append(
                dict(
                    key=f"{g.id}-{n}",
                    id=g.id,
                    name=g.full_name,
                    primary=link.is_primary,
                    alt=n,
                    raw=raw,
                    phone=whatsapp_number(raw),
                    email=email,
                )
            )
    return result


def invitation(db, sid, pid):
    return db.execute(
        text("SELECT * FROM invitations WHERE person_id=:p AND season_id=:s"), dict(p=pid, s=sid)
    ).first()


def message(url, code):
    # El modelo precompleta exclusivamente la pregunta Código. El enlace
    # antiguo sigue funcionando con el código separado.
    prefilled = url.endswith("=AKUA") and "entry." in url
    if prefilled:
        url = url.removesuffix("AKUA") + code
    instruction = "" if prefilled else f"Ingresen el código {code}. "
    return (
        f"¡Hola! Somos de AKUA. ¿Podrían completar la ficha médica de la colonia de verano en este enlace?\n{url}\n"
        f"{instruction}La ficha se firma por separado en AKUA. ¡Gracias!"
    )


def external(channel, contact, body):
    if channel == "whatsapp" and contact["phone"]:
        return "https://wa.me/" + contact["phone"] + "?" + urlencode({"text": body}, quote_via=quote)
    if channel == "gmail" and contact["email"]:
        return "https://mail.google.com/mail/?" + urlencode(
            dict(view="cm", fs="1", to=contact["email"], su="Colonia de verano · AKUA", body=body)
        )
    raise ValueError("Falta un medio de contacto válido.")
