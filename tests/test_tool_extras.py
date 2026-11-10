"""Hermes calls every tool handler with extra keyword arguments such as task_id."""

import json

from mapcore import tools


def test_every_tool_accepts_hermes_extras(store, monkeypatch):
    monkeypatch.setattr(tools, "store", store)
    monkeypatch.setattr(tools, "ACK_WAIT_SECONDS", 0)
    monkeypatch.setattr(tools, "OPEN_WAIT_SECONDS", 0)
    monkeypatch.setattr(tools.place_search, "search", lambda *a, **k: [])
    seen = {}

    def fake(args, session_id=None):
        seen["session_id"] = session_id
        return json.dumps({"ok": True})

    for name, handler in tools.HANDLERS.items():
        # A bad call is fine; a TypeError about task_id is not.
        try:
            handler({}, task_id="t-1", session_id="s-1", tool_call_id="c-1")
        except TypeError as exc:
            raise AssertionError(f"{name}: {exc}") from None

    wrapped = tools._guard(fake)
    assert json.loads(wrapped({}, task_id="t-1", session_id="s-1")) == {"ok": True}
    assert seen["session_id"] == "s-1"


def test_route_through_pins_and_points(store, monkeypatch):
    monkeypatch.setattr(tools, "store", store)
    monkeypatch.setattr(tools, "ACK_WAIT_SECONDS", 0)
    added = json.loads(tools.HANDLERS["map_add_pins"]({"pins": [
        {"id": "a", "lat": 35.0, "lon": 139.0, "label": "A", "note": " Best broth ", "url": "https://example.com/a"},
    ]}))
    assert added["pin_ids"] == ["a"]
    answer = json.loads(tools.HANDLERS["map_draw_route"]({"stops": [{"pin_id": "a"}, {"lat": 36.0, "lon": 139.0}], "label": "Day 1"}))
    assert 110 < answer["km"] < 112
    state = store.state()
    assert state["pins"][0]["note"] == "Best broth" and state["pins"][0]["url"] == "https://example.com/a"
    assert state["routes"] == [{"id": answer["route_id"], "label": "Day 1", "points": 2, "km": answer["km"]}]
    assert store.sync(0)["scene"]["routes"][0]["points"] == [[139.0, 35.0], [139.0, 36.0]]
    json.loads(tools.HANDLERS["map_clear"]({"target": "routes"}))
    assert store.state()["routes"] == [] and len(store.state()["pins"]) == 1


def test_route_and_pin_reject_bad_input(store, monkeypatch):
    monkeypatch.setattr(tools, "store", store)
    monkeypatch.setattr(tools, "ACK_WAIT_SECONDS", 0)
    assert "error" in json.loads(tools.HANDLERS["map_draw_route"]({"stops": [{"pin_id": "nope"}, {"lat": 1, "lon": 1}]}))
    assert "error" in json.loads(tools.HANDLERS["map_draw_route"]({"stops": [{"lat": 1, "lon": 1}]}))
    assert "error" in json.loads(tools.HANDLERS["map_add_pins"]({"pins": [{"lat": 1, "lon": 1, "url": "javascript:alert(1)"}]}))
    assert "error" in json.loads(tools.HANDLERS["map_plot_places"]({"places": [{"name": "x", "where": "y", "url": "file:///c"}]}))


def test_scene_saved_before_routes_existed_still_loads(store):
    store.add_pins([{"lat": 1.0, "lon": 2.0}])
    conn = store._open()
    scene = store._read(conn, "scene", None)
    del scene["routes"]
    store._write(conn, "scene", scene)
    conn.commit()
    conn.close()
    assert store.state()["routes"] == []
    assert store.add_route({"points": [[0, 0], [1, 1]], "km": 1.0})[1].startswith("route-")
