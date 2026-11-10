"""Place lookup through Photon, a free geocoder for OpenStreetMap data run by komoot.

Google Places can't be used here: Google's Maps Service Terms 14.2 forbid using its content with a
non-Google map. Each result carries a Google Maps link instead, which opens Google's own site.

Photon's public service asks users to be fair, so calls are spaced out and repeats are answered from
memory. Nothing here is written to disk.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from . import geo

logger = logging.getLogger(__name__)

PHOTON_URL = "https://photon.komoot.io/api/"
GOOGLE_SEARCH_URL = "https://www.google.com/maps/search/?api=1&query="
USER_AGENT = "hermes-maps/0.1.0"
ATTRIBUTION = "Place data © OpenStreetMap contributors, found with Photon by komoot"
TIMEOUT_SECONDS = 20
MAX_RESPONSE_BYTES = 2_000_000
MIN_SECONDS_BETWEEN_CALLS = 1.0
CACHE_SECONDS = 3600
CACHE_SIZE = 128
MAX_QUERY_LENGTH = 200
MAX_LIMIT = 10
MAX_TEXT = 120


def _download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return response.read(MAX_RESPONSE_BYTES + 1)


def _text(value: Any) -> str:
    return value.strip()[:MAX_TEXT] if isinstance(value, str) else ""


def _address(props: dict) -> str:
    street = " ".join(part for part in (_text(props.get("housenumber")), _text(props.get("street"))) if part)
    city = _text(props.get("city")) or _text(props.get("district"))
    parts = (street, city, _text(props.get("state")), _text(props.get("country")))
    return ", ".join(dict.fromkeys(part for part in parts if part))


def _result(feature: Any) -> dict | None:
    """One clean place, or None for an entry that can't be placed on a map."""
    try:
        props = feature["properties"]
        lon, lat = feature["geometry"]["coordinates"][:2]
        lat, lon = geo.latitude(lat), geo.longitude(lon)
    except (KeyError, TypeError, ValueError, geo.GeoError):
        return None
    name, address = _text(props.get("name")) or _text(props.get("street")), _address(props)
    label = ", ".join(part for part in (name, address) if part)
    if not label:
        return None
    return {
        "name": name or address,
        "kind": _text(props.get("osm_value")),
        "address": address,
        "lat": lat,
        "lon": lon,
        "google_maps_url": GOOGLE_SEARCH_URL + urllib.parse.quote(label, safe=""),
    }


def _fold(text: str) -> str:
    """Lower case with accents removed, so Café matches Cafe."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(char for char in decomposed if not unicodedata.combining(char)).casefold()


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", _fold(text))


def _in_area(place: dict, where: str) -> bool:
    text = _fold(f"{place['name']}, {place['address']}")
    parts = [part.strip() for part in _fold(where).split(",") if part.strip()]
    # The last part is usually the country, too broad to confirm a city when something narrower is given.
    specific = [part for part in (parts[:-1] or parts) if len(part) >= 3]
    return any(part in text for part in specific)


def _same_place_name(found: str, name: str, where: str) -> bool:
    """Most words shared, ignoring location words: Ichiran Shibuya is Ichiran, Sensoji is not Sensoji Hospital."""
    area = set(_words(where))
    wanted = {word for word in _words(name) if word not in area}
    words = {word for word in _words(found) if word not in area}
    return bool(wanted) and len(wanted & words) * 2 > len(wanted | words)


def queries(name: str, where: str) -> list[str]:
    """Searches to try in order. A street address hides small shops from Photon, so try the city first."""
    parts = [part.strip() for part in where.split(",") if part.strip()]
    tries = [f"{name}, {', '.join(parts[-2:])}", f"{name}, {where}"] if len(parts) > 2 else [f"{name}, {where}"]
    return list(dict.fromkeys(tries))


def pick(candidates: list[dict], name: str, where: str) -> tuple[dict | None, str]:
    """The candidate that is really this place, preferring an exact name. A wrong pin is worse than none."""
    local = [place for place in candidates if _in_area(place, where)]
    wanted = "".join(_words(name))
    for place in local:
        if "".join(_words(place["name"])) == wanted:
            return place, "exact"
    for place in local:
        if _same_place_name(place["name"], name, where):
            return place, "close"
    return None, ""


class Places:
    def __init__(
        self,
        download: Callable[[str], bytes] = _download,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._download = download
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._next_call = 0.0
        self._cache: dict[str, tuple[float, list[dict]]] = {}

    def search(
        self,
        query: Any,
        limit: Any = 5,
        bbox: list[float] | None = None,
        near: tuple[float, float] | None = None,
    ) -> list[dict]:
        if not isinstance(query, str) or not query.strip():
            raise geo.GeoError("query must say what to look for")
        if len(query) > MAX_QUERY_LENGTH:
            raise geo.GeoError(f"query must be at most {MAX_QUERY_LENGTH} characters")
        limit = int(geo.number(limit, "limit", 1, MAX_LIMIT))
        params: dict[str, Any] = {"q": query.strip(), "limit": limit, "lang": "en"}
        if bbox:
            params["bbox"] = ",".join(f"{value:.5f}" for value in bbox)
        if near:
            params["lat"], params["lon"] = f"{near[0]:.3f}", f"{near[1]:.3f}"
        url = f"{PHOTON_URL}?{urllib.parse.urlencode(params)}"

        with self._lock:
            now = self._clock()
            cached = self._cache.get(url)
            if cached and now - cached[0] < CACHE_SECONDS:
                return cached[1]
            if self._next_call > now:
                self._sleep(self._next_call - now)
            self._next_call = self._clock() + MIN_SECONDS_BETWEEN_CALLS
            results = self._fetch(url)
            while len(self._cache) >= CACHE_SIZE:
                self._cache.pop(next(iter(self._cache)))
            self._cache[url] = (self._clock(), results)
            return results

    def _fetch(self, url: str) -> list[dict]:
        try:
            body = self._download(url)
            if len(body) > MAX_RESPONSE_BYTES:
                raise ValueError("response too large")
            features = json.loads(body)["features"]
            if not isinstance(features, list):
                raise ValueError("no result list")
        except urllib.error.HTTPError as exc:
            logger.debug("hermes-maps: Photon answered HTTP %s", exc.code)
            reason = "it is limiting requests" if exc.code == 429 else f"it answered HTTP {exc.code}"
            raise geo.GeoError(f"Place search failed: {reason}. Do not guess coordinates.") from None
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.debug("hermes-maps: place search failed (%s)", type(exc).__name__)
            raise geo.GeoError("Place search is unavailable right now. Do not guess coordinates.") from None
        return [place for place in map(_result, features) if place]
