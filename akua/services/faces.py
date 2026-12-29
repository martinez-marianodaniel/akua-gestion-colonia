"""Ilustración sugerida por el nombre. No es un dato de sexo ni de género."""

from __future__ import annotations

from akua.text_norm import fold

_BOYS = frozenset(
    """aaron agustin alan alejandro alejo amadeo andres antonio bastian bautista benicio
    benjamin blas brayan bruno carlos ciro daniel dante dario david diego
    dylan elias emiliano emilio enzo esteban ezequiel facundo fausto federico felipe
    francisco franco gabriel gael gaspar genaro gino gonzalo hector hugo ian
    ignacio isaias ivan jeremias jeronimo joaco joaquin joel jorge jose juan
    julian kevin lautaro leandro leon leonel liam lisandro lorenzo luca lucas
    manuel marcos mariano martin mateo matias matteo maximiliano maximo miguel milo
    nahuel nathan nicolas nino noah octavio oliver oscar pablo patricio pedro
    rafael ramiro ramon rodrigo salvador santiago santino sebastian simon tadeo teo
    thiago tiago tiziano tobias tomas ulises uriel valentin valentino vicente victor
    walter yago""".split()
)
_GIRLS = frozenset(
    """abril agostina agustina ailen ailin alicia alina alma almendra amelia amparo
    ana andrea angela antonella antonia aurora bautistina beatriz belen bianca bruna
    camila candela carolina cataleya catalina cecilia celeste chiara cielo clara constanza
    daniela danna delfina elena emilia emma esmeralda eugenia eva florencia francisca
    gabriela giuliana guadalupe helena ines irene isabel isabella jazmin jimena josefina
    juana julia julieta justina lara laura lila lola luana lucia luna
    luz magdalena malena malvina mara maria martina mercedes mia micaela milagros
    morena natalia nina nora olivia paula pia pilar renata rita rocio
    sara sarah serena silvina sofia sol soledad trinidad uma valentina valeria
    valery vera victoria violeta vittoria ximena yamila zoe""".split()
)


def suggest_presentation(first_name: str) -> str:
    parts = fold(first_name or "").split()
    token = parts[0] if parts else ""
    if not token or (any(t in _BOYS for t in parts) and any(t in _GIRLS for t in parts)):
        return "neutro"
    if token in _BOYS:
        return "chico"
    if token in _GIRLS:
        return "chica"
    return "neutro"


def presentation_file(choice: str, first_name: str) -> str:
    picked = choice if choice in {"chico", "chica", "neutro"} else suggest_presentation(first_name)
    return f"{picked}.png"


def illustration_file(photo_kind: str, choice: str, first_name: str) -> str:
    if photo_kind in {"ejemplo", "cargada"}:
        return ""
    return presentation_file(choice or "", first_name)


def name_lists() -> dict[str, list[str]]:
    return {"chico": sorted(_BOYS), "chica": sorted(_GIRLS)}
