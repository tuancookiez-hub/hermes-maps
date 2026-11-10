import sqlite3

import pytest

from mapcore import geo
from mapcore.store import MAX_PINS, Store, clean_pin

SQUARE = [[-1, -1], [1, -1], [1, 1], [-1, 1]]


def test_new_scene_is_empty(store):
    state = store.state()
    assert state["pins"] == [] and state["selection"] is None
    assert state["mode"] == "simple" and state["map_on_screen"] is False


def test_late_page_gets_the_scene_and_open_page_gets_only_new_commands(store):
    store.add_pins([clean_pin({"lat": 1, "lon": 2, "label": "A"})])
    first = store.sync(0)
    assert [pin["label"] for pin in first["scene"]["pins"]] == ["A"]
    store.fly({"lat": 3, "lon": 4})
    second = store.sync(first["seq"])
    assert [command["kind"] for command in second["commands"]] == ["fly"]
    assert second["scene"]["camera"] == {"lat": 3, "lon": 4}


def test_pin_with_same_id_replaces(store):
    store.add_pins([{"id": "a", "lat": 1, "lon": 1}])
    store.add_pins([{"id": "a", "lat": 2, "lon": 2}])
    pins = store.state()["pins"]
    assert len(pins) == 1 and pins[0]["lat"] == 2


def test_generated_pin_ids_are_unique_after_a_clear(store):
    _, first = store.add_pins([{"lat": 1, "lon": 1}])
    store.clear("pins")
    _, second = store.add_pins([{"lat": 1, "lon": 1}])
    assert first != second


def test_pin_cap_leaves_the_scene_unchanged(store):
    store.add_pins([{"id": str(i), "lat": 0, "lon": 0} for i in range(MAX_PINS)])
    before = store.sync(0)["seq"]
    with pytest.raises(geo.GeoError):
        store.add_pins([{"id": "extra", "lat": 0, "lon": 0}])
    assert len(store.state()["pins"]) == MAX_PINS
    assert store.sync(0)["seq"] == before


def test_area_selection_finds_pins_inside_and_names_them(store):
    store.add_pins([{"id": "in", "lat": 0, "lon": 0, "label": "Inside"}, {"id": "out", "lat": 5, "lon": 5}])
    selection = store.select("area", ring=SQUARE)
    assert selection["pin_ids"] == ["in"]
    assert "1 pin: Inside" in selection["summary"]
    assert selection["bbox"] == [-1, -1, 1, 1]
    assert store.state()["selection"]["ring"] == SQUARE


def test_point_selection_on_a_pin(store):
    store.add_pins([{"id": "a", "lat": 1, "lon": 1, "label": "A"}])
    assert store.select("point", lat=1, lon=1, pin_id="a")["pin_id"] == "a"


def test_point_selection_ignores_unknown_pin(store):
    selection = store.select("point", lat=1, lon=1, pin_id="missing")
    assert "pin_id" not in selection and selection["pin_ids"] == []


@pytest.mark.parametrize("args", [
    dict(kind="point", lat=91, lon=0),
    dict(kind="point", lat="1", lon=0),
    dict(kind="point", lat=float("nan"), lon=0),
    dict(kind="area", ring=[[0, 0], [1, 1]]),
    dict(kind="area", ring="nope"),
    dict(kind="area", ring=[[0, i * 0.01] for i in range(600)]),
    dict(kind="circle"),
])
def test_bad_selections_are_refused(store, args):
    kind = args.pop("kind")
    with pytest.raises(geo.GeoError):
        store.select(kind, **args)
    assert store.state()["selection"] is None


def test_requested_selection_answers_the_request(store):
    _, request_id = store.request_selection("area", "Circle the cluster", "session-1")
    assert store.state()["waiting_for_selection"]["prompt"] == "Circle the cluster"
    selection = store.select("area", ring=SQUARE)
    assert selection["request_id"] == request_id and selection["session_id"] == "session-1"
    assert store.state()["waiting_for_selection"] is None


def test_agent_view_hides_the_session_id(store):
    store.request_selection("point", "Pick one", "session-1")
    store.select("point", lat=1, lon=1)
    assert "session_id" not in store.state()["selection"]


def test_cancelling_a_request(store):
    store.request_selection("point", "Pick one", None)
    store.cancel_request()
    assert store.state()["waiting_for_selection"] is None


def test_page_report_expires(store, clock):
    store.report_page({"on_screen": True, "camera": {"lat": 9, "lon": 9}})
    assert store.state()["map_on_screen"] is True
    assert store.state()["camera"] == {"lat": 9, "lon": 9}
    clock.now += 60
    assert store.state()["map_on_screen"] is False
    assert store.state()["camera"] is None


def test_old_commands_are_pruned_but_scene_survives(store):
    for i in range(250):
        store.fly({"lat": 0, "lon": i % 180})
    data = store.sync(0)
    assert len(data["commands"]) == 200 and data["seq"] == 250
    assert data["scene"]["camera"]["lon"] == 249 % 180


def test_clear_refuses_unknown_target(store):
    with pytest.raises(geo.GeoError):
        store.clear("everything")


@pytest.mark.parametrize("pin", [
    {"lat": 0}, {"lat": 0, "lon": 181}, "x",
    {"lat": 0, "lon": 0, "color": "red"},
    {"lat": 0, "lon": 0, "id": "a b"},
    {"lat": 0, "lon": 0, "label": 5},
])
def test_clean_pin_refuses_bad_input(pin):
    with pytest.raises(geo.GeoError):
        clean_pin(pin)


def test_clean_pin_truncates_long_labels():
    assert len(clean_pin({"lat": 0, "lon": 0, "label": "x" * 500})["label"]) == 120


def test_scene_survives_a_new_store_instance(tmp_path, clock):
    connect = lambda: sqlite3.connect(tmp_path / "again.db")
    Store(connect=connect, clock=clock).add_pins([{"id": "a", "lat": 1, "lon": 1}])
    assert Store(connect=connect, clock=clock).state()["pins"][0]["id"] == "a"
