"""Media inspection and preparation with ffmpeg: duration, hashing, transcoding, chunk cuts,
poster frames and waveform strips. Everything is cached by content hash."""
from __future__ import annotations

import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import ingest

VIDEO_EXT = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mov", ".mpg": "video/mpg",
             ".mpeg": "video/mpeg", ".avi": "video/avi", ".webm": "video/webm", ".wmv": "video/wmv",
             ".flv": "video/x-flv", ".3gp": "video/3gpp"}
AUDIO_EXT = {".mp3": "audio/mp3", ".wav": "audio/wav", ".m4a": "audio/m4a", ".aac": "audio/aac",
             ".ogg": "audio/ogg", ".flac": "audio/flac", ".opus": "audio/opus", ".aiff": "audio/aiff",
             ".aif": "audio/aiff"}
IMAGE_EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
# containers the API does not take directly; normalised to mp4 before upload
NORMALIZE_VIDEO = {".mkv", ".ts", ".m2ts", ".gif"}

_tools = None
_probe_cache: dict = {}
_hash_cache: dict = {}


def tools():
    """(ffmpeg, ffprobe) paths; searched on PATH, then in the WinGet ffmpeg package."""
    global _tools
    if _tools is None:
        ff, fp = shutil.which("ffmpeg"), shutil.which("ffprobe")
        if not ff or not fp:
            local = os.environ.get("LOCALAPPDATA", "")
            hits = glob.glob(os.path.join(local, "Microsoft", "WinGet", "Packages", "Gyan.FFmpeg*",
                                          "**", "bin", "ffmpeg.exe"), recursive=True)
            if hits:
                ff = ff or hits[0]
                fp = fp or os.path.join(os.path.dirname(hits[0]), "ffprobe.exe")
        _tools = (ff, fp)
    return _tools


def _run(cmd: list, timeout: float = 1800) -> subprocess.CompletedProcess:
    flags = 0x08000000 if sys.platform == "win32" else 0   # CREATE_NO_WINDOW: no console flash
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=flags)


def _fmt_err(proc) -> str:
    text = (proc.stderr or proc.stdout or "").strip().splitlines()
    return " | ".join(text[-3:]) if text else f"exit {proc.returncode}"


def probe(path) -> dict:
    """ffprobe summary: duration (s), streams, size. Cached by path+size+mtime."""
    path = Path(path)
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key in _probe_cache:
        return dict(_probe_cache[key])
    ff, fp = tools()
    if not fp:
        raise RuntimeError("ffprobe was not found on PATH (install ffmpeg to probe media).")
    proc = _run([fp, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)], 120)
    if proc.returncode != 0:
        raise ValueError(f"ffprobe could not read {path.name}: {_fmt_err(proc)}")
    data = json.loads(proc.stdout or "{}")
    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    try:
        duration = float(fmt.get("duration") or (video or audio).get("duration") or 0)
    except Exception:
        duration = 0.0
    fps = 0.0
    if video:
        rate = video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1"
        try:
            num, den = rate.split("/")
            fps = float(num) / float(den) if float(den) else 0.0
        except Exception:
            fps = 0.0
    out = {"duration": duration, "size": st.st_size, "width": int(video.get("width") or 0) if video else 0,
           "height": int(video.get("height") or 0) if video else 0, "fps": round(fps, 2),
           "has_video": bool(video), "has_audio": bool(audio),
           "frames": int(video.get("nb_frames") or 0) if video else 0,
           "vcodec": (video or {}).get("codec_name") or "", "acodec": (audio or {}).get("codec_name") or ""}
    _probe_cache[key] = out
    return dict(out)


def sha256(path) -> str:
    path = Path(path)
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key in _hash_cache:
        return _hash_cache[key]
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    _hash_cache[key] = h.hexdigest()
    return _hash_cache[key]


