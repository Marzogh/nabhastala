from pathlib import Path
from types import SimpleNamespace

from paa.render.editorial_data import annual_measures, month_nights


def test_editorial_calendar_includes_leap_day_without_inventing_data(tmp_path: Path) -> None:
    guide = SimpleNamespace(year=2028, month=2, night_plans=())
    nights = month_nights(guide, tmp_path)
    assert len(nights) == 29
    assert nights["2028-02-29"]["illumination"] is None
    assert nights["2028-02-29"]["dark"] is None


def test_annual_means_keep_zero_distinct_from_missing(tmp_path: Path) -> None:
    (tmp_path / "solar_dark_windows.csv").write_text(
        "date,duration_minutes\n2028-02-01,290\n"
    )
    (tmp_path / "milky_way_windows.csv").write_text("date,duration_minutes\n")
    row = annual_measures(tmp_path, 2028)[1]
    assert row["means"] == [10, None, 0]
    assert row["best_dark"] == row["best_core"] == {}


def test_opposition_copy_uses_the_published_local_event_day(tmp_path: Path) -> None:
    from paa.render.editorial_data import opposition_dates

    (tmp_path / "astronomical_phenomena.csv").write_text(
        "datetime_local,target,event\n"
        "2026-11-26T08:41:17.929389+10:00,Uranus,Opposition\n"
        "2027-11-30T19:21:53.686632+10:00,Uranus,Opposition\n"
    )
    assert opposition_dates(tmp_path, 2026) == {
        "Uranus": "2026-11-26T08:41:17.929389+10:00",
    }
