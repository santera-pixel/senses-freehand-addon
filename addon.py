"""Registers the Senses add-on with FreeHand.

The CLI, service and state live in senses.py, server.py and core/. The browser panel talks to the local service on
127.0.0.1:8765 directly; this route lets its offline card start the service through the add-on host, so a person
never has to open a terminal for it.
"""
from __future__ import annotations

from typing import Any


def _start(ctx: dict[str, Any]) -> dict[str, Any]:
    from freehand import addons as host
    try:
        return {"ok": True, "detail": host.start_service("senses")}
    except host.AddonError as exc:
        return {"ok": False, "detail": str(exc)}


def register(api: Any) -> None:
    api.route("POST", "/api/addons/senses/start", _start)
