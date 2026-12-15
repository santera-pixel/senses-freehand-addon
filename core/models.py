"""The Gemini models Senses can route to, with the free-tier limits reported for each.

Google publishes exact free-tier limits per project (AI Studio -> Rate limits), not in the docs,
except for the special models such as gemini-transcribe-1. The standard-model figures below are
the ones users report from their AI Studio dashboards (Nov-Dec 2026); override any of them in
state/config.json ("limits") or from the panel's settings so your own dashboard wins.
"""
from __future__ import annotations

DEEP = "deep"      # best perception, few requests a day
SCAN = "scan"      # many requests a day, shallower reading
SPEECH = "speech"  # dedicated speech-to-text

MODELS = [
    {
        "id": "gemini-4-hydrogen", "name": "Gemini 4 Hydrogen", "short": "Hydrogen",
        "tier": DEEP, "rank": 1, "hue": "#c9f158",
        "context": 1_048_576, "max_out": 65_536,
        "inputs": ["text", "image", "video", "audio", "pdf"], "agentic": True,
        "free": {"rpm": 5, "tpm": 250_000, "rpd": 20},
        "paid": {"in": 1.50, "out": 7.50},
        "blurb": "The flagship free model. The deepest eyes and ears on the list.",
    },
    {
        "id": "gemini-3.8-flash", "name": "Gemini 3.8 Flash", "short": "3.8 Flash",
        "tier": DEEP, "rank": 2, "hue": "#56cdf5",
        "context": 1_048_576, "max_out": 65_536,
        "inputs": ["text", "image", "video", "audio", "pdf"], "agentic": True,
        "free": {"rpm": 5, "tpm": 250_000, "rpd": 20},
        "paid": {"in": 0.75, "out": 4.50},
        "blurb": "Fast, strong multimodal reasoning. A second deep pool when Hydrogen is spent.",
    },
    {
        "id": "gemini-3.6-flash", "name": "Gemini 3.6 Flash", "short": "3.6 Flash",
        "tier": DEEP, "rank": 3, "hue": "#6f9cff",
        "context": 1_048_576, "max_out": 65_536,
        "inputs": ["text", "image", "video", "audio", "pdf"], "agentic": True,
        "free": {"rpm": 5, "tpm": 250_000, "rpd": 20},
        "paid": {"in": 0.75, "out": 4.50},
        "blurb": "An older Flash generation. The third deep pool.",
    },
    {
        "id": "gemini-3.5-flash-lite", "name": "Gemini 3.5 Flash-Lite", "short": "3.5 Lite",
        "tier": SCAN, "rank": 4, "hue": "#b58cff",
        "context": 1_048_576, "max_out": 65_536,
        "inputs": ["text", "image", "video", "audio", "pdf"], "agentic": True,
        "free": {"rpm": 10, "tpm": 250_000, "rpd": 500},
        "paid": {"in": 0.30, "out": 2.50},
        "blurb": "The volume sensor: 500 requests a day for bulk listening and scanning.",
    },
    {
        "id": "gemini-3.1-flash-lite", "name": "Gemini 3.1 Flash-Lite", "short": "3.1 Lite",
        "tier": SCAN, "rank": 5, "hue": "#e58edb",
        "context": 1_048_576, "max_out": 65_536,
        "inputs": ["text", "image", "video", "audio", "pdf"], "agentic": False,
        "free": {"rpm": 10, "tpm": 250_000, "rpd": 500},
        "paid": {"in": 0.25, "out": 2.00},
        "blurb": "An earlier Lite model. 500 requests a day, static video only.",
    },
    {
        "id": "gemini-transcribe-1", "name": "Gemini Transcribe 1", "short": "Transcribe",
        "tier": SPEECH, "rank": 6, "hue": "#ff8f6b",
        "context": 1_048_576, "max_out": 262_144,
        "inputs": ["audio"], "agentic": False, "speech": True,
        "free": {"rpm": 30, "tpm": 100_000, "rpd": 300},   # published in the rate-limits docs
        "paid": {"in": 1.25, "out": 7.50},
        "blurb": "Dedicated speech-to-text: up to 8 h audio, word timestamps, 8 speakers, 93 languages.",
    },
]

_BY_ID = {m["id"]: m for m in MODELS}
DEEP_IDS = [m["id"] for m in MODELS if m["tier"] == DEEP]
SCAN_IDS = [m["id"] for m in MODELS if m["tier"] == SCAN]


def model(model_id: str):
    return _BY_ID.get(model_id)


def is_model(model_id: str) -> bool:
    return model_id in _BY_ID


def limits_for(model_id: str, cfg: dict) -> dict:
    """Free-tier limits for one model, with any per-project override applied."""
    base = dict(_BY_ID[model_id]["free"])
    override = (cfg.get("limits") or {}).get(model_id) or {}
    for key in ("rpm", "tpm", "rpd"):
        if override.get(key) not in (None, ""):
            try:
                base[key] = int(override[key])
            except (TypeError, ValueError):
                pass
    return base


def public_list() -> list:
    """The registry as the panel sees it (no internal helper keys)."""
    return [
        {k: m[k] for k in ("id", "name", "short", "tier", "rank", "hue", "context", "max_out",
                           "inputs", "agentic", "free", "paid", "blurb") if k in m}
        for m in MODELS
    ]
