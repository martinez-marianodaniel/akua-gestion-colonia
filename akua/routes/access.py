"""Una operadora por proceso. El bloqueo invalida también las cookies anteriores."""

import hashlib
import json
import os
import secrets
import tempfile
import threading
from datetime import datetime, timedelta
from pathlib import Path
from time import monotonic

from flask import (
    Blueprint,
    abort,
    current_app,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from akua.extensions import db_session, get_engine
from akua.services.profile import current_profile
from akua.services.vault import backup, restore, unpack

bp = Blueprint("access", __name__)
TIMEOUT = 15 * 60


def install_access(app):
    app.register_blueprint(bp)
    app.config.update(SESSION_COOKIE_SAMESITE="Strict", SESSION_COOKIE_HTTPONLY=True)
    app.config["ACCESS_REQUIRED"] = not app.testing
    app.extensions["access"] = dict(token=None, last=0, failures=0, until=0)
    lock = app.extensions["access_lock"] = threading.RLock()

    @app.before_request
    def protect():
        if request.endpoint in {"static", "app_icon"}:
            return
        lock.acquire()
        g.access_lock = True
        if not app.config["ACCESS_REQUIRED"] or request.endpoint == "access.login":
            return
        state = app.extensions["access"]
        if (
            not state["token"]
            or state["token"] != session.get("access")
            or monotonic() - state["last"] >= TIMEOUT
        ):
            # Una solicitud auxiliar (icono, otra pestaña) no debe invalidar
            # el formulario que la operadora está completando.
            if "access" in session:
                session.pop("access")
            return redirect(url_for("access.login"))
        if request.endpoint != "responses.status":
            state["last"] = monotonic()

    @app.teardown_request
    def release(error):
        if g.pop("access_lock", False):
            try:
                db_session.remove()
            finally:
                lock.release()


def root():
    return current_app.config["SETTINGS"].data_dir.resolve()


def end_session():
    current_app.extensions["access"]["token"] = None
    session.clear()
    return redirect(url_for("access.login"))


@bp.post("/bloquear")
def logout():
    return end_session()


@bp.route("/acceso", methods=["GET", "POST"])
def login():
    state = current_app.extensions["access"]
    key = root() / "access.key"
    first = not key.exists()
    error = ""
    if request.method == "GET" and request.args.get("renovar") == "1":
        error = (
            "Se renovó el acceso. Volvé a escribir la contraseña. "
            "Si se repite, permití las cookies para esta dirección local."
        )
    if request.method == "POST":
        value = request.form.get("clave", "")
        if monotonic() < state["until"]:
            error = "Esperá un minuto antes de volver a intentar."
        elif first and len(value.strip()) < 12:
            error = "Usá al menos 12 caracteres, sin contar los espacios del principio y del final."
        elif first and value != request.form.get("repetir"):
            error = "Las contraseñas no coinciden. Escribí la misma en ambos campos."
        elif not first and not check_password_hash(key.read_text(), value):
            state["failures"] += 1
            if state["failures"] >= 5:
                state.update(failures=0, until=monotonic() + 60)
            error = "Contraseña incorrecta."
        else:
            if first:
                hashed = generate_password_hash(value, method="scrypt:65536:8:1")
                with key.open("x") as out:
                    out.write(hashed)
            session.clear()
            state.update(token=secrets.token_urlsafe(32), last=monotonic(), failures=0)
            session["access"] = state["token"]
            return redirect(url_for("kids.index"))
    return render_template("access.html", first=first, error=error)


def _local(path):
    if not path.is_absolute() or str(path).startswith(chr(92) * 2):
        raise ValueError
    if os.name == "nt":
        from ctypes import windll

        if windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3):
            raise ValueError
    return path


def _identity(path):
    with path.open("rb") as source:
        return (str(path), hashlib.file_digest(source, "sha256").hexdigest(), session.get("access"))


