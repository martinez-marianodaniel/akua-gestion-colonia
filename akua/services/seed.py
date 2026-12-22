"""Inicializa únicamente el catálogo operativo, sin registros personales."""

from __future__ import annotations

from sqlalchemy import select

from akua.extensions import db_session
from akua.models import AgeGroup, Period, Season
from akua.services.initial_catalog import GROUPS, PERIODS, SEASON


def ensure_operating_catalog() -> None:
    """Crea temporada, grupos y períodos si faltan. No pisa fechas ya guardadas."""

    season = db_session.scalar(select(Season).where(Season.is_current.is_(True)))
    if season is None:
        season = db_session.scalar(select(Season).order_by(Season.id))
    if season is None:
        season = Season(
            name=SEASON["name"],
            starts_on=SEASON["starts_on"],
            ends_on=SEASON["ends_on"],
            is_current=True,
        )
        db_session.add(season)
        db_session.flush()
    present_groups = set(db_session.scalars(select(AgeGroup.code)))
    for code, label, sort_order in GROUPS:
        if code not in present_groups:
            db_session.add(AgeGroup(code=code, label=label, sort_order=sort_order))
    present_periods = set(
        db_session.scalars(select(Period.code).where(Period.season_id == season.id))
    )
    for code, label, starts_on, ends_on, sort_order in PERIODS:
        if code not in present_periods:
            db_session.add(
                Period(
                    season_id=season.id,
                    code=code,
                    label=label,
                    starts_on=starts_on,
                    ends_on=ends_on,
                    sort_order=sort_order,
                )
            )
    db_session.commit()
