from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import datetime
from pathlib import Path

import numpy as np

from paa.compute.dark_windows import Interval, intersect
from paa.compute.galactic_centre import (
    GC,
    GC_ALTITUDES,
    GC_AZ,
    ILLUM,
    MOON,
    SEPARATION,
    Circumstances,
    SampleGrid,
    utc_at,
)
from paa.compute.sun_moon import DARK_FIELDS, ObservingPolicy, interval_row, threshold_intervals

WINDOW_FIELDS = (
    *DARK_FIELDS,
    "max_altitude_deg",
    "quality",
    "rating",
    "lunar_policy",
    "maximum_utc",
    "maximum_local",
    "start_azimuth_deg",
    "end_azimuth_deg",
    "moon_altitude_at_peak_deg",
    "moon_illumination_at_peak",
    "moon_gc_separation_at_peak_deg",
)
SUMMARY_FIELDS = (
    "month",
    "window_count",
    "excellent_count",
    "best_altitude_deg",
    "excellent_altitude_count",
)


def observing_rating(duration_minutes: float, max_altitude_deg: float | None) -> str:
    altitude = max_altitude_deg if max_altitude_deg is not None else -90
    if duration_minutes >= 420 and altitude >= 60:
        return "excellent"
    if duration_minutes >= 240 and altitude >= 45:
        return "good"
    if duration_minutes >= 120 and altitude >= 30:
        return "fair"
    return "limited"


def monthly_summary(rows: list[dict]) -> list[dict]:
    monthly = {}
    for row in rows:
        month = row["date"][:7]
        summary = monthly.setdefault(month, dict.fromkeys(SUMMARY_FIELDS, 0))
        summary["month"] = month
        if not summary["window_count"]:
            summary["best_altitude_deg"] = float(row["max_altitude_deg"])
        summary["window_count"] += 1
        summary["excellent_count"] += row["rating"] == "excellent"
        summary["excellent_altitude_count"] += row["quality"] == "excellent"
        summary["best_altitude_deg"] = max(
            summary["best_altitude_deg"], float(row["max_altitude_deg"])
        )
    return [monthly[month] for month in sorted(monthly)]


def compute_milky_way_outputs(
    dark_rows: list[dict],
    grid: SampleGrid,
    engine: Circumstances,
    events: list[dict],
    policy: ObservingPolicy,
) -> tuple[list[dict], list[dict]]:
    high = threshold_intervals(
        grid,
        engine,
        events,
        GC,
        policy.useful_altitude,
        above=True,
        published=policy.useful_altitude in GC_ALTITUDES,
    )
    maxima = [moment for moment, _value, kind in grid.extrema[GC] if kind == "maximum"]
    high_ends = [span.end for span in high]
    spans = []
    candidates = []
    for row in dark_rows:
        dark = Interval(
            datetime.fromisoformat(row["start_utc"]), datetime.fromisoformat(row["end_utc"])
        )
        for index in range(bisect_right(high_ends, dark.start), len(high)):
            if high[index].start >= dark.end:
                break
            span = intersect(dark, high[index])
            start, stop = span.start.timestamp(), span.end.timestamp()
            first, last = bisect_left(maxima, start), bisect_right(maxima, stop)
            spans.append((row["date"], span, len(candidates), 2 + last - first))
            candidates.extend([start, stop, *maxima[first:last]])
    if not candidates:
        return [], []
    gc = engine.evaluate(candidates, (GC, GC_AZ))
    peaks = []
    for _, _, first, size in spans:
        peaks.append(first + int(np.argmax(gc[GC][first : first + size])))
    moon = engine.evaluate([candidates[peak] for peak in peaks], (MOON, ILLUM, SEPARATION))
    rows = []
    for idx, ((day, span, first, _), peak) in enumerate(zip(spans, peaks, strict=True)):
        altitude = round(float(gc[GC][peak]), 9)
        maximum = utc_at(candidates[peak])
        row = interval_row(day, span, engine.zone)
        rows.append(
            {
                **row,
                "max_altitude_deg": altitude,
                "quality": "excellent" if altitude >= policy.excellent_altitude else "useful",
                "rating": observing_rating(row["duration_minutes"], altitude),
                "lunar_policy": policy.lunar_policy,
                "maximum_utc": maximum.isoformat(),
                "maximum_local": maximum.astimezone(engine.zone).isoformat(),
                "start_azimuth_deg": round(float(gc[GC_AZ][first]), 9),
                "end_azimuth_deg": round(float(gc[GC_AZ][first + 1]), 9),
                "moon_altitude_at_peak_deg": round(float(moon[MOON][idx]), 9),
                "moon_illumination_at_peak": round(float(moon[ILLUM][idx]), 9),
                "moon_gc_separation_at_peak_deg": round(float(moon[SEPARATION][idx]), 9),
            }
        )
    return rows, monthly_summary(rows)


def save_milky_way_chart(
    dark_rows: list[dict],
    grid: SampleGrid,
    policy: ObservingPolicy,
    path: Path,
) -> None:
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    path.parent.mkdir(parents=True, exist_ok=True)
    dates, altitudes = [], []
    for row in dark_rows:
        bounds = [datetime.fromisoformat(row[key]).timestamp() for key in ("start_utc", "end_utc")]
        first, last = np.searchsorted(grid.seconds, bounds)
        dates.extend(utc_at(second) for second in grid.seconds[first:last:10])
        altitudes.extend(grid.values[GC][first:last:10])
        dates.append(utc_at(bounds[1]))
        altitudes.append(np.nan)
    figure = Figure(figsize=(12, 4))
    FigureCanvasAgg(figure)
    axes = figure.subplots()
    axes.plot(dates, altitudes, linewidth=0.6)
    axes.axhline(policy.useful_altitude, linestyle="--", linewidth=0.8)
    axes.axhline(policy.excellent_altitude, linestyle=":", linewidth=0.8)
    axes.set(
        title="Milky Way Core Altitude During Dark Windows", ylabel="Altitude (deg)", xlabel="Date"
    )
    figure.tight_layout()
    figure.savefig(path, bbox_inches="tight")
