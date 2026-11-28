from pathlib import Path

from paa.compute import minor_planets
from paa.compute.minor_planets import _score_row, compute_minor_planets_and_comets


def test_score_row_prefers_bright_high_alt_high_elong() -> None:
    score, rating = _score_row(apmag=7.5, altitude=55, solar_elong=120)
    assert score >= 5
    assert rating == "excellent"


def test_comets_use_current_solution_and_preserve_missing_magnitude(
    tmp_path: Path, monkeypatch
) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "almanac.yaml").write_text(
        "minor_planets:\n  candidates: []\ncomets:\n  candidates: []\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        minor_planets,
        "query_comet_candidates",
        lambda **kwargs: [{"pdes": "10P"}],
    )
    calls: list[dict] = []

    def fake_best_for_target(**kwargs):
        calls.append(kwargs)
        return {
            "target": "10P",
            "best_datetime_utc": "2026-01-01T12:00:00",
            "best_datetime_local": "2026-01-01T22:00:00+10:00",
            "best_altitude_deg": 55.0,
            "best_apmag": "",
            "solar_elong_deg": 90.0,
            "score": 0,
            "rating": "unavailable",
        }

    monkeypatch.setattr(minor_planets, "_best_for_target", fake_best_for_target)

    _, comets = compute_minor_planets_and_comets(
        year=2026,
        site_lat=-27.5,
        site_lon=153.1,
        site_elev=30,
        timezone_name="Australia/Brisbane",
        config_dir=config_dir,
        cache_dir=tmp_path / "cache",
    )

    assert calls[0]["command"] == "DES=10P;CAP"
    assert calls[0]["permit_missing_magnitude"] is True
    assert calls[0]["cache_path"].parent.name == "comets"
    assert comets[0]["calc_status"] == "magnitude_unavailable"
    assert comets[0]["amateur_chaseable"] is False


def test_comet_parent_retry_keeps_fragment_queries_and_separates_the_cache(
    tmp_path: Path, monkeypatch
) -> None:
    import hashlib

    (tmp_path / "almanac.yaml").write_text("comets: {candidates: []}\n", encoding="utf-8")
    monkeypatch.setattr(
        minor_planets,
        "query_comet_candidates",
        lambda **kwargs: [{"pdes": "51P"}, {"pdes": "57P-A"}],
    )
    cache = tmp_path / "cache"
    comet_cache = cache / "comets"
    comet_cache.mkdir(parents=True)
    original_key = hashlib.sha256(b"DES=51P;CAP").hexdigest()[:16]
    original = comet_cache / f"{original_key}.txt"
    match_list = "Matching small-bodies:\n (3 matches. To SELECT, enter record #)\n"
    original.write_text(match_list, encoding="utf-8")
    requested = []

    class Ephemeris:
        text = """ Date__(UT)__HR:MN, Elev_(a-app), T-mag, N-mag, S-O-T
$$SOE
 2027-Jan-01 00:00, 42.5, 11.7, n.a., 75.0
$$EOE
"""

        @staticmethod
        def raise_for_status() -> None:
            pass

    def get(_url, *, params, timeout):
        requested.append(params["COMMAND"])
        return Ephemeris()

    monkeypatch.setattr("paa.sources.horizons.requests.get", get)
    _, comets = compute_minor_planets_and_comets(
        year=2027,
        site_lat=-27.5,
        site_lon=153.1,
        site_elev=30,
        timezone_name="Australia/Brisbane",
        config_dir=tmp_path,
        cache_dir=cache,
    )
    assert requested == ["'DES=51P;NOFRAG;CAP'", "'DES=57P-A;CAP'"]
    assert {row["target"]: row["calc_status"] for row in comets} == {
        "51P": "visible",
        "57P-A": "visible",
    }
    assert original.read_text(encoding="utf-8") == match_list
    parent_key = hashlib.sha256(b"DES=51P;NOFRAG;CAP").hexdigest()[:16]
    assert (comet_cache / f"{parent_key}.txt").read_text(encoding="utf-8") == Ephemeris.text
