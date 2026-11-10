import importlib.util
import sqlite3
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def api(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("hermes_maps_routes_test", ROOT / "dashboard" / "plugin_api.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # Built from the route module's own classes, as in production.
    monkeypatch.setattr(module, "store", module.store_module.Store(connect=lambda: sqlite3.connect(tmp_path / "routes.db")))
    return module


def test_selection_round_trip(api):
    answer = api.selection({"kind": "point", "lat": 1, "lon": 2})
    assert answer["ok"] and answer["selection"]["id"].startswith("sel-")
    assert api.sync("0")["scene"]["selection"]["lat"] == 1


def test_bad_selection_is_a_readable_answer(api):
    answer = api.selection({"kind": "point", "lat": 900, "lon": 2})
    assert answer == {"ok": False, "error": "lat must be between -90 and 90"}


def test_garbage_after_value_reads_from_start(api):
    assert api.sync("nope")["ok"] is True


def test_ack_ignores_unknown_fields(api):
    api.ack({"acked_seq": 3, "on_screen": True, "seen_at": 0, "x": 1})
    page = api.store.page()
    assert page["acked_seq"] == 3 and page["connected"] and "x" not in page


def test_storage_failure_is_not_a_crash(api, monkeypatch):
    monkeypatch.setattr(api.store, "sync", lambda after: 1 / 0)
    assert api.sync("0")["ok"] is False


def test_mode_route(api):
    assert api.mode({"mode": "cinematic"})["ok"]
    assert api.store.state()["mode"] == "cinematic"
    assert api.mode({"mode": "nope"})["ok"] is False
