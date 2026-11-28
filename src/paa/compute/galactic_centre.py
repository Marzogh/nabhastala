"""Annual, policy-independent topocentric circumstances and event refinement."""

from __future__ import annotations

import csv
import gzip
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from time import perf_counter
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from skyfield import almanac
from skyfield.api import Star, load, load_file, wgs84

from paa.models import Site

VERSION = "1"
RA_DEG = 266.4051
DEC_DEG = -28.936175
STEP_SECONDS = 60
REFINEMENT_SECONDS = 0.05
SOLAR_TWILIGHT = {"civil": -6., "nautical": -12., "astronomical": -18.}
GC_ALTITUDES = (0., 20., 30., 45., 60., 75.)
SUN, MOON, MOON_AZ, ILLUM, GC, GC_AZ, SEPARATION = (
    "sun_altitude_deg",
    "moon_altitude_deg",
    "moon_azimuth_deg",
    "moon_illumination_fraction",
    "galactic_centre_altitude_deg",
    "galactic_centre_azimuth_deg",
    "moon_gc_separation_deg",
)
SAMPLE_FIELDS = ("timestamp_utc", "timestamp_local", "observing_date",
                 SUN, MOON, MOON_AZ, ILLUM, GC, GC_AZ, SEPARATION)
EVENT_FIELDS = ("observing_date", "event", "field", "direction", "threshold",
                "timestamp_utc", "timestamp_local", "value")


def observing_date(local: datetime) -> date:
    return local.date() - timedelta(days=local.hour < 12)


def local_noon(day: date, zone: ZoneInfo) -> datetime:
    return datetime(day.year, day.month, day.day, 12, tzinfo=zone).astimezone(UTC)


def coverage(year: int, zone: ZoneInfo) -> tuple[int, int]:
    start = datetime(year, 1, 1, tzinfo=zone).astimezone(UTC)
    end = local_noon(date(year + 1, 1, 1), zone)
    return int(start.timestamp()), int(end.timestamp())


def utc_at(second: float) -> datetime:
    return datetime.fromtimestamp(float(second), UTC)


def stamp(second: float, zone: ZoneInfo) -> dict:
    instant = utc_at(second)
    local = instant.astimezone(zone)
    return {"timestamp_utc": instant.isoformat(), "timestamp_local": local.isoformat(),
            "observing_date": observing_date(local).isoformat()}


class Circumstances:
    def __init__(self, site: Site, kernel_path: Path):
        self.kernel = load_file(str(kernel_path))
        self.timescale = load.timescale()
        self.zone = ZoneInfo(site.timezone)
        self.topos = wgs84.latlon(site.latitude_deg, site.longitude_deg,
                                 elevation_m=site.elevation_m)
        self.observer = self.kernel["earth"] + self.topos
        self.target = Star(ra_hours=RA_DEG / 15, dec_degrees=DEC_DEG)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.kernel.close()

    def time(self, seconds):
        whole_days, remainder = np.divmod(np.asarray(seconds, dtype=float), 86400)
        return self.timescale.utc(1970, 1, 1 + whole_days, second=remainder)

    def evaluate(self, seconds, fields=SAMPLE_FIELDS[3:]) -> dict[str, np.ndarray]:
        observer = self.observer.at(self.time(seconds))
        values = {}
        if SUN in fields:
            solar = observer.observe(self.kernel["sun"]).apparent()
            values[SUN] = solar.altaz(temperature_C=None)[0].degrees
        if {MOON, MOON_AZ, ILLUM, SEPARATION}.intersection(fields):
            moon_astrometric = observer.observe(self.kernel["moon"])
            if ILLUM in fields:
                values[ILLUM] = moon_astrometric.fraction_illuminated(self.kernel["sun"])
            if {MOON, MOON_AZ, SEPARATION}.intersection(fields):
                moon = moon_astrometric.apparent()
                if MOON in fields or MOON_AZ in fields:
                    alt, az, _ = moon.altaz(temperature_C=None)
                    values.update({MOON: alt.degrees, MOON_AZ: az.degrees})
        if {GC, GC_AZ, SEPARATION}.intersection(fields):
            gc = observer.observe(self.target).apparent()
            if GC in fields or GC_AZ in fields:
                alt, az, _ = gc.altaz(temperature_C=None)
                values.update({GC: alt.degrees, GC_AZ: az.degrees})
        if SEPARATION in fields:
            values[SEPARATION] = moon.separation_from(gc).degrees
        return values

    def upper_transits(self, start: int, stop: int) -> np.ndarray:
        function = almanac.meridian_transits(self.kernel, self.target, self.topos)
        times, states = almanac.find_discrete(
            self.time(start), self.time(stop), function,
            epsilon=REFINEMENT_SECONDS / 86400,
        )
        return np.array([moment.timestamp()
                         for moment in times[states == 1].utc_datetime()])


