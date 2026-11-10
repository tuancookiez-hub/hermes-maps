"""Agent tools. Every tool changes the durable scene first, then tells Desktop, then waits briefly for
the page to confirm. The `delivery` field reports only what the page confirmed."""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import math
import time
from typing import Any, Callable

from . import geo, places
from .store import MAX_PINS_PER_CALL, MODES, PLUGIN_ID, SELECTION_KINDS, Store

logger = logging.getLogger(__name__)

TOOLSET = "hermes_maps"
ACK_WAIT_SECONDS = 1.5
OPEN_WAIT_SECONDS = 3.0
PAGE_CHECK_IN_SECONDS = 3.5
ACK_POLL_SECONDS = 0.1
MAX_ZOOM = 22
MAX_PITCH = 80
MAX_DURATION_MS = 15000
MAX_STAGGER_MS = 2000
MAX_PLOT_PLACES = 12
MAX_PLACE_TEXT = 120
PLOT_BUDGET_SECONDS = 100
SINGLE_PLACE_ZOOM = 14

store = Store()
place_search = places.Places()


def _notify(seq: int, kind: str) -> None:
    """Best effort: an open page also finds new commands by polling."""
    try:
        from hermes_cli.plugin_events import broadcast_plugin_event

        broadcast_plugin_event(PLUGIN_ID, "command", {"seq": seq, "kind": kind})
    except Exception as exc:
        logger.debug("hermes-maps: push failed (%s); the page will poll", type(exc).__name__)


def _delivery(seq: int, wait: float, sleep: Callable[[float], None] = time.sleep) -> str:
    """applied: on screen now. applied_off_screen: done, but the map is hidden. queued: no page has it yet."""
    deadline = time.monotonic() + wait
    while True:
        page = store.page()
        if page["connected"] and page.get("acked_seq", 0) >= seq:
            return "applied" if page.get("on_screen") else "applied_off_screen"
        if time.monotonic() >= deadline:
            return "queued"
        sleep(ACK_POLL_SECONDS)


_NOTES = {
    "applied": "The map page applied this.",
    "applied_off_screen": "The map page applied this, but the map is not visible right now, so the user cannot see it yet.",
    "queued": "Saved, but no map page confirmed it. It will appear when the map opens. Call map_open if you have not.",
}


def _result(seq: int, kind: str, wait: float = ACK_WAIT_SECONDS, **extra: Any) -> str:
    _notify(seq, kind)
    # If a page is open but the push went missing, its next check-in still needs time to arrive.
    delivery = _delivery(seq, max(wait, PAGE_CHECK_IN_SECONDS) if wait and store.page()["connected"] else wait)
    return json.dumps({"delivery": delivery, "note": _NOTES[delivery], **extra})


def _guard(handler: Callable[..., str]) -> Callable[..., str]:
    # Hermes passes extras such as task_id and session_id. Each tool gets only the ones it declares.
    accepted = set(list(inspect.signature(handler).parameters)[1:])

    def run(args: dict, **kwargs: Any) -> str:
        try:
            return handler(args or {}, **{key: value for key, value in kwargs.items() if key in accepted})
        except geo.GeoError as exc:
            return json.dumps({"error": str(exc)})

    run.__name__ = handler.__name__
    return run


def _map_open(args: dict) -> str:
    mode = args.get("mode")
    if mode is not None:
        store.set_mode(mode)
    return _result(store.open_map(), "open", OPEN_WAIT_SECONDS)


def _map_fly_to(args: dict) -> str:
    camera: dict[str, Any] = {"lat": geo.latitude(args.get("lat")), "lon": geo.longitude(args.get("lon"))}
    for name, low, high in (
        ("zoom", 0, MAX_ZOOM),
        ("pitch", 0, MAX_PITCH),
        ("bearing", -360, 360),
        ("duration_ms", 0, MAX_DURATION_MS),
    ):
        if args.get(name) is not None:
            camera[name] = geo.number(args[name], name, low, high)
    return _result(store.fly(camera), "fly")


def _map_add_pins(args: dict) -> str:
    from .store import clean_pin

    raw = args.get("pins")
    if not isinstance(raw, list) or not raw:
        raise geo.GeoError("pins must be a non-empty list")
    if len(raw) > MAX_PINS_PER_CALL:
        raise geo.GeoError(f"at most {MAX_PINS_PER_CALL} pins per call")
    pins = [clean_pin(pin) for pin in raw]
    stagger = args.get("stagger_ms")
    stagger_ms = int(geo.number(stagger, "stagger_ms", 0, MAX_STAGGER_MS)) if stagger is not None else 0
    seq, ids = store.add_pins(pins, stagger_ms)
    return _result(seq, "pins", pin_ids=ids)


