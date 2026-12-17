# Senses: eyes and ears for FreeHand on the Gemini free tier

Senses lets an agent that only reads text **watch video and hear audio**. It sends media to the Gemini
API (Files API + Interactions API), gets back timestamped Markdown, and keeps a strict account of the
free-tier quota so nothing is sent blind: per-model RPM / TPM / RPD windows, chunking, waiting, retries
and a local panel showing **what was asked**, **what the model described**, and **how much is left**.

- **Panel**: `http://127.0.0.1:8765/` (also embedded in the FreeHand web UI as the **Senses** drawer tab,
  and a Senses button beside the Memory button opens it).
- **CLI**: `py senses.py …` (or `senses.cmd …` on Windows).
- **State**: `~/.freehand/senses/` (override with `SENSES_STATE`): config (API key), ledger, jobs, results, upload cache. Nothing leaves this machine except Gemini API calls.

## Quick start

```powershell
# 1. give it a key (saved locally in senses/state/config.json; or paste it in the panel's Connect card)
py senses.py key set AIza...
# 2. start the local panel service (detached; prints the URL)
py senses.py up
# 3. open the panel (or the Senses tab in the FreeHand web UI)
start http://127.0.0.1:8765/
```

```text
py senses.py status                         quota deck: used / left / next slot for every model
py senses.py plan   clip.mp4                dry run: tokens, chunks, model, wait, ETA
py senses.py watch  clip.mp4 [focus]        timestamped account of what is seen and heard
py senses.py listen track.mp3 [focus]       instruments, mood, structure, texture (audio only, even for video)
py senses.py ask    clip.mp4 "who is on stage at 02:10?"
py senses.py transcribe interview.m4a       speech to text (gemini-transcribe-1: timestamps, speakers)
py senses.py run    file --intent watch --model auto --tier deep|scan --mode auto|static|agentic --resolution low|high
py senses.py jobs | job <id> | retry <id> | cancel <id> | delete <id>
py senses.py demo                           seed state-demo/ and serve a read-only preview on :8766
```

`--json` on `run`/`watch`/`listen`/`ask`/`transcribe`/`job`/`plan` returns
`{id, status, intent, model, elapsed_s, usage, error, result, units[]}` for the agent to consume.

**Links and GIFs:** the `file` argument may be a local path or an `http(s)://` link to a media file.
A link downloads once into `state/inbox/` (named `<name>-<hash>.<ext>` plus a `.json` sidecar) and is
then handled like any local file; later calls reuse the cached copy (`SENSES_URL_CACHE=0` bypasses it,
`SENSES_URL_MAX_MB` defaults to 500). The extension comes from Content-Type, then the URL path, then the
first bytes. Animated GIFs are accepted as **video**: they are re-encoded to MP4 before upload so the
model sees the motion; a single-frame GIF goes as an image. A web page link is refused with a pointer to
resolve it to a direct media link first (`dons links <url>`).

## Intents (the prompt recipes)

| intent | media | asks for |
|---|---|---|
| `watch` | video (including animated GIF) | Synopsis (+ anime-pixel-art quality bar: N/10 verdict + concrete defects) · `[MM:SS]` timeline of what is SEEN and HEARD · key moments · details · uncertain |
| `listen` | audio, or the audio track of a video | one-line summary · instruments/voices, genre, mood, structure · texture · timeline · uncertain |
| `ask` | video, audio, image | an answer grounded in the media with `[MM:SS]` evidence, or a plain "not in the media" |
| `transcribe` | audio, or the audio track of a video | routed to `gemini-transcribe-1` (no prompt, audio only) |

Optional focus text (or the question, for `ask`) is appended to the recipe.

## How a request is planned and paced

- **Token estimates** (from the Gemini docs): static video samples 1 fps: 66 tokens/frame at low resolution
  (default) or 258 at high: plus 32 tokens/s of audio (~98 or ~290 tok/s); audio alone 32 tok/s;
  Transcribe 1 ~25 tok/s; agentic video is variable (planned at ~50 tok/s).
