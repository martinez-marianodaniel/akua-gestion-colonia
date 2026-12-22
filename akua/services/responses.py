"""Contrato compartido para CSV y Forms API. Solo la revisión modifica legajos."""

import csv
import hashlib
import io
import json
import re
import unicodedata
from datetime import datetime

from sqlalchemy import select, text

from akua.models import Guardian, Person
from akua.services import health
from akua.services.cleaning import validate_person, validate_tutor
from akua.services.labels import RELATIONSHIP_LABELS
from akua.services.people import person_form_values, update_person
from akua.services.tutors import add_link, update_link
from akua.text_norm import compact_alnum, fold

PERSON = dict(
    first_name="Nombre",
    last_name="Apellido",
    dni="DNI",
    birth_date="Fecha de nacimiento",
    address="Domicilio",
)
FAMILY = dict(
    name="Nombre del tutor",
    kinship="Parentesco",
    phone="Teléfono del tutor",
    email="Correo del tutor",
    dni="DNI del tutor",
    phone_2="Teléfono alternativo del tutor",
    occupation="Ocupación del tutor",
)
MEDICAL = dict(
    coverage_status="Tiene cobertura",
    coverage_name="Obra social",
    coverage_number="Número de afiliado",
    coverage_phone="Teléfono de cobertura",
    coverage_address="Domicilio de cobertura",
    allergies="Alergias",
    allergy_detail="Detalle de alergias",
    allergy_avoidance="Qué evitar",
    medication="Medicación",
    medication_detail="Detalle de medicación",
    treatment="Tratamiento",
    treatment_detail="Detalle de tratamiento",
    coagulation="Problemas de coagulación",
    vaccines="Vacunas completas",
    missing_vaccines="Vacunas faltantes",
    vaccine_notes="Notas sobre vacunas",
    blood_group="Grupo sanguíneo",
    blood_rh="Factor RH",
    surgeries="Cirugías",
    traumas="Traumatismos",
    fractures="Fracturas",
    relevant_history="Antecedentes relevantes",
    history_notes="Notas de antecedentes",
    conditions_notes="Notas sobre enfermedades",
    **{"condicion_" + k: v for k, v in health.CONDITIONS},
)
LABELS = {
    "code": "Código",
    **PERSON,
    **{"tutor_" + k: v for k, v in FAMILY.items()},
    **{
        "second_" + k: v
        for k, v in zip(
            FAMILY,
            (
                "Nombre del segundo responsable",
                "Parentesco del segundo responsable",
                "Teléfono del segundo responsable",
                "Correo del segundo responsable",
                "DNI del segundo responsable",
                "Teléfono alternativo del segundo responsable",
                "Ocupación del segundo responsable",
            ),
            strict=True,
        )
    },
    **MEDICAL,
    "observations": "Observaciones",
}
YESNO = set(health._TRI_FIELDS) | {"condicion_" + k for k, _ in health.CONDITIONS}
HEADERS = {compact_alnum(v): k for k, v in LABELS.items()}


GRID_OPTIONS = ("Sí", "No", "No sé / Sin informar")
GRIDS = {
    f"Enfermedades y antecedentes · {n} de 2": {
        label: "condicion_" + key for key, label in health.CONDITIONS[start : start + 10]
    }
    for n, start in enumerate((0, 10), 1)
}
GRID_HEADERS = {f"{title} [{row}]": key for title, rows in GRIDS.items() for row, key in rows.items()}


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def parse(blob):
    if len(blob) > 6_000_000:
        raise ValueError
    rows = csv.reader(io.StringIO(blob.decode("utf-8-sig"), newline=""), strict=True)
    header = next(rows, [])
    keys = [GRID_HEADERS.get(h.strip(), HEADERS.get(compact_alnum(h))) for h in header]
    known = [k for k in keys if k]
    if not set(known).intersection(("code", "dni")) or len(known) != len(set(known)):
        raise ValueError
    if any(
        h.strip() not in GRID_HEADERS
        and compact_alnum(h)
        not in {
            *HEADERS,
            "marcatemporal",
            "marcadetiempo",
            "timestamp",
            "direcciondecorreoelectronico",
            "emailaddress",
        }
        for h in header
    ):
        raise ValueError
    for i, row in enumerate(rows):
        if not any(v.strip() for v in row):
            continue
        if i >= 5000 or len(row) != len(header) or any(len(x) > 2000 for x in row):
            raise ValueError
        yield normalize(zip(keys, row))


