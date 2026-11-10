"""Routes for the Hermes Maps Desktop page, under /api/plugins/hermes-maps/.

Every answer is HTTP 200 JSON, ``{"ok": true, ...}`` or ``{"ok": false, "error": ...}``, so the page
handles failures in one place. Handlers are plain ``def``: FastAPI runs them in its threadpool.
"""

import importlib
import importlib.util
import logging
import sys
from pathlib import Path

from fastapi import APIRouter

# Load the package under a private name: the agent loader's module name is its own business.
_ROOT = Path(__file__).resolve().parents[1]
_NAME = "_hermes_maps_http"
if _NAME not in sys.modules:
    _spec = importlib.util.spec_from_file_location(_NAME, _ROOT / "__init__.py", submodule_search_locations=[str(_ROOT)])
    _module = importlib.util.module_from_spec(_spec)
    sys.modules[_NAME] = _module
    _spec.loader.exec_module(_module)
geo = importlib.import_module(_NAME + ".mapcore.geo")
store_module = importlib.import_module(_NAME + ".mapcore.store")

logger = logging.getLogger(__name__)
router = APIRouter()
store = store_module.Store()


def _answer(work):
    try:
        return {"ok": True, **(work() or {})}
    except geo.GeoError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:  # never let a route raise: the page expects JSON either way
        logger.warning("hermes-maps: route failed (%s)", type(exc).__name__)
        return {"ok": False, "error": "Hermes Maps could not reach its storage."}


def _after(value: str) -> int:
    try:
        return max(int(value), 0)
    except ValueError:
        return 0


@router.get("/sync")
def sync(after: str = "0"):
    return _answer(lambda: store.sync(_after(after)))


@router.post("/ack")
def ack(body: dict):
    fields = ("acked_seq", "on_screen", "surface", "camera", "bounds")
    return _answer(lambda: store.report_page({k: body[k] for k in fields if k in body}))


@router.post("/selection")
def selection(body: dict):
    return _answer(lambda: {
        "selection": store.select(
            body.get("kind"),
            lat=body.get("lat"),
            lon=body.get("lon"),
            ring=body.get("ring"),
            pin_id=body.get("pin_id"),
        )
    })


@router.post("/selection/cancel")
def cancel_selection():
    return _answer(lambda: {"seq": store.cancel_request()})


@router.post("/selection/clear")
def clear_selection():
    return _answer(lambda: {"seq": store.clear("selection")})


@router.post("/mode")
def mode(body: dict):
    return _answer(lambda: {"seq": store.set_mode(body.get("mode"))})