def _map_clear(args: dict) -> str:
    return _result(store.clear(args.get("target", "all")), "clear")


def _map_get_state(args: dict) -> str:
    return json.dumps(store.state())


def _map_search_places(args: dict) -> str:
    area = args.get("area", "anywhere")
    if area not in ("anywhere", "visible_map"):
        raise geo.GeoError("area must be anywhere or visible_map")
    bbox, near = None, None
    if area == "visible_map":
        state = store.state()
        bounds = state["bounds"]
        if not bounds:
            raise geo.GeoError("The map is not open, so there is no visible area. Call map_open first, or use anywhere.")
        if -180 <= bounds["west"] < bounds["east"] <= 180:
            bbox = [bounds["west"], bounds["south"], bounds["east"], bounds["north"]]
        elif state["camera"]:
            near = (state["camera"]["lat"], state["camera"]["lon"])  # The view crosses the date line.
    results = place_search.search(args.get("query"), args.get("limit", 5), bbox, near)
    note = (
        "Check each result's address before using it: the first match can be a different place with the same "
        "name. Results are not on the map until you call map_add_pins with their lat and lon."
        if results
        else "Nothing found. OpenStreetMap may not list it. Try the local name, add the city, or use a broader word."
    )
    return json.dumps({"results": results, "count": len(results), "note": note, "attribution": places.ATTRIBUTION})


def _plot_request(raw: Any) -> list[dict]:
    from .store import clean_pin

    if not isinstance(raw, list) or not raw:
        raise geo.GeoError("places must be a non-empty list")
    if len(raw) > MAX_PLOT_PLACES:
        raise geo.GeoError(f"at most {MAX_PLOT_PLACES} places per call")
    clean = []
    for item in raw:
        name, where = (item.get("name"), item.get("where")) if isinstance(item, dict) else (None, None)
        for value in (name, where):
            if not isinstance(value, str) or not value.strip() or len(value) > MAX_PLACE_TEXT:
                raise geo.GeoError(f"each place needs a name and a where of at most {MAX_PLACE_TEXT} characters")
        entry = {"name": name.strip(), "where": where.strip()}
        # Checked now, so a bad note or link fails the call before any lookup is spent.
        extras = clean_pin({"lat": 0, "lon": 0, "note": item.get("note"), "url": item.get("url")})
        entry.update({key: extras[key] for key in ("note", "url") if key in extras})
        clean.append(entry)
    return clean


def _fit(placed: list[dict]) -> dict:
    """A camera that shows every pin so far."""
    lats, lons = [p["lat"] for p in placed], [p["lon"] for p in placed]
    span = max(max(lats) - min(lats), max(lons) - min(lons))
    zoom = max(2, min(SINGLE_PLACE_ZOOM, math.log2(360 / span) - 0.7)) if span else SINGLE_PLACE_ZOOM
    return {"lat": (min(lats) + max(lats)) / 2, "lon": (min(lons) + max(lons)) / 2, "zoom": round(zoom, 1)}


def _map_plot_places(args: dict) -> str:
    from .store import clean_pin

    wanted = _plot_request(args.get("places"))
    follow = args.get("fly", True) is not False
    deadline = time.monotonic() + PLOT_BUDGET_SECONDS
    placed: list[dict] = []
    not_placed: list[dict] = []
    seq, kind, stopped = 0, "pins", None

    for index, item in enumerate(wanted):
        if time.monotonic() >= deadline:
            stopped = "Ran out of time. Call map_plot_places again with these."
        if stopped:
            not_placed.extend({**later, "reason": stopped} for later in wanted[index:])
            break
        try:
            match, quality, candidates = None, "", []
            for query in places.queries(item["name"], item["where"]):
                found = place_search.search(query, 5)
                match, quality = places.pick(found, item["name"], item["where"])
                candidates = candidates or found
                if match:
                    break
            if match is None:
                entry = {**item, "reason": "No confident match, so no pin was added."}
                if candidates:
                    entry["candidates"] = [
                        {key: place[key] for key in ("name", "address", "lat", "lon")} for place in candidates[:3]
                    ]
                not_placed.append(entry)
                continue
            pin_id = "place-" + hashlib.sha1(f"{match['lat']:.5f},{match['lon']:.5f}".encode()).hexdigest()[:12]
            pin = clean_pin({"id": pin_id, "lat": match["lat"], "lon": match["lon"], "label": item["name"],
                             "note": item.get("note"), "url": item.get("url")})
            seq, _ = store.add_pins([pin])
        except geo.GeoError as exc:
            stopped = str(exc)
            not_placed.append({**item, "reason": stopped})
            continue
        placed.append({"name": item["name"], "matched": match["name"], "match": quality, "pin_id": pin_id,
                       **{key: match[key] for key in ("address", "lat", "lon", "google_maps_url")}})
        _notify(seq, "pins")
        if follow:
            seq, kind = store.fly(_fit(placed)), "fly"
            _notify(seq, "fly")

    summary = {"placed": placed, "not_placed": not_placed, "attribution": places.ATTRIBUTION}
    return _result(seq, kind, **summary) if seq else json.dumps(summary)


