"""Pruebas públicas de AKUA. Solo usan datos inventados y una carpeta temporal."""
import json
import os
import tempfile
import unittest
from io import BytesIO
from unittest.mock import patch

from openpyxl import Workbook
from sqlalchemy import func, select

from akua import create_app
from akua.extensions import db_session as db, dispose_engine, get_engine
from akua.migrations import upgrade
from akua.models import Enrollment, Person, Payment
from akua.services.batch_review import bulk_groups
from akua.services.excel_book import read_workbook
from akua.services.intake import apply_batch, store_report
from akua.services.interpretation import proposals
from akua.services.seed import ensure_operating_catalog


def ejemplo():
    book = Workbook()
    book.active.title = "Gastos"
    book.active.append(["Concepto", "Costo"])
    for mes in ("dic", "ene", "feb"):
        hoja = book.create_sheet("6-7 " + mes)
        hoja.append(["Inscripciones"])
        hoja.append(["Nº", "NOMBRE Y APELLIDO", "TURNO M/T", "NOMBRE MADRE O PADRE",
                     "TELEFONO 1", "TELEFONO 2", "OBSERVACION", "INSCRIPCION",
                     "fecha de inscripcion", "seña 1", "SEÑA 2", "TOTAL", "FICHA SALUD"])
        hoja.append([1, "Luna Estelar", "t", "Familia Ficticia", "00000001", "", "", 20000])
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


class PruebasPortfolio(unittest.TestCase):
    def setUp(self):
        directorio = tempfile.TemporaryDirectory()
        self.addCleanup(directorio.cleanup)
        entorno = patch.dict(os.environ, AKUA_DATA_DIR=directorio.name,
                             AKUA_PROFILE="produccion", AKUA_TESTING="1", AKUA_SEED="0")
        entorno.start()
        self.addCleanup(entorno.stop)
        self.app = create_app()
        self.addCleanup(dispose_engine)
        contexto = self.app.app_context()
        contexto.push()
        self.addCleanup(contexto.pop)
        self.addCleanup(db.remove)
        upgrade(get_engine())
        ensure_operating_catalog()

    def test_primer_inicio(self):
        self.assertEqual(db.scalar(select(func.count(Person.id))), 0)
        with self.app.test_client() as client:
            self.assertIn("Creá tu contraseña", client.get("/acceso").text)

    def test_reimportacion_y_senas_mensuales(self):
        payload = ejemplo()
        for _ in range(2):
            libro = read_workbook(payload, "ejemplo.xlsx")
            self.assertFalse(libro.incompatible)
            self.assertEqual(len(libro.rows), 3)
            self.assertEqual(libro.sheets[0].role, "ignorada")
            lote = store_report(db, libro)
            db.commit()
            grupos, _ = bulk_groups(db, lote, list(proposals(db, lote)))
            elegidos = {k: dict(stamp=g["stamp"], ids=[i["id"] for i in g["options"]])
                        for k, g in grupos.items() if k == "senas"}
            ok, mensaje = apply_batch(db, lote.id, self.app.config["SETTINGS"].database_path,
                                      review={"grupos": json.dumps(elegidos)})
            self.assertTrue(ok, mensaje)
            self.assertEqual(db.scalar(select(func.count(Person.id))), 1)
            self.assertEqual(db.scalar(select(func.count(Enrollment.id))), 3)
            self.assertEqual(db.scalar(select(func.count(Payment.id))), 3)
            self.assertEqual(db.scalar(select(func.sum(Payment.amount_cents))), 6000000)
