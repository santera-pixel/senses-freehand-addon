"""Token estimates, chunk plans and model routing.

Rates from the Gemini docs (Dec 2026): static video samples 1 frame/s at 66 tokens/frame (low
resolution, the default) or 258 (high), plus 32 tokens/s of audio; audio alone 32/s
(Transcribe 1 is billed at 25/s); agentic video is variable, ~1,500-3,000 tokens/min.
"""
from __future__ import annotations

import math
import time

from . import models, prompts, quota

VIDEO_RATE_LOW = 98.0     # 66 + 32
VIDEO_RATE_HIGH = 290.0   # 258 + 32
AGENTIC_RATE = 50.0       # planning guess for the variable agentic mode
AUDIO_RATE = 32.0
TRANSCRIBE_RATE = 25.0
IMAGE_TOKENS = 258.0
SAFETY = 0.96             # fraction of TPM one request may reserve
OVERHEAD = 300            # media metadata and framing


def resolve_mode(mode, media, intent, md):
    """auto: agentic for long videos on models that support it, static otherwise."""
    if mode in ("static", "agentic"):
        return mode if (mode == "static" or (md or {}).get("agentic")) else "static"
    if intent in ("listen", "transcribe"):
        return "static"
    if media.get("kind") == "video" and (md or {}).get("agentic") and float(media.get("duration") or 0) >= 600:
        return "agentic"
    return "static"


def send_kind(media, intent):
    if intent in ("listen", "transcribe") and media.get("kind") == "video":
        return "audio"
    return media.get("kind") or "video"


def rate_for(media, intent, mode, resolution, model_id, kind):
    md = models.model(model_id)
    if kind == "video":
        return AGENTIC_RATE if mode == "agentic" else (VIDEO_RATE_HIGH if resolution == "high" else VIDEO_RATE_LOW)
    if kind == "audio":
        return TRANSCRIBE_RATE if (md or {}).get("speech") else AUDIO_RATE
    return 0.0