def _map_draw_route(args: dict) -> str:
    from .store import clean_route

    stops = args.get("stops")
    if not isinstance(stops, list) or len(stops) < 2:
        raise geo.GeoError("stops must list at least 2 places, in travel order")
    pins = {pin["id"]: pin for pin in store.state()["pins"]}
    points = []
    for stop in stops:
        if isinstance(stop, dict) and isinstance(stop.get("pin_id"), str):
            pin = pins.get(stop["pin_id"])
            if not pin:
                raise geo.GeoError(f"no pin has the id {stop['pin_id'][:64]}; read the ids with map_get_state")
            points.append((pin["lat"], pin["lon"]))
        elif isinstance(stop, dict):
            points.append((geo.latitude(stop.get("lat")), geo.longitude(stop.get("lon"))))
        else:
            raise geo.GeoError("each stop must be an object with pin_id, or with lat and lon")
    route = clean_route(points, args.get("label"), args.get("color"), args.get("id"))
    seq, route_id = store.add_route(route)
    return _result(seq, "routes", route_id=route_id, km=route["km"],
                   about="Straight lines between the stops, not roads. km is the straight-line total.")


def _map_request_selection(args: dict, session_id: str | None = None) -> str:
    kind = args.get("kind", "area")
    prompt = args.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise geo.GeoError("prompt must say what you want the user to select")
    seq, request_id = store.request_selection(kind, prompt.strip(), session_id)
    return _result(
        seq,
        "request",
        request_id=request_id,
        next_step="End your turn. The user's selection arrives as their next chat message.",
    )


HANDLERS = {
    "map_open": _guard(_map_open),
    "map_fly_to": _guard(_map_fly_to),
    "map_add_pins": _guard(_map_add_pins),
    "map_clear": _guard(_map_clear),
    "map_draw_route": _guard(_map_draw_route),
    "map_get_state": _guard(_map_get_state),
    "map_plot_places": _guard(_map_plot_places),
    "map_search_places": _guard(_map_search_places),
    "map_request_selection": _guard(_map_request_selection),
}

