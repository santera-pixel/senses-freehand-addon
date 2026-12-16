"""Senses HTTP server: the panel (web/), a JSON API, and SSE ticks. Local only (127.0.0.1)."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import __version__, media, models, planner, prompts, quota, store as store_mod  # noqa: E402
from core.engine import Engine  # noqa: E402

WEB = ROOT / "web"
THUMB_RE = re.compile(r"^[0-9a-f]{16}(\.wave)?\.(jpg|png)$")


class Hub:
    def __init__(self, state_dir):
        self.store = store_mod.Store(state_dir)
        self.version = 0
        self.cond = threading.Condition()
        self.started = time.time()
        self.engine = Engine(self.store, on_change=self.bump)

    def bump(self):
        with self.cond:
            self.version += 1
            self.cond.notify_all()

    def wait_version(self, last, timeout=15.0):
        with self.cond:
            if self.version == last:
                self.cond.wait(timeout)
            return self.version

    def public_config(self):
        cfg = self.store.config()
        key = cfg.get("api_key") or ""
        demo = bool(cfg.get("demo"))
        hint = ("••••" + key[-4:]) if len(key) >= 8 else ("demo" if demo else ("set" if key else ""))
        return {"has_key": bool(key) or demo, "key_hint": hint, "count_polls": bool(cfg.get("count_polls", True)),
                "default_tier": cfg.get("default_tier"), "default_mode": cfg.get("default_mode"),
                "default_resolution": cfg.get("default_resolution"), "limits": cfg.get("limits") or {},
                "demo": bool(cfg.get("demo"))}

    def state(self):
        now = time.time()
        eng = self.engine
        return {
            "app": {"name": "Senses", "version": __version__, "now": now, "started": self.started,
                    "demo": bool(self.store.config().get("demo")), "pulse_port": self.store.config().get("port")},
            "config": self.public_config(),
            "models": eng.models_state(now),
            "api": eng.api_state,
            "totals": eng.totals(now),
            "jobs": eng.snapshot_jobs(),
            "activity": eng.activity(now),
            "intents": prompts.INTENTS,
            "catalog": models.public_list(),
            "pt_reset_in_s": max(0.0, quota.next_reset(now) - now),
        }

    def pulse(self):
        with self.engine._lock:
            jobs = list(self.engine.jobs.values())
        cfg = self.store.config()
        return {"ok": True, "running": sum(1 for j in jobs if j["status"] == "running"),
                "waiting": sum(1 for j in jobs if j["status"] == "waiting"),
                "has_key": bool(cfg.get("api_key")) or bool(cfg.get("demo")),
                "api_ok": bool(self.engine.api_state.get("ok", True)),
                "demo": bool(cfg.get("demo")), "now": time.time()}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "Senses/" + __version__
    hub: Hub = None

    def log_message(self, *args):
        pass

    # ---- plumbing ---------------------------------------------------------------------------
    def _send(self, status, body: bytes, ctype, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _json(self, obj, status=200, headers=None):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", headers)

    def _err(self, status, message):
        self._json({"ok": False, "error": str(message)}, status)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        raw = self.rfile.read(n)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            raise ValueError("Invalid JSON body")
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object")
        return data

    def _parts(self):
        u = urllib.parse.urlsplit(self.path)
        parts = [p for p in u.path.split("/") if p]
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        return parts, q

    def _file(self, name, ctype=None):
        if name != "index.html" and not re.match(r"^[a-z0-9_-]+\.(css|js|svg|png|jpg|woff2)$", name):
            return self._err(404, "Not found.")
        path = WEB / name
        if not path.exists():
            return self._err(404, "Not found.")
        if ctype is None:
            ctype = {"css": "text/css; charset=utf-8", "js": "application/javascript; charset=utf-8",
                     "svg": "image/svg+xml"}.get(name.rsplit(".", 1)[-1], "application/octet-stream")
        self._send(200, path.read_bytes(), ctype)

    # ---- GET --------------------------------------------------------------------------------
    def do_GET(self):
        parts, q = self._parts()
        hub = self.hub
        try:
            if not parts:
                return self._file("index.html", "text/html; charset=utf-8")
            if len(parts) == 2 and parts[0] == "static":
                return self._file(parts[1])
            if parts == ["api", "state"]:
                return self._json(hub.state())
            if parts == ["api", "pulse"]:
                return self._json(hub.pulse(), 200, {"Access-Control-Allow-Origin": "*"})
            if parts == ["api", "events"]:
                return self._sse()
            if len(parts) == 3 and parts[:2] == ["api", "jobs"]:
                detail = hub.engine.job_detail(parts[2])
                return self._json(detail) if detail else self._err(404, "No such job.")
            if len(parts) == 5 and parts[:2] == ["api", "jobs"] and parts[3] == "raw":
                raw = hub.engine.raw_response(parts[2], int(parts[4]))
                if raw is None:
                    return self._err(404, "No raw response saved.")
                return self._send(200, raw.encode("utf-8"), "application/json; charset=utf-8")
            if parts == ["api", "media", "meta"]:
                return self._media_meta(q.get("path") or "")
            if len(parts) == 3 and parts[:2] == ["api", "thumb"]:
                return self._thumb(parts[2])
            return self._err(404, "Not found.")
        except Exception as exc:
            traceback.print_exc()
            return self._err(500, f"{type(exc).__name__}: {exc}")

    def _media_meta(self, raw_path):
        path = raw_path.strip().strip('"')
        if not path:
            return self._err(400, "A media path is required.")
        try:
            rec = media.media_record(path)
        except ValueError as exc:
            return self._err(400, str(exc))
        hub = self.hub
        try:
            poster = media.poster(hub.store, rec)
            wave = media.waveform(hub.store, rec)
        except Exception:
            poster = wave = None
        rec["poster_url"] = f"/api/thumb/{Path(poster).name}" if poster else None
        rec["wave_url"] = f"/api/thumb/{Path(wave).name}" if wave else None
        rec["suggested_intent"] = "watch" if rec["kind"] == "video" else ("listen" if rec["kind"] == "audio" else "ask")
        return self._json(rec)

    def _thumb(self, name):
        if not THUMB_RE.match(name):
            return self._err(404, "Not found.")
        path = self.hub.store.dir / "thumbs" / name
        if not path.exists():
            return self._err(404, "Not found.")
        ctype = "image/png" if name.endswith(".png") else "image/jpeg"
        self._send(200, path.read_bytes(), ctype, {"Cache-Control": "private, max-age=3600"})

    def _sse(self):
        hub = self.hub
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        last = hub.version
        try:
            self.wfile.write(f"retry: 1500\ndata: {json.dumps({'v': last})}\n\n".encode("utf-8"))
            self.wfile.flush()
            t0 = time.time()
            while time.time() - t0 < 3600:
                v = hub.wait_version(last, 15.0)
                if v != last:
                    last = v
                    self.wfile.write(f"data: {json.dumps({'v': v})}\n\n".encode("utf-8"))
                else:
                    self.wfile.write(b": hb\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass

    # ---- POST / PUT / DELETE ------------------------------------------------------------------
    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        parts, _q = self._parts()
        hub = self.hub
        try:
            data = self._body()
        except ValueError as exc:
            return self._err(400, str(exc))
        try:
            if parts == ["api", "config"]:
                return self._post_config(data)
            if parts == ["api", "plan"]:
                return self._post_plan(data)
            if parts == ["api", "jobs"]:
                if hub.store.config().get("demo"):
                    raise ValueError("This is the demo state, start the real panel with `senses up` to send jobs.")
                return self._json({"ok": True, "job": hub.engine.submit(data)})
            if len(parts) == 4 and parts[:2] == ["api", "jobs"] and parts[3] == "retry":
                return self._json({"ok": True, "job": hub.engine.retry(parts[2])})
            if len(parts) == 4 and parts[:2] == ["api", "jobs"] and parts[3] == "cancel":
                return self._json({"ok": True, "job": hub.engine.cancel(parts[2])})
            return self._err(404, "Not found.")
        except ValueError as exc:
            return self._err(400, str(exc))
        except Exception as exc:
            traceback.print_exc()
            return self._err(500, f"{type(exc).__name__}: {exc}")

    def _post_config(self, data):
        hub = self.hub
        patch = {}
        if "api_key" in data:
            patch["api_key"] = str(data.get("api_key") or "").strip()
        if "base_url" in data and isinstance(data.get("base_url"), str) and data["base_url"].strip():
            patch["base_url"] = data["base_url"].strip().rstrip("/")
        if "count_polls" in data:
            patch["count_polls"] = bool(data["count_polls"])
        for key in ("default_tier", "default_mode", "default_resolution"):
            if key in data and isinstance(data[key], str):
                patch[key] = data[key]
        for key in ("foreground_timeout_s", "background_threshold_tokens", "file_ttl_hours"):
            if key in data:
                try:
                    patch[key] = max(1, int(float(data[key])))
                except (TypeError, ValueError):
                    pass
        for key in ("poll_schedule_s", "deep_poll_schedule_s", "retry_delays_s"):
            if key in data and isinstance(data[key], list):
                try:
                    patch[key] = [max(0.01, float(x)) for x in data[key]][:12]
                except (TypeError, ValueError):
                    pass
        for key in ("max_first_wait_s", "min_cooldown_s", "first_poll_fraction"):
            if key in data:
                try:
                    patch[key] = max(0.01, float(data[key]))
                except (TypeError, ValueError):
                    pass
        if isinstance(data.get("limits"), dict):
            limits = {}
            for mid, vals in data["limits"].items():
                if not models.is_model(mid) or not isinstance(vals, dict):
                    continue
                clean = {}
                for k in ("rpm", "tpm", "rpd"):
                    if k in vals and vals[k] not in (None, ""):
                        try:
                            clean[k] = int(vals[k])
                        except (TypeError, ValueError):
                            pass
                if clean:
                    limits[mid] = clean
            if limits:
                patch["limits"] = limits
        hub.store.patch_config(patch)
        if patch.get("api_key"):
            hub.engine.api_state = {"ok": True, "message": ""}
        hub.bump()
        return self._json({"ok": True, "config": hub.public_config()})

    def _post_plan(self, data):
        hub = self.hub
        rec = media.media_record(str(data.get("media_path") or "").strip().strip('"'))
        intent = (data.get("intent") or "").strip() or (
            "watch" if rec["kind"] == "video" else "listen" if rec["kind"] == "audio" else "ask")
        question = (data.get("question") or "").strip()
        if intent not in prompts.INTENTS or rec["kind"] not in prompts.INTENTS[intent]["kinds"]:
            raise ValueError("That intent does not apply to this kind of media.")
        cfg = hub.store.config()
        options = {"model": data.get("model") or "auto", "tier": data.get("tier") or cfg.get("default_tier") or "deep",
                   "mode": data.get("mode") or cfg.get("default_mode") or "auto",
                   "resolution": data.get("resolution") or cfg.get("default_resolution") or "low"}
        ev = planner.evaluate(rec, intent, question, options, cfg, hub.engine.ledger, time.time(),
                              blocked=hub.engine._cooldown)
        return self._json({"ok": True, "summary": planner.summary(ev)})

    def do_DELETE(self):
        parts, _q = self._parts()
        if len(parts) == 3 and parts[:2] == ["api", "jobs"]:
            try:
                ok = self.hub.engine.delete(parts[2])
            except ValueError as exc:
                return self._err(409, str(exc))
            return self._json({"ok": True}) if ok else self._err(404, "No such job.")
        return self._err(404, "Not found.")

    def do_PUT(self):
        parts, q = self._parts()
        if parts != ["api", "upload"]:
            return self._err(404, "Not found.")
        hub = self.hub
        name = os.path.basename((q.get("name") or "upload.bin").replace("\\", "/")) or "upload.bin"
        name = re.sub(r"[^A-Za-z0-9._ -]", "_", name)[:120] or "upload.bin"
        inbox = hub.store.dir / "inbox"
        dest = inbox / name
        stem, ext = os.path.splitext(name)
        i = 1
        while dest.exists():
            dest = inbox / f"{stem}-{i}{ext}"
            i += 1
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return self._err(400, "Empty upload.")
        remaining = n
        try:
            with open(dest, "wb") as fh:
                while remaining > 0:
                    chunk = self.rfile.read(min(1 << 20, remaining))
                    if not chunk:
                        break
                    fh.write(chunk)
                    remaining -= len(chunk)
        except Exception as exc:
            return self._err(500, f"Upload failed: {exc}")
        if remaining > 0:
            try:
                dest.unlink()
            except OSError:
                pass
            return self._err(400, "Upload was cut short.")
        return self._json({"ok": True, "path": str(dest), "name": dest.name, "size": dest.stat().st_size})


def build(state_dir, port=8765, host="127.0.0.1"):
    hub = Hub(state_dir)
    if not hub.store.config().get("demo"):
        hub.engine.start()          # the demo state is a snapshot: nothing is sent anywhere
    handler = type("BoundHandler", (Handler,), {"hub": hub})
    httpd = ThreadingHTTPServer((host, int(port)), handler)
    httpd.daemon_threads = True
    return httpd, hub


def main(argv=None):
    ap = argparse.ArgumentParser(description="Senses panel server")
    home = Path(os.environ.get("FREEHAND_HOME") or (Path.home() / ".freehand"))
    ap.add_argument("--state", default=str(Path(os.environ.get("SENSES_STATE") or (home / "senses"))))
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args(argv)
    cfg = store_mod.Store(args.state).config()
    port = args.port if args.port is not None else int(cfg.get("port") or 8765)
    httpd, hub = build(args.state, port, args.host)
    url = f"http://{args.host}:{httpd.server_address[1]}/"
    pidfile = Path(args.state) / "server.pid"
    try:
        pidfile.write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        pass
    print(f"Senses panel: {url}", flush=True)
    try:
        httpd.serve_forever(poll_interval=0.4)
    except KeyboardInterrupt:
        pass
    finally:
        hub.engine.stop()
        httpd.server_close()
        try:
            pidfile.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    main()