def text_tokens(*texts):
    return sum(max(1, len(t) // 4) for t in texts if t)


def est_request_s(tokens, agentic=False):
    """Rough wall-clock for the panel's ETA (real timings replace it once measured)."""
    return 8.0 + min(600.0, tokens / 2500.0) + (30.0 if agentic else 0.0)


def plan_for_model(media, intent, question, model_id, limits, mode="auto", resolution="low"):
    md = models.model(model_id)
    if md is None:
        raise ValueError(f"Unknown model: {model_id}")
    kind = send_kind(media, intent)
    eff_mode = resolve_mode(mode, media, intent, md)
    dur = float(media.get("duration") or 0.0)
    rate = rate_for(media, intent, eff_mode, resolution, model_id, kind)
    prompt = prompts.build(intent, question, None, kind)
    p_tok = text_tokens(prompt["system"], prompt["text"])
    max_out = min(int(prompt["max_out"]), int(md["max_out"]))
    budget_raw = min(int(limits["tpm"] * SAFETY), int(md["context"]) - max_out)
    overhead = p_tok + OVERHEAD
    raw = IMAGE_TOKENS if kind == "image" else dur * rate
    usable = budget_raw - overhead
    if usable <= 0:
        raise ValueError("The prompt is too large for this model's budget.")
    n = 1 if raw <= usable else int(math.ceil(raw / usable))
    n = max(1, min(n, 60))
    chunk_dur = dur / n if dur else 0.0
    chunks = []
    for i in range(n):
        st = round(i * chunk_dur, 3)
        en = dur if i == n - 1 else round((i + 1) * chunk_dur, 3)
        tok = (rate * (en - st) if dur else raw) + overhead
        chunks.append({"index": i, "start": st, "end": en, "duration": round(en - st, 3),
                       "tokens_est": int(math.ceil(tok))})
    return {"model": model_id, "send_kind": kind, "mode": eff_mode, "resolution": resolution,
            "rate": rate, "duration": dur, "tokens_raw": int(raw), "prompt_tokens": p_tok,
            "max_out": max_out, "budget": budget_raw, "chunks": chunks, "chunk_count": n,
            "total_est": sum(c["tokens_est"] for c in chunks)}


def candidates(intent, tier, requested):
    if requested and requested != "auto":
        return [requested] if models.is_model(requested) else []
    if intent == "transcribe":
        return ["gemini-transcribe-1"]
    return list(models.DEEP_IDS if (tier or "deep") != "scan" else models.SCAN_IDS)


def evaluate(media, intent, question, options, cfg, ledger, now=None, blocked=None):
    """Plan every candidate model, simulate the wait, and pick the best one available."""
    now = time.time() if now is None else now
    tier = options.get("tier") or cfg.get("default_tier") or "deep"
    requested = options.get("model") or "auto"
    mode = options.get("mode") or cfg.get("default_mode") or "auto"
    resolution = options.get("resolution") or cfg.get("default_resolution") or "low"
    count_polls = bool(cfg.get("count_polls", True))
    out = []
    for mid in candidates(intent, tier, requested):
        md = models.model(mid)
        if md is None:
            continue
        limits = models.limits_for(mid, cfg)
        try:
            pl = plan_for_model(media, intent, question, mid, limits, mode, resolution)
        except ValueError as exc:
            out.append({"model": mid, "name": md["name"], "short": md["short"], "tier": md["tier"],
                        "rank": md["rank"], "hue": md["hue"], "limits": limits, "plan": None,
                        "sim": {"feasible": False, "reason": str(exc), "at": now, "starts": []}})
            continue
        agentic = pl["mode"] == "agentic"
        b0 = max(now, float((blocked or {}).get(mid) or 0))      # a 429 cooldown holds this model
        sim = quota.simulate(ledger.for_model(mid), limits, b0, [c["tokens_est"] for c in pl["chunks"]],
                             duration_fn=lambda t, ag=agentic: est_request_s(t, ag), count_polls=count_polls)
        if sim.get("feasible"):
            sim["wait"] = max(0.0, float(sim["first_start"]) - now)
            sim["eta_s"] = max(0.0, float(sim["eta_s"]) + (b0 - now))
            lat = quota.recent_latency(ledger.for_model(mid))
            if lat:
                sim["eta_s"] = max(sim["eta_s"], (sim["starts"][-1] - now) + lat)
        out.append({"model": mid, "name": md["name"], "short": md["short"], "tier": md["tier"],
                    "rank": md["rank"], "hue": md["hue"], "limits": limits, "plan": pl, "sim": sim})
    feasible = [c for c in out if c.get("plan") and c["sim"].get("feasible")]
    chosen = None
    if feasible:
        ready = [c for c in feasible if c["sim"]["first_start"] <= now + 0.25]
        pool = ready or feasible
        chosen = min(pool, key=lambda c: (0.0 if c in ready else c["sim"]["first_start"], c["rank"]))
    result = {"intent": intent, "question": question or "", "options": {"tier": tier, "model": requested,
              "mode": mode, "resolution": resolution}, "candidates": out, "chosen": chosen,
              "feasible": chosen is not None, "now": now}
    if not chosen:
        resets = [c["sim"].get("at") for c in out if c["sim"].get("at")]
        result["retry_at"] = min(resets) if resets else None
    return result


def summary(ev: dict) -> dict:
    """The compact, JSON-safe version of an evaluate() result kept on a job and sent to the UI."""
    ch = ev.get("chosen")
    if not ch:
        return {"feasible": False, "retry_at": ev.get("retry_at"),
                "reason": next((c["sim"].get("reason") for c in ev.get("candidates", []) if c["sim"].get("at")),
                               "unavailable"),
                "candidates": [{"model": c["model"], "short": c["short"], "reason": c["sim"].get("reason")}
                               for c in ev.get("candidates", [])]}
    pl, sim = ch["plan"], ch["sim"]
    return {"feasible": True, "model": ch["model"], "model_name": ch["name"], "short": ch["short"],
            "hue": ch["hue"], "mode": pl["mode"], "resolution": pl["resolution"], "send_kind": pl["send_kind"],
            "rate": pl["rate"], "chunks": pl["chunks"], "chunk_count": pl["chunk_count"],
            "total_est": pl["total_est"], "prompt_tokens": pl["prompt_tokens"], "max_out": pl["max_out"],
            "starts_in_s": round(float(sim["wait"]), 1), "eta_s": round(float(sim["eta_s"]), 1),
            "reason": sim["reasons"][0] if sim.get("reasons") else "now",
            "pool": [{"model": c["model"], "short": c["short"], "starts_in_s": round(float(c["sim"]["wait"]), 1)}
                     for c in ev.get("candidates", []) if c.get("plan") and c["sim"].get("feasible")]}
