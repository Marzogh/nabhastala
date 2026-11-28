import json

from paa.edition_catalog import write_catalog


def test_chart_coverage_is_limited_to_available_samples(tmp_path):
    edition = tmp_path / "se_qld/2028"
    data = edition / "assets/data"
    chart = edition / "sky"
    shared = tmp_path / "assets/sky"
    for path in (chart, data, shared):
        path.mkdir(parents=True)
    (edition / "almanac.html").touch()
    (chart / "index.html").touch()

    bodies = {"Moon": {"stepMinutes": 60, "samples": [[0, 0], [1, 1], [2, 2]]}}
    (data / "sky-data.json").write_text(json.dumps({
        "year": 2028,
        "start": "2028-02-29T11:00:00+00:00",
        "localStart": "2027-12-31T14:00:00+00:00",
        "localStop": "2028-12-31T14:00:00+00:00",
        "bodies": bodies,
    }))
    (shared / "orientation-2028.json").write_text(json.dumps({
        "start": "2028-02-29T12:00:00+00:00",
        "stepMinutes": 360,
        "samples": [[0], [1]],
    }))

    [entry] = write_catalog(tmp_path, ({"id": "se_qld", "name": "Queensland"},))
    assert entry["sky"] == {
        "url": "se_qld/2028/sky/index.html",
        "start": "2028-02-29T12:00:00+00:00",
        "stop": "2028-02-29T13:00:00+00:00",
    }
