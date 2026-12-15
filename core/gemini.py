"""Minimal REST client for the Gemini Interactions API and Files API.

Endpoints (from the AI Studio docs, Dec 2026):
  POST {base}/v1beta/interactions            create an interaction (or background: true)
  GET  {base}/v1beta/interactions/{id}       poll one
  POST {base}/upload/v1beta/files            resumable upload, start
  POST {upload_url}                          upload bytes with X-Goog-Upload-Command: upload, finalize
  GET  {base}/v1beta/files/{id}              file state (PROCESSING -> ACTIVE)
"""
from __future__ import annotations

import json
import os
import time

from . import httpclient as requests


class GeminiError(Exception):
    def __init__(self, status, message, code="", retry_after=None, raw=None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code or ""
        self.retry_after = retry_after
        self.raw = raw

    @property
    def kind(self) -> str:
        s = self.status
        c = self.code.upper()
        m = self.message.upper()
        if s in (401, 403) or "API_KEY" in c or "API_KEY" in m or "PERMISSION" in c:
            return "auth"
        if s == 429 or "RESOURCE_EXHAUSTED" in c or "QUOTA" in c or "RATE" in c:
            return "quota"
        if s in (400, 404):
            return "bad_request"
        if c in ("TIMEOUT", "NETWORK") or s == 0:
            return "network"
        if s and s >= 500:
            return "unavailable"
        return "error"

    def short(self) -> str:
        return f"{self.status or ''} {self.code} {self.message}".strip()[:400]


def _error_from(r) -> GeminiError:
    msg = (r.text or "")[:400]
    code = ""
    try:
        data = r.json()
        err = data.get("error") if isinstance(data, dict) else None
        if isinstance(err, dict):
            msg = err.get("message") or msg
            code = err.get("status") or ""
        elif isinstance(err, str):
            msg = err
    except Exception:
        pass
    retry_after = None
    try:
        if r.headers.get("retry-after"):
            retry_after = float(r.headers["retry-after"])
    except Exception:
        retry_after = None
    return GeminiError(r.status_code, msg, code, retry_after, (r.text or "")[:2000])


def extract_text(resp: dict) -> str:
    """Final answer text from an Interaction, across the shapes the API has used."""
    out = []
    outputs = resp.get("outputs")
    if isinstance(outputs, list):
        for item in outputs:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict) and item.get("type") in ("text", None):
                if isinstance(item.get("text"), str):
                    out.append(item["text"])
    if not out:
        for step in resp.get("steps") or []:
            if not isinstance(step, dict) or step.get("type") != "model_output":
                continue
            content = step.get("content")
            if isinstance(content, str):
                out.append(content)
            elif isinstance(content, list):
                for c in content:
                    if isinstance(c, dict) and c.get("type") == "text" and isinstance(c.get("text"), str):
                        out.append(c["text"])
    if not out and isinstance(resp.get("output_text"), str):
        out.append(resp["output_text"])
    return "\n".join(x for x in out if x).strip()


def parse_usage(resp: dict) -> dict:
    u = resp.get("usage") if isinstance(resp.get("usage"), dict) else {}

    def num(*keys):
        for k in keys:
            v = u.get(k)
            if isinstance(v, (int, float)):
                return int(v)
        return 0

    tin = num("total_input_tokens", "input_tokens", "prompt_tokens")
    tout = num("total_output_tokens", "output_tokens", "candidates_tokens")
    thought = num("total_thought_tokens", "thought_tokens")
    tool = num("total_tool_use_tokens", "tool_use_tokens")
    total = num("total_tokens") or (tin + tout + thought + tool)
    return {"tokens_in": tin, "tokens_out": tout, "thought": thought, "tool": tool, "total": total}


