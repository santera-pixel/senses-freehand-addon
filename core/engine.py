"""Job engine: queue, quota-aware scheduler, request runners, result assembly.

One scheduler thread decides what may be sent now (per model: RPM, TPM, RPD) and hands units
to a small thread pool. A unit is one chunk of one job: prepare media -> upload (cached by
content hash) -> POST /v1beta/interactions (foreground when quick, background + sparse polling
when large) -> reconcile usage -> save text.
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor

from . import gemini, media, models, planner, prompts, quota

TERMINAL = ("done", "partial", "failed", "cancelled")


def _short(text: str, n: int = 300) -> str:
    text = (text or "").replace("\n", " ").strip()
    return text if len(text) <= n else text[: n - 1] + "…"


class Engine:
    def __init__(self, store, ledger=None, on_change=None):
        self.store = store
        self.ledger = ledger or quota.Ledger(store.usage_path)
        self.on_change = on_change or (lambda: None)
        self._lock = threading.RLock()
        self.jobs = self.store.read_json(self.store.jobs_path, {}) or {}
        self._stop = threading.Event()
        self._thread = None
        self._pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="senses-req")
        self._cooldown = {}            # model id -> unix ts before which nothing is sent to it
        self._cancel = set()           # job ids the person cancelled
        self.tick_s = 0.75
        self.api_state = {"ok": True, "message": ""}
        if not self.store.config().get("demo"):
            self._boot()

    # ---- lifecycle --------------------------------------------------------------------------
    def _boot(self):
        changed = False
        for job in self.jobs.values():
            if job.get("status") in TERMINAL:
                continue
            for unit in job.get("units", []):
                if unit.get("status") in ("running", "uploading", "polling"):
                    unit["status"] = "pending"
                    unit["error"] = "interrupted by a restart, resending"
                    unit["rid"] = None
                    unit["interaction_id"] = None
                    changed = True
            if job.get("status") != "queued":
                job["status"] = "queued"
                job["detail"] = "queued"
                changed = True
        if changed:
            self.store.write_json(self.store.jobs_path, self.jobs)

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="senses-scheduler", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        try:
            self._pool.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass

    def _loop(self):
        while not self._stop.is_set():
            try:
                self._tick()
            except Exception:
                traceback.print_exc()
            self._stop.wait(self.tick_s)

    # ---- persistence + change signal --------------------------------------------------------
    def _save_locked(self):
        for job in self.jobs.values():
            job["updated"] = job.get("updated") or job.get("created")
        self.store.write_json(self.store.jobs_path, self.jobs)

    def _changed_locked(self):
        try:
            self.on_change()
        except Exception:
            pass

    def _detail(self, job_id, text, field="detail"):
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                return
            job[field] = text
            job["updated"] = time.time()
            self._save_locked()
            self._changed_locked()

    # ---- jobs -----------------------------------------------------------------------------------
    def snapshot_jobs(self):
        with self._lock:
            return [self.public_job(j) for j in sorted(self.jobs.values(), key=lambda j: -j["created"])]

    def public_job(self, job: dict) -> dict:
        units = job.get("units", [])
        done = sum(1 for u in units if u.get("status") == "done")
        failed = sum(1 for u in units if u.get("status") in ("failed", "cancelled"))
        return {
            "id": job["id"], "created": job["created"], "updated": job.get("updated"),
            "intent": job["intent"], "question": job.get("question", ""),
            "name": job["media"]["name"], "kind": job["media"]["kind"], "hash": job["media"]["hash"],
            "duration": job["media"]["duration"], "size": job["media"]["size"],
            "status": job["status"], "detail": job.get("detail", ""), "wait_until": job.get("wait_until"),
            "model": job.get("model") or "", "error": job.get("error") or "",
            "options": job.get("options") or {}, "mode": (job.get("plan") or {}).get("mode"),
            "resolution": (job.get("plan") or {}).get("resolution"),
            "chunks_total": len(units), "chunks_done": done, "chunks_failed": failed,
            "tokens_est": (job.get("plan") or {}).get("total_est") or sum(u.get("tokens_est", 0) for u in units),
            "usage": job.get("usage") or {},
            "elapsed_s": round((job.get("finished") or time.time()) - job["created"], 1),
        }

    def job_detail(self, job_id: str):
        with self._lock:
            job = self.jobs.get(job_id)
            job = json.loads(json.dumps(job)) if job else None
        if not job:
            return None
        out = self.public_job(job)
        out["media"] = job["media"]
        out["plan"] = job.get("plan")
        units = []
        for u in job.get("units", []):
            u2 = {k: u.get(k) for k in ("index", "start", "end", "duration", "tokens_est", "status", "model",
                                        "attempts", "error", "execution", "poll_count", "started", "finished",
                                        "tokens_in", "tokens_out", "thought", "tool", "interaction_id")}
            text = ""
            if u.get("status") == "done":
                path = self.store.dir / "results" / f"{job_id}-{u['index']}.md"
                try:
                    text = path.read_text(encoding="utf-8")
                except Exception:
                    text = ""
            u2["text"] = text
            u2["request"] = u.get("request")
            u2["usage"] = u.get("usage") or {}
            u2["has_raw"] = (self.store.dir / "results" / f"{job_id}-{u['index']}.json").exists()
            units.append(u2)
        out["units"] = units
        return out

    def raw_response(self, job_id: str, index: int):
        path = self.store.dir / "results" / f"{job_id}-{int(index)}.json"
        try:
            return path.read_text(encoding="utf-8")
        except Exception:
            return None

    def submit(self, req: dict) -> dict:
        """req: {media_path, intent?, question?, model?, tier?, mode?, resolution?, priority?}"""
        cfg = self.store.config()
        path = str(req.get("media_path") or "").strip().strip('"')
        rec = media.media_record(path)
        intent = (req.get("intent") or "").strip() or (
            "watch" if rec["kind"] == "video" else "listen" if rec["kind"] == "audio" else "ask")
        if intent not in prompts.INTENTS:
            raise ValueError(f"Unknown intent '{intent}'. Use watch, listen, ask or transcribe.")
        if rec["kind"] not in prompts.INTENTS[intent]["kinds"]:
            raise ValueError(f"'{intent}' does not apply to {rec['kind']} files.")
        question = (req.get("question") or "").strip()
        if intent == "ask" and not question:
            raise ValueError("Ask needs a question.")
        options = {"model": req.get("model") or "auto",
                   "tier": req.get("tier") or cfg.get("default_tier") or "deep",
                   "mode": req.get("mode") or cfg.get("default_mode") or "auto",
                   "resolution": req.get("resolution") or cfg.get("default_resolution") or "low"}
        if options["model"] != "auto" and not models.is_model(options["model"]):
            raise ValueError(f"Unknown model '{options['model']}'.")
        now = time.time()
        ev = planner.evaluate(rec, intent, question, options, cfg, self.ledger, now, blocked=self._cooldown)
        s = planner.summary(ev)
        plan_chunks = s.get("chunks") if s.get("feasible") else None
        if not plan_chunks:
            for c in ev.get("candidates") or []:
                if c.get("plan"):
                    plan_chunks = c["plan"]["chunks"]
                    break
        if not plan_chunks:
            why = "; ".join(f"{c['short']}: {c['sim'].get('reason')}" for c in ev.get("candidates") or [])
            raise ValueError(f"No model can take this media ({why or 'no candidates'}).")
        jid = "j_" + uuid.uuid4().hex[:10]
        units = [{"index": c["index"], "start": c["start"], "end": c["end"], "duration": c["duration"],
                  "tokens_est": c["tokens_est"], "status": "pending", "model": None, "attempts": 0,
                  "error": ""} for c in plan_chunks]
        job = {"id": jid, "created": now, "updated": now, "intent": intent, "question": question,
               "media": {k: rec.get(k) for k in ("path", "name", "ext", "kind", "mime", "size", "duration",
                                                  "width", "height", "fps", "has_audio", "hash")},
               "options": options, "plan": s, "units": units,
               "status": "queued" if s.get("feasible") else "waiting", "detail": "queued",
               "wait_until": None if s.get("feasible") else ev.get("retry_at"), "error": "",
               "usage": {"tokens_in": 0, "tokens_out": 0, "thought": 0, "tool": 0, "total": 0},
               "model": s.get("model") or "", "priority": int(req.get("priority") or 5)}
        if not s.get("feasible"):
            job["detail"] = "quota exhausted on every pool, waiting for the reset"
        with self._lock:
            self.jobs[jid] = job
            self._save_locked()
            self._changed_locked()
        return self.public_job(job)

    # ---- scheduler ------------------------------------------------------------------------------
    def _set_waiting(self, job, model_id, until, text):
        with self._lock:
            changed = (job.get("status") != "waiting" or job.get("detail") != text
                       or abs(float(job.get("wait_until") or 0) - float(until or 0)) > 0.5)
            if not changed:
                return
            job["status"] = "waiting"
            job["wait_until"] = until
            job["detail"] = text
            if model_id and not job.get("model"):
                job["model"] = model_id
            job["updated"] = time.time()
            self._save_locked()
            self._changed_locked()

    def _tick(self):
        cfg = self.store.config()
        now = time.time()
        with self._lock:
            active = [j for j in self.jobs.values() if j["status"] not in TERMINAL]
        if not active:
            return
        for job in sorted(active, key=lambda j: (j.get("priority", 5), j["created"])):
            if job["id"] in self._cancel:
                continue
            with self._lock:
                pending = [u for u in job["units"] if u["status"] == "pending"]
            if not pending:
                continue
            ready = [u for u in pending if float(u.get("not_before") or 0) <= now]
            if not ready:
                continue
            ev = planner.evaluate(job["media"], job["intent"], job["question"], job["options"], cfg,
                                  self.ledger, now, blocked=self._cooldown)
            ch = ev.get("chosen")
            if ch and ch["plan"]["chunk_count"] != len(job["units"]):
                alt = [c for c in ev["candidates"] if c.get("plan") and c["sim"].get("feasible")
                       and c["plan"]["chunk_count"] == len(job["units"])]
                ch = min(alt, key=lambda c: (0.0 if c["sim"]["first_start"] <= now + 0.25 else c["sim"]["first_start"],
                                             c["rank"])) if alt else None
            if not ch:
                self._set_waiting(job, None, ev.get("retry_at"),
                                  "quota exhausted on every pool, waiting for the reset")
                continue
            sim = ch["sim"]
            if sim["wait"] > 0.25:
                self._set_waiting(job, ch["model"], sim["first_start"],
                                  f"waiting for {ch['short']} · {int(math.ceil(sim['wait']))}s")
                continue
            unit = min(ready, key=lambda u: u["index"])
            self._dispatch(job, unit, ch, ev, cfg)

    def _dispatch(self, job, unit, ch, ev, cfg):
        mid = ch["model"]
        idx = unit["index"]
        chunks = ch["plan"]["chunks"]
        if idx >= len(chunks):
            self._fail_unit(job["id"], idx, "chunk plan mismatch")
            return
        tokens = int(chunks[idx]["tokens_est"])
        rid = self.ledger.send(mid, est=tokens, kind="request", job=job["id"], chunk=idx)
        with self._lock:
            unit["status"] = "running"
            unit["model"] = mid
            unit["rid"] = rid
            unit["started"] = time.time()
            unit["tokens_est"] = tokens
            unit["execution"] = "foreground"
            unit["poll_count"] = 0
            unit["error"] = ""
            job["status"] = "running"
            job["model"] = job.get("model") or mid
            job["detail"] = f"{models.model(mid)['short']} · preparing media"
            job["wait_until"] = None
            job["plan"] = planner.summary(ev)
            job["updated"] = time.time()
            self._save_locked()
            self._changed_locked()
        try:
            self._pool.submit(self._run_unit, job["id"], idx, mid, rid, cfg)
        except Exception as exc:  # pool shut down: requeue
            self.ledger.end(rid, ok=False, status=0, error=str(exc))
            with self._lock:
                unit["status"] = "pending"
                unit["rid"] = None


    # ---- one unit of work -----------------------------------------------------------------------
    def _forget_file(self, key):
        cache = self.store.files_cache()
        if key in cache:
            cache.pop(key, None)
            self.store.save_files_cache(cache)

    def _file_for(self, client, cfg, path, mime, name, index, n_units):
        cache = self.store.files_cache()
        key = media.sha256(path) + "|" + mime
        now = time.time()
        ttl = float(cfg.get("file_ttl_hours") or 46) * 3600.0
        entry = cache.get(key)
        if isinstance(entry, dict) and entry.get("uri") and now - float(entry.get("uploaded") or 0) < ttl:
            return entry, key, True
        display = os.path.basename(name) + (f" #{index + 1}" if n_units > 1 else "")
        f = client.upload(path, mime, display)
        f = client.wait_active(f)
        uri = f.get("uri") or f.get("fileUri")
        if not uri:
            raise gemini.GeminiError(500, "Files API response had no uri.", "NO_URI", raw=json.dumps(f)[:500])
        entry = {"name": f.get("name"), "uri": uri, "mime": mime, "uploaded": now, "size": os.path.getsize(path)}
        cache[key] = entry
        self.store.save_files_cache(cache)
        return entry, key, False

    def _save_raw(self, job_id, index, resp):
        try:
            path = self.store.dir / "results" / f"{job_id}-{int(index)}.json"
            text = json.dumps(resp, ensure_ascii=False, indent=1)
            if len(text) > 400_000:
                text = text[:400_000] + "\n… (truncated)"
            path.write_text(text, encoding="utf-8")
        except Exception:
            pass

    def _background(self, client, job_id, index, model_id, unit, payload, cfg, predicted):
        body = dict(payload)
        body["background"] = True
        with self._lock:
            unit["execution"] = "background"
        resp = client.create(body, timeout=(20, 90))
        iid = resp.get("id")
        status = str(resp.get("status") or "in_progress").lower()
        with self._lock:
            unit["interaction_id"] = iid
            self._save_locked()
        deep = (models.model(model_id) or {}).get("tier") == models.DEEP
        if deep:
            schedule = [float(x) for x in (cfg.get("deep_poll_schedule_s") or [60, 90, 120, 180])]
            first_wait = float(cfg.get("max_first_wait_s") or 60.0)
        else:
            schedule = [float(x) for x in (cfg.get("poll_schedule_s") or [20, 30, 45, 60])]
            first_wait = min(float(cfg.get("max_first_wait_s") or 60.0),
                             max(0.05, predicted * float(cfg.get("first_poll_fraction") or 0.75)))
        step, t0 = 0, time.time()
        while status in ("in_progress", "requires_action", "queued", "pending", ""):
            if time.time() - t0 > 3600:
                raise gemini.GeminiError(504, "The background interaction did not finish within an hour.", "TIMEOUT")
            if job_id in self._cancel:
                raise gemini.GeminiError(0, "cancelled", "CANCELLED")
            wait = first_wait if step == 0 else schedule[min(step - 1, len(schedule) - 1)]
            step += 1
            if self._stop.wait(wait):
                raise gemini.GeminiError(0, "server is stopping", "STOPPED")
            prid = self.ledger.send(model_id, est=0, kind="poll", job=job_id, chunk=index)
            try:
                resp = client.get(iid)
            except gemini.GeminiError as exc:
                self.ledger.end(prid, ok=False, status=exc.status, error=exc.short())
                if exc.kind == "quota":
                    continue          # the minute window is full: keep waiting on the schedule
                raise
            self.ledger.end(prid, ok=True)
            status = str(resp.get("status") or "").lower()
            with self._lock:
                unit["poll_count"] = step
                self._save_locked()
        return resp

    def _run_unit(self, job_id, index, model_id, rid, cfg):
        with self._lock:
            job = self.jobs[job_id]
            unit = job["units"][index]
            media_rec = dict(job["media"])
            intent, question = job["intent"], job.get("question", "")
            n_units = len(job["units"])
            plan = dict(job.get("plan") or {})
        short = models.model(model_id)["short"]
        send_kind = planner.send_kind(media_rec, intent)
        plan_mode = plan.get("mode") or "static"
        resolution = plan.get("resolution") or "low"
        cache_key, cached, started = None, False, time.time()
        try:
            client = gemini.Gemini(cfg)
            if not client.key:
                raise gemini.GeminiError(401, "No Gemini API key is set. Add one in Senses settings.", "MISSING_KEY")
            whole = n_units == 1
            self._detail(job_id, f"{short} · preparing media")
            path, mime = media.prepare_unit(self.store, media_rec, send_kind, index, unit["start"],
                                            unit["duration"], whole)
            self._detail(job_id, f"{short} · uploading media…")
            entry, cache_key, cached = self._file_for(client, cfg, path, mime, media_rec["name"], index, n_units)
            chunk = {"index": index, "count": n_units, "start": unit["start"], "end": unit["end"]} if n_units > 1 else None
            spec = prompts.build(intent, question, chunk, send_kind)
            item = {"type": send_kind, "uri": entry["uri"], "mime_type": mime}
            if send_kind == "video":
                if plan_mode == "agentic":
                    item["processing"] = "agentic"
                if resolution == "high":
                    item["resolution"] = "high"
            items = [item] + ([{"type": "text", "text": spec["text"]}] if spec["text"] else [])
            payload = {"model": model_id, "input": items, "generation_config": {"max_output_tokens": spec["max_out"]}}
            if spec["system"]:
                payload["system_instruction"] = spec["system"]
            with self._lock:
                unit["request"] = {"model": model_id, "system_instruction": spec["system"], "input": items,
                                   "generation_config": payload["generation_config"]}
                self._save_locked()
            predicted = planner.est_request_s(unit["tokens_est"], plan_mode == "agentic")
            if send_kind == "audio":
                predicted += min(60.0, float(unit["duration"]) * 0.02)
            threshold = float(cfg.get("background_threshold_tokens") or 90000)
            deep = (models.model(model_id) or {}).get("tier") == models.DEEP
            # deep models think for minutes even on short clips: always go straight to background
            use_bg = deep or plan_mode == "agentic" or unit["tokens_est"] >= threshold or predicted > 45.0
            resp = None
            if not use_bg:
                self._detail(job_id, f"{short} · {prompts.INTENTS[intent]['verb'].lower()}…")
                try:
                    resp = client.create(payload, timeout=(20, float(cfg.get("foreground_timeout_s") or 120)))
                except gemini.GeminiError as exc:
                    if exc.kind == "network" and exc.code == "TIMEOUT":
                        use_bg = True      # keep the same reservation and continue in the background
                    else:
                        raise
            if use_bg and resp is None:
                self._detail(job_id, f"{short} · {prompts.INTENTS[intent]['verb'].lower()}… (background)")
                resp = self._background(client, job_id, index, model_id, unit, payload, cfg, predicted)
            status = str(resp.get("status") or "completed").lower() if isinstance(resp, dict) else "completed"
            if status in ("failed", "cancelled"):
                self._save_raw(job_id, index, resp)
                detail = json.dumps(resp.get("errors") or resp.get("error") or "")[:300]
                raise gemini.GeminiError(500, f"Interaction ended '{status}': {detail}", "INTERACTION_FAILED")
            text = gemini.extract_text(resp if isinstance(resp, dict) else {})
            if not text.strip():
                self._save_raw(job_id, index, resp)
                raise gemini.GeminiError(502, "The model returned no text (open the raw response to inspect it).",
                                         "EMPTY_RESPONSE")
            usage = gemini.parse_usage(resp if isinstance(resp, dict) else {})
            self._save_raw(job_id, index, resp)
            (self.store.dir / "results" / f"{job_id}-{index}.md").write_text(text, encoding="utf-8")
            finished = time.time()
            self.ledger.end(rid, ok=True, tokens_in=usage["tokens_in"], tokens_out=usage["tokens_out"],
                            thought=usage["thought"], tool=usage["tool"], status=200,
                            elapsed=finished - started)
            with self._lock:
                job = self.jobs[job_id]
                unit = job["units"][index]
                cancelled = job_id in self._cancel
                unit.update({"status": "cancelled" if cancelled else "done", "finished": finished,
                             "tokens_in": usage["tokens_in"], "tokens_out": usage["tokens_out"],
                             "thought": usage["thought"], "tool": usage["tool"], "usage": usage,
                             "error": "", "duration_s": round(finished - started, 1)})
                unit.pop("rid", None)
                unit.pop("not_before", None)
                job["detail"] = f"{short} · excerpt {index + 1}/{n_units} returned"
                job["updated"] = finished
                self._save_locked()
                self._changed_locked()
            self._maybe_finalize(job_id)
        except gemini.GeminiError as exc:
            if exc.kind == "bad_request" and cached and cache_key:
                self._forget_file(cache_key)
            self._handle_failure(job_id, index, model_id, rid, exc, cfg, cached)
        except Exception as exc:  # noqa: BLE001 - a worker must never die silently
            traceback.print_exc()
            self._handle_failure(job_id, index, model_id, rid,
                                 gemini.GeminiError(500, f"{type(exc).__name__}: {exc}", "INTERNAL"), cfg, False)

    # ---- failures, retries, finalisation ---------------------------------------------------------
    def _fail_unit(self, job_id, index, message):
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                return
            unit = job["units"][index]
            unit.update({"status": "failed", "error": _short(message, 400), "finished": time.time()})
            unit.pop("rid", None)
            self._save_locked()
            self._changed_locked()
        self._maybe_finalize(job_id)

    def _handle_failure(self, job_id, index, model_id, rid, exc, cfg, cached=False):
        kind, now = exc.kind, time.time()
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                return
            unit = job["units"][index]
            attempts = int(unit.get("attempts") or 0)
        if kind == "quota":
            self.ledger.end(rid, ok=False, status=exc.status or 429, error=exc.short())
            cool = max(float(cfg.get("min_cooldown_s") or 5.0), min(3600.0, float(exc.retry_after or 60)))
            self._cooldown[model_id] = now + cool
            with self._lock:
                unit.update({"status": "pending", "model": None, "error": "", "not_before": 0})
                unit.pop("rid", None)
                job["status"] = "queued"
                job["detail"] = "waiting for the quota window to reopen"
                self._save_locked()
                self._changed_locked()
            return
        if exc.code == "STOPPED":
            self.ledger.end(rid, ok=False, status=0, error="server stopping")
            with self._lock:
                unit.update({"status": "pending", "error": "", "not_before": 0})
                unit.pop("rid", None)
                job["status"] = "queued"
                job["detail"] = "queued"
                self._save_locked()
                self._changed_locked()
            return
        if exc.code == "CANCELLED":
            self.ledger.end(rid, ok=False, status=0, error="cancelled")
            with self._lock:
                unit.update({"status": "cancelled", "error": "", "finished": time.time()})
                unit.pop("rid", None)
                self._save_locked()
                self._changed_locked()
            self._maybe_finalize(job_id)
            return
        if kind == "auth":
            self.ledger.end(rid, ok=False, status=exc.status, error=exc.short())
            self.api_state = {"ok": False, "message": _short(exc.message, 300)}
            self._fail_unit(job_id, index, f"API key rejected, check it in Senses settings ({exc.message[:160]})")
            return
        if kind == "bad_request":
            self.ledger.end(rid, ok=False, status=exc.status, error=exc.short())
            if cached and attempts < 2:
                with self._lock:
                    unit.update({"status": "pending", "error": "", "attempts": attempts + 1, "not_before": now + 1.0})
                    unit.pop("rid", None)
                    job["status"] = "queued"
                    job["detail"] = "retrying after a rejected upload"
                    self._save_locked()
                    self._changed_locked()
                return
            self._fail_unit(job_id, index, f"The request was rejected: {exc.message[:300]}")
            return
        if kind in ("network", "unavailable"):
            self.ledger.end(rid, ok=False, status=exc.status or 0, error=exc.short())
            max_retries = int(cfg.get("max_retries") or 3)
            if attempts < max_retries:
                delays = [float(x) for x in (cfg.get("retry_delays_s") or [5, 15, 40])]
                delay = delays[min(attempts, len(delays) - 1)]
                with self._lock:
                    unit.update({"status": "pending", "error": f"retrying after: {_short(exc.short(), 120)}",
                                 "attempts": attempts + 1, "not_before": now + delay})
                    unit.pop("rid", None)
                    job["status"] = "queued"
                    job["detail"] = f"retrying in {int(delay)}s"
                    self._save_locked()
                    self._changed_locked()
                return
            self._fail_unit(job_id, index, f"Failed after {attempts + 1} attempts: {exc.message[:200]}")
            return
        self.ledger.end(rid, ok=False, status=exc.status or 0, error=exc.short())
        self._fail_unit(job_id, index, exc.message[:300])

    def _maybe_finalize(self, job_id):
        with self._lock:
            job = self.jobs.get(job_id)
            if not job or job["status"] in TERMINAL:
                return
            units = job["units"]
            if any(u["status"] in ("pending", "running") for u in units):
                return
            cancelled = job_id in self._cancel or any(u["status"] == "cancelled" for u in units)
            done = [u for u in units if u["status"] == "done"]
            failed = [u for u in units if u["status"] == "failed"]
            texts = []
            for u in sorted(units, key=lambda x: x["index"]):
                if u["status"] != "done":
                    continue
                try:
                    t = (self.store.dir / "results" / f"{job_id}-{u['index']}.md").read_text(encoding="utf-8")
                except Exception:
                    t = ""
                texts.append((f"## Excerpt {u['index'] + 1} of {len(units)} · from {prompts.fmt_ts(u['start'])}\n\n{t}"
                              if len(units) > 1 else t))
            result = "\n\n".join(texts).strip()
            (self.store.dir / "results" / f"{job_id}.md").write_text(result, encoding="utf-8")
            tot = {"tokens_in": 0, "tokens_out": 0, "thought": 0, "tool": 0, "total": 0}
            for u in done:
                for k in ("tokens_in", "tokens_out", "thought", "tool"):
                    tot[k] += int(u.get(k) or 0)
            tot["total"] = tot["tokens_in"] + tot["tokens_out"] + tot["thought"] + tot["tool"]
            job["usage"] = tot
            job["status"] = "cancelled" if cancelled else ("done" if not failed else ("partial" if done else "failed"))
            job["finished"] = time.time()
            job["elapsed_s"] = round(job["finished"] - job["created"], 1)
            job["error"] = "; ".join(f"excerpt {u['index'] + 1}: {u['error']}" for u in failed)[:600]
            job["detail"] = (f"{len(done)} of {len(units)} excerpt(s) returned" if len(units) > 1
                             else ("done" if done else "failed"))
            job["updated"] = job["finished"]
            self._save_locked()
            self._changed_locked()

    def retry(self, job_id):
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                raise ValueError("No such job.")
            if job["status"] not in TERMINAL:
                return self.public_job(job)
            self._cancel.discard(job_id)
            for u in job["units"]:
                if u["status"] in ("failed", "cancelled"):
                    u.update({"status": "pending", "error": "", "attempts": 0, "not_before": 0})
                    u.pop("finished", None)
            job["status"] = "queued"
            job["detail"] = "queued"
            job["error"] = ""
            job.pop("finished", None)
            job["updated"] = time.time()
            self._save_locked()
            self._changed_locked()
        return self.public_job(job)

    def cancel(self, job_id):
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                raise ValueError("No such job.")
            self._cancel.add(job_id)
            for u in job["units"]:
                if u["status"] == "pending":
                    u["status"] = "cancelled"
                    u["finished"] = time.time()
            running = any(u["status"] == "running" for u in job["units"])
            job["detail"] = "cancelling…" if running else "cancelled"
            job["updated"] = time.time()
            self._save_locked()
            self._changed_locked()
        if not running:
            self._maybe_finalize(job_id)
        with self._lock:
            return self.public_job(self.jobs[job_id])

    def delete(self, job_id):
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                return False
            if any(u["status"] == "running" for u in job["units"]):
                raise ValueError("An excerpt is still running, cancel the job first.")
            self.jobs.pop(job_id, None)
            self._cancel.discard(job_id)
            self._save_locked()
            self._changed_locked()
        for p in (self.store.dir / "results").glob(f"{job_id}*"):
            try:
                p.unlink()
            except OSError:
                pass
        return True

    # ---- panel state helpers ---------------------------------------------------------------------
    def models_state(self, now=None):
        cfg = self.store.config()
        now = now or time.time()
        count_polls = bool(cfg.get("count_polls", True))
        out = []
        with self._lock:
            jobs = list(self.jobs.values())
        for m in models.MODELS:
            mid = m["id"]
            lim = models.limits_for(mid, cfg)
            attempts = self.ledger.for_model(mid)
            used = quota.usage(attempts, now, count_polls)
            slot = quota.earliest_slot(attempts, lim, now, 0, count_polls)
            inflight = sum(1 for j in jobs for u in j["units"] if u.get("status") == "running" and u.get("model") == mid)
            queued = sum(1 for j in jobs if j["status"] in ("queued", "waiting"))
            out.append({
                "id": mid, "name": m["name"], "short": m["short"], "tier": m["tier"], "hue": m["hue"],
                "rank": m["rank"], "agentic": m["agentic"], "inputs": m["inputs"], "context": m["context"],
                "blurb": m["blurb"], "paid": m.get("paid"),
                "limits": lim, "used": used,
                "remaining": {"rpm": max(0, lim["rpm"] - used["rpm"]),
                              "tpm": max(0, lim["tpm"] - used["tpm"]),
                              "rpd": max(0, lim["rpd"] - used["rpd"])},
                "resets_in_s": max(0.0, quota.next_reset(now) - now),
                "next_slot_s": round(max(0.0, slot["at"] - now), 1) if slot["feasible"] else None,
                "blocked_reason": None if slot["feasible"] else slot["reason"],
                "in_flight": inflight, "queued": queued,
            })
        return out

    def totals(self, now=None):
        now = now or time.time()
        day0 = quota.day_start(now)
        snap = self.ledger.snapshot()
        reqs = [a for a in snap if a["kind"] == "request" and a["ts"] >= day0]
        tokens = sum((a["tokens"] if (a["ended"] and a["ok"])
                      else (a["est"] if (not a["ended"] and now - a["ts"] < quota.RESERVE_EXPIRY_S) else 0)) for a in reqs)
        with self._lock:
            jobs = list(self.jobs.values())
        finished_today = [j for j in jobs if (j.get("finished") or 0) >= day0 and j["status"] in ("done", "partial")]
        return {"requests_today": len(reqs), "tokens_today": tokens,
                "media_s_today": round(sum(float(j["media"]["duration"] or 0) for j in finished_today), 1),
                "jobs_today": sum(1 for j in jobs if j["created"] >= day0),
                "jobs_done_today": len(finished_today),
                "resets_in_s": max(0.0, quota.next_reset(now) - now)}

    def activity(self, now=None, minutes=60):
        cfg = self.store.config()
        now = now or time.time()
        first = (int(now // 60) - (minutes - 1)) * 60
        cells = {}
        for a in self.ledger.snapshot():
            if a["ts"] < first or (a["kind"] == "poll" and not cfg.get("count_polls", True)):
                continue
            b = int(a["ts"] // 60) * 60
            cell = cells.setdefault((b, a["model"]), {"ts": b, "model": a["model"], "tokens": 0, "requests": 0, "polls": 0})
            if a["kind"] == "poll":
                cell["polls"] += 1
            else:
                cell["requests"] += 1
                cell["tokens"] += (a["tokens"] if (a["ended"] and a["ok"])
                                   else (a["est"] if (not a["ended"] and now - a["ts"] < quota.RESERVE_EXPIRY_S) else 0))
        return sorted(cells.values(), key=lambda c: (c["ts"], c["model"]))
