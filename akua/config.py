"""Configuración local. Los datos no viven en el repositorio."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    host: str
    port: int
    testing: bool
    debug_errors: bool

    @property
    def database_path(self) -> Path:
        return self.data_dir / "akua.sqlite3"

    @property
    def database_url(self) -> str:
        return "sqlite:///" + self.database_path.resolve().as_posix()


def load_settings() -> Settings:
    override = os.environ.get("AKUA_DATA_DIR", "").strip()
    if override:
        data_dir = Path(override).expanduser()
    else:
        local = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        profile = os.environ.get("AKUA_PROFILE", "").strip()
        folder = {
            "produccion": "GestionColoniaOficial",
            "pruebas": "GestionColoniaPruebas",
        }.get(profile, "GestionColonia")
        data_dir = base / "AKUA" / folder
    from akua.services.vault import recover
    recover(data_dir.resolve())
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "fotos").mkdir(exist_ok=True)
    (data_dir / "documentos").mkdir(exist_ok=True)
    host = os.environ.get("AKUA_HOST", "127.0.0.1").strip() or "127.0.0.1"
    return Settings(
        data_dir=data_dir,
        host=host,
        port=_port(os.environ.get("AKUA_PORT", "8765")),
        testing=os.environ.get("AKUA_TESTING") == "1",
        debug_errors=os.environ.get("AKUA_DEBUG") == "1",
    )


def assert_loopback(host: str) -> str:
    cleaned = host.strip()
    if cleaned not in LOOPBACK_HOSTS:
        raise RuntimeError("AKUA solo puede escuchar en loopback.")
    if cleaned == "localhost":
        return "127.0.0.1"
    return cleaned


def _port(raw: str) -> int:
    try:
        port = int(raw)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("AKUA_PORT tiene que ser un número.") from exc
    if not 1 <= port <= 65535:
        raise RuntimeError("AKUA_PORT está fuera de rango.")
    return port
