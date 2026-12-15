"""What Senses asks the model for: four intents with dense, timestamped Markdown recipes."""
from __future__ import annotations

INTENTS = {
    "watch": {
        "label": "Watch", "verb": "Watching", "blurb": "Timestamped account of what is seen and heard",
        "kinds": ["video"], "extract_audio": False, "max_out": 8192,
    },
    "listen": {
        "label": "Listen", "verb": "Listening", "blurb": "Instruments, mood, structure and sound",
        "kinds": ["video", "audio"], "extract_audio": True, "max_out": 4096,
    },
    "ask": {
        "label": "Ask", "verb": "Asking", "blurb": "A question about the media, answered with timestamps",
        "kinds": ["video", "audio", "image"], "extract_audio": False, "max_out": 4096,
    },
    "transcribe": {
        "label": "Transcribe", "verb": "Transcribing", "blurb": "Speech to text: timestamps, speakers",
        "kinds": ["video", "audio"], "extract_audio": True, "max_out": 8192,
    },
}

SENSE = ("You are the eyes and ears for an AI agent that cannot see or hear. "
         "Report faithfully and densely in Markdown, grounded only in what is actually in the media. "
         "Never invent details; put anything unclear, cut off or guessed under Uncertain.")

WATCH = """Watch this video and produce a dense, faithful report in Markdown with these sections:

## Synopsis
One paragraph: what this video is, its setting, who or what is on screen, and the overall arc.

## Timeline
Timestamped entries in the form `[MM:SS]`, in order, covering the whole clip, roughly one entry every 15-60 seconds, more often when things change quickly. For each: what is SEEN (people, actions, setting, on-screen text) and what is HEARD (speech gist, music, sounds). Quote exact on-screen text and important spoken lines.

## Key moments
- `[MM:SS]`, what happens and why it matters.

## Details
- People / speakers (and what identifies them)
- On-screen text, titles, logos
- Audio: speech, music, notable sounds

## Uncertain
Anything ambiguous, blurry, cut off or guessed."""

LISTEN = """Listen to this audio and produce a dense, faithful report in Markdown with these sections:

## In one line
What this recording is (speech, music, soundscape, mix) and its dominant character.

## What is heard
- Instruments / voices / sound sources, with where they enter and leave `[MM:SS]`
- Genre or style, tempo feel, mood / emotion
- Structure: sections with timestamps `[MM:SS]`
- Voices: language, character, what is said (quote key lines)
- Texture and tone: bright or dark, dense or sparse, polished or raw
- Other sounds: ambience, noise, artefacts

## Timeline
`[MM:SS]`, notable events in order

## Uncertain
Anything unclear or guessed; say if a detail is not audible."""

ASK_SYSTEM = ("You are the eyes and ears for an AI agent that cannot see or hear. Answer using only what is "
              "actually in the attached media. Cite evidence as `[MM:SS]` timestamps. If the media does not show "
              "or say something, say so plainly, do not guess.")


def fmt_ts(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def build(intent: str, question: str = "", chunk=None, send_kind: str = "video") -> dict:
    """(system, user text, max output tokens) for one request.

    chunk: {"index": i, "count": n, "start": s, "end": e} when the media was split.
    """
    spec = INTENTS[intent]
    focus = (question or "").strip()
    if intent == "transcribe":
        system, text = "", ""
    elif intent == "watch":
        system = SENSE
        text = WATCH + (f"\n\nFocus especially on: {focus}" if focus else "")
    elif intent == "listen":
        system = SENSE
        text = LISTEN + (f"\n\nFocus especially on: {focus}" if focus else "")
    elif intent == "ask":
        system = ASK_SYSTEM
        q = focus or "Describe what is in this media."
        text = (f"Question: {q}\n\nAnswer in Markdown: concise, specific, with `[MM:SS]` timestamps "
                f"where the media supports them.")
    else:
        raise ValueError(f"Unknown intent: {intent}")
    if chunk and chunk.get("count", 1) > 1:
        start = float(chunk.get("start") or 0)
        end = float(chunk.get("end") or 0)
        note = (f"\n\n---\nThis is excerpt {chunk['index'] + 1} of {chunk['count']} of the source, covering "
                f"{fmt_ts(start)}–{fmt_ts(end)}. Give every timestamp in terms of the ORIGINAL source: add "
                f"{fmt_ts(start)} to your clip-relative times (the clip's 00:30 is [{fmt_ts(start + 30)}]).")
        text = (text + note) if text else ""
    return {"system": system, "text": text, "max_out": int(spec["max_out"])}
