"""Regenerar el modelo desde la raíz con python -m herramientas.generar_formulario."""

import json
from pathlib import Path

from akua.services.health import DECLARATION
from akua.services.responses import GRID_OPTIONS, GRIDS, LABELS, RELATIONSHIP_LABELS, YESNO


def generate():
    options = {key: ["Sí", "No", "Sin informar"] for key in YESNO | {"coverage_status"}}
    options.update(
        second_kinship=list(RELATIONSHIP_LABELS.values()),
        tutor_kinship=list(RELATIONSHIP_LABELS.values()),
        blood_group=["A", "B", "O", "AB"],
        blood_rh=["Positivo", "Negativo"],
    )
    questions = []
    for key, title in LABELS.items():
        if key == "conditions_notes":
            continue
        if key == "condicion_sarampion":
            questions.extend([name, GRID_OPTIONS, list(rows)] for name, rows in GRIDS.items())
        if not key.startswith("condicion_") or key == "condicion_otras":
            questions.append([title, options.get(key, [])])
        if key == "condicion_otras":
            questions.append([LABELS["conditions_notes"], []])
    rows = ",\n".join("    " + json.dumps(q, ensure_ascii=False) for q in questions)
    script = Path(__file__).resolve().parents[1] / "formularios/CrearFormulario.gs"
    template = script.with_suffix(".in").read_text(encoding="utf8")
    return template.replace("%%PREGUNTAS%%", rows).replace("%%DECLARACION%%", DECLARATION)


if __name__ == "__main__":
    Path("formularios/CrearFormulario.gs").write_text(generate(), encoding="utf8")
