from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from html import escape
from math import inf
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

LABEL_OVERRIDES = {
    "apmag": "Apparent magnitude",
    "datetime_local": "Local date and time",
    "datetime_utc": "UTC date and time",
    "id": "ID",
    "moon_illumination_fraction": "Moon illumination",
    "ra": "Right ascension",
    "utc": "UTC",
    "zhr": "Zenithal hourly rate",
}

MISSING_VALUES = {"", "none", "null", "nan", "n/a"}
RATING_TONES = {
    "excellent": "excellent",
    "good": "good",
    "fair": "fair",
    "poor": "poor",
    "limited": "poor",
    "query_failed": "unavailable",
    "unavailable": "unavailable",
}
RATING_PRIORITY = {"excellent": 4, "good": 3, "fair": 2, "poor": 1, "limited": 1}


@dataclass(frozen=True)
class OpportunityView:
    """A renderer-owned candidate; its score is copied, never recalculated."""

    key: str
    category: str
    title: str
    date_local: str
    rating: str
    reason: str
    score: float | None = None
    source_order: int = 0
    observable: bool = True
    complete: bool = True
    include_when_poor: bool = False
    event_type: str = ""
    target: str = ""


@dataclass(frozen=True)
class MonthSummaryView:
    month: int
    verdict: str
    rating: str
    best_dark_window: str | None
    moon_state: str
    highlights: tuple[OpportunityView, ...] = ()
    month_name: str = ""
    href: str = ""
    lead_category: str = "General observing"
    index_summary: str = ""
    index_dark_window: str | None = None
    moon_illumination: float | None = None
    calendar_events: tuple[OpportunityView, ...] = ()
    dark_period: str = ""
    least_moon_date: str = ""
    lead_planet: str = ""

    def __post_init__(self) -> None:
        _validate_month(self.month)
        if len(self.highlights) > 2:
            raise ValueError("A month summary can contain at most two highlights")


@dataclass(frozen=True)
class EclipseView:
    title: str
    maximum: str
    best_visible: str
    visible_phases: tuple[tuple[str, str], ...]
    depth: str
    expectation: str


@dataclass(frozen=True)
class AnnualOverviewView:
    year: int
    site_id: str
    site_slug: str
    months: tuple[MonthSummaryView, ...]
    highlights: tuple[OpportunityView, ...] = ()
    planet_seasons: tuple[PlanetSeasonView, ...] = ()
    eclipses: tuple[EclipseView, ...] = ()

    def __post_init__(self) -> None:
        if tuple(month.month for month in self.months) != tuple(range(1, 13)):
            raise ValueError("An annual overview requires months 1 through 12 in order")


@dataclass(frozen=True)
class PlanetSeasonView:
    planet: str
    best_date: str
    best_altitude_deg: float | None
    rating: str


@dataclass(frozen=True)
class NightWindowView:
    date: str
    start_local: str
    end_local: str
    duration_minutes: float
    moon_illumination: float | None


@dataclass(frozen=True)
class MilkyWaySessionView:
    date: str
    start_local: str
    end_local: str
    duration_minutes: float
    max_altitude_deg: float
    rating: str


@dataclass(frozen=True)
class MoonSampleView:
    date: str
    illumination: float
    phase_index: float
    illuminated_path: str


@dataclass(frozen=True)
class PlanetMonthView:
    planet: str
    best_date: str
    best_time_local: str
    altitude_deg: float
    rating: str
    period: str


@dataclass(frozen=True)
class PlanetGroupView:
    period: str
    planets: tuple[PlanetMonthView, ...]


@dataclass(frozen=True)
class DownloadView:
    label: str
    filename: str


@dataclass(frozen=True)
class MonthGuideView:
    year: int
    month: int
    site_id: str
    site_slug: str
    verdict: str
    highlights: tuple[OpportunityView, ...] = ()
    rating: str = "unavailable"
    month_name: str = ""
    new_moon_date: str | None = None
    full_moon_date: str | None = None
    representative_date: str | None = None
    dusk_local: str | None = None
    dawn_local: str | None = None
    planner_default_date: str | None = None
    night_plans: tuple[dict[str, object], ...] = ()
    moon_samples: tuple[MoonSampleView, ...] = ()
    best_dark_moon: MoonSampleView | None = None
    dark_windows: tuple[NightWindowView, ...] = ()
    milky_way_sessions: tuple[MilkyWaySessionView, ...] = ()
    planet_groups: tuple[PlanetGroupView, ...] = ()
    other_opportunities: tuple[OpportunityView, ...] = ()
    data_notes: tuple[str, ...] = ()
    downloads: tuple[DownloadView, ...] = ()
    lead_planet: str = ""
    lead_category: str = ""

    def __post_init__(self) -> None:
        _validate_month(self.month)
        if len(self.highlights) > 5:
            raise ValueError("A monthly guide can contain at most five highlights")


