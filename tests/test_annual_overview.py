import csv
from pathlib import Path

import pytest

from paa.render.almanac_views import (
    _candidate_rows,
    build_annual_overview,
    rank_diverse_opportunities,
)


def _write_csv(data_dir: Path, filename: str, rows: list[dict[str, object]]) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    with (data_dir / filename).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _write_overview_fixture(data_dir: Path) -> None:
    _write_csv(
        data_dir,
        "moon_phase.csv",
        [
            {"date": "2027-01-01", "moon_illumination_fraction": 0.4},
            {"date": "2027-01-02", "moon_illumination_fraction": 0.05},
        ],
    )
    _write_csv(
        data_dir,
        "moon_dark_windows.csv",
        [
            {"date": "2027-01-02", "duration_minutes": 180},
            {"date": "2027-01-03", "duration_minutes": 260},
        ],
    )
    _write_csv(
        data_dir,
        "milky_way_monthly_summary.csv",
        [{"month": "2027-01", "window_count": 4, "excellent_count": 2}],
    )
    _write_csv(
        data_dir,
        "milky_way_windows.csv",
        [
            {
                "date": "2027-01-07",
                "start_local": "2027-01-07T02:00:00+10:00",
                "end_local": "2027-01-07T04:00:00+10:00",
                "duration_minutes": 120,
                "max_altitude_deg": 72,
                "quality": "excellent",
            }
        ],
    )
    _write_csv(
        data_dir,
        "planet_visibility_monthly_summary.csv",
        [
            {
                "month": "2027-01",
                "planet": "Jupiter",
                "best_date": "2027-01-10",
                "best_altitude_deg": 61,
                "rating": "excellent",
            },
            {
                "month": "2027-02",
                "planet": "Jupiter",
                "best_date": "2027-02-10",
                "best_altitude_deg": 42,
                "rating": "good",
            },
        ],
    )
    _write_csv(
        data_dir,
        "meteor_showers.csv",
        [
            {
                "id": "geminids",
                "name": "Geminids",
                "peak_date_local": "2027-12-14",
                "radiant_alt_predawn_deg": 35,
                "moon_illumination_fraction": 0.2,
                "score": 4,
                "rating": "good",
            }
        ],
    )
    _write_csv(
        data_dir,
        "minor_planets.csv",
        [
            {
                "target": "4;",
                "best_datetime_local": "2027-11-05T22:00:00+10:00",
                "best_altitude_deg": 67,
                "best_apmag": 6.8,
                "score": 6,
                "rating": "excellent",
            }
        ],
    )
    _write_csv(
        data_dir,
        "comets.csv",
        [
            {
                "target": "10P",
                "best_datetime_local": "",
                "best_altitude_deg": "",
                "best_apmag": "",
                "score": 0,
                "rating": "query_failed",
                "amateur_chaseable": "False",
            }
        ],
    )