def normalize(items):
    items = list(items)
    if any(not isinstance(v, str) or len(v) > 2000 for k, v in items):
        raise ValueError
    data = {k: v.strip() for k, v in items if k and v.strip() and fold(v.strip()) != "sin informar"}
    for k, v in list(data.items()):
        if k in YESNO or k == "coverage_status":
            value = fold(v)
            if value in ("no se / sin informar", "no se/sin informar", "no se"):
                del data[k]
                continue
            if value not in ("si", "no"):
                raise ValueError
            data[k] = value if k in YESNO else {"si": "informada", "no": "no_tiene"}[value]
        if k in ("dni", "tutor_dni", "second_dni"):
            data[k] = re.sub(r"[. -]", "", v)
            if not re.fullmatch("[0-9]{7,8}", data[k]):
                raise ValueError
        if k == "birth_date":
            data[k] = datetime.strptime(v, "%d/%m/%Y" if "/" in v else "%Y-%m-%d").date().isoformat()
        if k in {"tutor_kinship", "second_kinship"}:
            data[k] = next(
                (key for key, label in RELATIONSHIP_LABELS.items() if fold(label) == fold(v)), ""
            )
            if not data[k]:
                raise ValueError
        if k == "blood_rh":
            data[k] = {"+": "positivo", "-": "negativo"}.get(v, fold(v))
        if k == "blood_group":
            data[k] = v.upper()
        if (k == "blood_rh" and data[k] not in health.RH_VALUES) or (
            k == "blood_group" and data[k] not in health.BLOOD_GROUPS
        ):
            raise ValueError
    if not (data.get("dni") or data.get("code")):
        raise ValueError
    if "observations" in data:
        data["history_notes"] = "\n".join(
            filter(None, [data.get("history_notes"), data.pop("observations")])
        )
    if "code" in data:
        data["code"] = data["code"].upper()
    return data


def stage(db, season, blob):
    return ingest(db, season, ((data, None) for data in parse(blob)))


def count_event(db, season, stats, data, event):
    if stats is None:
        return
    person, warning = match(db, season, data)
    buckets = [stats.setdefault("total", {})]
    if person:
        buckets.append(stats.setdefault(person.id, {}))
    for counts in buckets:
        counts[event] = counts.get(event, 0) + 1
        if not person or warning:
            counts["association"] = counts.get("association", 0) + 1


def sync_message(counts, child=False):
    return (
        ("Este legajo" if child else "Toda la temporada")
        + f" · Respuestas nuevas · {counts.get('new', 0)}. "
        + f"Actualizadas para revisar · {counts.get('updated', 0)}. "
        + f"Ya registradas, sin cambios · {counts.get('unchanged', 0)}."
        + (f" Otros envíos con datos idénticos · {counts['same']}." if counts.get("same") else "")
        + (f" Con problemas de asociación · {counts['association']}." if counts.get("association") else "")
    )