- **Chunking**: one request may reserve at most `min(96% of TPM, context − max_output)`. A 40-min video at
  low resolution is ~236k tokens → one request; at high resolution ~698k → 3 excerpts. `listen`/`transcribe`
  on a video first extract the audio track (16 kHz mono mp3 40k: a 40-min track uploads as ~12 MB).
  Excerpts are timestamped against the original source in the prompt.
- **Routing (`--model auto`)**: `scan` tier (default) → Gemini 3.5 Flash-Lite → 3.1 Flash-Lite (500 req/day each);
  `deep` tier → 4 Hydrogen → 3.8 Flash → 3.6 Flash (20 req/day each). The planner simulates each candidate's
  earliest possible start and picks the best pool that can go **now** (or the one that opens soonest); when one
  model's pool is saturated the next job spills to the next pool automatically.
- **Quota ledger** (`state/usage.jsonl`): every send is reserved before it leaves and reconciled with the
  API's own `usage` numbers. Rolling 60 s windows for RPM and TPM; RPD resets at midnight **Pacific**.
  Failed requests count as requests (no tokens). Background polls count too (`count_polls`, on by default -
  the reported polling-quota bug; turn it off in Settings if that gets fixed).
- **Waiting**: the scheduler thread sleeps until the earliest allowed moment and shows `waiting for X · 42s`
  in the panel; the composer's plan box shows `starts in … · ETA …` before you spend anything.
- **Execution**: small requests go foreground. Deep models (they think for minutes: measured: Hydrogen took
  ~8 min for a 6 s clip) and anything big go to `background: true` with a sparse poll schedule ([60, 90, 120,
  180] s for deep, [20, 30, 45, 60] s otherwise; first poll scored by predicted duration). ETA learns from
  the elapsed times recorded in the ledger.
- **Retries**: 429 → cool down the model, release its tokens, re-route (usually to the next pool); 5xx/network
  → retry with 5/15/40 s delays; 400 → invalidate the cached upload once and retry, else fail with the API message;
  401/403 → mark the key rejected and stop.
- **Uploads**: resumable Files API upload, cached by content hash + mime for 46 h; identical media reused by
  later jobs (including repeated asks on the same video) without re-uploading.
- **Auth**: `x-goog-api-key` header on every call; key stored only in `state/config.json`, masked in every
  API response and in the UI (`••••last4`).

## Models and free-tier limits (reported; edit in Settings or `state/config.json`)

| model id | tier | free RPM / TPM / RPD | notes |
|---|---|---|---|
| `gemini-4-hydrogen` | deep | 5 / 250,000 / 20 | flagship; heavy thinking (minutes per request) |
| `gemini-3.8-flash` | deep | 5 / 250,000 / 20 | |
| `gemini-3.6-flash` | deep | 5 / 250,000 / 20 | |
| `gemini-3.5-flash-lite` | scan | 10 / 250,000 / 500 | fast; the default lane |
| `gemini-3.1-flash-lite` | scan | 10 / 250,000 / 500 | fast; static video only |
| `gemini-transcribe-1` | speech | 30 / 100,000 / 300 | official published limits; audio only, up to 8 h |

Limits are **per project** (all keys in a project share them) and **separate per model**. Only Transcribe 1's
numbers are published in Google's docs; the rest are what users report from AI Studio dashboards, so the
Settings dialog lets you replace them with what your own rate-limit page shows.

> Measured on a real free key (2026-12-15): Flash-Lite watched a 6 s clip in 4.6 s (794 in / 431 out tokens);
> 3.5 Flash-Lite heard a 10 s speech clip in 8.7 s; Transcribe 1 returned it in 6.3 s; Hydrogen completed the
> same 6 s clip after ~8 min in the background with 1,870 thought tokens. Lite pools are the everyday lane;
> deep pools are for deliberate, patient requests.

## The panel

A flat, paper-and-ink utility in light or dark (the header button cycles Theme: auto / light / dark; the system
preference is the default, and `?theme=dark` forces one for a link). One accent colour, hairline rules, no
gradients or shadows except the drawer. Sections:

