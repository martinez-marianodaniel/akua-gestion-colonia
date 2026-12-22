"""El mensaje externo solo contiene texto institucional, enlace y código opaco."""

import re
from urllib.parse import quote, urlencode

import phonenumbers as phones
from sqlalchemy import text


def whatsapp_number(raw):
    if not raw or not re.fullmatch(r"[0-9 +().-]+", raw):
        return ""
    digits = re.sub("[^0-9]", "", raw)
    if not raw.strip().startswith("+") and digits.startswith("54") and len(digits) in (12, 13):
        raw = "+" + digits
    try:
        number = phones.parse(raw, "AR")
        if number.country_code != 54 or not phones.is_valid_number_for_region(number, "AR"):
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
