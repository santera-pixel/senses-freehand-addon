"""Registers the Senses add-on with FreeHand.

The CLI, service and state live in senses.py, server.py and core/; the browser panel talks to the local service
directly on 127.0.0.1:8765 (its origins are declared in addon.json), so no Python hook is needed here yet.
"""
from __future__ import annotations

from typing import Any


def register(api: Any) -> None:
    # The panel is a plain iframe to the local service; nothing to route through FreeHand's server.
    _ = api
