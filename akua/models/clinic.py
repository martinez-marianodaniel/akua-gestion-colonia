"""Ficha médica por temporada, documentos privados y perfil de la instalación."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from akua.extensions import Base


class Installation(Base):
    __tablename__ = "installations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    profile: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class HealthForm(Base):
    __tablename__ = "health_forms"
    __table_args__ = (UniqueConstraint("person_id", "season_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_id: Mapped[int] = mapped_column(
        ForeignKey("persons.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    season_id: Mapped[int] = mapped_column(ForeignKey("seasons.id"), nullable=False, index=True)
    delivery_status: Mapped[str] = mapped_column(String(20), nullable=False)
    coverage_status: Mapped[str] = mapped_column(String(20), nullable=False, default="sin_informar")
    coverage_name: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    coverage_number: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    coverage_phone: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    coverage_address: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    conditions_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    conditions_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    surgeries: Mapped[str] = mapped_column(Text, nullable=False, default="")
    traumas: Mapped[str] = mapped_column(Text, nullable=False, default="")
    fractures: Mapped[str] = mapped_column(Text, nullable=False, default="")
    relevant_history: Mapped[str] = mapped_column(Text, nullable=False, default="")
    history_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    allergies: Mapped[str] = mapped_column(String(20), nullable=False, default="sin_informar")
    allergy_detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    allergy_avoidance: Mapped[str] = mapped_column(Text, nullable=False, default="")
    coagulation: Mapped[str] = mapped_column(String(20), nullable=False, default="sin_informar")
    medication: Mapped[str] = mapped_column(String(20), nullable=False, default="sin_informar")
    medication_detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    treatment: Mapped[str] = mapped_column(String(20), nullable=False, default="sin_informar")
    treatment_detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    blood_group: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    blood_rh: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    vaccines: Mapped[str] = mapped_column(String(20), nullable=False, default="sin_informar")
    missing_vaccines: Mapped[str] = mapped_column(Text, nullable=False, default="")
    vaccine_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    signer_guardian_id: Mapped[int | None] = mapped_column(ForeignKey("guardians.id", ondelete="SET NULL"))
    reception_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    support_document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"), nullable=True)
    recorded_on: Mapped[date | None] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="carga_manual")
    content_state: Mapped[str] = mapped_column(String(20), nullable=False, default="sin_cargar")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class HealthRevision(Base):
    __tablename__ = "health_revisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    health_form_id: Mapped[int] = mapped_column(
        ForeignKey("health_forms.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    snapshot: Mapped[str] = mapped_column(Text, nullable=False)


class StoredDocument(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_id: Mapped[int] = mapped_column(
        ForeignKey("persons.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    season_id: Mapped[int] = mapped_column(ForeignKey("seasons.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    description: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    label: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    stored_name: Mapped[str | None] = mapped_column(String(48), unique=True)
    media_type: Mapped[str | None] = mapped_column(String(40))
    byte_size: Mapped[int | None] = mapped_column(Integer)
    physical: Mapped[int] = mapped_column(Integer, default=0)
    received_on: Mapped[date | None] = mapped_column(Date)
    signer: Mapped[str] = mapped_column(String(120), default="")
    signature: Mapped[str] = mapped_column(String(20), default="sin_informar")
    attached_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="activo")
    withdraw_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    replaced_by_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
