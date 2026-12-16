"""Pull a media URL into the local inbox cache so it is sent like any other upload.

A URL downloads once into <state>/inbox and is reused on later calls. The file kind comes from
the response Content-Type, then the URL path, then the first bytes, so CDN links with missing or
generic headers still land on the right extension. Web page URLs are refused with a pointer to a
link extractor, because a page is not media.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

URL_RE = re.compile(r"^https?://\S+$", re.I)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")

CONTENT_EXT = {
    "video/mp4": ".mp4", "video/webm": ".webm", "video/quicktime": ".mov", "video/x-matroska": ".mkv",
    "video/x-msvideo": ".avi", "video/mpeg": ".mpg", "video/3gpp": ".3gp", "video/x-flv": ".flv",
    "video/ogg": ".webm",
    "image/gif": ".gif", "image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp",
    "audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/wav": ".wav", "audio/x-wav": ".wav",
    "audio/mp4": ".m4a", "audio/x-m4a": ".m4a", "audio/aac": ".aac", "audio/ogg": ".ogg",
    "audio/flac": ".flac", "audio/x-flac": ".flac", "audio/opus": ".opus", "audio/aiff": ".aiff",
    "audio/x-aiff": ".aiff",
}
MEDIA_EXT = set(CONTENT_EXT.values()) | {".m4v", ".mpg", ".mpeg", ".wmv", ".ts", ".m2ts"}
HTML_TYPES = {"text/html", "application/xhtml+xml"}

WEBPAGE_HINT = ("That link is a web page, not a media file. Resolve it to a direct media link first "
                "(for example `dons links <url>`), then pass that link here.")
KIND_HINT = ("Could not tell what kind of media that link is. Pass a direct link to an image, GIF, "
             "audio or video file.")


def is_url(value) -> bool:
    return bool(URL_RE.match(str(value or "").strip()))


def _state_dir() -> Path:
    home = Path(os.environ.get("FREEHAND_HOME") or (Path.home() / ".freehand"))
    return Path(os.environ.get("SENSES_STATE") or (home / "senses"))


def default_inbox() -> Path:
    return _state_dir() / "inbox"


def _max_bytes() -> int:
    try:
        return int(float(os.environ.get("SENSES_URL_MAX_MB") or 500) * 1_000_000)
    except ValueError:
        return 500_000_000


def _timeout() -> float:
    try:
        return float(os.environ.get("SENSES_URL_TIMEOUT_S") or 60)
    except ValueError:
        return 60.0


def _url_ext(*urls: str) -> str:
    for url in urls:
        path = urllib.parse.urlparse(url or "").path
        ext = os.path.splitext(path)[1].lower()
        if ext in MEDIA_EXT:
            return ext
    return ""


def sniff_ext(head: bytes) -> str:
    """Guess a media extension from the first bytes of a response."""
    if not head:
        return ""
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return ".wav"
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return ".avi"
    if head[:4] == b"RIFF" and head[8:12] == b"AIFF":
        return ".aiff"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return ".webm"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand == b"qt  ":
            return ".mov"
        if brand in (b"M4A ", b"M4B "):
            return ".m4a"
        return ".mp4"
    if head.startswith(b"OggS"):
        return ".ogg"
    if head.startswith(b"fLaC"):
        return ".flac"
    if head.startswith(b"ID3"):
        return ".mp3"
    if len(head) > 1 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0 and (head[1] & 0x06) != 0:
        return ".mp3"
    return ""


def extension_for(content_type: str, head: bytes, *urls: str) -> str:
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ctype in CONTENT_EXT:
        return CONTENT_EXT[ctype]
    return _url_ext(*urls) or sniff_ext(head)


def _key(url: str) -> str:
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]


def _display_stem(url: str) -> str:
    path = urllib.parse.urlparse(url).path
    stem = os.path.splitext(os.path.basename(path))[0]
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")
    return stem[:60] or "media"


def _cached(inbox: Path, url: str):
    meta_path = inbox / f"url-{_key(url)}.json"
    if not meta_path.exists():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    path = Path(str(meta.get("path") or ""))
    if path.exists() and path.stat().st_size > 0:
        return path
    return None


def fetch_url(url: str, inbox=None) -> str:
    """Download url once into the inbox cache and return the local file path."""
    url = str(url).strip()
    inbox = Path(inbox or default_inbox())
    inbox.mkdir(parents=True, exist_ok=True)
    reuse = os.environ.get("SENSES_URL_CACHE", "1").strip().lower() not in ("0", "false", "no")
    if reuse:
        hit = _cached(inbox, url)
        if hit:
            return str(hit)
    key = _key(url)
    part = inbox / f"url-{key}.{os.getpid()}.part"
    meta_path = inbox / f"url-{key}.json"
    limit = _max_bytes()
    timeout = _timeout()
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    head, ctype, final_url, total = b"", "", url, 0
    try:
        try:
            resp = urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as exc:
            raise ValueError(f"The link answered HTTP {exc.code} {exc.reason or ''}: {url}".replace("  ", " ")) from None
        except (socket.timeout, TimeoutError):
            raise ValueError(f"Timed out after {timeout:g}s fetching the link: {url}") from None
        except urllib.error.URLError as exc:
            raise ValueError(f"Could not fetch the link ({exc.reason}): {url}") from None
        with resp:
            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype in HTML_TYPES:
                raise ValueError(WEBPAGE_HINT)
            final_url = resp.geturl() or url
            with open(part, "wb") as fh:
                while True:
                    try:
                        chunk = resp.read(1 << 18)
                    except (socket.timeout, TimeoutError):
                        raise ValueError(f"Timed out reading the link after {timeout:g}s: {url}") from None
                    if not chunk:
                        break
                    if not head:
                        head = bytes(chunk[:64])
                    total += len(chunk)
                    if total > limit:
                        raise ValueError(f"The link is larger than the {limit / 1_000_000:g} MB URL limit "
                                         f"(raise SENSES_URL_MAX_MB to allow more): {url}")
                    fh.write(chunk)
        if total == 0:
            raise ValueError(f"The link returned an empty body: {url}")
        ext = extension_for(ctype, head, final_url, url)
        if not ext:
            raise ValueError(f"{KIND_HINT} (Content-Type: {ctype or 'none'})")
        target = inbox / f"{_display_stem(url)}-{key}{ext}"
        os.replace(part, target)
        meta = {"url": url, "final_url": final_url, "content_type": ctype, "ext": ext, "size": total,
                "fetched": time.time(), "path": str(target)}
        meta_path.write_text(json.dumps(meta, indent=1), encoding="utf-8")
        return str(target)
    finally:
        try:
            if part.exists():
                part.unlink()
        except OSError:
            pass
