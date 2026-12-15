"""The HTTP API + panel service against the mock Gemini (no network)."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import httpclient as requests  # stdlib transport: senses runs without third-party packages

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import server  # noqa: E402
import mock_gemini  # noqa: E402
from test_core import _make_clip  # noqa: E402


class ServerApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="senses-srv-"))
        self.mock = mock_gemini.MockGemini()
        self.state = self.tmp / "state"
        self.httpd, self.hub = server.build(self.state, 0)
        self.hub.engine.tick_s = 0.05
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.clip = _make_clip(self.tmp)
        r = requests.post(self.base + "/api/config", json={
            "api_key": "test-key-1234", "base_url": self.mock.url, "poll_schedule_s": [0.05, 0.05],
            "max_first_wait_s": 0.05, "min_cooldown_s": 0.3, "retry_delays_s": [0.2, 0.2, 0.2],
            "background_threshold_tokens": 10 ** 9, "deep_poll_schedule_s": [0.05, 0.05, 0.05]})
        self.assertEqual(r.status_code, 200)

    def tearDown(self):
        self.hub.engine.stop()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.mock.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_state_and_pulse(self):
        s = requests.get(self.base + "/api/state").json()
        self.assertTrue(s["config"]["has_key"])
        self.assertNotIn("api_key", s["config"])
        self.assertEqual(s["config"]["key_hint"], "••••1234")
        self.assertEqual(len(s["models"]), 6)
        hy = next(m for m in s["models"] if m["id"] == "gemini-4-hydrogen")
        self.assertEqual(hy["limits"]["rpd"], 20)
        self.assertEqual(hy["used"]["rpd"], 0)
        p = requests.get(self.base + "/api/pulse")
        self.assertEqual(p.headers.get("Access-Control-Allow-Origin"), "*")
        self.assertTrue(p.json()["ok"])

    def test_media_meta_plan_and_job_lifecycle(self):
        meta = requests.get(self.base + "/api/media/meta", params={"path": str(self.clip)}).json()
        self.assertEqual(meta["kind"], "video")
        self.assertAlmostEqual(meta["duration"], 2.0, delta=0.2)
        self.assertTrue(meta["poster_url"])
        plan = requests.post(self.base + "/api/plan", json={"media_path": str(self.clip), "intent": "watch", "tier": "deep"}).json()
        self.assertTrue(plan["summary"]["feasible"])
        self.assertEqual(plan["summary"]["model"], "gemini-4-hydrogen")
        job = requests.post(self.base + "/api/jobs", json={"media_path": str(self.clip), "intent": "watch", "tier": "deep"}).json()["job"]
        deadline = time.time() + 25
        detail = None
        while time.time() < deadline:
            detail = requests.get(self.base + f"/api/jobs/{job['id']}").json()
            if detail["status"] in ("done", "failed", "partial", "cancelled"):
                break
            time.sleep(0.1)
        self.assertEqual(detail["status"], "done")
        self.assertIn("## Synopsis", detail["units"][0]["text"])
        self.assertEqual(detail["units"][0]["model"], "gemini-4-hydrogen")
        self.assertIn("Timeline", detail["units"][0]["request"]["input"][1]["text"])
        raw = requests.get(self.base + f"/api/jobs/{job['id']}/raw/0")
        self.assertEqual(raw.status_code, 200)
        self.assertIn("model_output", raw.text)
        thumb = requests.get(self.base + meta["poster_url"])
        self.assertEqual(thumb.status_code, 200)
        self.assertTrue(thumb.headers["Content-Type"].startswith("image/"))
        # state now shows the usage
        s = requests.get(self.base + "/api/state").json()
        hy = next(m for m in s["models"] if m["id"] == "gemini-4-hydrogen")
        self.assertGreaterEqual(hy["used"]["rpd"], 1)
        self.assertGreaterEqual(s["totals"]["requests_today"], 1)
        self.assertEqual(s["jobs"][0]["id"], job["id"])
        # delete
        self.assertEqual(requests.delete(self.base + f"/api/jobs/{job['id']}").status_code, 200)
        self.assertEqual(requests.get(self.base + f"/api/jobs/{job['id']}").status_code, 404)

    def test_upload_endpoint_and_errors(self):
        name = "my clip.mp4"
        r = requests.put(self.base + "/api/upload", params={"name": name}, data=self.clip.read_bytes())
        self.assertEqual(r.status_code, 200)
        out = r.json()
        self.assertTrue(Path(out["path"]).exists())
        self.assertEqual(out["size"], self.clip.stat().st_size)
        bad = requests.post(self.base + "/api/jobs", json={"media_path": str(self.tmp / "nope.mp4"), "intent": "watch"})
        self.assertEqual(bad.status_code, 400)
        self.assertIn("error", bad.json())
        self.assertEqual(requests.get(self.base + "/api/jobs/nope").status_code, 404)
        self.assertEqual(requests.get(self.base + "/api/thumb/../../config.json").status_code, 404)
        self.assertEqual(requests.get(self.base + "/").status_code, 200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
