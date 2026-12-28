from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from akua.extensions import Base


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enrollment_id: Mapped[int] = mapped_column(
        ForeignKey("enrollments.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    paid_on: Mapped[date | None] = mapped_column(Date)
    period_id: Mapped[int | None] = mapped_column(ForeignKey("periods.id"))
    operation_key: Mapped[str | None] = mapped_column(String(64), index=True)
    concept: Mapped[str] = mapped_column(String(20), nullable=False)
    concept_detail: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    method: Mapped[str | None] = mapped_column(String(20))
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    void_reason: Mapped[str | None] = mapped_column(Text)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    client_key: Mapped[str | None] = mapped_column(String(64), unique=True)
    account_snapshot: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    enrollment: Mapped[Enrollment] = relationship(back_populates="payments")
    receipt: Mapped[Receipt | None] = relationship(back_populates="payment", uselist=False)


class Receipt(Base):
    __tablename__ = "receipts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    payment_id: Mapped[int] = mapped_column(
        ForeignKey("payments.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    snapshot: Mapped[str] = mapped_column(Text, nullable=False)

    payment: Mapped[Payment] = relationship(back_populates="receipt")


class ReceiptCounter(Base):
    __tablename__ = "receipt_counters"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    next_number: Mapped[int] = mapped_column(Integer, nullable=False)
