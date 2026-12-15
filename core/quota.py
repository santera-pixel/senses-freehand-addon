"""Free-tier quota as a ledger: rolling RPM/TPM windows, daily RPD on Pacific midnight, and
the earliest moment a request of N tokens can be sent without crossing any limit."""
from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    _PT = ZoneInfo("America/Los_Angeles")
except Exception:  # Windows without tzdata: fixed Pacific offset, DST ignored
    _PT = timezone(timedelta(hours=-8))

WINDOW_S = 60.0
RESERVE_EXPIRY_S = 600.0   # an unresolved send is assumed lost (not consuming tokens) after this


def _pt(now: float) -> datetime:
    return datetime.fromtimestamp(now, _PT)


def day_start(now: float) -> float:
    d = _pt(now)
    return d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def next_reset(now: float) -> float:
    d = _pt(now) + timedelta(days=1)
    return d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


class Ledger:
    """Append-only usage.jsonl, mirrored in memory.

    A send is written before the request leaves ("reserved" tokens), then reconciled with the
    API's own usage numbers. A failed request counts as a request but releases its tokens.
    """

    def __init__(self, path=None):
        self.path = path
        self._lock = threading.RLock()
        self.attempts = {}
        self.order = []
        if path is not None:
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    for line in fh:
                        line = line.strip()
                        if line:
                            self._apply(json.loads(line))
            except FileNotFoundError:
                pass

    def _apply(self, rec: dict) -> None:
        kind = rec.get("e")
        if kind == "send":
            rid = rec["rid"]
            if rid not in self.attempts:
                self.order.append(rid)
            self.attempts[rid] = {
                "rid": rid, "ts": rec["ts"], "model": rec["model"], "kind": rec.get("kind", "request"),
                "est": rec.get("est", 0), "job": rec.get("job", ""), "chunk": rec.get("chunk", 0),
                "ended": False, "ok": None, "status": None, "tokens_in": 0, "tokens_out": 0,
                "thought": 0, "tool": 0, "tokens": 0, "elapsed": rec.get("elapsed") or 0,
            }
        elif kind == "end":
            a = self.attempts.get(rec["rid"])
            if a is None:
                return
            a["ended"] = True
            a["ok"] = bool(rec.get("ok"))
            a["status"] = rec.get("status")
            a["elapsed"] = rec.get("elapsed") or a.get("elapsed") or 0
            if a["ok"]:
                a["tokens_in"] = int(rec.get("tokens_in") or 0)
                a["tokens_out"] = int(rec.get("tokens_out") or 0)
                a["thought"] = int(rec.get("thought") or 0)
                a["tool"] = int(rec.get("tool") or 0)
                # input TPM counts what was fed in, including media loaded on demand (tool use)
                a["tokens"] = a["tokens_in"] + a["tool"]
            else:
                a["tokens"] = 0

    def _append(self, rec: dict) -> None:
        self._apply(rec)
        if self.path is not None:
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def send(self, model: str, est: int = 0, kind: str = "request", job: str = "", chunk: int = 0,
             ts: float | None = None, rid: str | None = None) -> str:
        rid = rid or uuid.uuid4().hex[:12]
        rec = {"e": "send", "rid": rid, "ts": time.time() if ts is None else ts, "model": model,
               "kind": kind, "est": int(est), "job": job, "chunk": chunk}
        with self._lock:
            self._append(rec)
        return rid

    def end(self, rid: str, ok: bool, tokens_in: int = 0, tokens_out: int = 0, thought: int = 0,
            tool: int = 0, status=None, error: str = "", ts: float | None = None, elapsed=None) -> None:
        rec = {"e": "end", "rid": rid, "ts": time.time() if ts is None else ts, "ok": bool(ok),
               "tokens_in": int(tokens_in or 0), "tokens_out": int(tokens_out or 0),
               "thought": int(thought or 0), "tool": int(tool or 0), "status": status,
               "error": (error or "")[:300]}
        if elapsed is not None:
            rec["elapsed"] = round(float(elapsed), 1)
        with self._lock:
            self._append(rec)

    def snapshot(self) -> list:
        with self._lock:
            return [dict(a) for a in (self.attempts[r] for r in self.order)]

    def for_model(self, model: str) -> list:
        with self._lock:
            return [dict(a) for a in (self.attempts[r] for r in self.order) if a["model"] == model]


