"""In-process mock of the Gemini Files + Interactions API for tests (no network, no key)."""
from __future__ import annotations

import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TEXT = "## Synopsis\nA mock video of a test pattern.\n\n## Timeline\n- `[00:00]` Mock entry.\n"


class MockGemini:
    def __init__(self):
        self.calls = []
        self.uploads = 0
        self.files = {}
        self.interactions = {}
        self.poll_delay = 0            # polls answered in_progress before completing
        self.quota_429 = {}            # model -> how many 429s to answer first
        self.fail_first = set()        # models that answer 503 once
        self.input_tokens = 1234
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _json(self, code, obj, headers=None):
                body = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                path = urllib.parse.urlsplit(self.path).path
                raw = self.rfile.read(n) if n else b""
                if path == "/upload/v1beta/files":
                    outer.calls.append(("upload_start",))
                    outer.uploads += 1
                    fid = f"files/mock{outer.uploads}"
                    port = self.server.server_address[1]
                    self._json(200, {"ok": True},
                               {"x-goog-upload-url": f"http://127.0.0.1:{port}/upload_session/{fid}"})
                elif path.startswith("/upload_session/"):
                    fid = path.rsplit("/", 1)[-1]
                    outer.files[fid] = {"name": fid, "uri": f"http://127.0.0.1:{self.server.server_address[1]}/v1beta/{fid}",
                                        "mimeType": "application/octet-stream", "state": "ACTIVE", "bytes": len(raw)}
                    outer.calls.append(("upload_finish", fid, len(raw)))
                    self._json(200, {"file": outer.files[fid]})
                elif path == "/v1beta/interactions":
                    body = json.loads(raw or b"{}")
                    model = body.get("model")
                    outer.calls.append(("create", model, body))
                    if outer.quota_429.get(model, 0) > 0:
                        outer.quota_429[model] -= 1
                        return self._json(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                                                          "message": "mock quota exceeded"}}, {"retry-after": "0.1"})
                    if model in outer.fail_first:
                        outer.fail_first.discard(model)
                        return self._json(503, {"error": {"code": 503, "status": "UNAVAILABLE",
                                                          "message": "mock unavailable"}})
                    iid = f"int_{len(outer.interactions) + 1}"
                    text = f"{TEXT}\n(mock {model} · {len(body.get('input') or [])} item(s))"
                    usage = {"total_input_tokens": outer.input_tokens, "total_output_tokens": 120,
                             "total_tokens": outer.input_tokens + 120}
                    if body.get("background"):
                        outer.interactions[iid] = {"polls": 0, "text": text, "usage": usage}
                        return self._json(200, {"id": iid, "status": "in_progress"})
                    self._json(200, {"id": iid, "status": "completed", "usage": usage,
                                     "outputs": [{"type": "text", "text": text}],
                                     "steps": [{"type": "model_output", "content": [{"type": "text", "text": text}]}]})
                else:
                    self._json(404, {"error": {"message": "not found"}})

            def do_GET(self):
                path = urllib.parse.urlsplit(self.path).path
                if path.startswith("/v1beta/interactions/"):
                    iid = path.rsplit("/", 1)[-1]
                    it = outer.interactions.get(iid)
                    if not it:
                        return self._json(404, {"error": {"message": "no such interaction"}})
                    outer.calls.append(("poll", iid))
                    it["polls"] += 1
                    if it["polls"] <= outer.poll_delay:
                        return self._json(200, {"id": iid, "status": "in_progress"})
                    return self._json(200, {"id": iid, "status": "completed", "usage": it["usage"],
                                            "steps": [{"type": "model_output",
                                                       "content": [{"type": "text", "text": it["text"]}]}]})
                if path.startswith("/v1beta/files/"):
                    f = outer.files.get(path[len("/v1beta/"):])
                    return self._json(200, f) if f else self._json(404, {"error": {"message": "no file"}})
                self._json(404, {"error": {"message": "not found"}})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
