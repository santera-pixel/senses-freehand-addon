"""Seed state-demo/ with believable jobs, usage and results so the panel can be previewed without a key."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from core import media  # noqa: E402

STATE = ROOT / "state-demo"
NOW = time.time()


def _gradient(name: str, c0: str, c1: str, out: Path):
    ff, _ = media.tools()
    if not ff:
        return
    ff = str(ff)
    cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
           "-i", f"gradients=s=640x360:c0={c0}:c1={c1}:x0=0:y0=0:x1=640:y1=360:nb_colors=2",
           "-frames:v", "1", "-q:v", "3", str(out)]
    subprocess.run(cmd, capture_output=True)


def _wave(out: Path):
    ff, _ = media.tools()
    if not ff:
        return
    ff = str(ff)
    wav = out.with_suffix(".tmp.wav")
    subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                    "-i", "aevalsrc='0.45*sin(2*PI*(180+40*sin(2*PI*0.21*t))*t)*exp(-0.8*mod(t,0.5))*(0.6+0.4*sin(2*PI*0.07*t))':s=16000:d=24",
                    str(wav)], capture_output=True)
    subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-i", str(wav), "-filter_complex",
                    "aformat=channel_layouts=mono,showwavespic=s=640x88:colors=0xc9f158", "-frames:v", "1", str(out)],
                   capture_output=True)
    wav.unlink(missing_ok=True)


TEXT_WATCH = """## Synopsis
A 40-minute recorded lecture on attention in transformer models, given to a small seminar room. The speaker starts from the limits of fixed-length context vectors, derives scaled dot-product attention on the whiteboard, extends it to multi-head attention, then finishes with a live walkthrough of a minimal PyTorch implementation.

## Timeline
- `[00:00]` Title slide: "Attention Is Still All You Need, Lecture 04", the speaker's name and the course code. He introduces the session and the three questions the lecture will answer.
- `[01:10]` Whiteboard: an encoder-decoder diagram with a single context vector. He argues that compressing a 30-word sentence into one vector loses word order.
- `[04:25]` On-screen slide: "Query · Key · Value" with the formula softmax(QKᵀ/√dₖ)V. He reads it aloud and explains why the dot product measures relevance.
- `[09:40]` Worked example: three words, hand-computed attention weights (0.62, 0.25, 0.13) written in a table on the slide.
- `[15:05]` Multi-head attention: eight coloured arrows from one token to its neighbours. He notes that each head learns a different relation, syntax, coreference, position.
- `[21:30]` Question from the audience about cost; he writes the O(n²) complexity on the board and compares a 512-token sentence to a 4k-token one.
- `[27:15]` Live code: a 30-line PyTorch implementation (`class SelfAttention`), typed on screen and run against a random tensor of shape 2×5×4.
- `[33:50]` Output matrix printed in the terminal, shapes annotated in red on screen. He explains masking briefly and shows the triangular mask.
- `[38:20]` Summary slide: "attention = learned, content-based lookup". Reading list and office hours.

## Key moments
- `[04:25]` The core formula appears and is derived from the intuition of a soft dictionary lookup.
- `[09:40]` Hand-worked attention weights make the softmax step concrete.
- `[27:15]` The minimal implementation ties the maths to code.

## Details
- People / speakers: one lecturer (male, glasses, dark jumper, named on the title slide); an audience member asks one question at `[21:30]`.
- On-screen text: title slide, the formula, the weight table, the code listing, the closing summary slide.
- Audio: clear speech; a faint projector fan; a door closes at `[12:05]`; no music.

## Uncertain
- The course code on the title slide is too small to read reliably.
- Two words in the audience question at `[21:30]` are unclear."""

TEXT_LISTEN = """## In one line
A laid-back instrumental neo-soul groove in a minor key, warm electric piano chords, a round bass line, and a swung drum pattern with a late-night, unhurried feel.

## What is heard
- Instruments: electric piano / Rhodes chords from `[00:00]`; bass enters at `[00:04]`; kick and rimshot around `[00:08]`; a wah-wah guitar line from `[01:12]`; a muted trumpet answer phrase at `[02:05]`–`[02:38]`.
- Genre / style: neo-soul / lo-fi jazz-funk. Tempo feels about 78–84 BPM with a relaxed swing. Mood: mellow, slightly wistful, calm.
- Structure: intro `[00:00]`–`[00:14]`; A section `[00:14]`–`[01:10]`; B section with guitar `[01:10]`–`[02:04]`; trumpet break `[02:04]`–`[02:40]`; return to the A section and a fade `[02:40]`–`[03:42]`.
- Voices: none, instrumental.
- Texture and tone: dark and round; the Rhodes is warm and slightly chorused, the drums sit back with a soft, dusty edge.
- Other sounds: a faint vinyl crackle under the whole piece; a short tape-stop artefact at `[03:39]`.