class Gemini:
    def __init__(self, cfg: dict):
        self.base = (cfg.get("base_url") or "https://generativelanguage.googleapis.com").rstrip("/")
        self.key = cfg.get("api_key") or ""
        self.rev = cfg.get("api_revision") or "2026-05-20"
        self.s = requests.Session()

    def _json_headers(self) -> dict:
        return {"x-goog-api-key": self.key, "Content-Type": "application/json", "Api-Revision": self.rev}

    def upload(self, path: str, mime: str, display_name: str) -> dict:
        """Resumable upload; returns the file resource (name, uri, state)."""
        size = os.path.getsize(path)
        url = f"{self.base}/upload/v1beta/files"
        headers = {"x-goog-api-key": self.key, "X-Goog-Upload-Protocol": "resumable",
                   "X-Goog-Upload-Command": "start",
                   "X-Goog-Upload-Header-Content-Length": str(size),
                   "X-Goog-Upload-Header-Content-Type": mime, "Content-Type": "application/json"}
        try:
            r = self.s.post(url, headers=headers, json={"file": {"display_name": display_name[:200]}},
                            timeout=(20, 60))
        except requests.Timeout as exc:
            raise GeminiError(0, f"upload start timed out: {exc}", "TIMEOUT") from None
        except requests.RequestException as exc:
            raise GeminiError(0, f"network error: {exc}", "NETWORK") from None
        if r.status_code >= 400:
            raise _error_from(r)
        upload_url = r.headers.get("x-goog-upload-url") or r.headers.get("X-Goog-Upload-URL")
        if not upload_url:
            raise GeminiError(500, "Files API returned no upload URL.", "NO_UPLOAD_URL", raw=r.text[:500])
        try:
            with open(path, "rb") as fh:
                r2 = self.s.post(upload_url, data=fh, headers={
                    "Content-Length": str(size), "X-Goog-Upload-Offset": "0",
                    "X-Goog-Upload-Command": "upload, finalize"}, timeout=(20, 900))
        except requests.Timeout as exc:
            raise GeminiError(0, f"upload timed out: {exc}", "TIMEOUT") from None
        except requests.RequestException as exc:
            raise GeminiError(0, f"network error during upload: {exc}", "NETWORK") from None
        if r2.status_code >= 400:
            raise _error_from(r2)
        try:
            data = r2.json()
        except Exception:
            raise GeminiError(500, "Files API returned a non-JSON upload response.", "BAD_UPLOAD", raw=r2.text[:500])
        return data.get("file") if isinstance(data.get("file"), dict) else data

    def file_info(self, name: str) -> dict:
        url = f"{self.base}/v1beta/{name}"
        try:
            r = self.s.get(url, headers={"x-goog-api-key": self.key}, timeout=(20, 60))
        except requests.RequestException as exc:
            raise GeminiError(0, f"network error: {exc}", "NETWORK") from None
        if r.status_code >= 400:
            raise _error_from(r)
        data = r.json()
        return data.get("file") if isinstance(data.get("file"), dict) else data

    def wait_active(self, file: dict, timeout: float = 900) -> dict:
        t0 = time.time()
        cur = file
        while True:
            state = str(cur.get("state") or cur.get("fileState") or "ACTIVE").upper()
            if state in ("ACTIVE", ""):
                return cur
            if state in ("FAILED", "ERROR"):
                raise GeminiError(500, "The Files API could not process this file (state FAILED).", "FILE_FAILED",
                                  raw=json.dumps(cur)[:800])
            if time.time() - t0 > timeout:
                raise GeminiError(504, "Timed out waiting for the uploaded file to become ACTIVE.", "TIMEOUT")
            if not cur.get("name"):
                return cur
            time.sleep(2.0 if time.time() - t0 < 20 else 5.0)
            cur = self.file_info(cur["name"])

    def create(self, payload: dict, timeout=None) -> dict:
        url = f"{self.base}/v1beta/interactions"
        t = timeout if isinstance(timeout, tuple) else (20, timeout or 300)
        try:
            r = self.s.post(url, headers=self._json_headers(), json=payload, timeout=t)
        except requests.Timeout as exc:
            raise GeminiError(0, f"request timed out after {t[1]}s: {exc}", "TIMEOUT") from None
        except requests.RequestException as exc:
            raise GeminiError(0, f"network error: {exc}", "NETWORK") from None
        if r.status_code >= 400:
            raise _error_from(r)
        try:
            return r.json()
        except Exception:
            raise GeminiError(500, "The API returned a non-JSON response.", "BAD_RESPONSE", raw=r.text[:800])

    def get(self, interaction_id: str) -> dict:
        url = f"{self.base}/v1beta/interactions/{interaction_id}"
        try:
            r = self.s.get(url, headers={"x-goog-api-key": self.key}, timeout=(20, 60))
        except requests.RequestException as exc:
            raise GeminiError(0, f"network error: {exc}", "NETWORK") from None
        if r.status_code >= 400:
            raise _error_from(r)
        return r.json()

    def delete(self, interaction_id: str) -> None:
        try:
            self.s.delete(f"{self.base}/v1beta/interactions/{interaction_id}",
                          headers={"x-goog-api-key": self.key}, timeout=(10, 20))
        except Exception:
            pass
