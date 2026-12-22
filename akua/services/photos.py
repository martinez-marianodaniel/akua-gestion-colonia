"""Copia propia de la foto. El nombre del archivo es el id interno, no el original."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 20_000_000
_ALLOWED = frozenset({"JPEG", "PNG", "WEBP"})


class PhotoError(Exception):
    pass


def save_portrait(data_dir: Path, person_id: int, blob: bytes) -> None:
    full_png, mini_png = prepare_portrait(blob)
    swap_portrait(data_dir, person_id, full_png, mini_png)


def swap_portrait(data_dir: Path, person_id: int, full_png: bytes, mini_png: bytes) -> tuple[bytes | None, bytes | None]:
    folder = _folder(data_dir, person_id)
    folder.mkdir(parents=True, exist_ok=True)
    previous_full = _read(folder / "full.png")
    previous_mini = _read(folder / "mini.png")
    _atomic(folder / "full.png", full_png)
    _atomic(folder / "mini.png", mini_png)
    return previous_full, previous_mini


def restore_portrait(data_dir: Path, person_id: int, full_png: bytes | None, mini_png: bytes | None) -> None:
    folder = _folder(data_dir, person_id)
    if full_png is None and mini_png is None:
        remove_portrait(data_dir, person_id)
        return
    folder.mkdir(parents=True, exist_ok=True)
    if full_png is not None:
        _atomic(folder / "full.png", full_png)
    if mini_png is not None:
        _atomic(folder / "mini.png", mini_png)


def remove_portrait(data_dir: Path, person_id: int) -> None:
    folder = _folder(data_dir, person_id)
    for name in ("full.png", "mini.png"):
        path = folder / name
        if path.exists():
            path.unlink()


def stored_portrait(data_dir: Path, person_id: int, kind: str) -> Path:
    if kind not in {"mini", "legajo"}:
        raise PhotoError("tipo")
    folder = _folder(data_dir, person_id)
    path = folder / ("mini.png" if kind == "mini" else "full.png")
    if not path.is_file():
        raise PhotoError("falta")
    return path


def prepare_portrait(blob: bytes) -> tuple[bytes, bytes]:
    if not blob:
        raise PhotoError("Elegí una imagen antes de guardarla.")
    if len(blob) > MAX_BYTES:
        raise PhotoError("La imagen supera los 8 MB.")
    previous = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        try:
            with Image.open(BytesIO(blob)) as probe:
                probe.verify()
            with Image.open(BytesIO(blob)) as image:
                if image.format not in _ALLOWED:
                    raise PhotoError("Usá un archivo JPG, PNG o WEBP.")
                turned = ImageOps.exif_transpose(image)
                rgb = turned.convert("RGB")
        except PhotoError:
            raise
        except Exception as exc:
            raise PhotoError("El archivo no es una imagen válida.") from exc
    finally:
        Image.MAX_IMAGE_PIXELS = previous
    full = rgb.copy()
    full.thumbnail((800, 800), Image.Resampling.LANCZOS)
    mini = rgb.copy()
    mini.thumbnail((96, 96), Image.Resampling.LANCZOS)
    return _png(full), _png(mini)


def _png(image: Image.Image) -> bytes:
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _folder(data_dir: Path, person_id: int) -> Path:
    root = (data_dir / "fotos").resolve()
    folder = (root / str(int(person_id))).resolve()
    if not folder.is_relative_to(root):
        raise PhotoError("ruta")
    return folder


def _read(path: Path) -> bytes | None:
    if path.is_file():
        return path.read_bytes()
    return None


def _atomic(path: Path, payload: bytes) -> None:
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_bytes(payload)
    try:
        temporary.replace(path)
    except PermissionError:
        path.write_bytes(payload)
        if temporary.exists():
            temporary.unlink()