def ingest(db, season, entries, *, form_id=None, stats=None):
    """El llamador confirma el lote entero. La huella vieja sigue sirviendo para CSV."""
    added = repeated = 0
    for data, remote in entries:
        content = digest(data)
        args = dict(s=season, h=content, p=json.dumps(data), origin="CSV")
        previous = None
        if remote:
            rid, submitted = remote
            args.update(f=form_id, rid=rid, when=submitted, origin="Google")
            previous = db.execute(
                text("""SELECT v.response_id, v.submitted, r.content_hash
                FROM form_versions v JOIN responses r ON v.response_id=r.id
                WHERE v.season_id=:s AND v.form_id=:f AND v.remote_id=:rid
                ORDER BY v.submitted DESC LIMIT 1"""),
                args,
            ).first()
            if previous and previous.submitted >= submitted:
                if previous.submitted == submitted and previous.content_hash != content:
                    raise ValueError("Cambió el contrato de una respuesta ya leída.")
                repeated += 1
                count_event(db, season, stats, data, "unchanged")
                continue
        existing = db.scalar(
            text("""SELECT id FROM responses
            WHERE season_id=:s AND content_hash=:h
              AND (state!='sustituida' OR :origin='CSV') ORDER BY id DESC LIMIT 1"""),
            args,
        )
        if previous and previous.content_hash != content:
            # Una edición, incluso si vuelve a un valor antiguo, exige revisar otra vez.
            # Si ya llegó por CSV después de la respuesta original se reutiliza.
            if not existing or existing <= previous.response_id:
                existing = None
            db.execute(
                text("""UPDATE responses SET state='sustituida'
                  WHERE id=:id AND state='pendiente' AND NOT EXISTS
                  (SELECT 1 FROM form_versions WHERE response_id=:id AND (remote_id!=:rid OR form_id!=:f))"""),
                dict(args, id=previous.response_id),
            )
        if not existing:
            args["d"] = digest([form_id, remote, content]) if remote else content
            cur = db.execute(
                text("""INSERT INTO responses(season_id,digest,content_hash,payload,origin)
                VALUES(:s,:d,:h,:p,:origin)"""),
                args,
            )
            existing = cur.lastrowid
            added += 1
            count_event(db, season, stats, data, "updated" if previous else "new")
        else:
            repeated += 1
            count_event(
                db,
                season,
                stats,
                data,
                "unchanged" if previous and previous.content_hash == content else "same",
            )
        if remote:
            db.execute(
                text("""INSERT INTO form_versions(season_id,form_id,remote_id,submitted,response_id)
                VALUES (:s,:f,:rid,:when,:id)"""),
                dict(args, id=existing),
            )
    if not (added or repeated or form_id):
        raise ValueError
    return added, repeated


def api_entries(form, responses):
    """Resolver títulos por questionId. No aceptar silenciosamente una columna desconocida."""
    mapping = {}
    grid_ids = set()
    for item in form.get("items", []):
        if "questionGroupItem" in item:
            allowed = GRIDS.get(item.get("title"))
            group = item["questionGroupItem"]
            cols = group.get("grid", {}).get("columns", {})
            questions = group.get("questions", [])
            if (
                not allowed
                or "questionItem" in item
                or len(questions) != len(allowed)
                or cols.get("type") != "RADIO"
                or any(o.get("isOther") for o in cols.get("options", []))
                or tuple(o.get("value") for o in cols.get("options", [])) != GRID_OPTIONS
            ):
                raise ValueError("Cuadrícula incompatible.")
            for question in questions:
                key = allowed.get(question.get("rowQuestion", {}).get("title"))
                qid = question.get("questionId")
                if (
                    not key
                    or key in mapping.values()
                    or not qid
                    or qid in mapping
                    or any(k.endswith("Question") and k != "rowQuestion" for k in question)
                ):
                    raise ValueError("Fila desconocida o repetida.")
                mapping[qid] = key
                grid_ids.add(qid)
            continue
        if "questionItem" not in item:
            continue
        q = item["questionItem"]["question"]
        if (
            any(
                field in q
                for field in (
                    "fileUploadQuestion",
                    "scaleQuestion",
                    "timeQuestion",
                    "rowQuestion",
                    "ratingQuestion",
                )
            )
            or q.get("choiceQuestion", {}).get("type") == "CHECKBOX"
        ):
            raise ValueError("Tipo de pregunta incompatible.")
        key = HEADERS.get(compact_alnum(item["title"]))
        if not key or key in mapping.values() or not q.get("questionId") or q["questionId"] in mapping:
            raise ValueError
        mapping[q["questionId"]] = key
    if grid_ids and len(grid_ids) != len(GRID_HEADERS):
        raise ValueError("Falta una de las dos cuadrículas del modelo.")
    if "code" not in mapping.values() and "dni" not in mapping.values():
        raise ValueError
    for row in responses:
        if not row.get("responseId") or row.get("formId", form["formId"]) != form["formId"]:
            raise ValueError
        stamp = row["lastSubmittedTime"]
        m = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?Z", stamp)
        if not m:
            raise ValueError
        datetime.fromisoformat(m[1])
        when = m[1] + "." + (m[2] or "").ljust(9, "0") + "Z"
        items = []
        for qid, answer in row.get("answers", {}).items():
            if qid not in mapping or answer.get("questionId", qid) != qid:
                raise ValueError("Respuesta ajena al modelo.")
            values = answer["textAnswers"].get("answers", [])
            if qid in grid_ids:
                if values == []:
                    continue
                if len(values) != 1 or values[0]["value"] not in (*GRID_OPTIONS, ""):
                    raise ValueError("Opción de cuadrícula desconocida.")
            if len(values) != 1:
                raise ValueError
            items.append((mapping[qid], values[0]["value"]))
        yield normalize(items), (row["responseId"], when)


