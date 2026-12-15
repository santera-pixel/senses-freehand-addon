"""State on disk: config, uploaded-file cache, ledger file. Atomic json, no external deps."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

DEFAULTS = {
    "api_key": "",
    "base_url": "https://generativelanguage.googleapis.com",
    "api_revision": "2026-05-20",
    "port": 8765,
    # per-model free-tier overrides, e.g. {"gemini-4-hydrogen": {"rpm": 5, "tpm": 250000, "rpd": 20}}
    "limits": {},
    # Polling GETs reportedly count against RPM/RPD, which is expensive on a 20-a-day model.
    # Counting them here keeps the panel from promising quota it cannot actually use.
    "count_polls": True,
    "poll_schedule_s": [20, 30, 45, 60],
    "deep_poll_schedule_s": [60, 90, 120, 180],
    "max_first_wait_s": 60.0,
    "first_poll_fraction": 0.75,
    "foreground_timeout_s": 120,
    "background_threshold_tokens": 90000,
    "max_retries": 3,
    "min_cooldown_s": 5.0,
    "retry_delays_s": [5, 15, 40],
    "tick_s": 0.75,
    "file_ttl_hours": 46,
    "default_tier": "scan",
    "default_mode": "auto",
    "default_resolution": "low",
    "demo": False,
}


class Store:
    def __init__(self, directory):
        self.dir = Path(directory).resolve()
        for sub in ("results", "thumbs", "work", "inbox"):
            (self.dir / sub).mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.config_path = self.dir / "config.json"
        self.jobs_path = self.dir / "jobs.json"
        self.files_path = self.dir / "files.json"
        self.usage_path = self.dir / "usage.jsonl"
        self._cfg = None
        self._cfg_mtime = None

    @staticmethod
    def read_json(path, default):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return default

    @staticmethod
    def write_json(path, value):
        path = Path(path)
        tmp = path.with_name(path.name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(value, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)

    def config(self) -> dict:
        with self._lock:
            try:
                mtime = self.config_path.stat().st_mtime_ns
            except FileNotFoundError:
                mtime = None
            if self._cfg is None or mtime != self._cfg_mtime:
                raw = self.read_json(self.config_path, {}) or {}
                cfg = dict(DEFAULTS)
                for key, value in raw.items():
                    if key in DEFAULTS or key == "demo":
                        cfg[key] = value
                limits = dict(DEFAULTS["limits"])
                limits.update(raw.get("limits") or {})
                cfg["limits"] = limits
                self._cfg = cfg
                self._cfg_mtime = mtime
            return json.loads(json.dumps(self._cfg))

    def patch_config(self, patch: dict) -> dict:
        with self._lock:
            raw = self.read_json(self.config_path, {}) or {}
            for key, value in patch.items():
                if key == "limits":
                    merged = dict(raw.get("limits") or {})
                    for mid, vals in (value or {}).items():
                        if vals is None:
                            merged.pop(mid, None)
                        else:
                            merged[mid] = {**merged.get(mid, {}), **vals}
                    raw["limits"] = merged
                else:
                    raw[key] = value
            self.write_json(self.config_path, raw)
            self._cfg_mtime = None
            return self.config()

    def files_cache(self) -> dict:
        with self._lock:
            return self.read_json(self.files_path, {}) or {}

    def save_files_cache(self, cache: dict) -> None:
        with self._lock:
            self.write_json(self.files_path, cache)
