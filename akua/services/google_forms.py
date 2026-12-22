"""Cliente de escritorio. Endpoints fijos, lectura bajo demanda, ningún dato en logs."""

import base64
import hashlib
import json
import os
import re
import secrets
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from akua.services.responses import api_entries

SCOPES = " ".join(
    "https://www.googleapis.com/auth/forms." + key for key in ("body.readonly", "responses.readonly")
)
TOKEN = "https://oauth2.googleapis.com/token"
PUBLIC = r"https://(?:forms\.gle/[A-Za-z0-9_-]+|docs\.google\.com/forms/d/(?:e/)?[A-Za-z0-9_-]+/viewform(?:\?(?:usp=[a-z_]+|(?:usp=pp_url&)?entry\.[0-9]{1,15}=AKUA))?)"
ID = r"[a-zA-Z0-9_-]{1,256}"


class ConnectionIssue(Exception):
    """Solo incluir explicaciones aptas para la interfaz."""


def atomic(path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_bytes(data)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def settings(base, sid):
    try:
        return _settings(base, sid)
    except (OSError, KeyError, ValueError, TypeError):
        # Un daño en la configuración opcional no impide abrir el legajo.
        return dict(season=sid, url="", id="", invalid=True)


def _settings(base, sid):
    path = base / f"forms-{sid}.json"
    legacy = base / "forms.url"
    if not path.exists() and legacy.is_file():
        link = legacy.read_text(encoding="utf8").strip()
        if re.fullmatch(PUBLIC, link):
            save_settings(base, sid, link, "")
            legacy.rename(base / "forms.url.legacy")
    if path.exists():
        cfg = json.loads(path.read_text(encoding="utf8"))
        if (
            cfg["season"] == sid
            and (not cfg["url"] or re.fullmatch(PUBLIC, cfg["url"]))
            and (not cfg["id"] or re.fullmatch(ID, cfg["id"]))
        ):
            return cfg
    return dict(season=sid, url="", id="")


def validate_settings(base, sid, url, form_id):
    if url and not re.fullmatch(PUBLIC, url):
        raise ValueError("Pegá el enlace para responder de Google Forms o forms.gle.")
    if form_id and (not re.fullmatch(ID, form_id) or not url or "forms.gle/" in url):
        raise ValueError("Para la API usá el ID de edición y el enlace largo para responder.")
    if form_id and any(
        json.loads(p.read_text(encoding="utf8")).get("id") == form_id
        for p in base.glob("forms-*.json")
        if p.name != f"forms-{sid}.json"
    ):
        raise ValueError("Ese formulario pertenece a otra temporada.")


def save_settings(base, sid, url, form_id):
    validate_settings(base, sid, url, form_id)
    atomic(base / f"forms-{sid}.json", json.dumps(dict(season=sid, url=url, id=form_id)).encode())


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def exchange(url, *, data=None, bearer=None):
    headers = {"Authorization": "Bearer " + bearer} if bearer else {}
    req = Request(url, data=urlencode(data).encode() if data else None, headers=headers)
    try:
        with build_opener(NoRedirect).open(req, timeout=20) as reply:
            body = reply.read(16_000_001)
            if len(body) > 16_000_000:
                raise ConnectionIssue("La respuesta de Google supera el límite. Revisá el formulario.")
            return json.loads(body or b"{}")
    except HTTPError as exc:
        if exc.code in (400, 401, 403):
            raise ConnectionIssue(
                "Revisá el ID, la autorización y los permisos de lectura. Podés volver a conectar."
            ) from None
        if exc.code == 429:
            raise ConnectionIssue(
                "Google alcanzó el límite de consultas. Volvé a intentar más tarde."
            ) from None
        raise ConnectionIssue(
            "Google no pudo completar la operación. Revisá el formulario e intentá de nuevo."
        ) from None
    except (URLError, TimeoutError, OSError):
        raise ConnectionIssue("No se pudo conectar con Google. Revisá Internet o usá CSV.") from None


def request_code(client):
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    answer = {}

    class Callback(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, *args):
            pass

        def do_GET(self):
            parsed = urlsplit(self.path)
            params = parse_qs(parsed.query)
            if (
                parsed.path != "/oauth"
                or params.get("state") != [state]
                or self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}"
            ):
                self.send_error(400)
                return
            answer.update(params)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write("Volvé a AKUA para ver el resultado. Podés cerrar esta pestaña.".encode())

    class QuietServer(HTTPServer):
        def handle_error(self, request, client_address):
            # Nunca imprimir la URL de autorización ni el código de retorno.
            pass

    with QuietServer(("127.0.0.1", 0), Callback) as server:
        server.timeout = 1
        redirect = f"http://127.0.0.1:{server.server_port}/oauth"
        params = dict(
            client_id=client["client_id"],
            redirect_uri=redirect,
            response_type="code",
            scope=SCOPES,
            access_type="offline",
            prompt="consent",
            state=state,
            code_challenge=challenge,
            code_challenge_method="S256",
        )
        if not webbrowser.open_new_tab("https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params)):
            raise ConnectionIssue("No se pudo abrir el navegador externo.")
        deadline = time.monotonic() + 180
        while not answer and time.monotonic() < deadline:
            server.handle_request()
    if not answer.get("code"):
        raise ConnectionIssue("Permiso cancelado o vencido. Intentá conectar nuevamente.")
    return exchange(
        TOKEN,
        data=dict(
            client,
            code=answer["code"][0],
            redirect_uri=redirect,
            grant_type="authorization_code",
            code_verifier=verifier,
        ),
    )


class DesktopGoogle:
    def __init__(self, base, cfg):
        self.cfg = cfg
        self.path = base / f"google-{cfg['season']}.dpapi"

    def connected(self):
        return self.path.is_file()

    def authorize(self, raw):
        if os.name != "nt":
            raise ConnectionIssue(
                "La conexión requiere la protección de credenciales de Windows. Podés usar CSV."
            )
        import win32crypt

        # No usar endpoints suministrados en el archivo.
        installed = json.loads(raw)["installed"]
        client = {key: installed[key] for key in ("client_id", "client_secret")}
        if (
            not re.fullmatch(r"[\w.-]+\.apps\.googleusercontent\.com", client["client_id"])
            or not client["client_secret"]
        ):
            raise ValueError
        tokens = request_code(client)
        self.schema(tokens["access_token"])
        protected = json.dumps(
            dict(client, refresh_token=tokens["refresh_token"], form=self.cfg["id"])
        ).encode()
        return win32crypt.CryptProtectData(protected, "AKUA", None, None, None, 1)

    def credentials(self):
        if os.name != "nt" or not self.connected():
            raise ConnectionIssue("Conectá la cuenta autorizada en Windows.")
        import win32crypt

        cfg = json.loads(win32crypt.CryptUnprotectData(self.path.read_bytes(), None, None, None, 1)[1])
        previous = cfg.pop("previous_form", None)
        if self.cfg["id"] not in (cfg.pop("form"), previous):
            raise ConnectionIssue("Volvé a conectar el formulario de esta temporada.")
        return cfg

    def switch(self, cfg):
        """Validar el nuevo destino antes de tocar la conexión anterior."""
        import win32crypt

        client = self.credentials()
        token = exchange(TOKEN, data=dict(client, grant_type="refresh_token"))["access_token"]
        candidate = DesktopGoogle(self.path.parent, cfg)
        candidate.schema(token)

        # Datos puente protegidos para tolerar un cierre entre los dos reemplazos.
        def protect(**extra):
            payload = json.dumps(dict(client, form=cfg["id"], **extra)).encode()
            return win32crypt.CryptProtectData(payload, "AKUA", None, None, None, 1)

        return protect(previous_form=self.cfg["id"]), protect()

    def revoke(self):
        exchange("https://oauth2.googleapis.com/revoke", data={"token": self.credentials()["refresh_token"]})

    def schema(self, token):
        form = exchange("https://forms.googleapis.com/v1/forms/" + self.cfg["id"], bearer=token)
        if (
            form["formId"] != self.cfg["id"]
            or form["responderUri"].split("?")[0] != self.cfg["url"].split("?")[0]
        ):
            raise ConnectionIssue("El enlace público y el ID de edición no corresponden al mismo formulario.")
        list(api_entries(form, []))
        return form

    def read(self):
        token = exchange(TOKEN, data=dict(self.credentials(), grant_type="refresh_token"))["access_token"]
        form = self.schema(token)
        url = "https://forms.googleapis.com/v1/forms/" + self.cfg["id"] + "/responses?"
        params = {"pageSize": 100}
        results = []
        seen = set()
        while True:
            page = exchange(url + urlencode(params), bearer=token)
            results.extend(api_entries(form, page.get("responses", [])))
            cursor = page.get("nextPageToken")
            if not cursor:
                return results
            if cursor in seen or len(results) > 50000:
                raise ConnectionIssue("Consulta demasiado grande o incompleta. No se aplicaron cambios.")
            seen.add(cursor)
            params["pageToken"] = cursor