## Timeline
- `[00:00]` Rhodes chord swell.
- `[00:08]` Drums enter, bass locks in.
- `[01:12]` Guitar line enters on the left.
- `[02:05]` Trumpet phrase, sparse and breathy.
- `[02:40]` Return to the main chords.
- `[03:39]` Tape-stop ending.

## Uncertain
- Whether the guitar is a real wah pedal or a filtered synth, could be either.
- Under the mono 16 kbps audio it is not possible to judge stereo width or the precise reverb tail."""

TEXT_TRANSCRIBE = """[00:00] Speaker 1: So the first thing I want to understand is when the migration actually started, because the dashboard says one thing and the ticket says another.
[00:11] Speaker 2: Right, the migration ran on the weekend of the twelfth. The ticket was opened on the tenth, but that was just the planning ticket.
[00:24] Speaker 1: Okay, and did anyone tell the support team before it went live?
[00:31] Speaker 2: We posted in the channel on Friday. Nobody acknowledged it, which is, I think, where this whole thread comes from.
[00:44] Speaker 1: And the dashboard, which timezone is it showing?
[00:49] Speaker 2: UTC. So the twelfth, 02:00 UTC, is Friday evening for the support team.
[01:03] Speaker 1: That explains the gap. Let's write that down.
[12:20] Speaker 2: The rollback took about eleven minutes, most of it waiting on the cache to drain.
[21:05] Speaker 1: Did we lose any writes during that window?
[21:10] Speaker 2: Two, both retried successfully by the client. I have the request IDs.
[27:30] Speaker 1: Good. Let's put the timeline in the postmortem and close it out.
[27:41] Speaker 2: I'll add the channel link today."""


def _chunks(n, duration, rate, overhead=460):
    out, step = [], duration / n
    for i in range(n):
        st = round(i * step, 3)
        en = duration if i == n - 1 else round((i + 1) * step, 3)
        out.append({"index": i, "start": st, "end": en, "duration": round(en - st, 3),
                    "tokens_est": int(round((en - st) * rate + overhead))})
    return out


def _plan(model_id, mode, resolution, send_kind, chunks, starts_in=0.0, eta=60.0):
    from core import models
    md = models.model(model_id)
    return {"feasible": True, "model": model_id, "model_name": md["name"], "short": md["short"], "hue": md["hue"],
            "mode": mode, "resolution": resolution, "send_kind": send_kind, "rate": 100.0, "chunks": chunks,
            "chunk_count": len(chunks), "total_est": sum(c["tokens_est"] for c in chunks), "prompt_tokens": 320,
            "max_out": 8192, "starts_in_s": starts_in, "eta_s": eta, "reason": "now" if starts_in == 0 else "tpm",
            "pool": [{"model": model_id, "short": md["short"], "starts_in_s": starts_in}]}


def _media(name, kind, duration, size, hash16):
    return {"path": f"C:/Media/{name}", "name": name, "ext": Path(name).suffix.lower(), "kind": kind,
            "mime": "video/mp4" if kind == "video" else "audio/mp3", "size": size, "duration": duration,
            "width": 1920 if kind == "video" else 0, "height": 1080 if kind == "video" else 0, "fps": 30.0,
            "has_audio": True, "hash": hash16 + "a0b3c5d6e7f80912"}


def _request(model_id, intent, send_kind, mime, question="", chunk=None, mode="static", resolution="low"):
    from core import prompts as pr
    spec = pr.build(intent, question, chunk, send_kind)
    item = {"type": send_kind, "uri": "https://generativelanguage.googleapis.com/v1beta/files/demo" + intent,
            "mime_type": mime}
    if send_kind == "video":
        if mode == "agentic":
            item["processing"] = "agentic"
        if resolution == "high":
            item["resolution"] = "high"
    items = [item] + ([{"type": "text", "text": spec["text"]}] if spec["text"] else [])
    return {"model": model_id, "system_instruction": spec["system"], "input": items,
            "generation_config": {"max_output_tokens": spec["max_out"]}}


