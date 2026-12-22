"""Lotes de importación. No guardan una copia del Excel completo."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from akua.extensions import Base


class ImportBatch(Base):
    __tablename__ = "import_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    filename: Mapped[str] = mapped_column(String(180), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    backup_name: Mapped[str] = mapped_column(String(180), nullable=False, default="")
    summary_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    result_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")


class ImportRow(Base):
    __tablename__ = "import_rows"
    __table_args__ = (UniqueConstraint("batch_id", "sheet_name", "excel_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("import_batches.id"), nullable=False, index=True)
    sheet_name: Mapped[str] = mapped_column(String(80), nullable=False)
    excel_row: Mapped[int] = mapped_column(Integer, nullable=False)
    group_code: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    period_code: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False, default="pendiente")
    modality_choice: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    cluster_key: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    safe: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_finance: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    inscription_state: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    chosen_person_id: Mapped[int | None] = mapped_column(ForeignKey("persons.id"))
    person_id: Mapped[int | None] = mapped_column(ForeignKey("persons.id"))
    enrollment_id: Mapped[int | None] = mapped_column(ForeignKey("enrollments.id"))
    proposed_json: Mapped[str] = mapped_column(Text, nullable=False)
    baseline_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    issue_key: Mapped[str] = mapped_column(String(64), nullable=False, default="")


class ImportLink(Base):
    __tablename__ = "import_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_key: Mapped[str] = mapped_column(String(180), nullable=False, unique=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("persons.id"), nullable=False, index=True)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ImportFact(Base):
    """Un dato financiero de origen. Varios lotes pueden citar el mismo."""

    __tablename__ = "import_facts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    origin_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    person_id: Mapped[int | None] = mapped_column(ForeignKey("persons.id"), index=True)
    period_code: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    group_code: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    field_code: Mapped[str] = mapped_column(String(20), nullable=False)
    column_letter: Mapped[str] = mapped_column(String(4), nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    numeric_cents: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ImportApply(Base):
    """Cada aplicación de un lote, con su propio respaldo."""

    __tablename__ = "import_applies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("import_batches.id"), nullable=False, index=True)
    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    backup_name: Mapped[str] = mapped_column(String(180), nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)


class ImportCell(Base):
    __tablename__ = "import_cells"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("import_batches.id"), nullable=False, index=True)
    row_id: Mapped[int] = mapped_column(ForeignKey("import_rows.id"), nullable=False, index=True)
    person_id: Mapped[int | None] = mapped_column(ForeignKey("persons.id"))
    enrollment_id: Mapped[int | None] = mapped_column(ForeignKey("enrollments.id"))
    field_code: Mapped[str] = mapped_column(String(20), nullable=False)
    sheet_name: Mapped[str] = mapped_column(String(80), nullable=False)
    excel_row: Mapped[int] = mapped_column(Integer, nullable=False)
    column_letter: Mapped[str] = mapped_column(String(4), nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    numeric_cents: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id"))
    origin_key: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    fact_id: Mapped[int | None] = mapped_column(ForeignKey("import_facts.id"), index=True)