- **Limits today**: a table, one row per model: pool, requests left today, tokens used this minute, next slot
  (ready / in 42s / out for today / 1 running).
- **Tokens per minute, last hour**: one bar per minute, plus a sentence of real totals for today.
- **Analyse a file**: drop a video or audio file (uploaded to `state/inbox/`) or paste a path on this PC; intent
  tabs (keys 1-4), focus or question, model, quality, video mode, resolution; the plan line (about N tokens,
  N requests, model, starts now or in Xs, about Ys) updates before you press the button, which names the action
  ("Watch this video", "Listen to this audio", "Ask about this video", "Transcribe this audio").
- **Jobs**: one row per job (thumbnail, intent, model, duration, tokens, status); click a row for the drawer:
  Plan, Sent to the model (system instruction, prompt, media), Returned (Markdown with `[MM:SS]` chips; excerpt
  tabs for split jobs), Tokens and timing, Raw response JSON, and Copy / Retry / Cancel / Delete.
- **Connect card and Settings**: paste the key, edit per-model free limits, toggle poll counting.

A recorded click-through lives in `tests/ui_smoke.mjs` (headless Chromium over CDP, no dependencies):
theme cycle, drawer open/close, settings dialog, path load plus plan, intent switch, 390 px overflow, console errors.

## Inside FreeHand (add-on)

- Capability: declared in `addon.json` (kind `CLI`), so every FreeHand session sees Senses in its
  `<capabilities>` block with the commands and intents. `~/.freehand/bin/senses` shim is written by the host.
- Side panel → **Senses** tab and header button (`web/panel.js`, `web/panel.css`): registers through
  `window.FreehandAddons.registerPanel`; embeds the local panel (`?embed=1&theme=<FreeHand theme>`) as an iframe;
  when the service is not running it explains how to start it (`senses up` or `freehand addons up senses`) with a
  retry button. The header button polls `http://127.0.0.1:8765/api/pulse` every 4 s and shows the active-job count.
- Local service: `freehand addons up senses` runs `senses.py up`; `addon.json` declares port 8765 and the two
  origins for CSP `connect-src` and `frame-src`.

## HTTP API (local, 127.0.0.1:8765)

`GET /api/state` · `GET /api/pulse` (CORS *) · `GET /api/events` (SSE version ticks) ·
`GET /api/jobs/<id>` · `GET /api/jobs/<id>/raw/<excerpt>` · `GET /api/media/meta?path=…` ·
`GET /api/thumb/<name>` · `POST /api/plan` · `POST /api/jobs` · `POST /api/jobs/<id>/retry|cancel` ·
`DELETE /api/jobs/<id>` · `POST /api/config` · `PUT /api/upload?name=…`

## Files

```
senses/
  senses.py            CLI (talks to the running service over HTTP; auto-starts it)
  server.py            panel + JSON API + SSE (stdlib ThreadingHTTPServer)
  demo.py              seeds state-demo/ for `senses demo`
  core/
    models.py          registry: ids, tiers, hues, free limits, context
    store.py           atomic state files, config (+ per-model limit overrides)
    quota.py           ledger, rolling RPM/TPM windows, Pacific-day RPD, earliest-slot, simulate
    planner.py         token estimates, chunk plans, candidate simulation, routing/ETA
    prompts.py         intents and their system/prompt recipes
    media.py           ffprobe, hashing, mp3/mp4 preparation, chunk cuts, poster, waveform
    ingest.py          URL media intake into the inbox cache (Content-Type / URL / magic bytes)
    gemini.py          REST client: resumable upload, interactions create/get
    engine.py          job store, scheduler thread, workers, retries, finalisation
  web/                 index.html · styles.css · app.js  (vanilla, no build step)
  state/               config.json · usage.jsonl · jobs.json · files.json · results/ · thumbs/ · inbox/
  state-demo/          read-only showcase state (seeded by demo.py)
  tests/               test_core.py (27) · test_server.py (3) · mock_gemini.py
```

Run the offline tests: `py tests/test_core.py` and `py tests/test_server.py` (they use an in-process mock
Gemini API: no network, no key).