def _unit(c, status, model, **kw):
    u = {"index": c["index"], "start": c["start"], "end": c["end"], "duration": c["duration"],
         "tokens_est": c["tokens_est"], "status": status, "model": model, "attempts": 0, "error": "",
         "execution": "background" if c["tokens_est"] > 90000 else "foreground",
         "poll_count": 3 if c["tokens_est"] > 90000 else 0, "started": None, "finished": None,
         "interaction_id": None, "tokens_in": None, "tokens_out": None, "thought": 0, "tool": 0}
    u.update(kw)
    return u


def seed():
    import shutil
    if STATE.exists():
        shutil.rmtree(STATE)
    for sub in ("results", "thumbs", "work", "inbox"):
        (STATE / sub).mkdir(parents=True, exist_ok=True)
    (STATE / "config.json").write_text(json.dumps({
        "api_key": "AIzaSyDEMO00000000000000000000000004f2a", "demo": True, "port": 8766,
        "count_polls": True}, indent=1), encoding="utf-8")
    _gradient("a", "0x16283c", "0x39a0c8", STATE / "thumbs" / "7c1a9be4f0d24e11.jpg")
    _gradient("b", "0x2a1f3d", "0xc39bff", STATE / "thumbs" / "c5e2a81f4d7b9036.jpg")
    _gradient("c", "0x3a2410", "0xe9a23b", STATE / "thumbs" / "e4a7c3b9d2f10658.jpg")
    _wave(STATE / "thumbs" / "2f9d4c7a1b8e6305.wave.png")
    _wave(STATE / "thumbs" / "9b3e7d2c5f1a8c4d.wave.png")

    jobs, ledger = {}, []

    def send(rid, ts, model, est, job, chunk=0, kind="request"):
        ledger.append({"e": "send", "rid": rid, "ts": ts, "model": model, "kind": kind, "est": est,
                       "job": job, "chunk": chunk})

    def end(rid, ts, tokens_in=0, tokens_out=0, ok=True, status=200):
        ledger.append({"e": "end", "rid": rid, "ts": ts, "ok": ok, "tokens_in": tokens_in,
                       "tokens_out": tokens_out, "thought": 0, "tool": 0, "status": status, "error": ""})

    def write_result(jid, idx, text, raw):
        (STATE / "results" / f"{jid}-{idx}.md").write_text(text, encoding="utf-8")
        (STATE / "results" / f"{jid}-{idx}.json").write_text(json.dumps(raw, ensure_ascii=False, indent=1),
                                                             encoding="utf-8")

    # 1, a 40-minute lecture watched by Hydrogen (single static request, background + polls)
    m1 = _media("lecture-04_attention.mp4", "video", 2400.0, 412_000_000, "7c1a9be4f0d24e11")
    c1 = _chunks(1, 2400.0, 98.0)
    t0 = NOW - 1500
    jobs["j_demo0001"] = {
        "id": "j_demo0001", "created": t0, "updated": t0 + 118, "intent": "watch", "question": "",
        "media": m1, "options": {"model": "auto", "tier": "deep", "mode": "static", "resolution": "low"},
        "plan": _plan("gemini-4-hydrogen", "static", "low", "video", c1, 0.0, 104.0),
        "units": [_unit(c1[0], "done", "gemini-4-hydrogen", started=t0 + 22, finished=t0 + 118,
                        interaction_id="v1_demo_0001", tokens_in=235_940, tokens_out=2_310,
                        request=_request("gemini-4-hydrogen", "watch", "video", "video/mp4"),
                        usage={"tokens_in": 235_940, "tokens_out": 2_310, "thought": 0, "tool": 0, "total": 238_250},
                        duration_s=96.0)],
        "status": "done", "detail": "done", "wait_until": None, "error": "",
        "usage": {"tokens_in": 235_940, "tokens_out": 2_310, "thought": 0, "tool": 0, "total": 238_250},
        "model": "gemini-4-hydrogen", "priority": 5, "finished": t0 + 118}
    write_result("j_demo0001", 0, TEXT_WATCH, {
        "id": "v1_demo_0001", "status": "completed", "model": "gemini-4-hydrogen",
        "usage": {"total_input_tokens": 235_940, "total_output_tokens": 2310, "total_tokens": 238250},
        "steps": [{"type": "thought", "signature": "(demo)"},
                  {"type": "model_output", "content": [{"type": "text", "text": TEXT_WATCH}]}]})
    (STATE / "results" / "j_demo0001.md").write_text(TEXT_WATCH, encoding="utf-8")
    send("d1a1", t0 + 22, "gemini-4-hydrogen", c1[0]["tokens_est"], "j_demo0001", 0)
    end("d1a1", t0 + 118, 235_940, 2_310)
    for i, dt in enumerate((t0 + 40, t0 + 70, t0 + 100)):
        send(f"d1p{i}", dt, "gemini-4-hydrogen", 0, "j_demo0001", 0, "poll")
        end(f"d1p{i}", dt + 0.8)

    # 2, a 3:42 instrumental heard by a Flash-Lite (scan tier)
    m2 = _media("midnight_drive_take3.wav", "audio", 222.0, 38_400_000, "2f9d4c7a1b8e6305")
    c2 = _chunks(1, 222.0, 32.0, 420)
    t2 = NOW - 480
    jobs["j_demo0002"] = {
        "id": "j_demo0002", "created": t2, "updated": t2 + 31, "intent": "listen", "question": "focus on the instruments",
        "media": m2, "options": {"model": "auto", "tier": "scan", "mode": "auto", "resolution": "low"},
        "plan": _plan("gemini-3.5-flash-lite", "static", "low", "audio", c2, 0.0, 40.0),
        "units": [_unit(c2[0], "done", "gemini-3.5-flash-lite", started=t2 + 12, finished=t2 + 31,
                        interaction_id="v1_demo_0002", tokens_in=7_406, tokens_out=615,
                        request=_request("gemini-3.5-flash-lite", "listen", "audio", "audio/mp3",
                                         "focus on the instruments"),
                        usage={"tokens_in": 7_406, "tokens_out": 615, "thought": 0, "tool": 0, "total": 8_021},
                        duration_s=19.0)],
        "status": "done", "detail": "done", "wait_until": None, "error": "",
        "usage": {"tokens_in": 7_406, "tokens_out": 615, "thought": 0, "tool": 0, "total": 8_021},
        "model": "gemini-3.5-flash-lite", "priority": 5, "finished": t2 + 31}
    write_result("j_demo0002", 0, TEXT_LISTEN, {
        "id": "v1_demo_0002", "status": "completed", "model": "gemini-3.5-flash-lite",
        "usage": {"total_input_tokens": 7406, "total_output_tokens": 615, "total_tokens": 8021},
        "steps": [{"type": "model_output", "content": [{"type": "text", "text": TEXT_LISTEN}]}]})
    (STATE / "results" / "j_demo0002.md").write_text(TEXT_LISTEN, encoding="utf-8")
    send("d2a1", t2 + 12, "gemini-3.5-flash-lite", c2[0]["tokens_est"], "j_demo0002", 0)
    end("d2a1", t2 + 31, 7_406, 615)

    # 3, a 28-minute interview transcribed by Gemini Transcribe 1
    m3 = _media("interview_raw.m4a", "audio", 1690.0, 21_200_000, "9b3e7d2c5f1a8c4d")
    c3 = _chunks(1, 1690.0, 25.0, 60)
    t3 = NOW - 1000
    jobs["j_demo0003"] = {
        "id": "j_demo0003", "created": t3, "updated": t3 + 44, "intent": "transcribe", "question": "",
        "media": m3, "options": {"model": "auto", "tier": "deep", "mode": "auto", "resolution": "low"},
        "plan": _plan("gemini-transcribe-1", "static", "low", "audio", c3, 0.0, 42.0),
        "units": [_unit(c3[0], "done", "gemini-transcribe-1", started=t3 + 10, finished=t3 + 44,
                        interaction_id="v1_demo_0003", tokens_in=42_250, tokens_out=1_900,
                        request=_request("gemini-transcribe-1", "transcribe", "audio", "audio/mp3"),
                        usage={"tokens_in": 42_250, "tokens_out": 1_900, "thought": 0, "tool": 0, "total": 44_150},
                        duration_s=34.0)],
        "status": "done", "detail": "done", "wait_until": None, "error": "",
        "usage": {"tokens_in": 42_250, "tokens_out": 1_900, "thought": 0, "tool": 0, "total": 44_150},
        "model": "gemini-transcribe-1", "priority": 5, "finished": t3 + 44}
    write_result("j_demo0003", 0, TEXT_TRANSCRIBE, {
        "id": "v1_demo_0003", "status": "completed", "model": "gemini-transcribe-1",
        "usage": {"total_input_tokens": 42250, "total_output_tokens": 1900, "total_tokens": 44150},
        "steps": [{"type": "model_output", "content": [{"type": "text", "text": TEXT_TRANSCRIBE}]}]})
    (STATE / "results" / "j_demo0003.md").write_text(TEXT_TRANSCRIBE, encoding="utf-8")
    send("d3a1", t3 + 10, "gemini-transcribe-1", c3[0]["tokens_est"], "j_demo0003", 0)
    end("d3a1", t3 + 44, 42_250, 1_900)

    # 4, a 6-minute product demo waiting for Hydrogen's next token window
    m4 = _media("product-demo_final.mov", "video", 380.0, 189_000_000, "c5e2a81f4d7b9036")
    c4 = _chunks(1, 380.0, 98.0)
    t4 = NOW - 44
    jobs["j_demo0004"] = {
        "id": "j_demo0004", "created": t4, "updated": NOW - 6, "intent": "watch", "question": "",
        "media": m4, "options": {"model": "auto", "tier": "deep", "mode": "static", "resolution": "low"},
        "plan": _plan("gemini-4-hydrogen", "static", "low", "video", c4, 38.0, 81.0),
        "units": [_unit(c4[0], "pending", None)],
        "status": "waiting", "detail": "waiting for Hydrogen · 38s", "wait_until": NOW + 38, "error": "",
        "usage": {"tokens_in": 0, "tokens_out": 0, "thought": 0, "tool": 0, "total": 0},
        "model": "gemini-4-hydrogen", "priority": 5}

    # 5, a 40-minute keynote at high resolution: 3 excerpts, two back, one in flight on 3.6 Flash
    m5 = _media("keynote_highres.mp4", "video", 2400.0, 1_940_000_000, "e4a7c3b9d2f10658")
    c5 = _chunks(3, 2400.0, 290.0)
    t5 = NOW - 640

    def req5(i):
        return _request("gemini-3.8-flash", "watch", "video", "video/mp4",
                        chunk={"index": i, "count": 3, "start": c5[i]["start"], "end": c5[i]["end"]},
                        resolution="high")

    u5 = [
        _unit(c5[0], "done", "gemini-3.8-flash", started=t5 + 10, finished=t5 + 70, interaction_id="v1_demo_0005",
              tokens_in=232_310, tokens_out=1_820, request=req5(0), poll_count=3, duration_s=60.0,
              usage={"tokens_in": 232_310, "tokens_out": 1_820, "thought": 0, "tool": 0, "total": 234_130}),
        _unit(c5[1], "done", "gemini-3.8-flash", started=NOW - 52, finished=NOW - 12, interaction_id="v1_demo_0006",
              tokens_in=232_390, tokens_out=1_650, request=req5(1), poll_count=2, duration_s=40.0,
              usage={"tokens_in": 232_390, "tokens_out": 1_650, "thought": 0, "tool": 0, "total": 234_040}),
        _unit(c5[2], "running", "gemini-3.6-flash", started=NOW - 18, interaction_id="v1_demo_0007",
              request=req5(2), poll_count=1, execution="background"),
    ]
    jobs["j_demo0005"] = {
        "id": "j_demo0005", "created": t5, "updated": NOW - 4, "intent": "watch", "question": "",
        "media": m5, "options": {"model": "auto", "tier": "deep", "mode": "static", "resolution": "high"},
        "plan": _plan("gemini-3.8-flash", "static", "high", "video", c5, 0.0, 221.0),
        "units": u5, "status": "running", "detail": "3.6 Flash · watching…", "wait_until": None, "error": "",
        "usage": {"tokens_in": 464_700, "tokens_out": 3_470, "thought": 0, "tool": 0, "total": 468_170},
        "model": "gemini-3.8-flash", "priority": 5}
    write_result("j_demo0005", 0, EXCERPT_A, {
        "id": "v1_demo_0005", "status": "completed", "model": "gemini-3.8-flash",
        "usage": {"total_input_tokens": 232310, "total_output_tokens": 1820, "total_tokens": 234130},
        "steps": [{"type": "model_output", "content": [{"type": "text", "text": EXCERPT_A}]}]})
    write_result("j_demo0005", 1, EXCERPT_B, {
        "id": "v1_demo_0006", "status": "completed", "model": "gemini-3.8-flash",
        "usage": {"total_input_tokens": 232390, "total_output_tokens": 1650, "total_tokens": 234040},
        "steps": [{"type": "model_output", "content": [{"type": "text", "text": EXCERPT_B}]}]})
    send("d5a0", t5 + 10, "gemini-3.8-flash", c5[0]["tokens_est"], "j_demo0005", 0)
    end("d5a0", t5 + 70, 232_310, 1_820)
    for i, dt in enumerate((t5 + 30, t5 + 55, t5 + 65)):
        send(f"d5p{i}", dt, "gemini-3.8-flash", 0, "j_demo0005", 0, "poll")
        end(f"d5p{i}", dt + 0.6)
    send("d5a1", NOW - 52, "gemini-3.8-flash", c5[1]["tokens_est"], "j_demo0005", 1)
    end("d5a1", NOW - 12, 232_390, 1_650)
    send("d5a2", NOW - 18, "gemini-3.6-flash", c5[2]["tokens_est"], "j_demo0005", 2)   # still in flight
    send("d5p9", NOW - 5, "gemini-3.6-flash", 0, "j_demo0005", 2, "poll")
    end("d5p9", NOW - 4.5)

    # a little earlier traffic so the throughput chart has a shape
    for rid, dt, model, tin, tout in (
            ("dd1", NOW - 3300, "gemini-3.8-flash", 12_250, 700),
            ("dd2", NOW - 2400, "gemini-3.5-flash-lite", 3_410, 300),
            ("dd3", NOW - 1800, "gemini-3.5-flash-lite", 5_100, 420),
            ("dd4", NOW - 900, "gemini-3.5-flash-lite", 2_040, 190)):
        send(rid, dt, model, tin + 60, "j_old" + rid, 0)
        end(rid, dt + 9, tin, tout)

    (STATE / "jobs.json").write_text(json.dumps(jobs, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(STATE / "usage.jsonl", "w", encoding="utf-8") as fh:
        for rec in ledger:
            fh.write(json.dumps(rec) + "\n")
    (STATE / "files.json").write_text("{}", encoding="utf-8")
    return jobs


EXCERPT_B = """## Synopsis
Excerpt 2 of 3 (13:20–26:40). The keynote continues with battery and software: the page-based OS "Still", a three-week battery claim, and the API for third-party "cards".

## Timeline
- `[13:20]` Slide "three weeks, one charge". He holds up an e-ink panel to show it can hold an image with no power.
- `[16:05]` Software demo: the home screen is a single page of "cards"; a note card opens as you turn the dial.
- `[19:40]` Developer slide: a Python card SDK, three lines of code on screen.
- `[23:00]` A short video of early testers using the device in a kitchen and on a train.
- `[25:30]` He reads heat-map usage stats from the beta.

## Details
- On-screen text: "Still OS", "three weeks, one charge", the snippet `from halo import Card`.
- Audio: ambient bed returns; the click of the dial at `[16:30]`.

## Uncertain
- The exact SDK version string is blurred."""

EXCERPT_A = """## Synopsis
Excerpt 1 of 3 (00:00–13:20). A product keynote on a stage: the presenter walks through a new device, an e-ink desk companion, from the problem slide to the first live demo.

## Timeline
- `[00:00]` Title slide "Introducing Halo, a calmer computer". The presenter walks on; applause.
- `[02:15]` Problem slide: four screenshots of notification clutter. He quotes a stat: "the average knowledge worker checks a chat app every six minutes".
- `[05:40]` The device is revealed on a plinth: a 10-inch matte e-ink slab with a single dial. The audience murmurs.
- `[09:05]` First live demo: the dial scrolls a reading list; the screen refreshes slowly and deliberately.
- `[12:10]` Pricing slide: $349, ships in March. Cut to a close-up of the device's side profile.

## Key moments
- `[05:40]` The reveal.
- `[09:05]` Dial demo, the core interaction.

## Details
- People: one male presenter in a dark shirt; a stage hand briefly at `[05:50]`.
- On-screen text: "Halo", "a calmer computer", "$349 · ships in March".
- Audio: applause at `[00:00]` and `[05:40]`; a light electronic bed under the demo.

## Uncertain
- The small logo on the dial is not legible."""


def main():
    jobs = seed()
    print(f"demo state written to {STATE} ({len(jobs)} jobs)")
    print(f"preview:  py \"{ROOT / 'server.py'}\" --state \"{STATE}\" --port 8766")


if __name__ == "__main__":
    main()