def _counted(a: dict, count_polls: bool = True) -> bool:
    return a["kind"] == "request" or (count_polls and a["kind"] == "poll")


def _tokens(a: dict, now: float) -> int:
    """Input tokens this attempt holds against TPM right now."""
    if a["kind"] != "request":
        return 0
    if a["ended"]:
        return a["tokens"] if a["ok"] else 0
    if now - a["ts"] < RESERVE_EXPIRY_S:
        return a["est"]          # still in flight: reserved
    return 0


def usage(attempts: list, now: float, count_polls: bool = True) -> dict:
    """Used RPM, TPM and RPD for one model's attempts at time `now`."""
    rpm = tpm = rpd = 0
    start = day_start(now)
    for a in attempts:
        if not _counted(a, count_polls):
            continue
        if a["ts"] >= start:
            rpd += 1
        if a["ts"] > now - WINDOW_S:
            rpm += 1
            tpm += _tokens(a, now)
    return {"rpm": rpm, "tpm": tpm, "rpd": rpd}


def earliest_slot(attempts: list, limits: dict, now: float, need_tokens: int, count_polls: bool = True) -> dict:
    """Earliest time >= now at which a request needing `need_tokens` input tokens can be sent."""
    rpm_lim, tpm_lim, rpd_lim = limits["rpm"], limits["tpm"], limits["rpd"]
    used_today = sum(1 for a in attempts if _counted(a, count_polls) and a["ts"] >= day_start(now))
    if used_today >= rpd_lim:
        at = next_reset(now)
        return {"feasible": False, "reason": "rpd", "at": at, "wait": max(0.0, at - now)}
    if need_tokens > tpm_lim:
        return {"feasible": False, "reason": "too_large", "at": now, "wait": 0.0}
    reqs = sorted(a["ts"] for a in attempts if _counted(a, count_polls) and a["ts"] > now - WINDOW_S)
    t_rpm = now
    if len(reqs) >= rpm_lim:
        t_rpm = reqs[len(reqs) - rpm_lim] + WINDOW_S + 0.001
    events = sorted((a["ts"], _tokens(a, now)) for a in attempts
                    if a["kind"] == "request" and a["ts"] > now - WINDOW_S and _tokens(a, now) > 0)
    total = sum(t for _, t in events)
    t_tpm = now
    i = 0
    while total + need_tokens > tpm_lim and i < len(events):
        total -= events[i][1]
        t_tpm = max(t_tpm, events[i][0] + WINDOW_S + 0.001)
        i += 1
    if total + need_tokens > tpm_lim:
        return {"feasible": False, "reason": "too_large", "at": now, "wait": 0.0}
    at = max(now, t_rpm, t_tpm)
    reason = "now" if at <= now + 1e-6 else ("rpm" if t_rpm >= t_tpm else "tpm")
    return {"feasible": True, "reason": reason, "at": at, "wait": max(0.0, at - now)}


def simulate(attempts: list, limits: dict, now: float, chunk_tokens: list,
             duration_fn=None, count_polls: bool = True) -> dict:
    """Project when each chunk of a multi-chunk job would start if submitted now."""
    sim = [dict(a) for a in attempts]
    starts, reasons = [], []
    t = now
    for tok in chunk_tokens:
        slot = earliest_slot(sim, limits, t, int(tok), count_polls)
        if not slot["feasible"]:
            return {"feasible": False, "reason": slot["reason"], "at": slot["at"],
                    "starts": starts, "reasons": reasons}
        starts.append(slot["at"])
        reasons.append(slot["reason"])
        sim.append({"kind": "request", "ts": slot["at"], "ended": False, "ok": None,
                    "est": int(tok), "tokens": 0, "model": "sim"})
        t = slot["at"] + 0.002
    last_dur = duration_fn(chunk_tokens[-1]) if duration_fn else 0.0
    eta = (starts[-1] + last_dur) if starts else now
    return {"feasible": True, "starts": starts, "reasons": reasons, "first_start": starts[0],
            "wait": max(0.0, starts[0] - now), "eta_s": max(0.0, eta - now), "last_dur": last_dur}


def recent_latency(attempts: list, n: int = 5) -> float:
    """Median wall-clock of the last few successful requests for a model (0 when unknown)."""
    vals = [float(a["elapsed"]) for a in attempts if a.get("ok") and a.get("elapsed")]
    vals = vals[-n:]
    if not vals:
        return 0.0
    vals.sort()
    return vals[len(vals) // 2]
