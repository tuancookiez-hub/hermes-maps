import json
import sys
import types

import pytest

from mapcore import tools
from mapcore.tools import HANDLERS, SCHEMAS


@pytest.fixture(autouse=True)
def wired(store, monkeypatch):
    """A fake push door, so no test imports the real Hermes gateway."""
    sent = []
    module = types.ModuleType("hermes_cli.plugin_events")
    module.broadcast_plugin_event = lambda plugin, event, payload: sent.append((plugin, event, payload))
    monkeypatch.setitem(sys.modules, "hermes_cli", types.ModuleType("hermes_cli"))
    monkeypatch.setitem(sys.modules, "hermes_cli.plugin_events", module)
    monkeypatch.setattr(tools, "store", store)
    monkeypatch.setattr(tools, "ACK_WAIT_SECONDS", 0)
    monkeypatch.setattr(tools, "OPEN_WAIT_SECONDS", 0)
    return sent


def call(name, **args):
    return json.loads(HANDLERS[name](args))


def test_every_tool_has_a_matching_schema():
    assert set(HANDLERS) == set(SCHEMAS)
    assert all(SCHEMAS[name]["name"] == name for name in HANDLERS)


def test_no_page_means_queued_never_applied():
    assert call("map_fly_to", lat=1, lon=2)["delivery"] == "queued"


def test_confirmed_on_screen_is_applied(store):
    store.report_page({"acked_seq": 1, "on_screen": True})
    assert call("map_fly_to", lat=1, lon=2)["delivery"] == "applied"


def test_hidden_map_is_reported_as_hidden(store):
    store.report_page({"acked_seq": 1, "on_screen": False})
    assert call("map_fly_to", lat=1, lon=2)["delivery"] == "applied_off_screen"


def test_page_that_has_not_reached_this_command_is_queued(store):
    store.report_page({"acked_seq": 0, "on_screen": True})
    assert call("map_fly_to", lat=1, lon=2)["delivery"] == "queued"


def test_tools_push_to_desktop(wired):
    call("map_open")
    assert wired == [("hermes-maps", "command", {"seq": 1, "kind": "open"})]


def test_push_failure_does_not_fail_the_tool(monkeypatch):
    module = sys.modules["hermes_cli.plugin_events"]

    def boom(*args):
        raise RuntimeError("no gateway")

    monkeypatch.setattr(module, "broadcast_plugin_event", boom)
    assert call("map_fly_to", lat=1, lon=2)["delivery"] == "queued"


def test_open_sets_mode():
    call("map_open", mode="cinematic")
    assert call("map_get_state")["mode"] == "cinematic"


def test_add_pins_returns_ids():
    assert call("map_add_pins", pins=[{"lat": 1, "lon": 1}, {"lat": 2, "lon": 2, "id": "x"}])["pin_ids"] == ["pin-1", "x"]


def test_bad_arguments_return_a_readable_error():
    assert "lat" in call("map_fly_to", lat=95, lon=0)["error"]
    assert "pins" in call("map_add_pins", pins=[])["error"]
    assert "prompt" in call("map_request_selection", kind="area")["error"]
    assert "mode" in call("map_open", mode="neon")["error"]


def test_request_selection_keeps_the_session():
    json.loads(HANDLERS["map_request_selection"]({"prompt": "Pick"}, session_id="s1"))
    assert tools.store.sync(0)["scene"]["pending"]["session_id"] == "s1"
