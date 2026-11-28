"""Visible shadow-axis intersections with an oblate planetary reference surface."""

from __future__ import annotations

from collections.abc import Iterator

import numpy as np


def shadow_margin(position, sun, pole, radii):
    """Positive where the central ray reaches an observer-facing surface point.

    Components are in a common tangent frame: east, north, toward the observer.
    Position uses kilometres; Sun and pole vectors are unit directions.
    """
    equatorial, polar = radii
    factor = (equatorial / polar)**2 - 1
    # Work in equatorial radii to condition the ray/ellipsoid quadratic.
    v = position / equatorial
    direction = -sun
    dp = np.sum(direction * pole, axis=-1)
    vp = np.sum(v * pole, axis=-1)
    a = 1 + factor * dp**2
    b = np.sum(v * direction, axis=-1) + factor * vp * dp
    c = np.sum(v * v, axis=-1) + factor * vp**2 - 1
    discriminant = b**2 - a*c
    along = (-b - np.sqrt(np.maximum(0, discriminant))) / a
    hit = v + along[..., None] * direction
    sight = hit[..., 2] + factor * np.sum(hit * pole, axis=-1) * pole[..., 2]
    return np.minimum(np.minimum(discriminant, along), sight)


def vectors(xy_arcsec, moon_km, parent_km, phase_deg, sun_pa, observer_lat, pole_pa):
    east, north = np.deg2rad(xy_arcsec.T / 3600)
    shift = np.column_stack((moon_km * np.sin(east), moon_km * np.sin(north),
                            parent_km - moon_km * np.cos(east) * np.cos(north)))
    phase, s_pa, latitude, p_pa = np.deg2rad([phase_deg, sun_pa, observer_lat, pole_pa])
    sun = np.column_stack((np.sin(phase) * np.sin(s_pa), np.sin(phase) * np.cos(s_pa),
                           np.cos(phase)))
    pole = np.column_stack((np.cos(latitude) * np.sin(p_pa), np.cos(latitude) * np.cos(p_pa),
                            np.sin(latitude)))
    return np.column_stack((shift, sun, pole))


def shadow_contacts(times, geometry, radii, start, stop) -> Iterator[tuple]:
    def margin(at):
        rows = np.column_stack([np.interp(at, times, column) for column in geometry.T])
        pos, sun, pole = np.split(rows, 3, axis=1)
        sun /= np.linalg.norm(sun, axis=1)[:, None]
        pole /= np.linalg.norm(pole, axis=1)[:, None]
        return shadow_margin(pos, sun, pole, radii)

    minutes = np.arange(times[0], times[-1]+60, 60)
    state = margin(minutes) > 0
    changes = np.flatnonzero(state[:-1] != state[1:])
    if not len(changes):
        if state[0]:
            yield "shadow_axis_transit", start, stop, None, None
        return
    lo, hi = minutes[changes].astype(float), minutes[changes+1].astype(float)
    ingress = state[changes+1]
    while np.max(hi-lo) > 1:
        midway = (lo + hi) / 2
        past = (margin(midway) > 0) == ingress
        hi, lo = np.where(past, midway, hi), np.where(past, lo, midway)

    began = times[0] if state[0] else None
    for instant, enters in zip((lo+hi)/2, ingress, strict=True):
        if enters:
            began = instant
        elif began is not None:
            if began < stop and instant > start:
                yield (
                    "shadow_axis_transit", max(start, began), min(stop, instant), None, None
                )
            began = None
    if began is not None and began < stop:
        yield "shadow_axis_transit", max(start, began), stop, None, None
