# senses — FreeHand add-on

Eyes and ears for a text-only agent: send a video or audio file to the Gemini free-tier models and get back a
timestamped description, an audio analysis, an answer to a question or a transcript. A quota-aware scheduler paces
requests across free pools, and a local panel shows every job.

![The Senses panel embedded in FreeHand's drawer](docs/senses-panel.png)

| The panel in light | The panel in dark |
|---|---|
| ![Senses home, light theme](docs/senses-home.png) | ![Senses home, dark theme](docs/senses-home-dark.png) |

## What it wires into FreeHand

| Piece | Wired to |
|---|---|
| `senses` CLI | `~/.freehand/bin/senses` shim from the manifest's `bin` |
| Local service | `freehand addons up senses` starts `senses up` on `127.0.0.1:8765` |
| Capability row | `senses` appears in every new session's `<capabilities>` block with its intents |
| Panel | `web/panel.js` adds the Senses button in the header and the **Senses** drawer tab; the iframe opens the service with `?embed=1` and follows FreeHand's light/dark theme (`?theme=light|dark`) |
| CSP / frame origins | `http://127.0.0.1:8765` declared in `addon.json` |

State (API key, quota ledger, jobs, results, upload cache) lives in `~/.freehand/senses/`, not in this repo.

## Install

Requires FreeHand from the fork and `ffmpeg` / `ffprobe` on PATH.

```powershell
freehand addons install https://github.com/santera-pixel/senses-freehand-addon
freehand addons env --install
senses key set AIza...            # saved to ~/.freehand/senses/config.json; or paste it in the panel's Connect card
senses up                         # or: freehand addons up senses
freehand addons doctor senses
```

Open the **Senses** tab in the side panel (or http://127.0.0.1:8765/). When the service is not running, the tab's
offline card has a **Start Senses** button; `freehand addons up senses` does the same from a terminal. To have it
start at logon, run `powershell -ExecutionPolicy Bypass -File install-autostart.ps1` once from this folder.

## Use

```text
senses status                       quota deck: used / left / next slot for each model
senses plan   clip.mp4              dry run: tokens, chunks, model, wait, ETA
senses watch  clip.mp4              timestamped account of what is seen and heard
senses listen track.mp3             instruments, mood, structure (audio only, even for video)
senses ask    clip.mp4 "question"   answer with [MM:SS] evidence
senses transcribe interview.m4a     speech to text
senses jobs | job ID | retry ID | cancel ID | delete ID
```

`file` is a local path or an `http(s)://` link to a media file: links download once into the inbox cache
(`~/.freehand/senses/inbox`) and are then treated like local files. Animated GIFs are accepted and sent as
motion (re-encoded to MP4); a link to a web page is refused — resolve it to a direct media link first
(`dons links <url>`).

`--tier scan` (default) uses the fast Lite pools; `--tier deep` uses Hydrogen / 3.8 Flash / 3.6 Flash. `--json` on
`run`, `watch`, `listen`, `ask`, `transcribe` and `job` returns one JSON object for the agent to read. The full
planner and quota details are in [docs/module.md](docs/module.md) and in the service's own web panel.

## Notes

- Media is uploaded to the Gemini Files API for analysis; nothing else leaves the machine.
- The add-on carries a small stdlib HTTP client (`core/httpclient.py`), so it needs no third-party Python package.
- Remove with `freehand addons remove senses`. State in `~/.freehand/senses/` is kept; delete it yourself if wanted.
- MIT licensed.

## Quality bar

When watching visual media (`watch`, `ask`) the prompt also carries an **anime-style pixel-art quality bar**: the model is told to judge the work against showcase-grade anime pixel-art illustrations (anatomy, silhouette, line quality, shading, detail density, palette cohesion, template/stock look) and to end with `Quality verdict: N/10 vs professional anime pixel art - biggest defects: ...` instead of only listing what is present.
