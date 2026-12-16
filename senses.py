"""senses, talk to the Senses perception service from the terminal.

  senses status                         quota deck and service state
  senses run <file> --intent watch      submit a perception and wait for the report
  senses watch|listen|transcribe <file>
  senses ask <file> "question"
  senses plan <file>                    dry-run: tokens, chunks, model, wait, ETA
  senses key set <GEMINI_API_KEY>       store the key on this machine
  senses serve | up | down              the local panel service
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import ingest, models, store as store_mod  # noqa: E402

TERMINAL = ("done", "partial", "failed", "cancelled")


def state_dir() -> Path:
    home = Path(os.environ.get("FREEHAND_HOME") or (Path.home() / ".freehand"))
    return Path(os.environ.get("SENSES_STATE") or (home / "senses"))


def config() -> dict:
    return store_mod.Store(state_dir()).config()


def port_of(override=None) -> int:
    return int(override or os.environ.get("SENSES_PORT") or config().get("port") or 8765)


def api(method: str, path: str, body=None, timeout: float = 30, port=None):
    url = f"http://127.0.0.1:{port_of(port)}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8"))
            raise RuntimeError(payload.get("error") or f"HTTP {exc.code}") from None
        except json.JSONDecodeError:
            raise RuntimeError(f"HTTP {exc.code}") from None
    except urllib.error.URLError as exc:
        raise ConnectionError(str(exc)) from None


def is_alive(port=None) -> bool:
    try:
        return bool(api("GET", "/api/pulse", timeout=1.5, port=port).get("ok"))
    except Exception:
        return False


def start_server(port=None) -> bool:
    """Start the panel service detached; True once it answers."""
    if is_alive(port):
        return True
    p = port_of(port)
    d = state_dir()
    d.mkdir(parents=True, exist_ok=True)
    log = open(d / "server.log", "ab")
    kwargs = {"stdout": log, "stderr": log, "stdin": subprocess.DEVNULL}
    if os.name == "nt":
        # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP: hidden even when the parent has no console (wscript at logon)
        kwargs["creationflags"] = 0x08000000 | 0x00000200
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen([sys.executable, str(ROOT / "server.py"), "--state", str(d), "--port", str(p)], **kwargs)
    for _ in range(40):
        time.sleep(0.25)
        if is_alive(port):
            return True
    return False


def ensure(port=None) -> bool:
    if is_alive(port):
        return True
    ok = start_server(port)
    if not ok:
        print("Could not start the Senses server, see state/server.log", file=sys.stderr)
    return ok


def human_tokens(n) -> str:
    n = float(n or 0)
    if n >= 1_000_000:
        return f"{n / 1e6:.2f}M"
    if n >= 1000:
        return f"{n / 1000:.1f}k"
    return str(int(n))


def cmd_key(args):
    store = store_mod.Store(state_dir())
    if args.action == "set":
        key = (args.value or "").strip()
        if not key:
            print("Give the key: senses key set <GEMINI_API_KEY>", file=sys.stderr)
            return 2
        store.patch_config({"api_key": key})
        print(f"Key saved (…{key[-4:]}) in {store.config_path}")
        if is_alive():
            api("POST", "/api/config", {"api_key": key})
        return 0
    if args.action == "clear":
        store.patch_config({"api_key": ""})
        print("Key cleared.")
        return 0
    key = store.config().get("api_key") or ""
    print(f"key: {'….'.join([key[:3], key[-4:]]) if len(key) > 8 else ('set' if key else 'not set')}")
    return 0


def fmt_dur(s) -> str:
    s = max(0, int(float(s or 0)))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}h {m:02d}m" if h else (f"{m}m {sec:02d}s" if m else f"{sec}s")


def fmt_ts(t) -> str:
    t = max(0, int(float(t or 0)))
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def print_plan(s: dict) -> None:
    if not s.get("feasible"):
        reset = s.get("retry_at")
        tail = f", resets in {fmt_dur(reset - time.time())}" if reset else ""
        print(f"not feasible now ({s.get('reason')}){tail}")
        for c in s.get("candidates", []):
            print(f"   {c['short']}: {c.get('reason')}")
        return
    print(f"{s['model_name']} · {s['mode']} · {s['send_kind']} · {s['chunk_count']} request(s) · "
          f"≈{human_tokens(s['total_est'])} tokens · starts in {fmt_dur(s['starts_in_s'])} · ETA {fmt_dur(s['eta_s'])}")
    for c in s.get("chunks", []):
        print(f"   excerpt {c['index'] + 1}: {fmt_ts(c['start'])}–{fmt_ts(c['end'])} (~{human_tokens(c['tokens_est'])} tokens)")


def plan_payload(args) -> dict:
    source = str(getattr(args, "file", "") or "").strip().strip('"')
    media_path = ingest.fetch_url(source) if ingest.is_url(source) else str(Path(source).expanduser().resolve())
    return {"media_path": media_path,
            "intent": getattr(args, "intent", None) or None,
            "question": getattr(args, "question", None) or "",
            "model": getattr(args, "model", None) or "auto",
            "tier": getattr(args, "tier", None), "mode": getattr(args, "mode", None),
            "resolution": getattr(args, "resolution", None)}


def cmd_status(args):
    if not ensure():
        return 2
    s = api("GET", "/api/state")
    if args.json:
        slim = {k: s[k] for k in ("config", "models", "totals", "jobs", "api")}
        print(json.dumps(slim, ensure_ascii=False, indent=1))
        return 0
    cfg, t = s["config"], s["totals"]
    print("Senses · " + (f"connected ({cfg['key_hint']})" if cfg["has_key"] else "NO API KEY, run: senses key set <KEY>"))
    if s.get("api", {}).get("message"):
        print("  ! " + s["api"]["message"])
    print(f"today: {t['requests_today']} requests · {human_tokens(t['tokens_today'])} tokens · "
          f"{int(t['media_s_today'])}s media · resets in {fmt_dur(t['resets_in_s'])}")
    print()
    print(f"{'model':13} {'tier':6} {'RPD':>9} {'TPM':>17} {'RPM':>8}  next slot")
    for m in s["models"]:
        u, lim = m["used"], m["limits"]
        slot = ("now" if m.get("next_slot_s") == 0 else
                (f"{m['next_slot_s']:.0f}s" if m.get("next_slot_s") is not None else str(m.get("blocked_reason") or ", ")))
        print(f"{m['short']:13} {m['tier']:6} {u['rpd']:>4}/{lim['rpd']:<4} "
              f"{human_tokens(u['tpm']):>8}/{human_tokens(lim['tpm']):<8} {u['rpm']:>3}/{lim['rpm']:<4}  {slot}")
    jobs = s["jobs"][:10]
    if jobs:
        print("\njobs:")
        for j in jobs:
            print(f"  {j['id']}  {j['status']:9} {j['intent']:10} {j['name'][:40]:40} {j.get('model', '')}  {j.get('detail', '')}")
    print(f"\npanel: http://127.0.0.1:{port_of()}/")
    return 0


def cmd_plan(args):
    if not ensure():
        return 2
    res = api("POST", "/api/plan", plan_payload(args))
    if args.json:
        print(json.dumps(res["summary"], ensure_ascii=False, indent=1))
    else:
        print_plan(res["summary"])
    return 0


def cmd_run(args):
    if not ensure():
        return 2
    job = api("POST", "/api/jobs", plan_payload(args))["job"]
    jid = job["id"]
    if getattr(args, "no_wait", False):
        print(json.dumps({"id": jid, "status": job["status"], "detail": job.get("detail")}) if args.json else jid)
        return 0
    deadline = time.time() + float(getattr(args, "timeout", 1800) or 1800)
    last = None
    while True:
        d = api("GET", f"/api/jobs/{jid}")
        st = d["status"]
        if st != last and not args.json:
            print(f"[{jid}] {st} · {d.get('detail') or ''}", file=sys.stderr)
            last = st
        if st in TERMINAL:
            break
        if time.time() > deadline:
            print(f"[{jid}] still {st}, check later with: senses job {jid}", file=sys.stderr)
            return 3
        time.sleep(1.5)
    out = {"id": jid, "status": st, "intent": d["intent"], "model": d.get("model") or "", "file": d["name"],
           "elapsed_s": d.get("elapsed_s"), "usage": d.get("usage"), "error": d.get("error") or "",
           "result": "\n\n".join(u.get("text") or "" for u in d.get("units", []) if u.get("status") == "done"),
           "units": [{"index": u["index"], "status": u["status"], "model": u.get("model"),
                      "tokens_in": u.get("tokens_in"), "tokens_out": u.get("tokens_out"), "text": u.get("text")}
                     for u in d.get("units", [])]}
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        if out["result"]:
            print(out["result"])
        if out["error"]:
            print("error: " + out["error"], file=sys.stderr)
    if getattr(args, "out", None):
        Path(args.out).write_text(out["result"], encoding="utf-8")
    return 0 if st in ("done", "partial") else 1


def cmd_jobs(args):
    if not ensure():
        return 2
    jobs = api("GET", "/api/state")["jobs"]
    if args.json:
        print(json.dumps(jobs, ensure_ascii=False, indent=1))
        return 0
    for j in jobs[: args.limit]:
        print(f"{j['id']}  {j['status']:9} {j['intent']:10} {j['name'][:44]:44} {j.get('model', ''):20} {j.get('detail', '')}")
    if not jobs:
        print("no perceptions yet")
    return 0


def cmd_job(args):
    if not ensure():
        return 2
    d = api("GET", f"/api/jobs/{args.id}")
    if args.json:
        print(json.dumps(d, ensure_ascii=False, indent=1))
        return 0
    print(f"{d['id']} · {d['status']} · {d['intent']} · {d['name']} · model {d.get('model')} · {d.get('detail')}")
    if d.get("error"):
        print("error:", d["error"])
    for u in d.get("units", []):
        print(f"\n--- excerpt {u['index'] + 1}/{len(d['units'])} · {u['status']} · {u.get('model') or ''} · "
              f"in {u.get('tokens_in')} out {u.get('tokens_out')} · {u.get('execution') or ''} ---")
        if u.get("error"):
            print("error:", u["error"])
        if u.get("text"):
            print(u["text"])
    return 0


def cmd_retry(args):
    if not ensure():
        return 2
    print(json.dumps(api("POST", f"/api/jobs/{args.id}/retry", {})["job"].get("status")))
    return 0


def cmd_cancel(args):
    if not ensure():
        return 2
    print(json.dumps(api("POST", f"/api/jobs/{args.id}/cancel", {})["job"].get("status")))
    return 0


def cmd_delete(args):
    if not ensure():
        return 2
    api("DELETE", f"/api/jobs/{args.id}")
    print("deleted")
    return 0


def cmd_serve(args):
    return subprocess.call([sys.executable, str(ROOT / "server.py"), "--state", str(state_dir()),
                            "--port", str(port_of(args.port))])


def cmd_up(args):
    ok = ensure(args.port)
    url = f"http://127.0.0.1:{port_of(args.port)}/"
    print(url if ok else "failed to start, see state/server.log")
    if ok and args.open:
        import webbrowser
        webbrowser.open(url)
    return 0 if ok else 1


def cmd_down(args):
    pidfile = state_dir() / "server.pid"
    try:
        pid = int(pidfile.read_text().strip())
    except Exception:
        print("no pid file, the server is probably not running")
        return 1
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
        else:
            os.kill(pid, 15)
    except Exception as exc:
        print(f"could not stop pid {pid}: {exc}")
        return 1
    print(f"stopped {pid}")
    return 0


def cmd_demo(args):
    """Seed a believable state-demo/ and serve it on 8766, a read-only preview of the panel."""
    import demo as demo_mod
    demo_mod.seed()
    port = int(args.port or 8766)
    print(f"demo state seeded; panel: http://127.0.0.1:{port}/", flush=True)
    return subprocess.call([sys.executable, str(ROOT / "server.py"), "--state", str(demo_mod.STATE),
                            "--port", str(port)])


def cmd_models(args):
    for m in models.MODELS:
        f = m["free"]
        print(f"{m['name']:24} {m['id']:22} {m['tier']:6} free {f['rpm']} rpm / {f['tpm']:,} tpm / {f['rpd']} rpd"
              f"  ctx {m['context']:,}  {'agentic' if m['agentic'] else ''}")
    return 0


def add_common(p, intent=None):
    p.add_argument("file")
    p.add_argument("--intent", default=intent, choices=["watch", "listen", "ask", "transcribe"])
    p.add_argument("--question", "-q", default="")
    p.add_argument("--model", default="auto")
    p.add_argument("--tier", default=None, choices=["deep", "scan"])
    p.add_argument("--mode", default=None, choices=["auto", "static", "agentic"])
    p.add_argument("--resolution", default=None, choices=["low", "high"])
    p.add_argument("--json", action="store_true")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="senses", description="Senses, see and hear media through Gemini's free tier.")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("status"); p.add_argument("--json", action="store_true"); p.set_defaults(func=cmd_status)
    p = sub.add_parser("models"); p.set_defaults(func=cmd_models)

    p = sub.add_parser("key"); p.add_argument("action", choices=["set", "show", "clear"])
    p.add_argument("value", nargs="?"); p.set_defaults(func=cmd_key)

    p = sub.add_parser("plan"); add_common(p); p.set_defaults(func=cmd_plan)
    p = sub.add_parser("run")
    add_common(p); p.add_argument("--no-wait", action="store_true"); p.add_argument("--timeout", default=1800)
    p.add_argument("--out", default=None); p.set_defaults(func=cmd_run)

    p = sub.add_parser("watch"); add_common(p, "watch"); p.add_argument("focus", nargs="?")
    p.add_argument("--timeout", default=1800); p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_run, no_wait=False)

    p = sub.add_parser("listen"); add_common(p, "listen"); p.add_argument("focus", nargs="?")
    p.add_argument("--timeout", default=1800); p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_run, no_wait=False)

    p = sub.add_parser("transcribe"); add_common(p, "transcribe")
    p.add_argument("--timeout", default=1800); p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_run, no_wait=False, question="")

    p = sub.add_parser("ask"); p.add_argument("file"); p.add_argument("question")
    p.add_argument("--model", default="auto"); p.add_argument("--tier", default=None, choices=["deep", "scan"])
    p.add_argument("--mode", default=None, choices=["auto", "static", "agentic"])
    p.add_argument("--resolution", default=None, choices=["low", "high"])
    p.add_argument("--json", action="store_true"); p.add_argument("--timeout", default=1800)
    p.add_argument("--out", default=None); p.add_argument("--intent", default="ask", choices=["ask"])
    p.set_defaults(func=cmd_run, no_wait=False)

    p = sub.add_parser("jobs"); p.add_argument("--json", action="store_true"); p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_jobs)
    p = sub.add_parser("job"); p.add_argument("id"); p.add_argument("--json", action="store_true"); p.set_defaults(func=cmd_job)
    p = sub.add_parser("retry"); p.add_argument("id"); p.set_defaults(func=cmd_retry)
    p = sub.add_parser("cancel"); p.add_argument("id"); p.set_defaults(func=cmd_cancel)
    p = sub.add_parser("delete"); p.add_argument("id"); p.set_defaults(func=cmd_delete)

    p = sub.add_parser("serve"); p.add_argument("--port", type=int, default=None); p.set_defaults(func=cmd_serve)
    p = sub.add_parser("up"); p.add_argument("--port", type=int, default=None); p.add_argument("--open", action="store_true")
    p.set_defaults(func=cmd_up)
    p = sub.add_parser("down"); p.set_defaults(func=cmd_down)
    p = sub.add_parser("demo"); p.add_argument("--port", type=int, default=8766); p.set_defaults(func=cmd_demo)

    args = ap.parse_args(argv)
    if not getattr(args, "func", None):
        ap.print_help()
        return 0
    # `watch <file> "focus"` / `listen <file> "focus"`: the positional focus is the question
    focus = getattr(args, "focus", None)
    if focus:
        args.question = focus
    return args.func(args) or 0


if __name__ == "__main__":
    sys.exit(main())