SCHEMAS = {
    "map_open": {
        "name": "map_open",
        "description": "Show the live map in Hermes Desktop. Call this first. Reports whether the map page confirmed it.",
        "parameters": {
            "type": "object",
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": list(MODES),
                    "description": "simple is a clean flat map. cinematic is a dark globe with long camera moves and pulsing pins.",
                }
            },
        },
    },
    "map_fly_to": {
        "name": "map_fly_to",
        "description": "Move the map camera to a location. 'applied' means the move started, not that it finished.",
        "parameters": {
            "type": "object",
            "properties": {
                "lat": {"type": "number", "minimum": -90, "maximum": 90},
                "lon": {"type": "number", "minimum": -180, "maximum": 180},
                "zoom": {"type": "number", "minimum": 0, "maximum": MAX_ZOOM, "description": "2 continent, 5 country, 10 city, 15 street."},
                "pitch": {"type": "number", "minimum": 0, "maximum": MAX_PITCH, "description": "Camera tilt in degrees."},
                "bearing": {"type": "number", "minimum": -360, "maximum": 360, "description": "Camera rotation in degrees."},
                "duration_ms": {"type": "number", "minimum": 0, "maximum": MAX_DURATION_MS},
            },
            "required": ["lat", "lon"],
        },
    },
    "map_add_pins": {
        "name": "map_add_pins",
        "description": "Drop animated pins on the map. A pin with an existing id is replaced. Returns each pin's id.",
        "parameters": {
            "type": "object",
            "properties": {
                "pins": {
                    "type": "array",
                    "maxItems": MAX_PINS_PER_CALL,
                    "items": {
                        "type": "object",
                        "properties": {
                            "lat": {"type": "number"},
                            "lon": {"type": "number"},
                            "label": {"type": "string"},
                            "note": {"type": "string", "description": "One line on why this place matters. Shown when the user clicks the pin."},
                            "url": {"type": "string", "description": "The web page this came from. The user can open it from the pin."},
                            "id": {"type": "string"},
                            "color": {"type": "string", "description": "Hex colour such as #ff8800."},
                        },
                        "required": ["lat", "lon"],
                    },
                },
                "stagger_ms": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": MAX_STAGGER_MS,
                    "description": "Delay between each pin appearing, for a sequential reveal.",
                },
            },
            "required": ["pins"],
        },
    },
    "map_clear": {
        "name": "map_clear",
        "description": "Remove pins, routes, the user's selection, or all of them. The default is all.",
        "parameters": {
            "type": "object",
            "properties": {"target": {"type": "string", "enum": ["pins", "routes", "selection", "all"]}},
        },
    },
    "map_draw_route": {
        "name": "map_draw_route",
        "description": (
            "Draw a line through places in travel order, for an itinerary, a walk or a journey. Each stop is a "
            "pin_id from map_plot_places or map_add_pins, or a lat and lon. The line is straight between stops, "
            "not a road route, and km is the straight-line total. A route with an existing id is replaced."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "stops": {
                    "type": "array",
                    "minItems": 2,
                    "maxItems": 200,
                    "items": {
                        "type": "object",
                        "properties": {
                            "pin_id": {"type": "string"},
                            "lat": {"type": "number"},
                            "lon": {"type": "number"},
                        },
                    },
                },
                "label": {"type": "string", "description": "Such as 'Day 1'."},
                "color": {"type": "string", "description": "Hex colour such as #ff8800."},
                "id": {"type": "string"},
            },
            "required": ["stops"],
        },
    },
    "map_get_state": {
        "name": "map_get_state",
        "description": (
            "See the map as it is now: whether it is on screen, camera and visible bounds (including where the "
            "user has moved it), mode, pins, and the user's latest selection with its full geometry."
        ),
        "parameters": {"type": "object", "properties": {}},
    },
    "map_plot_places": {
        "name": "map_plot_places",
        "description": (
            "Put places found by web_search or web_extract on the map. After map_open, pass the names and where "
            "each one is, with a one-line note and the source url when you have them. Hermes Maps looks up real "
            "coordinates, drops each pin as it is found and moves the camera to show them. Allow about 10 "
            "seconds per place. Never invent coordinates. A place with no "
            "confident match comes back in not_placed instead of getting a wrong pin. Read its candidates: if one "
            "is clearly the same place, call map_add_pins with its lat and lon. Otherwise tell the user it "
            "could not be placed."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "places": {
                    "type": "array",
                    "maxItems": MAX_PLOT_PLACES,
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string", "description": "The place's name as the source gives it."},
                            "where": {"type": "string", "description": "City and country, such as 'Paris, France'. A street address is better."},
                            "note": {"type": "string", "description": "One line on why this place made the list. Shown when the user clicks the pin."},
                            "url": {"type": "string", "description": "The web page it came from. The user can open it from the pin."},
                        },
                        "required": ["name", "where"],
                    },
                },
                "fly": {"type": "boolean", "description": "Move the camera to show the pins. The default is true."},
            },
            "required": ["places"],
        },
    },
    "map_search_places": {
        "name": "map_search_places",
        "description": (
            "Find real places by name, address or type, with coordinates. Use this instead of guessing "
            "coordinates. Include the city or country for a named place, such as 'Eiffel Tower Paris'. Use "
            "area=visible_map for requests like 'cafes here'. Data comes from OpenStreetMap, so ratings, "
            "opening hours and very new businesses are missing. For those, use web search or give the user "
            "the google_maps_url in each result. This tool does not change the map."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "maxLength": places.MAX_QUERY_LENGTH},
                "area": {
                    "type": "string",
                    "enum": ["anywhere", "visible_map"],
                    "description": "visible_map searches only what the map shows now. The default is anywhere.",
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": places.MAX_LIMIT},
            },
            "required": ["query"],
        },
    },
    "map_request_selection": {
        "name": "map_request_selection",
        "description": (
            "Ask the user to click a point or circle an area on the map. Their selection arrives as their next "
            "chat message, so end your turn after calling this. It lists any pins inside."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": list(SELECTION_KINDS)},
                "prompt": {"type": "string", "description": "Short instruction shown on the map."},
            },
            "required": ["prompt"],
        },
    },
}
