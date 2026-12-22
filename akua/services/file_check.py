"""Comprueba que un archivo sea un PDF, JPG o PNG real.

La revisión estructural no garantiza que el archivo esté libre de contenido malicioso.
No se ejecutan scripts ni se abren archivos embebidos.
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.errors import PdfReadError

_MAX_EDGE = 8_000
_MAX_PIXELS = 20_000_000
_MAX_PAGES = 30
_SUFFIXES = {".pdf": "pdf", ".jpg": "jpg", ".jpeg": "jpg", ".png": "png"}


def check_upload(filename: str, data: bytes) -> tuple[str, str] | str:
    suffix = Path(filename or "").suffix.lower()
    expected = _SUFFIXES.get(suffix)
    sniffed = _sniff(data)
    if expected is None or sniffed is None:
        return "El archivo tiene que ser un PDF, JPG o PNG."
    kind, media = sniffed
    if expected != kind:
        return "El contenido no coincide con la extensión."
    if kind == "pdf":
        error = _pdf(data)
    else:
        error = _image(data, kind)
    if error:
        return error
    return kind, media


def _sniff(data: bytes) -> tuple[str, str] | None:
    if data.startswith(b"%PDF-"):
        return "pdf", "application/pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg", "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", "image/png"
    return None


def _pdf(data: bytes) -> str | None:
    try:
        reader = PdfReader(BytesIO(data), strict=False)
        if reader.is_encrypted:
            reader.decrypt("")
        if reader.is_encrypted:
            return "El PDF está protegido con contraseña y no se puede incorporar."
        count = len(reader.pages)
        if count < 1:
            return "El PDF no tiene páginas."
        if count > _MAX_PAGES:
            return "El PDF supera las 30 páginas."
        for page in reader.pages:
            box = page.mediabox
            if float(box.width) <= 0 or float(box.height) <= 0:
                return "El PDF no tiene una página válida."
    except (PdfReadError, ValueError, TypeError):
        return "El archivo no es un PDF válido."
    except Exception:
        return "El archivo no es un PDF válido."
    return None


def _image(data: bytes, kind: str) -> str | None:
    previous = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = _MAX_PIXELS + 1
    try:
        with Image.open(BytesIO(data)) as image:
            image.verify()
        with Image.open(BytesIO(data)) as image:
            width, height = image.size
            if width < 1 or height < 1 or width > _MAX_EDGE or height > _MAX_EDGE or width * height > _MAX_PIXELS:
                return "La imagen supera el tamaño permitido."
            if kind == "jpg" and image.format != "JPEG":
                return "El contenido no coincide con un JPG."
            if kind == "png" and image.format != "PNG":
                return "El contenido no coincide con un PNG."
            image.load()
    except Image.DecompressionBombError:
        return "La imagen supera el tamaño permitido."
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        return "La imagen está dañada o no se puede leer."
    except Exception:
        return "La imagen está dañada o no se puede leer."
    finally:
        Image.MAX_IMAGE_PIXELS = previous
    return None