def match(db, season, data):
    code = db.scalar(
        text("SELECT person_id FROM invitations WHERE code=:c AND season_id=:s"),
        dict(c=data.get("code"), s=season),
    )
    dni = db.scalar(select(Person.id).where(Person.dni == data.get("dni"))) if data.get("dni") else None
    if data.get("code") and (not code or (dni and code != dni)):
        return None, "El código no corresponde o contradice el DNI. Revisá el origen."
    person = db.get(Person, code or dni) if code or dni else None
    if person and person.dni and data.get("dni") and person.dni != data["dni"]:
        return None, "El DNI contradice el legajo. Revisá el origen."
    return person, ""


ADULTS = ("tutor_", "second_")


def spelling(value):
    text = " ".join(str(value or "").casefold().split())
    return unicodedata.normalize("NFC", text).translate(str.maketrans("áéíóúü", "aeiouu"))


def difference(key, old, new):
    if not new:
        return "Sin respuesta"
    if old == new:
        return "Coincide"
    if missing(key, old):
        return "Completar"
    if key in (
        "first_name",
        "last_name",
        "address",
        "tutor_name",
        "second_name",
        "tutor_occupation",
        "second_occupation",
    ):
        if spelling(old) == spelling(new):
            return "Solo formato"
    if key.endswith("_email") and str(old).casefold() == str(new).casefold():
        return "Solo formato"
    if key.endswith(("phone", "phone_2")) and re.fullmatch(r"[+\d(). -]+", old + new):
        if re.sub(r"[(). -]", "", old) == re.sub(r"[(). -]", "", new):
            return "Solo formato"
    return "Conflicto"


def snapshot(db, person, season, data=None, targets=None):
    record = health._row_for(db, person.id, season)
    values = health._values_from(record, season)
    values["health_revision"] = str(record.updated_at) if record else ""
    values.update({"condicion_" + k: v for k, v in values.pop("conditions").items()})
    values.update(person_form_values(person))
    data = data or {}
    links = person.guardian_links
    values["updated"] = str(person.updated_at)
    values["linked"] = sorted((l.guardian_id, l.is_primary) for l in links)
    targets = targets or {}
    for prefix in ADULTS:
        dni = data.get(prefix + "dni")
        name = spelling(data.get(prefix + "name"))
        by_id = [l for l in links if dni and dni == l.guardian.dni]
        by_name = [l for l in links if name and name == spelling(l.guardian.full_name)]
        candidates = by_id or by_name
        target = targets.get(prefix, "")
        link = candidates[0] if len(candidates) == 1 else None
        if not link and prefix == "tutor_":
            link = next((l for l in links if l.is_primary), links[0] if links else None)
        if target:
            link = next((l for l in links if str(l.guardian_id) == target), None)
            if not link and target != "nuevo":
                raise ValueError("Ese adulto ya no está vinculado. Volvé a comparar.")
        info = values[prefix + "meta"] = dict(
            id=None,
            shared=0,
            primary=False,
            target=target,
            verify=bool(links or prefix == "second_"),
            different=False,
            extend=False,
        )
        if not link:
            continue
        g = link.guardian
        old = spelling(g.full_name)
        extend = bool(dni and dni == g.dni and old and name.startswith(old + " "))
        different = bool((dni and g.dni and dni != g.dni) or (name and name != old and not extend))
        info.update(
            id=g.id,
            primary=link.is_primary,
            shared=len(g.links),
            children=sorted(x.person_id for x in g.links),
            different=different,
            extend=extend,
            verify=bool(
                different
                or len(candidates) != 1
                or prefix == "second_"
                or target
                or (dni and not g.dni)
                or (not by_id and data.get(prefix + "name", "").strip() != g.full_name.strip())
            ),
        )
        adult = dict(
            name=g.full_name,
            phone=g.phone_1,
            dni=g.dni,
            phone_2=g.phone_2,
            occupation=g.occupation,
            email=g.email,
            kinship=link.kinship,
        )
        values.update({prefix + k: v or "" for k, v in adult.items()})
    return values