def _validate_month(month: int) -> int:
    if not 1 <= month <= 12:
        raise ValueError(f"Invalid month: {month!r}")
    return month


def opportunity_is_eligible(candidate: OpportunityView) -> bool:
    """Return whether a candidate can appear in an editorial highlight list."""
    rating = candidate.rating.strip().lower()
    if not (
        candidate.observable
        and candidate.complete
        and candidate.title.strip()
        and candidate.reason.strip()
        and candidate.date_local.strip()
    ):
        return False
    if rating == "poor":
        return candidate.include_when_poor
    return rating in {"excellent", "good", "fair"}


def rank_opportunities(
    candidates: Iterable[OpportunityView],
    *,
    limit: int,
    month: int | None = None,
) -> tuple[OpportunityView, ...]:
    """Select eligible highlights using a stable, documented display order."""
    if limit < 0:
        raise ValueError("Highlight limit cannot be negative")
    if month is not None:
        _validate_month(month)

    eligible = [
        candidate
        for candidate in candidates
        if opportunity_is_eligible(candidate)
        and (month is None or candidate.date_local[5:7] == f"{month:02d}")
    ]
    eligible.sort(
        key=lambda candidate: (
            -RATING_PRIORITY[candidate.rating.strip().lower()],
            -(candidate.score if candidate.score is not None else -inf),
            candidate.date_local,
            candidate.source_order,
            candidate.title.casefold(),
        )
    )
    return tuple(eligible[:limit])


def humanize_label(name: str) -> str:
    key = name.strip().lower()
    if key in LABEL_OVERRIDES:
        return LABEL_OVERRIDES[key]
    return key.replace("_", " ").strip().capitalize()


def format_local_datetime(value: object, timezone_name: str | None = None) -> str:
    text = str(value).strip()
    if text.lower() in MISSING_VALUES:
        return "—"
    try:
        parsed = datetime.fromisoformat(text)
        if timezone_name and parsed.tzinfo is not None:
            parsed = parsed.astimezone(ZoneInfo(timezone_name))
    except (ValueError, ZoneInfoNotFoundError):
        return text

    hour = parsed.strftime("%I").lstrip("0") or "0"
    rendered = f"{parsed.day} {parsed.strftime('%b %Y')}, {hour}:{parsed.strftime('%M %p').lower()}"
    if parsed.tzinfo is not None:
        zone = parsed.tzname()
        if zone:
            rendered += f" {zone}"
    return rendered


def format_local_date(value: object, *, include_year: bool = False) -> str:
    text = str(value).strip()
    if text.lower() in MISSING_VALUES:
        return "—"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return text
    rendered = f"{parsed.day} {parsed.strftime('%b')}"
    return f"{rendered} {parsed.year}" if include_year else rendered


def format_local_time(value: object) -> str:
    text = str(value).strip()
    if text.lower() in MISSING_VALUES:
        return "—"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return text
    hour = parsed.strftime("%I").lstrip("0") or "0"
    return f"{hour}:{parsed.strftime('%M %p').lower()}"


def format_duration_minutes(value: float) -> str:
    hours, minutes = divmod(round(value), 60)
    return f"{hours}h {minutes:02d}m" if hours else f"{minutes}m"


def rating_tone(value: object) -> str:
    return RATING_TONES.get(str(value).strip().lower(), "neutral")


def format_display_value(
    column: str,
    value: object,
    *,
    timezone_name: str | None = None,
) -> str:
    if value is None or str(value).strip().lower() in MISSING_VALUES:
        return "—"
    text = str(value).strip()
    key = column.lower()
    if "datetime" in key or key.endswith(("_local", "_utc")):
        return format_local_datetime(text, timezone_name)
    if key == "moon_illumination_fraction":
        try:
            return f"{float(text):.0%}"
        except ValueError:
            return text
    if text.lower() in {"true", "false"}:
        return "Yes" if text.lower() == "true" else "No"
    if key in {"rating", "score"} and not text.replace(".", "", 1).isdigit():
        return text.replace("_", " ").capitalize()
    return text


def escape_display(value: object) -> str:
    """Escape display text for the current pre-template renderer."""
    return escape(str(value), quote=True)