def media_record(path) -> dict:
    """Everything Senses knows about a media file or URL, from its extension and ffprobe.

    An http(s) URL is downloaded once into the inbox cache and then treated as a local file.
    A GIF is motion when it has more than one frame (kind video, re-encoded to mp4 in
    prepare_unit); a single-frame GIF is sent as an image.
    """
    source = str(path or "").strip().strip('"')
    if ingest.is_url(source):
        path = ingest.fetch_url(source)
    path = Path(path).expanduser()
    if not path.exists() or not path.is_file():
        raise ValueError(f"File not found: {path}")
    ext = path.suffix.lower()
    if ext == ".gif":
        p = probe(path)
        moving = (p["frames"] > 1) if p.get("frames") else (p["duration"] > 0.05)
        kind, mime = ("video", "image/gif") if (moving and p["has_video"]) else ("image", "image/gif")
    elif ext in VIDEO_EXT:
        kind, mime = "video", VIDEO_EXT[ext]
    elif ext in AUDIO_EXT:
        kind, mime = "audio", AUDIO_EXT[ext]
    elif ext in IMAGE_EXT:
        kind, mime = "image", IMAGE_EXT[ext]
    elif ext in NORMALIZE_VIDEO:
        kind, mime = "video", "video/mp4"
    else:
        raise ValueError(f"Unsupported media type '{ext or path.name}'. "
                         f"Video: mp4, mov, webm, avi, mpg, wmv, flv, 3gp, gif. "
                         f"Audio: mp3, wav, m4a, aac, ogg, flac, opus.")
    info = {"path": str(path.resolve()), "name": path.name, "ext": ext, "kind": kind, "mime": mime,
            "size": path.stat().st_size, "duration": 0.0, "width": 0, "height": 0, "fps": 0.0,
            "has_audio": kind == "audio", "has_video": kind == "video", "hash": ""}
    if kind != "image":
        p = probe(path)
        info.update({"duration": p["duration"], "width": p["width"], "height": p["height"],
                     "fps": p["fps"], "has_audio": p["has_audio"], "has_video": p["has_video"]})
    if info["duration"] <= 0 and kind != "image":
        raise ValueError(f"Could not read the duration of {path.name}.")
    info["hash"] = sha256(path)
    return info


def _mp3(src, out, start=None, dur=None):
    ff, _ = tools()
    cmd = [ff, "-y", "-hide_banner", "-loglevel", "error"]
    if start is not None:
        cmd += ["-ss", f"{start:.3f}"]
    if dur is not None:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "40k", str(out)]
    proc = _run(cmd)
    if proc.returncode != 0 or not Path(out).exists():
        raise RuntimeError(f"ffmpeg could not convert audio: {_fmt_err(proc)}")


def _mp4(src, out, start=None, dur=None, has_audio=True):
    ff, _ = tools()
    cmd = [ff, "-y", "-hide_banner", "-loglevel", "error"]
    if start is not None:
        cmd += ["-ss", f"{start:.3f}"]
    if dur is not None:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-i", str(src), "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p"]
    cmd += ["-c:a", "aac", "-b:a", "96k"] if has_audio else ["-an"]
    cmd += ["-movflags", "+faststart", str(out)]
    proc = _run(cmd)
    if proc.returncode != 0 or not Path(out).exists():
        raise RuntimeError(f"ffmpeg could not prepare the video: {_fmt_err(proc)}")


def prepare_unit(store, media: dict, send_kind: str, index: int, start: float, duration: float, whole: bool):
    """Return (path, mime) of the file to upload for one chunk of a job.

    Audio is always squeezed to 16 kHz mono mp3 40k (Gemini hears 16 kbps mono anyway, so a
    40-minute track uploads as ~12 MB instead of hundreds). Chunked video is re-encoded to cut
    cleanly; a whole, already-supported video uploads untouched.
    """
    if send_kind == "image":
        return media["path"], media["mime"]
    work = Path(store.dir) / "work"
    work.mkdir(parents=True, exist_ok=True)
    h = media["hash"][:16]
    if send_kind == "audio":
        out = work / f"{h}_audio_{index}.mp3"
        if not (out.exists() and out.stat().st_size > 0):
            _mp3(media["path"], out, None if whole else start, None if whole else duration)
        return str(out), "audio/mp3"
    if whole and media["kind"] == "video" and media["ext"] not in NORMALIZE_VIDEO:
        return media["path"], media["mime"]
    out = work / f"{h}_video_{index}.mp4"
    if not (out.exists() and out.stat().st_size > 0):
        _mp4(media["path"], out, None if whole else start, None if whole else duration, media["has_audio"])
    return str(out), "video/mp4"


def poster(store, media: dict):
    """A poster frame for a video, cached in state/thumbs."""
    if media.get("kind") != "video" or not media.get("path"):
        return None
    out = Path(store.dir) / "thumbs" / f"{media['hash'][:16]}.jpg"
    if out.exists() and out.stat().st_size > 0:
        return str(out)
    ff, _ = tools()
    if not ff:
        return None
    t = min(3.0, max(0.0, float(media.get("duration") or 0) * 0.1))
    proc = _run([ff, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", media["path"],
                 "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4", str(out)], 120)
    return str(out) if proc.returncode == 0 and out.exists() else None


def waveform(store, media: dict):
    """A waveform strip for an audio file, cached in state/thumbs."""
    if media.get("kind") != "audio" or not media.get("path"):
        return None
    out = Path(store.dir) / "thumbs" / f"{media['hash'][:16]}.wave.png"
    if out.exists() and out.stat().st_size > 0:
        return str(out)
    ff, _ = tools()
    if not ff:
        return None
    proc = _run([ff, "-y", "-hide_banner", "-loglevel", "error", "-i", media["path"], "-filter_complex",
                 "aformat=channel_layouts=mono,showwavespic=s=640x88:colors=0xc9f158",
                 "-frames:v", "1", str(out)], 120)
    return str(out) if proc.returncode == 0 and out.exists() else None