def apply_adults(db, person, current, selected, decisions):
    changed = {}
    for prefix in ADULTS:
        fields = {k: v for k, v in selected.items() if k.startswith(prefix)}
        if not fields:
            continue
        info = current[prefix + "meta"]
        gid = info["id"]
        decision = decisions.get(prefix, {})
        if info["shared"] > 1 and fields.keys() - {prefix + "kinship"} and not decision.get("shared"):
            raise ValueError("Confirmá el alcance del cambio en el tutor compartido.")
        if info["verify"] and decision.get("mode") != ("mismo" if gid else "nuevo"):
            raise ValueError(
                "El adulto difiere o requiere verificación. Confirmá su identidad o dejalo pendiente."
            )
        if gid and gid in changed.values():
            raise ValueError(
                "Los dos responsables apuntan al mismo adulto. Elegí a quién corresponde cada uno."
            )
        combined = {**current, **fields}
        if len(combined.get(prefix + "name", "")) > 120:
            raise ValueError("Nombre del tutor demasiado largo.")
        cleaned, errors = validate_tutor(combined, prefix=prefix)
        if errors or not cleaned:
            raise ValueError(
                "Revisá nombre, parentesco y datos del responsable. Si es nuevo, marcá nombre y parentesco."
            )
        if cleaned["dni"] and db.scalar(
            select(Guardian.id).where(Guardian.dni == cleaned["dni"], Guardian.id != gid)
        ):
            raise ValueError(
                "Ese DNI ya existe. Usá Gestionar tutores para verificar y vincular a ese adulto."
            )
        if gid:
            guardian = db.get(Guardian, gid)
            # La validación general puede reformatear datos. Solo se escriben los elegidos.
            for key, attr in (
                ("name", "full_name"),
                ("dni", "dni"),
                ("phone", "phone_1"),
                ("phone_2", "phone_2"),
                ("email", "email"),
                ("occupation", "occupation"),
            ):
                if prefix + key not in fields:
                    cleaned[attr] = getattr(guardian, attr)
            cleaned["is_primary"] = info["primary"]
            update_link(person, guardian, cleaned)
        else:
            if any(
                spelling(name) == spelling(cleaned["full_name"])
                for name in db.scalars(select(Guardian.full_name))
            ):
                raise ValueError("Puede existir ese adulto. Verificá el vínculo en Gestionar tutores.")
            cleaned["is_primary"] = prefix == "tutor_" and not current["linked"]
            gid = add_link(db, person, cleaned).guardian_id
        db.flush()
        changed[prefix] = gid
    return changed


