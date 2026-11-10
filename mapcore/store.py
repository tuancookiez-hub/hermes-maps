"""The durable scene and the command queue.

Tools can run in a different process from the Desktop routes, so SQLite in Hermes plugin storage is
the meeting point. The scene is the full current picture; a page that opens late draws it directly.
Commands record what changed, so a page that is already open can animate the change. The page reports
what it actually did with `report_page`, which is how tools can tell applied from merely queued.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Callable

from . import geo

PLUGIN_ID = "hermes-maps"
MODES = ("simple", "cinematic")
SELECTION_KINDS = ("point", "area")
CLEAR_TARGETS = ("pins", "routes", "selection", "all")
MAX_PINS = 500
MAX_PINS_PER_CALL = 200
MAX_LABEL = 120
MAX_NOTE = 240
MAX_URL = 500
MAX_ROUTES = 20
MAX_ROUTE_POINTS = 200
MAX_PROMPT = 240
COMMANDS_KEPT = 200
PAGE_FRESH_SECONDS = 8.0
PINS_NAMED_IN_SUMMARY = 20

_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_URL_RE = re.compile(r"^https?://[^\s<>\"']+$")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS commands (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  payload TEXT NOT NULL,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def default_connect():
    from plugins.plugin_storage import plugin_db

    return plugin_db(PLUGIN_ID)


def new_scene() -> dict[str, Any]:
    return {"camera": None, "pins": [], "routes": [], "mode": "simple", "selection": None, "pending": None, "next_id": 1}


class Store:
    def __init__(self, connect: Callable[[], Any] = default_connect, clock: Callable[[], float] = time.time):
        self._connect = connect
        self._clock = clock

    def _open(self):
        conn = self._connect()
        conn.executescript(_SCHEMA)
        return conn

    @staticmethod
    def _read(conn, key: str, default: Any) -> Any:
        row = conn.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    @staticmethod
    def _write(conn, key: str, value: Any) -> None:
        conn.execute(
            "INSERT INTO state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value, separators=(",", ":"))),
        )

    def _change(self, kind: str, payload: dict, mutate: Callable[[dict], Any]) -> tuple[int, Any]:
        """Apply `mutate` to the scene and record one command, atomically. Returns (seq, mutate's result)."""
        conn = self._open()
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                scene = {**new_scene(), **(self._read(conn, "scene", None) or {})}
                result = mutate(scene)
                self._write(conn, "scene", scene)
                cursor = conn.execute(
                    "INSERT INTO commands (kind, payload, created_at) VALUES (?, ?, ?)",
                    (kind, json.dumps(payload, separators=(",", ":")), self._clock()),
                )
                seq = int(cursor.lastrowid)
                conn.execute("DELETE FROM commands WHERE seq <= ?", (seq - COMMANDS_KEPT,))
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
            return seq, result
        finally:
            conn.close()

    # Changes from Hermes -----------------------------------------------------------------------

    def open_map(self) -> int:
        return self._change("open", {}, lambda scene: None)[0]

    def fly(self, camera: dict) -> int:
        def mutate(scene: dict) -> None:
            scene["camera"] = camera

        return self._change("fly", {"camera": camera}, mutate)[0]

    def set_mode(self, mode: str) -> int:
        if mode not in MODES:
            raise geo.GeoError(f"mode must be one of {', '.join(MODES)}")

        def mutate(scene: dict) -> None:
            scene["mode"] = mode

        return self._change("mode", {"mode": mode}, mutate)[0]

    def add_pins(self, pins: list[dict], stagger_ms: int = 0) -> tuple[int, list[str]]:
        def mutate(scene: dict) -> list[str]:
            current = {pin["id"]: pin for pin in scene["pins"]}
            ids = []
            for pin in pins:
                pin_id = pin.get("id")
                if not pin_id:
                    pin_id = f"pin-{scene['next_id']}"
                    scene["next_id"] += 1
                current[pin_id] = {**pin, "id": pin_id}
                ids.append(pin_id)
            if len(current) > MAX_PINS:
                raise geo.GeoError(f"the map can hold at most {MAX_PINS} pins; clear some first")
            scene["pins"] = list(current.values())
            return ids

        return self._change("pins", {"stagger_ms": stagger_ms}, mutate)

    def add_route(self, route: dict) -> tuple[int, str]:
        """Draw a line through `route["points"]`. A route with an existing id is replaced."""

        def mutate(scene: dict) -> str:
            route_id = route.get("id")
            if not route_id:
                route_id = f"route-{scene['next_id']}"
                scene["next_id"] += 1
            current = {item["id"]: item for item in scene["routes"]}
            current[route_id] = {**route, "id": route_id}
            if len(current) > MAX_ROUTES:
                raise geo.GeoError(f"the map can hold at most {MAX_ROUTES} routes; clear some first")
            scene["routes"] = list(current.values())
            return route_id

        return self._change("routes", {}, mutate)

    def clear(self, target: str) -> int:
        if target not in CLEAR_TARGETS:
            raise geo.GeoError(f"target must be one of {', '.join(CLEAR_TARGETS)}")

        def mutate(scene: dict) -> None:
            if target in ("pins", "all"):
                scene["pins"] = []
            if target in ("routes", "all"):
                scene["routes"] = []
            if target in ("selection", "all"):
                scene["selection"] = None
                scene["pending"] = None

        return self._change("clear", {"target": target}, mutate)[0]

    def request_selection(self, kind: str, prompt: str, session_id: str | None) -> tuple[int, str]:
        if kind not in SELECTION_KINDS:
            raise geo.GeoError(f"kind must be one of {', '.join(SELECTION_KINDS)}")

        def mutate(scene: dict) -> str:
            request_id = f"req-{scene['next_id']}"
            scene["next_id"] += 1
            scene["pending"] = {"id": request_id, "kind": kind, "prompt": prompt[:MAX_PROMPT], "session_id": session_id}
            return request_id

        return self._change("request", {}, mutate)

    # Changes from the page ---------------------------------------------------------------------

    def select(self, kind: str, *, lat: Any = None, lon: Any = None, ring: Any = None, pin_id: Any = None) -> dict:
        """Record what the user selected. Clears any open request, which this selection answers."""
        if kind == "point":
            shape = {"lat": round(geo.latitude(lat), 6), "lon": round(geo.longitude(lon), 6)}
        elif kind == "area":
            shape = {"ring": geo.clean_ring(ring)}
        else:
            raise geo.GeoError(f"kind must be one of {', '.join(SELECTION_KINDS)}")

        def mutate(scene: dict) -> dict:
            selection: dict[str, Any] = {"id": f"sel-{scene['next_id']}", "kind": kind, **shape, "created_at": self._clock()}
            scene["next_id"] += 1
            if kind == "area":
                inside = [p for p in scene["pins"] if geo.contains(shape["ring"], p["lon"], p["lat"])]
                selection["bbox"] = geo.bbox(shape["ring"])
                selection["area_km2"] = round(geo.area_km2(shape["ring"]), 2)
                selection["pin_ids"] = [p["id"] for p in inside]
            else:
                inside = [p for p in scene["pins"] if p["id"] == pin_id]
                if inside:
                    selection["pin_id"] = inside[0]["id"]
                    selection["pin_ids"] = [inside[0]["id"]]
                else:
                    selection["pin_ids"] = []
            pending = scene["pending"]
            if pending:
                selection["request_id"] = pending["id"]
                selection["request_prompt"] = pending["prompt"]
                selection["session_id"] = pending["session_id"]
            scene["pending"] = None
            selection["summary"] = summarize(selection, inside)
            scene["selection"] = selection
            return selection

        return self._change("selection", {}, mutate)[1]

    def cancel_request(self) -> int:
        def mutate(scene: dict) -> None:
            scene["pending"] = None

        return self._change("clear", {"target": "request"}, mutate)[0]

    def report_page(self, report: dict) -> None:
        """Record what the page last applied and what is on screen."""
        conn = self._open()
        try:
            previous = self._read(conn, "page", {})
            self._write(conn, "page", {**previous, **report, "seen_at": self._clock()})
            conn.commit()
        finally:
            conn.close()

    # Reads -------------------------------------------------------------------------------------

    def sync(self, after: int) -> dict:
        """The scene plus every command newer than `after`, for the page."""
        conn = self._open()
        try:
            scene = {**new_scene(), **(self._read(conn, "scene", None) or {})}
            rows = conn.execute(
                "SELECT seq, kind, payload FROM commands WHERE seq > ? ORDER BY seq", (after,)
            ).fetchall()
            latest = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'commands'").fetchone()
        finally:
            conn.close()
        return {
            "scene": scene,
            "commands": [{"seq": seq, "kind": kind, **json.loads(payload)} for seq, kind, payload in rows],
            "seq": int(latest[0]) if latest else 0,
        }

    def page(self) -> dict:
        conn = self._open()
        try:
            page = self._read(conn, "page", {})
        finally:
            conn.close()
        age = self._clock() - page.get("seen_at", 0)
        return {**page, "connected": age <= PAGE_FRESH_SECONDS}

    def state(self) -> dict:
        """What the agent sees."""
        data = self.sync(2**62)
        scene, page = data["scene"], self.page()
        selection = scene["selection"]
        if selection:
            selection = {k: v for k, v in selection.items() if k != "session_id"}
        pending = scene["pending"]
        return {
            "map_on_screen": bool(page["connected"] and page.get("on_screen")),
            "map_open": page["connected"],
            "mode": scene["mode"],
            "camera": page.get("camera") if page["connected"] else scene["camera"],
            "bounds": page.get("bounds") if page["connected"] else None,
            "pins": scene["pins"],
            "routes": [
                {"id": route["id"], "label": route.get("label"), "points": len(route["points"]), "km": route.get("km")}
                for route in scene["routes"]
            ],
            "selection": selection,
            "waiting_for_selection": {"kind": pending["kind"], "prompt": pending["prompt"]} if pending else None,
        }


def summarize(selection: dict, pins: list[dict]) -> str:
    """One readable line for the chat message that delivers a selection to Hermes."""
    if selection["kind"] == "point":
        text = f"point at lat {selection['lat']}, lon {selection['lon']}"
    else:
        west, south, east, north = selection["bbox"]
        text = (
            f"area of about {selection['area_km2']:g} km², "
            f"bounding box west {west}, south {south}, east {east}, north {north}"
        )
    if pins:
        names = [p.get("label") or p["id"] for p in pins[:PINS_NAMED_IN_SUMMARY]]
        extra = len(pins) - len(names)
        text += f", including {len(pins)} pin{'s' if len(pins) != 1 else ''}: " + ", ".join(names)
        if extra:
            text += f", and {extra} more"
    return f"[Hermes Maps] Map selection {selection['id']}: {text}. Full geometry is in map_get_state."


def clean_pin(raw: object) -> dict:
    """Validate one pin from a tool call. The label is shown as text, never as markup."""
    if not isinstance(raw, dict):
        raise geo.GeoError("each pin must be an object with lat and lon")
    pin: dict[str, Any] = {"lat": geo.latitude(raw.get("lat")), "lon": geo.longitude(raw.get("lon"))}
    label = raw.get("label")
    if label is not None:
        if not isinstance(label, str):
            raise geo.GeoError("label must be text")
        pin["label"] = label.strip()[:MAX_LABEL]
    note = raw.get("note")
    if note is not None:
        if not isinstance(note, str):
            raise geo.GeoError("note must be text")
        if note.strip():
            pin["note"] = note.strip()[:MAX_NOTE]
    url = raw.get("url")
    if url is not None:
        if not isinstance(url, str) or len(url) > MAX_URL or not _URL_RE.fullmatch(url.strip()):
            raise geo.GeoError("url must be an http or https link")
        pin["url"] = url.strip()
    pin_id = raw.get("id")
    if pin_id is not None:
        if not isinstance(pin_id, str) or not _ID_RE.fullmatch(pin_id):
            raise geo.GeoError("id must be 1 to 64 letters, digits or . _ : -")
        pin["id"] = pin_id
    color = raw.get("color")
    if color is not None:
        if not isinstance(color, str) or not _COLOR_RE.fullmatch(color):
            raise geo.GeoError("color must look like #ff8800")
        pin["color"] = color
    return pin


def clean_route(points: list[tuple[float, float]], label: object = None, color: object = None, route_id: object = None) -> dict:
    """Validate one route. `points` are (lat, lon) pairs in travel order."""
    if not 2 <= len(points) <= MAX_ROUTE_POINTS:
        raise geo.GeoError(f"a route needs 2 to {MAX_ROUTE_POINTS} points")
    line = [[round(geo.longitude(lon), 6), round(geo.latitude(lat), 6)] for lat, lon in points]
    km = sum(geo.distance_km(a[1], a[0], b[1], b[0]) for a, b in zip(line, line[1:]))
    route: dict[str, Any] = {"points": line, "km": round(km, 1)}
    if label is not None:
        if not isinstance(label, str):
            raise geo.GeoError("label must be text")
        route["label"] = label.strip()[:MAX_LABEL]
    if color is not None:
        if not isinstance(color, str) or not _COLOR_RE.fullmatch(color):
            raise geo.GeoError("color must look like #ff8800")
        route["color"] = color
    if route_id is not None:
        if not isinstance(route_id, str) or not _ID_RE.fullmatch(route_id):
            raise geo.GeoError("id must be 1 to 64 letters, digits or . _ : -")
        route["id"] = route_id
    return route
