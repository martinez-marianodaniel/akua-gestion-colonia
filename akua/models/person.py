from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from akua.extensions import Base


class Person(Base):
    __tablename__ = "persons"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    first_name: Mapped[str] = mapped_column(String(80), nullable=False)
    last_name: Mapped[str] = mapped_column(String(80), nullable=False)
    dni: Mapped[str | None] = mapped_column(String(16))
    birth_date: Mapped[date | None] = mapped_column(Date)
    address: Mapped[str | None] = mapped_column(String(160))
    email: Mapped[str | None] = mapped_column(String(120))
    phone: Mapped[str | None] = mapped_column(String(40))
    phone_alt: Mapped[str | None] = mapped_column(String(40))
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    has_example_photo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    photo_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="ninguna")
    avatar_choice: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    record_status: Mapped[str] = mapped_column(String(20), nullable=False, default="activo")
    search_text: Mapped[str] = mapped_column(String(240), nullable=False)
    sort_name: Mapped[str] = mapped_column(String(180), nullable=False)
    origin: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    guardian_links: Mapped[list[PersonGuardian]] = relationship(
        back_populates="person",
        cascade="all, delete-orphan",
    )
    medical: Mapped[MedicalSheet | None] = relationship(back_populates="person", uselist=False)
    enrollments: Mapped[list[Enrollment]] = relationship(back_populates="person")


class Guardian(Base):
    """Adulto reusable. El parentesco vive en el vínculo, para poder compartir hermanos."""

    __tablename__ = "guardians"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    dni: Mapped[str | None] = mapped_column(String(16))
    phone_1: Mapped[str | None] = mapped_column(String(40))
    phone_2: Mapped[str | None] = mapped_column(String(40))
    occupation: Mapped[str | None] = mapped_column(String(80))
    email: Mapped[str | None] = mapped_column(String(120))
    search_text: Mapped[str] = mapped_column(String(240), nullable=False, default="")

    links: Mapped[list[PersonGuardian]] = relationship(back_populates="guardian")


class PersonGuardian(Base):
    __tablename__ = "person_guardians"
    __table_args__ = (UniqueConstraint("person_id", "guardian_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_id: Mapped[int] = mapped_column(
        ForeignKey("persons.id", ondelete="CASCADE"), nullable=False, index=True
    )
    guardian_id: Mapped[int] = mapped_column(
        ForeignKey("guardians.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    kinship: Mapped[str] = mapped_column("relationship", String(20), nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    person: Mapped[Person] = relationship(back_populates="guardian_links")
    guardian: Mapped[Guardian] = relationship(back_populates="links")


class MedicalSheet(Base):
    """Solo el estado de entrega de la ficha en papel. El detalle clínico viene después."""

    __tablename__ = "medical_sheets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person_id: Mapped[int] = mapped_column(
        ForeignKey("persons.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    delivery_status: Mapped[str] = mapped_column(String(20), nullable=False)
    recorded_on: Mapped[date | None] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(20), nullable=False)

    person: Mapped[Person] = relationship(back_populates="medical")
