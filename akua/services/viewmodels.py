from __future__ import annotations

from dataclasses import dataclass

from akua.services.labels import FICHA_FILTER_OPTIONS, SHIFT_OPTIONS, STATUS_OPTIONS


@dataclass
class Filters:
    q: str = ""
    grupo: str = ""
    periodo: str = ""
    turno: str = ""
    estado: str = ""
    situacion: str = ""
    ficha: str = ""
    pagina: int = 1
    sel: int | None = None
    buscar: str = "chicos"

    @property
    def active(self) -> bool:
        return any((self.q, self.grupo, self.periodo, self.turno, self.estado, self.situacion, self.ficha)) or self.buscar in {
            "tutores",
            "todos",
        }

    def query(self, **overrides: object) -> dict[str, object]:
        pagina = self.pagina
        if "pagina" in overrides:
            pagina = overrides.pop("pagina")
        values: dict[str, object] = {
            "q": self.q,
            "grupo": self.grupo,
            "periodo": self.periodo,
            "turno": self.turno,
            "estado": self.estado,
            "situacion": self.situacion,
            "ficha": self.ficha,
            "buscar": self.buscar,
        }
        values.update(overrides)
        data: dict[str, object] = {}
        for key, value in values.items():
            if key == "buscar" and value in ("", None, "chicos"):
                continue
            if value not in ("", None):
                data[key] = value
        if pagina not in (None, 1, "1"):
            data["pagina"] = int(pagina)  # type: ignore[arg-type]
        return data


@dataclass(frozen=True)
class Badge:
    code: str
    label: str


@dataclass
class KidRow:
    id: int
    display_name: str
    dni_label: str
    initials: str
    has_photo: bool
    photo_alt: str
    sort_name: str
    groups: list[str]
    lines: list[str]
    payment_badges: list[Badge]
    medical_badge: Badge
    record_status: str = "activo"
    match_hint: str = ""
    match_rank: int = 1
    avatar_file: str = ""


@dataclass(frozen=True)
class MovementView:
    id: int
    date_label: str
    concept_label: str
    method_label: str
    amount_label: str
    notes: str
    voided: bool
    void_reason: str | None
    voided_label: str
    status_label: str
    receipt_number: str
    amount_cents: int = 0
    void_balance_label: str = ""


@dataclass
class EnrollmentView:
    id: int
    period_label: str
    group_label: str
    group_code: str
    modality_label: str
    modality: str
    shift_label: str
    shift_code: str
    period_code: str | None
    dates_label: str
    notes: str
    status_code: str
    status_label: str
    agreed_label: str
    paid_label: str
    balance_label: str
    balance_cents: int | None
    balance_note: str | None
    movements: list[MovementView]
    date_note: str = ""


@dataclass
class GuardianView:
    id: int
    full_name: str
    kinship: str
    relationship_label: str
    phone_1: str
    phone_2: str | None
    occupation: str
    email: str
    dni_label: str
    is_primary: bool
    shared_with: list[str]
    channels: dict[str, str]


@dataclass
class KidDetail:
    id: int
    display_name: str
    initials: str
    has_photo: bool
    photo_kind: str
    photo_alt: str
    photo_caption: str
    dni_label: str
    birth_label: str
    age_label: str | None
    address_label: str
    notes: str
    record_status: str
    record_label: str
    origin: str
    guardians: list[GuardianView]
    medical_code: str
    medical_label: str
    medical_help: str
    medical_meta: str
    enrollments: list[EnrollmentView]
    groups_label: str
    contact_warning: str
    dni_incomplete: bool
    medical_content_code: str = ""
    medical_content_label: str = ""
    match_hint: str = ""
    avatar_file: str = ""
    avatar_choice: str = ""
    pending_imports: list = None  # type: ignore[assignment]
    name_needs_review: bool = False


@dataclass
class RosterPage:
    filters: Filters
    rows: list[KidRow]
    total: int
    page: int
    pages: int
    start: int
    end: int
    total_label: str
    selected: KidDetail | None
    groups: list[tuple[str, str]]
    periods: list[tuple[str, str]]
    shift_options: tuple[tuple[str, str], ...] = SHIFT_OPTIONS
    status_options: tuple[tuple[str, str], ...] = STATUS_OPTIONS
    ficha_options: tuple[tuple[str, str], ...] = FICHA_FILTER_OPTIONS
    redirect_to: int | None = None
