"""Ilustraciones de ejemplo. No son fotos de personas."""

from __future__ import annotations

import shutil
import threading
from pathlib import Path

from PIL import Image, ImageDraw

_lock = threading.Lock()

_BACKGROUNDS = (
    (6, 74, 131),
    (8, 124, 185),
    (12, 90, 138),
    (10, 58, 102),
    (16, 108, 146),
    (7, 82, 112),
)
_SKINS = (
    (244, 220, 196),
    (232, 190, 154),
    (214, 168, 132),
    (198, 146, 110),
    (168, 118, 86),
    (150, 102, 74),
)
_HAIR = (
    (42, 32, 28),
    (72, 48, 36),
    (28, 28, 32),
    (92, 60, 36),
    (48, 36, 32),
    (20, 20, 24),
)
_SHIRTS = (
    (245, 250, 255),
    (73, 197, 232),
    (226, 240, 248),
    (14, 92, 140),
)


def ensure_avatar(data_dir: Path, person_id: int, kind: str, illustration: str) -> Path:
    if kind not in {"mini", "legajo"}:
        raise ValueError(kind)
    root = (data_dir / "fotos").resolve()
    folder = (root / str(person_id)).resolve()
    if not folder.is_relative_to(root):
        raise ValueError("ruta")
    full = folder / "full.png"
    mini = folder / "mini.png"
    with _lock:
        if not full.exists():
            if illustration not in {"chico.png", "chica.png", "neutro.png"}:
                raise ValueError("ilustración")
            folder.mkdir(parents=True, exist_ok=True)
            source = Path(__file__).resolve().parents[1] / "static" / "avatares" / illustration
            temporary = full.with_suffix(".tmp")
            shutil.copyfile(source, temporary)
            temporary.replace(full)
        if kind == "mini" and not mini.exists():
            with Image.open(full) as image:
                image.resize((96, 96), Image.Resampling.LANCZOS).save(mini, "PNG")
    return mini if kind == "mini" else full


def render_avatar(path: Path, size: int, salt: int, background: tuple[int, int, int] | None = None) -> None:
    _render(path, size, salt, background)


def _render(path: Path, size: int, salt: int, background: tuple[int, int, int] | None = None) -> None:
    if background is None:
        background = _BACKGROUNDS[salt % len(_BACKGROUNDS)]
    skin = _SKINS[(salt // 2) % len(_SKINS)]
    hair = _HAIR[(salt // 3) % len(_HAIR)]
    shirt = _SHIRTS[(salt // 5) % len(_SHIRTS)]
    style = salt % 4
    image = Image.new("RGB", (size, size), background)
    draw = ImageDraw.Draw(image)
    draw.ellipse(
        (size * 0.58, -size * 0.18, size * 1.12, size * 0.42),
        fill=_mix(background, (255, 255, 255), 0.16),
    )
    if style in (1, 3):
        draw.ellipse((size * 0.16, size * 0.14, size * 0.84, size * 0.80), fill=hair)
    draw.ellipse((size * 0.06, size * 0.70, size * 0.94, size * 1.28), fill=shirt)
    draw.rectangle((size * 0.42, size * 0.58, size * 0.58, size * 0.78), fill=skin)
    draw.ellipse((size * 0.28, size * 0.18, size * 0.72, size * 0.66), fill=skin)
    if style == 0:
        draw.chord(
            (size * 0.28, size * 0.12, size * 0.72, size * 0.50),
            start=200,
            end=340,
            fill=hair,
        )
    elif style == 2:
        draw.ellipse((size * 0.26, size * 0.14, size * 0.74, size * 0.40), fill=hair)
    elif style == 3:
        draw.pieslice(
            (size * 0.26, size * 0.12, size * 0.74, size * 0.46),
            start=200,
            end=340,
            fill=hair,
        )
    if size >= 280:
        eye_y = size * 0.40
        eye = max(3, size // 70)
        ink = (55, 40, 36)
        draw.ellipse((size * 0.38, eye_y, size * 0.38 + eye * 2, eye_y + eye * 2), fill=ink)
        draw.ellipse((size * 0.54, eye_y, size * 0.54 + eye * 2, eye_y + eye * 2), fill=ink)
        draw.arc(
            (size * 0.42, size * 0.46, size * 0.58, size * 0.58),
            start=20,
            end=160,
            fill=(176, 96, 96),
            width=max(2, size // 160),
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    image.save(temporary, "PNG")
    temporary.replace(path)


def _mix(left: tuple[int, int, int], right: tuple[int, int, int], amount: float) -> tuple[int, int, int]:
    return tuple(int(left[index] * (1 - amount) + right[index] * amount) for index in range(3))
