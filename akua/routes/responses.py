import csv
import hmac
import json
import secrets
import threading
import webbrowser
from time import monotonic

from flask import (
    Blueprint,
    abort,
    current_app,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from akua.extensions import db_session as db
from akua.models import Person, Season
from akua.routes.access import TIMEOUT, root
from akua.routes.return_context import form_origin
from akua.services import google_forms as google
from akua.services import invitations
from akua.services import responses as service
from akua.services.profile import current_profile
from akua.text_norm import person_label

bp = Blueprint("responses", __name__, url_prefix="/formularios")


def season():
    return db.scalar(select(Season.id).where(Season.is_current.is_(True))) or abort(409)


def connection(cfg):
    return current_app.extensions.get("forms_provider", google.DesktopGoogle)(root(), cfg)


def job():
    return current_app.extensions.setdefault("forms_job", dict(busy=False, message="", error=False))


def run_job(app, operation, cfg, provider, raw, owner):
    # No mantener el mutex de acceso ni una transacción SQLite durante la red.
    state = app.extensions["forms_job"]
    try:
        if operation == "cambiar":
            result = provider.switch(raw)
        elif operation == "conectar":
            result = provider.authorize(raw)
        elif operation == "revocar":
            provider.revoke()
        else:
            result = provider.read()
        with app.extensions["access_lock"], app.app_context():
            sid = cfg["season"]
            access = app.extensions["access"]
            if (
                (
                    app.config["ACCESS_REQUIRED"]
                    and (not owner or owner != access["token"] or monotonic() - access["last"] >= TIMEOUT)
                )
                or season() != sid
                or google.settings(root(), sid) != cfg
            ):
                raise google.ConnectionIssue("Cambió la sesión o la configuración. Volvé a consultar.")
            if operation == "cambiar":
                old = provider.path.read_bytes()
                bridge, secured = result
                google.atomic(provider.path, bridge)
                try:
                    google.save_settings(root(), sid, raw["url"], raw["id"])
                except Exception:
                    google.atomic(provider.path, old)
                    raise
                try:
                    google.atomic(provider.path, secured)
                    message = "Formulario verificado y actualizado. Se conservó la autorización de la cuenta."
                except OSError:
                    message = "Formulario actualizado. Repetí la validación para finalizar el cambio local."
            elif operation == "conectar":
                google.atomic(provider.path, result)
                message = "Cuenta conectada. Ya podés buscar respuestas."
            elif operation == "revocar":
                provider.path.unlink(missing_ok=True)
                message = "Permiso revocado y conexión local eliminada."
            else:
                stats = {}
                service.ingest(db, sid, result, form_id=cfg["id"], stats=stats)
                db.execute(
                    text("""INSERT OR REPLACE INTO form_checks(season_id,form_id,checked_at)
                    VALUES (:s,:f,datetime('now','localtime'))"""),
                    dict(s=sid, f=cfg["id"]),
                )
                db.commit()
                app.extensions["forms_stats"] = stats
                message = service.sync_message(stats.get("total", {}))
            state.update(message=message, error=False)
    except google.ConnectionIssue as exc:
        state.update(message=str(exc), error=True)
    except (KeyError, TypeError, ValueError):
        state.update(
            message="No se importaron las respuestas. Revisá el archivo .json de conexión, los permisos y que los títulos y respuestas coincidan con el modelo.",
            error=True,
        )
    except Exception:
        state.update(
            message="No se pudo completar la operación con Google. Revisá la conexión y la cuenta.",
            error=True,
        )
    finally:
        state["busy"] = False


@bp.post("/google")
def synchronize():
    action = request.form.get("accion")
    cfg = google.settings(root(), season())
    provider = connection(cfg)
    if job()["busy"]:
        return jsonify(error="Ya hay una consulta en curso."), 409
    current_app.extensions.pop("forms_stats", None)
    if action == "desconectar":
        provider.path.unlink(missing_ok=True)
        job().update(
            message="Se borró la autorización local. Revisá los permisos en tu cuenta Google.", error=False
        )
        return jsonify(job())
    if action not in ("conectar", "cambiar", "buscar", "revocar") or not cfg["id"] or not cfg["url"]:
        return jsonify(error="Configurá la temporada y el formulario primero."), 400
    raw = None
    if action == "conectar":
        if not request.form.get("aprobado") or "archivo" not in request.files:
            return jsonify(error="Verificá que hayas elegido el archivo .json de conexión y marcado la autorización."), 400
        raw = request.files["archivo"].read(65537)
        if len(raw) > 65536:
            return jsonify(error="Revisá el archivo de configuración."), 400
    elif not provider.connected():
        return jsonify(error="Conectá una cuenta autorizada."), 400
    if action == "cambiar":
        raw = dict(
            season=cfg["season"],
            url=request.form.get("url", "").strip(),
            id=request.form.get("form_id", "").strip(),
        )
        if (
            not raw["id"]
            or not request.form.get("cambio")
            or (current_profile(db) == "produccion" and not request.form.get("aprobado"))
        ):
            return jsonify(error="Confirmá el cambio, el ID y la autorización correspondiente."), 400
        try:
            google.validate_settings(root(), raw["season"], raw["url"], raw["id"])
        except (ValueError, OSError):
            return jsonify(error="Revisá el enlace largo y el ID de edición de esta temporada."), 400
    app = current_app._get_current_object()
    job().update(
        busy=True,
        error=False,
        message=(
            "Autorizá la lectura en el navegador externo."
            if action == "conectar"
            else "Consultando a Google… Podés seguir trabajando."
        ),
    )
    threading.Thread(
        target=run_job, daemon=True, args=(app, action, cfg, provider, raw, app.extensions["access"]["token"])
    ).start()
    return jsonify(job()), 202


@bp.get("/estado")
def status():
    person = form_origin()
    state = job().copy()
    if person and not state["busy"] and not state["error"]:
        stats = current_app.extensions.get("forms_stats")
        if stats is not None:
            state["message"] = service.sync_message(stats.get(person.id, {}), True)
        data = family(person.id, season())
        state["pending"] = [
            dict(id=r.id, url=url_for("responses.review", rid=r.id, desde=person.id))
            for r in data["replies"]
            if r.state == "pendiente"
        ]
        state["label"] = data["reply_label"]
    return jsonify(state)


def response_list(sid):
    rows = db.execute(
        text("""SELECT * FROM responses WHERE season_id=:s
                 ORDER BY state='pendiente' DESC,id DESC"""),
        dict(s=sid),
    )
    for r in rows:
        data = json.loads(r.payload)
        warning = ""
        person = db.get(Person, r.person_id) if r.person_id else None
        conflict = False
        if r.state == "pendiente":
            person, warning = service.match(db, sid, data)
            if r.person_id and not warning and (not person or r.person_id == person.id):
                person = db.get(Person, r.person_id)
            if person:
                current = service.snapshot(db, person, sid, data)
                conflict = any(
                    service.difference(k, current.get(k), v) == "Conflicto"
                    for k, v in data.items()
                    if k != "code"
                )
            conflict = bool(warning or not person or conflict)
        yield dict(
            id=r.id,
            name=person_label(data.get("last_name"), data.get("first_name")),
            pid=person.id if person else None,
            state=r.state,
            conflict=conflict,
            date=r.received_at,
            origin=r.origin,
        )


def family(pid, sid):
    cfg = google.settings(root(), sid)
    invite = invitations.invitation(db, sid, pid)
    person = db.get(Person, pid)
    replies = []
    if person is None:
        abort(404)
    rows = db.execute(
        text("""SELECT id,state,payload,person_id FROM responses WHERE season_id=:s
       AND (person_id=:p OR json_extract(payload,'$.code')=:c OR json_extract(payload,'$.dni')=:d)
       ORDER BY state='pendiente' DESC, id DESC"""),
        dict(s=sid, p=pid, c=invite.code if invite else None, d=person.dni),
    )
    for row in rows:
        if row.state == "pendiente":
            matched, warning = service.match(db, sid, json.loads(row.payload))
            if (
                warning
                or (matched and matched.id != pid)
                or (row.person_id and row.person_id != pid)
                or (not matched and not row.person_id)
            ):
                continue
        elif row.person_id != pid:
            continue
        replies.append(row)
    labels = {
        "pendiente": "Recibida · pendiente de revisión",
        "aplicada": "Incorporada",
        "conservada": "Revisada · sin cambios",
        "descartada": "Descartada",
        "sustituida": "Sustituida",
    }
    contacts = invitations.contacts(person)
    return dict(
        contacts=contacts,
        stamp=service.digest([cfg, contacts]),
        reply_label=labels.get(replies[0].state, "Sin recibir") if replies else "Sin recibir",
        invite=invite,
        replies=replies,
        link=cfg["url"],
        connected=bool(cfg["id"] and connection(cfg).connected()),
        body=invitations.message(cfg["url"], invite.code) if cfg["url"] and invite else "",
    )


@bp.route("", methods=["GET", "POST"])
def index():
    origin = form_origin()
    sid = season()
    cfg = google.settings(root(), sid)
    message = ""
    error = "Revisá la configuración local del formulario." if cfg.get("invalid") else ""
    official = current_profile(db) == "produccion"
    if request.method == "POST":
        if request.form.get("accion") == "configurar":
            link = request.form.get("url", "").strip()
            fid = request.form.get("form_id", "").strip() if link else ""
            try:
                if job()["busy"] or (connection(cfg).connected() and (link, fid) != (cfg["url"], cfg["id"])):
                    raise ValueError(
                        "Esperá el fin de la consulta. Para cambiar de modelo usá Verificar y cambiar formulario."
                    )
                if official and link and not request.form.get("aprobado"):
                    raise ValueError("Falta la autorización del club.")
                google.save_settings(root(), sid, link, fid)
                cfg = google.settings(root(), sid)
                message = "Enlace guardado." if link else "Envíos desactivados."
            except (ValueError, OSError) as exc:
                error = str(exc) if type(exc) is ValueError else "No se pudo guardar la configuración."
        elif official and not cfg["url"]:
            error = "Primero configurá el formulario autorizado por AKUA."
        else:
            try:
                new, repeated = service.stage(db, sid, request.files["archivo"].read())
                db.commit()
                message = f"Respuestas nuevas · {new}. Ya registradas, sin cambios · {repeated}. No se modificaron legajos."
            except (ValueError, csv.Error, KeyError):
                db.rollback()
                error = "No se importó ninguna fila. Revisá los títulos, el código o DNI y las respuestas. Usá CSV UTF-8 separado por comas."
    items = list(response_list(sid))
    for r in db.execute(
        text("""SELECT i.*,p.last_name,p.first_name FROM invitations i JOIN persons p ON p.id=i.person_id
                  WHERE i.season_id=:s ORDER BY i.rowid DESC"""),
        dict(s=sid),
    ):
        items.append(
            dict(
                name=person_label(r.last_name, r.first_name),
                pid=r.person_id,
                state="enviada" if r.sent_at else "preparada",
                date=r.sent_at or r.prepared_at,
                origin="AKUA",
            )
        )
    if origin:
        items.sort(key=lambda item: item["pid"] != origin.id)
    checked = db.scalar(
        text("SELECT checked_at FROM form_checks WHERE season_id=:s AND form_id=:f"), dict(s=sid, f=cfg["id"])
    )
    return render_template(
        "responses.html",
        origin=origin,
        items=items,
        cfg=cfg,
        checked=checked,
        job=job(),
        connected=connection(cfg).connected(),
        error=error,
        message=message,
        official=official,
    )


@bp.post("/invitar/<int:pid>")
def invite(pid):
    p = db.get(Person, pid) or abort(404)
    sid = season()
    cfg = google.settings(root(), sid)
    if not cfg["url"]:
        if request.form.get("preparar") == "1":
            return jsonify(error="Se desactivó el enlace. Revisá la configuración de la temporada."), 409
        return redirect(url_for("responses.index", desde=pid, _anchor="configurar"))
    if request.form.get("preparar") == "1" and request.form.get("sello") != service.digest(
        [cfg, invitations.contacts(p)]
    ):
        return jsonify(error="Cambió la configuración o la familia. Volvé a abrir la ficha."), 409
    args = dict(p=pid, s=sid, c=secrets.token_hex(12).upper())
    db.execute(
        text("""INSERT OR IGNORE INTO invitations(person_id,season_id,code,prepared_at)
        VALUES(:p,:s,:c,datetime('now','localtime'))"""),
        args,
    )
    db.execute(
        text("""UPDATE invitations SET prepared_at=coalesce(prepared_at,datetime('now','localtime'))
        WHERE person_id=:p AND season_id=:s"""),
        args,
    )
    db.commit()
    if request.form.get("preparar") == "1":
        data = family(pid, sid)
        return jsonify(
            code=data["invite"].code,
            body=data["body"],
            prepared=data["invite"].prepared_at,
            sent=data["invite"].sent_at,
        )
    if request.form.get("volver"):
        return redirect(url_for("kids.detail", person_id=pid, _anchor="ficha"))
    return render_template("invite.html", person=p, origin=p, family=family(pid, sid))


@bp.post("/contacto/<int:pid>")
def contact(pid):
    person = db.get(Person, pid) or abort(404)
    sid = season()
    invite = invitations.invitation(db, sid, pid)
    cfg = google.settings(root(), sid)
    if "sello" in request.form and request.form["sello"] != service.digest(
        [cfg, invitations.contacts(person)]
    ):
        return jsonify(error="Cambió el formulario o el destinatario. Volvé a abrir la ficha."), 409
    recipient = next(
        (c for c in invitations.contacts(person) if c["key"] == request.form.get("contacto")), None
    )
    if not invite or not cfg["url"] or not recipient or request.form.get("codigo") != invite.code:
        return jsonify(error="Revisá la invitación y el tutor vinculado."), 400
    action = request.form.get("accion")
    if action == "informar" and request.form.get("confirmo"):
        db.execute(
            text(
                """UPDATE invitations SET sent_at=datetime('now','localtime'),guardian_id=:g WHERE code=:c"""
            ),
            dict(g=recipient["id"], c=invite.code),
        )
        db.commit()
        return jsonify(sent=True)
    try:
        link = invitations.external(action, recipient, invitations.message(cfg["url"], invite.code))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    try:
        opened = webbrowser.open_new_tab(link)
    except (webbrowser.Error, OSError):
        opened = False
    if not opened:
        return jsonify(error="No se pudo abrir el navegador externo. Copiá el mensaje."), 503
    return jsonify(opened=True)


@bp.get("/<int:rid>/historial")
def history(rid):
    origin = form_origin()
    row = db.execute(
        text(
            "SELECT * FROM responses WHERE id=:r AND season_id=:s AND (state!='pendiente' OR reviewed_at IS NOT NULL)"
        ),
        dict(r=rid, s=season()),
    ).first() or abort(404)
    return render_template(
        "answer_history.html",
        row=row,
        origin=origin,
        labels=service.LABELS,
        data=json.loads(row.payload),
        before=json.loads(row.previous_values or "{}"),
        selected=json.loads(row.selected or "[]"),
        reviews=[
            dict(
                date=r.reviewed_at,
                action=r.action,
                before=json.loads(r.old_values),
                after=json.loads(r.new_values),
                decisions=json.loads(r.decisions),
            )
            for r in db.execute(
                text("SELECT * FROM response_reviews WHERE response_id=:r ORDER BY id"), dict(r=rid)
            )
        ],
        versions=db.execute(
            text(
                "SELECT form_id, remote_id, submitted FROM form_versions WHERE response_id=:r ORDER BY submitted"
            ),
            dict(r=rid),
        ).all(),
    )


@bp.route("/<int:rid>", methods=["GET", "POST"])
def review(rid):
    origin = form_origin()
    sid = season()
    row = db.execute(
        text("SELECT * FROM responses WHERE id=:i AND season_id=:s AND state='pendiente'"), dict(i=rid, s=sid)
    ).first() or abort(404)
    data = json.loads(row.payload)
    person, warning = service.match(db, sid, data)
    manual = request.values.get("legajo", "")
    if not person and not warning and manual.isascii() and manual.isdigit() and len(manual) <= 9:
        person = db.get(Person, int(manual))
        if person and person.dni and data.get("dni") != person.dni:
            person = None
            warning = "El DNI no coincide con ese legajo."
    # Una revisión parcial ya fue asociada explícitamente. Nunca moverla de legajo.
    if row.person_id:
        if warning or (person and row.person_id != person.id):
            person = None
            warning = "Los datos personales cambiaron desde la última revisión. Revisá el legajo original."
        else:
            person = db.get(Person, row.person_id)
            if person and person.dni and data.get("dni") and data["dni"] != person.dni:
                person = None
                warning = "El DNI ya no coincide con el legajo original."
    prefixes = [prefix for prefix in service.ADULTS if any(k.startswith(prefix) for k in data)]
    targets = {prefix: request.args.get(prefix + "adulto", "") for prefix in prefixes}
    try:
        current = service.snapshot(db, person, sid, data, targets) if person else {}
    except ValueError:
        abort(409)
    stamp = service.digest(
        [
            current,
            person.id if person else None,
            row.digest,
            row.reviewed_at,
            row.selected,
            row.previous_values,
            db.scalar(text("SELECT max(id) FROM response_reviews WHERE response_id=:r"), dict(r=rid)),
        ]
    )
    error = ""
    if request.method == "POST":
        action = request.form.get("accion")
        if action not in ("aplicar", "descartar", "conservar"):
            abort(400)
        discard = action == "descartar"
        fields = request.form.getlist("campo") if action == "aplicar" else []
        selected = {k: v for k, v in data.items() if k in fields and k != "code" and v != current.get(k)}
        decisions = {}
        pending = False
        for prefix in prefixes:
            mode = request.form.get(prefix + "modo", "")
            if action == "aplicar" and mode in ("conservar", "pendiente"):
                selected = {k: v for k, v in selected.items() if not k.startswith(prefix)}
                pending |= mode == "pendiente"
            info = current.get(prefix + "meta", {})
            decisions[prefix] = dict(
                mode=mode if action == "aplicar" else action,
                shared=request.form.get(prefix + "compartido") == "1",
                target=info.get("id"),
                scope=info.get("shared", 0),
            )
        try:
            if request.form.get("sello") != stamp or not request.form.get("confirmo"):
                raise ValueError(
                    "Confirmá la revisión. Si el legajo cambió, revisá los valores actualizados."
                )
            changed = {}
            after = {}
            if not discard:
                if not person:
                    raise ValueError("Elegí un legajo.")
                if action == "aplicar" and not selected:
                    raise ValueError("Marcá datos para aplicar o usá Conservar todo.")
                if selected:
                    changed = service.apply(db, person, current, selected, decisions)
                    db.flush()
                    db.expire_all()
                    for key, adult_id in changed.items():
                        decisions[key]["applied_to"] = adult_id
                    refreshed = service.snapshot(
                        db, person, sid, data, {k: str(v) for k, v in changed.items()}
                    )
                    after = {k: refreshed.get(k) for k in selected}
            previous = {k: current.get(k) for k in selected}
            applied = json.loads(row.selected or "[]")
            applied = list(dict.fromkeys([*applied, *selected]))
            before = {**previous, **json.loads(row.previous_values or "{}")}
            state = (
                "pendiente"
                if pending
                else "aplicada"
                if applied
                else "descartada"
                if discard
                else "conservada"
            )
            args = dict(
                i=rid,
                state=state,
                p=person.id if person else row.person_id,
                old=json.dumps(before),
                fields=json.dumps(applied),
                new=json.dumps(after),
                prev=json.dumps(previous),
                decisions=json.dumps(decisions),
                action="parcial" if pending else action,
            )
            result = db.execute(
                text("""UPDATE responses SET state=:state,person_id=:p,reviewed_at=CURRENT_TIMESTAMP,
                         selected=:fields,previous_values=:old WHERE id=:i AND state='pendiente'"""),
                args,
            )
            if result.rowcount != 1:
                raise ValueError("Ya se revisó esa respuesta.")
            db.execute(
                text("""INSERT INTO response_reviews
                (response_id,person_id,action,old_values,new_values,decisions)
                VALUES(:i,:p,:action,:prev,:new,:decisions)"""),
                args,
            )
            db.commit()
            return redirect(
                url_for("responses.index", desde=origin.id if origin else None)
                if discard or (origin and origin.id != person.id)
                else url_for("kids.detail", person_id=person.id, _anchor="ficha")
            )
        except (ValueError, IntegrityError) as exc:
            db.rollback()
            error = str(exc) if isinstance(exc, ValueError) else "Revisá los datos duplicados."
    comparison = service.compare(data, current)
    for items in comparison.values():
        for item in items:
            item["version"] = hmac.digest(
                current_app.secret_key, f"{rid}.{item['version']}".encode(), "sha256"
            ).hex()
    return render_template(
        "review_response.html",
        origin=origin,
        person=person,
        data=data,
        current=current,
        stamp=stamp,
        rid=rid,
        partial=bool(row.selected),
        prefixes=prefixes,
        choices=request.form.getlist("campo") if error and request.form.get("sello") == stamp else [],
        groups=comparison,
        display=service.display,
        labels=service.LABELS,
        warning=warning,
        error=error,
    )
