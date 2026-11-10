"""Validation and small spherical-geometry helpers. Coordinates are (lon, lat) in degrees, as in GeoJSON."""

from __future__ import annotations

import math
from typing import Sequence

EARTH_RADIUS_KM = 6371.0088
MIN_RING_POINTS = 3
MAX_RING_POINTS = 512


class GeoError(ValueError):
    """Bad coordinates. The message is written for the caller to read."""


def number(value: object, name: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GeoError(f"{name} must be a number")
    result = float(value)
    if not math.isfinite(result) or not low <= result <= high:
        raise GeoError(f"{name} must be between {low:g} and {high:g}")
    return result


def latitude(value: object) -> float:
    return number(value, "lat", -90, 90)


def longitude(value: object) -> float:
    return number(value, "lon", -180, 180)


def unwrap(ring: Sequence[Sequence[float]]) -> list[tuple[float, float]]:
    """Make longitudes continuous, so a ring crossing the antimeridian stays one shape."""
    result: list[tuple[float, float]] = []
    previous = None
    for lon, lat in ring:
        if previous is not None:
            while lon - previous > 180:
                lon -= 360
            while lon - previous < -180:
                lon += 360
        result.append((lon, lat))
        previous = lon
    return result


def clean_ring(ring: object) -> list[list[float]]:
    """Validate a list of [lon, lat] points and return it open (without a repeated last point)."""
    if not isinstance(ring, list):
        raise GeoError("ring must be a list of [lon, lat] points")
    points: list[list[float]] = []
    for point in ring:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise GeoError("each ring point must be [lon, lat]")
        points.append([longitude(point[0]), latitude(point[1])])
    if len(points) > 1 and points[0] == points[-1]:
        points.pop()
    if len(points) < MIN_RING_POINTS:
        raise GeoError(f"an area needs at least {MIN_RING_POINTS} points")
    if len(points) > MAX_RING_POINTS:
        raise GeoError(f"an area can have at most {MAX_RING_POINTS} points")
    return points


def contains(ring: Sequence[Sequence[float]], lon: float, lat: float) -> bool:
    """Ray-casting point-in-polygon test on an open ring."""
    shape = unwrap(ring)
    middle = sum(p[0] for p in shape) / len(shape)
    while lon - middle > 180:
        lon -= 360
    while lon - middle < -180:
        lon += 360
    inside = False
    x1, y1 = shape[-1]
    for x2, y2 in shape:
        if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
        x1, y1 = x2, y2
    return inside


def bbox(ring: Sequence[Sequence[float]]) -> list[float]:
    """[west, south, east, north]. West can exceed east when the ring crosses the antimeridian."""
    shape = unwrap(ring)
    west = min(p[0] for p in shape)
    east = max(p[0] for p in shape)
    wrap = lambda v: ((v + 180) % 360) - 180 if not -180 <= v <= 180 else v
    return [round(wrap(west), 5), round(min(p[1] for p in shape), 5),
            round(wrap(east), 5), round(max(p[1] for p in shape), 5)]


def area_km2(ring: Sequence[Sequence[float]]) -> float:
    """Spherical polygon area (Chamberlain and Duquette)."""
    shape = unwrap(ring)
    total = 0.0
    for i, (lon, _) in enumerate(shape):
        _, south = shape[i - 1]
        _, north = shape[(i + 1) % len(shape)]
        total += math.radians(lon) * (math.sin(math.radians(north)) - math.sin(math.radians(south)))
    return abs(total) * EARTH_RADIUS_KM**2 / 2


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance (haversine)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))