class SampleGrid:
    """A UTC minute grid, with precisely solved extrema between its samples."""

    def __init__(self, start: int, stop: int, values: dict, extrema: dict | None = None):
        self.seconds = np.arange(start, stop + 1, STEP_SECONDS, dtype=np.int64)
        self.values = values
        self.extrema = extrema if extrema is not None else {}

    @classmethod
    def read(cls, path: Path, start: int, stop: int, events: list[dict]):
        fields = (SUN, MOON, ILLUM, GC)
        frame = pd.read_csv(path, usecols=fields, dtype=float)
        extrema = {field: [] for field in fields}
        for row in events:
            if row["direction"] in {"minimum", "maximum"}:
                extrema[row["field"]].append((
                    datetime.fromisoformat(row["timestamp_utc"]).timestamp(),
                    float(row["value"]), row["direction"],
                ))
        return cls(start, stop, {field: frame[field].to_numpy() for field in fields}, extrema)

    def calculate_extrema(self, engine: Circumstances) -> None:
        for field in (SUN, MOON, ILLUM, GC):
            values = self.values[field]
            delta = np.diff(values)
            indices = np.flatnonzero((delta[:-1] > 0) != (delta[1:] > 0)) + 1
            sign = np.where(delta[indices - 1] > 0, 1, -1)
            left = self.seconds[indices - 1].astype(float)
            right = self.seconds[indices + 1].astype(float)
            for _ in range(20):
                a = (2 * left + right) / 3
                b = (left + 2 * right) / 3
                value_a, value_b = engine.evaluate(np.r_[a, b], (field,))[field].reshape(2, -1)
                move_left = sign * value_a < sign * value_b
                left = np.where(move_left, a, left)
                right = np.where(move_left, right, b)
            instants = (left + right) / 2
            exact = engine.evaluate(instants, (field,))[field]
            self.extrema[field] = [
                (instant, value, "maximum" if kind > 0 else "minimum")
                for instant, value, kind in zip(instants, exact, sign, strict=True)
            ]

    def crossings(self, engine: Circumstances, field: str, threshold: float):
        return self.crossings_for(engine, field, (threshold,))[threshold]

    def crossings_for(self, engine: Circumstances, field: str, thresholds):
        extrema = self.extrema[field]
        times = np.concatenate((self.seconds, [row[0] for row in extrema]))
        values = np.concatenate((self.values[field], [row[1] for row in extrema]))
        order = np.argsort(times)
        times, values = times[order], values[order]
        brackets = []
        for threshold in thresholds:
            above = values > threshold
            # An exactly tangent isolated extremum has no positive-duration state change.
            equal = (values[1:-1] == threshold) & (above[:-2] == above[2:])
            above[1:-1] = np.where(equal, above[:-2], above[1:-1])
            indices = np.flatnonzero(above[:-1] != above[1:])
            brackets.extend((times[i], times[i + 1], threshold, above[i + 1]) for i in indices)
        result = {threshold: [] for threshold in thresholds}
        if not brackets:
            return result
        left, right, limits, increases = np.array(brackets).T
        # Refine each numerical crossing in the appropriate direction. The CSV grid
        # supplies brackets only, including ones bracketing a grazing extremum.
        for _ in range(11):
            middle = (left + right) / 2
            above = engine.evaluate(middle, (field,))[field] > limits
            move_left = above != increases
            left = np.where(move_left, middle, left)
            right = np.where(move_left, right, middle)
        instants = (left + right) / 2
        for instant, threshold, rising in zip(instants, limits, increases, strict=True):
            result[threshold].append((float(instant), bool(rising)))
        return result