def _last(base):
    try:
        last = json.loads((base / "backup-status.json").read_text(encoding="utf8"))
        date = datetime.fromisoformat(last["when"])
        return dict(
            date=date.strftime("%d/%m/%Y · %H:%M"),
            dest=last["destination"],
            old=datetime.now() - date > timedelta(hours=24),
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None


@bp.route("/copias", methods=["GET", "POST"])
def copies():
    message = error = verified = ""
    base = root()
    state = current_app.extensions["access"]
    if request.method == "POST":
        f = request.form
        password = f.get("secreto", "")
        profile = current_profile(db_session)
        prior = state.pop("verified", None)
        try:
            path = _local(_local(Path(f["ruta"].strip().strip('"'))).resolve())
            if f["accion"] == "crear":
                if password != f.get("repetir") or check_password_hash(
                    (base / "access.key").read_text(), password
                ):
                    raise ValueError
                target = backup(base, path, password, profile)
                message = f"Copia protegida con clave y verificada en {target}"
                status = dict(when=datetime.now().isoformat(), destination=str(target))
                tmp = base / "backup-status.tmp"
                tmp.write_text(json.dumps(status), encoding="utf8")
                tmp.replace(base / "backup-status.json")
            elif f["accion"] in ("verificar", "restaurar") and path.suffix.lower() == ".akua":
                with tempfile.TemporaryDirectory(dir=base.parent) as tmp:
                    stage = Path(tmp)
                    identity = _identity(path)
                    if f["accion"] == "restaurar" and prior != identity:
                        raise ValueError
                    count = unpack(path, password, stage, profile)
                    if identity != _identity(path):
                        raise ValueError
                    if f["accion"] == "restaurar":
                        if f.get("confirmar") != "RESTAURAR" or not check_password_hash(
                            (base / "access.key").read_text(), f.get("actual", "")
                        ):
                            raise ValueError
                        db_session.remove()
                        get_engine().dispose()
                        restore(base, stage)
                        return end_session()
                    state["verified"] = identity
                    verified = str(path)
                    message = f"Copia válida para este perfil · {count} legajos. Se comprobaron los datos y los archivos adjuntos."
            else:
                raise ValueError
        except Exception:
            error = "No se pudo completar la operación. Revisá el disco, el espacio disponible y las claves. La copia debe corresponder a este perfil y tener una clave distinta de la de acceso. Verificala antes de restaurarla."
    return render_template(
        "copies.html",
        desktop="desktop" in current_app.extensions,
        message=message,
        error=error,
        last=_last(base),
        verified=verified,
    )


@bp.post("/copias/explorar")
def browse():
    # Solo nombres de directorios y copias, sin servir archivos por ruta.
    if "desktop" in current_app.extensions:
        abort(404)
    try:
        if os.name == "nt":
            import ctypes

            roots = [
                Path(f"{chr(i)}:/")
                for i in range(65, 91)
                if ctypes.windll.kernel32.GetDriveTypeW(f"{chr(i)}:\\") in (2, 3)
            ]
        else:
            roots = [p for p in (Path.home(), root().parent, Path("/media"), Path("/mnt")) if p.is_dir()]
        path = request.form.get("carpeta", "")
        if not path:
            return jsonify(options=[(str(p), str(p), False) for p in dict.fromkeys(roots)])
        folder = _local(_local(Path(path)).resolve())
        if not any(folder.is_relative_to(p) for p in roots):
            abort(403)
        items = []
        for p in folder.iterdir():
            if p.name.startswith(".") or p.is_symlink() or (os.name == "nt" and p.is_junction()):
                continue
            if p.is_dir():
                items.append((p.name, str(p), False))
            elif request.form.get("tipo") == "archivo" and p.suffix.lower() == ".akua" and p.is_file():
                items.append((p.name, str(p), True))
        return jsonify(options=sorted(items), parent="" if folder in roots else str(folder.parent))
    except (OSError, ValueError):
        abort(400)


@bp.post("/actividad")
def activity():
    return "", 204


@bp.post("/copias/elegir")
def choose():
    window = current_app.extensions.get("desktop")
    if window is None:
        abort(404)
    import webview

    if request.form.get("tipo") == "carpeta":
        result = window.create_file_dialog(webview.FOLDER_DIALOG)
    elif request.form.get("tipo") == "archivo":
        result = window.create_file_dialog(webview.OPEN_DIALOG, file_types=("Copias AKUA (*.akua)",))
    else:
        abort(400)
    return jsonify(ruta=result if isinstance(result, str) else result[0] if result else "")
