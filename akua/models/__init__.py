"""Importar este paquete registra todas las tablas en el metadata."""

from akua.models import (
    catalog,
    clinic as clinic_module,
    enrollment as enrollment_module,
    payment as payment_module,
    person as person_module,
    transfer as transfer_module,
)
from akua.models.catalog import AgeGroup, Period, Season
from akua.models.clinic import HealthForm, HealthRevision, Installation, StoredDocument
from akua.models.enrollment import Enrollment
from akua.models.payment import Payment, Receipt, ReceiptCounter
from akua.models.transfer import ImportApply, ImportBatch, ImportCell, ImportFact, ImportLink, ImportRow
from akua.models.person import Guardian, MedicalSheet, Person, PersonGuardian

# Las anotaciones quedan como texto. Estos nombres tienen que existir
# en cada módulo antes de que SQLAlchemy arme las relaciones.
person_module.Enrollment = Enrollment
person_module.Guardian = Guardian
person_module.MedicalSheet = MedicalSheet
person_module.PersonGuardian = PersonGuardian
enrollment_module.Person = Person
enrollment_module.AgeGroup = AgeGroup
enrollment_module.Period = Period
enrollment_module.Season = Season
enrollment_module.Payment = Payment
payment_module.Enrollment = Enrollment
payment_module.Receipt = Receipt
catalog.Season = Season
clinic_module.HealthForm = HealthForm
clinic_module.HealthRevision = HealthRevision
clinic_module.Installation = Installation
clinic_module.StoredDocument = StoredDocument
transfer_module.ImportApply = ImportApply
transfer_module.ImportBatch = ImportBatch
transfer_module.ImportCell = ImportCell
transfer_module.ImportFact = ImportFact
transfer_module.ImportLink = ImportLink
transfer_module.ImportRow = ImportRow

__all__ = [
    "AgeGroup",
    "Enrollment",
    "Guardian",
    "HealthForm",
    "ImportApply",
    "ImportBatch",
    "ImportCell",
    "ImportFact",
    "ImportLink",
    "ImportRow",
    "HealthRevision",
    "Installation",
    "MedicalSheet",
    "Payment",
    "Period",
    "Receipt",
    "ReceiptCounter",
    "Person",
    "PersonGuardian",
    "Season",
    "StoredDocument",
]
