"""Hermes Maps: a live map shared between Hermes and the user.

Tools live in mapcore/tools.py, the durable scene and command queue in mapcore/store.py, and geometry
helpers in mapcore/geo.py. The Desktop page reads the routes in dashboard/plugin_api.py.
"""

from __future__ import annotations

from typing import Any

__version__ = "0.1.0"


def register(ctx: Any) -> None:
    # Imported here so that loading this package from a test runner never needs relative imports.
    from .mapcore.tools import HANDLERS, SCHEMAS, TOOLSET

    for name, handler in HANDLERS.items():
        ctx.register_tool(
            name=name,
            toolset=TOOLSET,
            schema=SCHEMAS[name],
            handler=handler,
            emoji="🗺️",
        )