def apply(db, person, current, selected, decisions=None):
    values = {**current, **selected}
    if selected.keys() & PERSON.keys():
        if max(len(values[k]) for k in ("first_name", "last_name")) > 80:
            raise ValueError("El nombre o el apellido es demasiado largo.")
        if len(values["address"]) > 160:
            raise ValueError("Revisá la longitud del domicilio.")
        if values["dni"] and db.scalar(
            select(Person.id).where(Person.dni == values["dni"], Person.id != person.id)
        ):
            raise ValueError("Ese DNI ya existe en otro legajo.")
        cleaned, errors = validate_person(values, require_dni=False)
        if errors:
            raise ValueError(next(iter(errors.values())))
        for key in ("first_name", "last_name", "dni", "birth_date", "address", "notes", "avatar_choice"):
            if key not in selected:
                cleaned[key] = getattr(person, key)
        update_person(person, cleaned)
    changed = apply_adults(db, person, current, selected, decisions or {})
    if selected.keys() & MEDICAL.keys():
        if any(len(values[key]) > limit for key, limit in health._TEXT_LIMITS.items()):
            raise ValueError("Un detalle supera el espacio de la ficha. Revisalo en el legajo.")
        test = values.copy()
        health._clear_hidden(test)
        if test != values:
            raise ValueError(
                "Revisá los detalles asociados. No se borran ni se omiten datos automáticamente."
            )
        if current["delivery_status"] == "recibida":
            raise ValueError("La ficha está firmada. Revisá los cambios médicos directamente en el legajo.")
        if current["content_state"] == "cargada":
            values["guardar"] = "completa"
        errors = health.save_health(db, person.id, values, change_kind="formulario")
        if errors:
            raise ValueError(next(iter(errors.values())))

    return changed


def missing(key, value):
    # Marcadores que genera la importación cuando una parte del nombre falta.
    return (
        not value
        or value == "sin_informar"
        or (
            key in ("first_name", "last_name")
            and value == {"first_name": "Sin nombre", "last_name": "Sin apellido"}[key]
        )
    )


def compatible(key, data, current):
    if key in {"dni", "tutor_dni", "second_dni", "blood_group", "blood_rh"}:
        return False
    if key.startswith(ADULTS):
        info = current.get(key.split("_")[0] + "_meta", {})
        if not info.get("id") or info.get("verify") or info.get("shared", 0) > 1:
            return False
    # En el marcado conjunto solo sumar detalles si también se cumple su condición.
    for parent, required, fields in (
        (
            "coverage_status",
            "informada",
            {"coverage_name", "coverage_number", "coverage_phone", "coverage_address"},
        ),
        ("allergies", "si", {"allergy_detail", "allergy_avoidance"}),
        ("medication", "si", {"medication_detail"}),
        ("treatment", "si", {"treatment_detail"}),
        ("vaccines", "no", {"missing_vaccines"}),
    ):
        if key in fields:
            active = current.get(parent)
            return (missing(parent, active) or active == required) and data.get(parent, active) == required
    return True


def display(key, value):
    if missing(key, value):
        return "Sin informar"
    if key in YESNO:
        return health.TRI_LABELS.get(value, value)
    if key == "coverage_status":
        return health.COVERAGE_LABELS.get(value, value)
    if key == "blood_rh":
        return health.RH_LABELS.get(value, value)
    if key.endswith("_kinship"):
        return RELATIONSHIP_LABELS.get(value, value)
    if key == "birth_date":
        return datetime.fromisoformat(value).strftime("%d/%m/%Y")
    return value


def compare(data, current):
    sections = {
        title: []
        for title in (
            "Datos que requieren una decisión",
            "Datos nuevos que pueden completarse",
            "Datos coincidentes",
            "Campos sin respuesta",
        )
    }
    for key, label in LABELS.items():
        if key in ("code", "observations"):
            continue
        old, new = current.get(key), data.get(key)
        status = difference(key, old, new)
        locked = key in MEDICAL and current.get("delivery_status") == "recibida"
        safe = status == "Completar" and not locked and compatible(key, data, current)
        title = (
            "Campos sin respuesta"
            if not new
            else "Datos coincidentes"
            if status == "Coincide"
            else "Datos nuevos que pueden completarse"
            if safe
            else "Datos que requieren una decisión"
        )
        target = current.get(key.split("_")[0] + "_meta") if key.startswith(ADULTS) else None
        sections[title].append(
            dict(
                key=key,
                label=label,
                old=old,
                new=new,
                status=status,
                locked=locked,
                safe=safe,
                version=digest([key, old, new, target, locked]),
            )
        )
    return sections