def test_annual_overview_selects_month_signals_and_diverse_complete_highlights(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    _write_overview_fixture(data_dir)

    overview = build_annual_overview(2027, "se_qld", data_dir)

    assert len(overview.months) == 12
    january = overview.months[0]
    assert january.moon_illumination == 0.05
    assert january.best_dark_window == "3 Jan 2027 · 4h 20m"
    assert january.lead_category == "Galactic Centre"
    assert "2:00 am to 4:00 am" in january.verdict
    assert january.href == "months/01.html"
    assert {item.category for item in overview.highlights} == {
        "Milky Way",
        "Planets",
        "Meteor showers",
        "Minor planets",
    }
    assert all(item.category != "Comets" for item in overview.highlights)
    assert any(item.title == "4 Vesta" for item in overview.highlights)
    assert overview.planet_seasons[0].best_date == "2027-01-10"


def test_annual_overview_prioritises_outer_planet_opposition(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    _write_overview_fixture(data_dir)
    _write_csv(
        data_dir,
        "planet_visibility_daily.csv",
        [
            {
                "date": "2027-10-04",
                "planet": "Saturn",
                "solar_elong_deg": 177.3,
                "twilight_best_time_local": "2027-10-04T23:30:00+10:00",
                "visibility_rating": "excellent",
            },
            {
                "date": "2027-12-04",
                "planet": "Saturn",
                "solar_elong_deg": 120,
                "twilight_best_time_local": "2027-12-04T20:30:00+10:00",
                "visibility_rating": "excellent",
            },
        ],
    )

    overview = build_annual_overview(2027, "se_qld", data_dir)

    october = overview.months[9]
    december = overview.months[11]
    assert october.lead_category == "Planet opposition"
    assert october.verdict == "Saturn reaches opposition on 4 Oct 2027 and is highest around 11:30 pm."
    assert december.lead_category == "Meteor shower"
    assert "Geminids peak on 14 Dec 2027" in december.verdict


def test_diverse_ranking_validates_limit() -> None:
    assert rank_diverse_opportunities([], limit=0) == ()
    with pytest.raises(ValueError, match="limit"):
        rank_diverse_opportunities([], limit=-1)


def test_occultation_contacts_form_one_ranked_observing_event(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    _write_csv(
        data_dir,
        "lunar_occultations.csv",
        [
            {
                "datetime_local": "2026-06-28T01:58:00+10:00",
                "target": "Antares",
                "target_mag": 1.06,
                "moon_altitude_deg": 43.1,
                "limb": "leading limb",
                "event_type": "Geometric disappearance",
                "is_planetary": False,
                "score": "fair",
            },
            {
                "datetime_local": "2026-06-28T03:01:00+10:00",
                "target": "Antares",
                "target_mag": 1.06,
                "moon_altitude_deg": 32.0,
                "limb": "trailing limb",
                "event_type": "Geometric reappearance",
                "is_planetary": False,
                "score": "fair",
            },
        ],
    )

    occultations = [
        candidate
        for candidate in _candidate_rows(data_dir)
        if candidate.category == "Occultations"
    ]

    assert len(occultations) == 1
    assert occultations[0].rating == "fair"
    assert occultations[0].title == "Moon covers Antares"
    assert "Disappears 1:58 am · Reappears 3:01 am" in occultations[0].reason


def test_annual_calendar_includes_published_events_without_a_total_cap(tmp_path: Path) -> None:
    data = tmp_path / "data"
    planets = ["Jupiter", "Mars", "Neptune", "Saturn", "Uranus"]

    def phenomenon(day, target, event, visibility, value=""):
        return {
            "datetime_local": f"{day}T00:18:00+05:30",
            "target": target, "event": event, "visibility": visibility, "value": value,
        }

    _write_csv(data, "astronomical_phenomena.csv", [
        *(phenomenon(f"2027-{month:02}-01", planet, "Opposition", "Best annual placement")
          for month, planet in enumerate(planets, start=2)),
        phenomenon("2027-01-01", "Venus", "Greatest western elongation", "Morning sky", "46°"),
        phenomenon("2027-08-01", "Moon", "Total lunar eclipse", "Visible at maximum"),
        phenomenon("2027-09-01", "Sun", "Partial solar eclipse", "Below horizon"),
        phenomenon("2027-10-01", "Mars", "Stationary point", "Date applies worldwide"),
        phenomenon("2028-01-01", "Saturn", "Opposition", "Best annual placement"),
    ])

    def conjunction(day, separation, score, altitude=35):
        return {
            "date_local": day, "event_time_local": f"{day}T21:00:00+05:30",
            "event_type": "moon_planet_conjunction", "primary_body": "Moon",
            "secondary_body": "Venus", "separation_deg": separation,
            "alt_primary_deg": altitude, "alt_secondary_deg": 37,
            "sun_altitude_deg": -12, "visibility_rating": "good", "score": score,
        }

    _write_csv(data, "conjunctions.csv", [
        conjunction("2027-01-05", 0.8, 7),
        conjunction("2027-01-06", 0.5, 8),
        conjunction("2027-02-05", 0.3, 8, altitude=-1),
    ])
    overview = build_annual_overview(2027, "malabar_coast", data)
    events = overview.highlights
    assert overview.months[0].calendar_events == events[:2]
    assert overview.months[7].calendar_events == (events[-1],)
    assert not overview.months[8].calendar_events
    assert len(events) == 8
    assert [item.title for item in events if item.event_type == "Opposition"] == [
        f"{planet} opposition" for planet in planets
    ]
    assert [item.date_local for item in events] == sorted(item.date_local for item in events)
    assert events[1].date_local == "2027-01-06T21:00:00+05:30"
    assert events[1].category == "Conjunctions"
    assert events[-1].title == "Total lunar eclipse"


def test_opposition_summary_uses_published_date_over_highest_elongation(tmp_path: Path) -> None:
    _write_csv(tmp_path, "astronomical_phenomena.csv", [{
        "datetime_local": "2027-09-29T00:18:00+10:00",
        "event": "Opposition", "target": "Neptune", "visibility": "Best annual placement",
    }])
    _write_csv(tmp_path, "planet_visibility_daily.csv", [
        {
            "date": "2027-09-28", "planet": "Neptune", "solar_elong_deg": 179,
            "twilight_best_time_local": "2027-09-28T23:30:00+10:00",
        },
        {
            "date": "2027-09-29", "planet": "Neptune", "solar_elong_deg": 178.9,
            "twilight_best_time_local": "2027-09-29T23:20:00+10:00",
        },
    ])
    overview = build_annual_overview(2027, "se_qld", tmp_path)
    assert overview.highlights[0].date_local == "2027-09-29T00:18:00+10:00"
    assert overview.months[8].lead_planet == "Neptune"
    assert overview.months[7].lead_planet == ""
    assert overview.months[8].verdict == "Neptune reaches opposition on 29 Sep 2027 and is highest around 11:20 pm."