def read_events(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def generate(year: int, site: Site, kernel_path: Path, data: Path, moon_horizon: float) -> None:
    begun = perf_counter()
    zone = ZoneInfo(site.timezone)
    start, stop = coverage(year, zone)
    fields = SAMPLE_FIELDS[3:]
    grid = SampleGrid(start, stop, {field: [] for field in fields})
    sample_path = data / "galactic_centre_samples.csv.gz"
    temporary = sample_path.with_suffix(".tmp")
    with Circumstances(site, kernel_path) as engine:
        with temporary.open("wb") as raw, gzip.GzipFile(
            filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=4
        ) as compressed:
            import io

            with io.TextIOWrapper(compressed, encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(SAMPLE_FIELDS)
                batch_size = 7 * 1440
                for offset in range(0, len(grid.seconds), batch_size):
                    seconds = grid.seconds[offset:offset + batch_size]
                    values = engine.evaluate(seconds)
                    for field in fields:
                        grid.values[field].append(values[field])
                    for second, metrics in zip(seconds, zip(*(values[f] for f in fields)),
                                               strict=True):
                        instant = utc_at(second)
                        local = instant.astimezone(zone)
                        writer.writerow((instant.isoformat(), local.isoformat(),
                                         observing_date(local).isoformat(),
                                         *(f"{value:.9f}" for value in metrics)))
                    if offset % (4 * batch_size) == 0 or offset + len(seconds) == len(grid.seconds):
                        print(f"[galactic centre] {site.id}: {offset + len(seconds):,}/"
                              f"{len(grid.seconds):,} minute samples", flush=True)

        grid.values = {field: np.concatenate(batches) for field, batches in grid.values.items()}
        print(f"[galactic centre] {site.id}: refining crossings and culminations", flush=True)
        grid.calculate_extrema(engine)
        events = []
        for field, extrema in grid.extrema.items():
            for instant, value, direction in extrema:
                events.append((instant, f"{field}_{direction}", field, direction, "", value))
        specs = {
            SUN: {alt: (f"{name}_dawn", f"{name}_dusk")
                  for name, alt in SOLAR_TWILIGHT.items()},
            MOON: {moon_horizon: ("moonrise", "moonset")},
            GC: {alt: ("galactic_centre_rise", "galactic_centre_set") if alt == 0
                 else (f"galactic_centre_{alt:g}_up", f"galactic_centre_{alt:g}_down")
                 for alt in GC_ALTITUDES},
        }
        for field, limits in specs.items():
            for threshold, crossings in grid.crossings_for(engine, field, limits).items():
                seconds = [second for second, _ in crossings]
                values = engine.evaluate(seconds, (field,))[field]
                for (instant, rising), value in zip(crossings, values, strict=True):
                    events.append((instant, limits[threshold][0 if rising else 1], field,
                                   "rising" if rising else "falling", threshold, value))
        transits = engine.upper_transits(start, stop)
        values = engine.evaluate(transits, (GC,))[GC]
        events.extend((instant, "galactic_centre_upper_transit", GC, "transit", "", value)
                      for instant, value in zip(transits, values, strict=True))

    events_path = data / "galactic_centre_events.csv"
    event_temp = events_path.with_suffix(".tmp")
    with event_temp.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=EVENT_FIELDS)
        writer.writeheader()
        for instant, event, field, direction, threshold, value in sorted(events):
            writer.writerow({**stamp(instant, zone), "event": event, "field": field,
                             "direction": direction, "threshold": threshold,
                             "value": f"{value:.9f}"})
    event_temp.replace(events_path)
    temporary.replace(sample_path)
    elapsed = perf_counter() - begun
    print(f"[galactic centre] {site.id}: {len(events):,} events, "
          f"{sample_path.stat().st_size / 2**20:.1f} MiB gzip in {elapsed:.1f} s", flush=True)
