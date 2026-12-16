"""Offline tests: quota maths, planner, text extraction, and the engine against a mock Gemini."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import gemini, media, models, planner, prompts, quota, store as st  # noqa: E402
from core.engine import Engine  # noqa: E402
import mock_gemini  # noqa: E402

NOW = 1_800_100_000.0
LIM = {"rpm": 5, "tpm": 250_000, "rpd": 20}


class QuotaTests(unittest.TestCase):
    def test_rpm_window_and_slot(self):
        led = quota.Ledger()
        led.send("m", est=100_000, ts=NOW)
        led.send("m", est=100_000, ts=NOW + 5)
        att = led.for_model("m")
        self.assertEqual(quota.usage(att, NOW + 6)["rpm"], 2)
        slot = quota.earliest_slot(att, {"rpm": 2, "tpm": 250_000, "rpd": 20}, NOW + 6, 10_000)
        self.assertTrue(slot["feasible"])
        self.assertAlmostEqual(slot["at"], NOW + 60.001, delta=0.05)
        self.assertEqual(slot["reason"], "rpm")
        later = quota.earliest_slot(att, {"rpm": 2, "tpm": 250_000, "rpd": 20}, NOW + 61, 10_000)
        self.assertEqual(later["reason"], "now")

    def test_tpm_reservation_then_reconcile(self):
        led = quota.Ledger()
        led.send("m", est=236_000, ts=NOW)                     # in flight: reserved
        slot = quota.earliest_slot(led.for_model("m"), LIM, NOW + 1, 236_000)
        self.assertEqual(slot["reason"], "tpm")
        self.assertGreater(slot["wait"], 58)
        led.end(led.order[0], True, tokens_in=200_000, tokens_out=500)
        self.assertEqual(quota.usage(led.for_model("m"), NOW + 2)["tpm"], 200_000)

    def test_failed_request_counts_as_request_not_tokens(self):
        led = quota.Ledger()
        rid = led.send("m", est=236_000, ts=NOW)
        led.end(rid, False, status=429)
        used = quota.usage(led.for_model("m"), NOW + 1)
        self.assertEqual(used["rpm"], 1)
        self.assertEqual(used["tpm"], 0)
        self.assertEqual(used["rpd"], 1)

    def test_rpd_exhausted_waits_for_pacific_midnight(self):
        led = quota.Ledger()
        for i in range(2):
            led.send("m", est=1000, ts=NOW - 3600 + i)
        slot = quota.earliest_slot(led.for_model("m"), {"rpm": 5, "tpm": 250_000, "rpd": 2}, NOW, 1000)
        self.assertFalse(slot["feasible"])
        self.assertEqual(slot["reason"], "rpd")
        self.assertAlmostEqual(slot["at"], quota.next_reset(NOW), delta=1.0)
        self.assertGreater(slot["at"], NOW)

    def test_simulate_sequential_chunks(self):
        sim = quota.simulate([], LIM, NOW, [236_000, 236_000, 236_000], lambda t: 60)
        self.assertTrue(sim["feasible"])
        self.assertEqual([round(s - NOW) for s in sim["starts"]], [0, 60, 120])
        self.assertEqual(round(sim["eta_s"]), 180)
        too_big = quota.simulate([], LIM, NOW, [300_000], None)
        self.assertFalse(too_big["feasible"])
        self.assertEqual(too_big["reason"], "too_large")

    def test_polls_count_when_enabled(self):
        led = quota.Ledger()
        led.send("m", est=0, kind="poll", ts=NOW)
        led.send("m", est=0, kind="poll", ts=NOW + 1)
        self.assertEqual(quota.usage(led.for_model("m"), NOW + 2, True)["rpm"], 2)
        self.assertEqual(quota.usage(led.for_model("m"), NOW + 2, False)["rpm"], 0)


class PlannerTests(unittest.TestCase):
    def test_40_minute_video_token_plans(self):
        cfg = dict(st.DEFAULTS)
        led = quota.Ledger()
        video = {"kind": "video", "duration": 2400.0, "has_audio": True, "hash": "x"}
        audio = {"kind": "audio", "duration": 2400.0, "hash": "y"}
        opts = {"tier": "deep", "model": "auto", "mode": "static", "resolution": "low"}
        s = planner.summary(planner.evaluate(video, "watch", "", opts, cfg, led, NOW))
        self.assertEqual(s["model"], "gemini-4-hydrogen")
        self.assertEqual(s["chunk_count"], 1)
        self.assertGreater(s["total_est"], 235_000)
        self.assertLess(s["total_est"], 240_000)
        s = planner.summary(planner.evaluate(video, "watch", "", {**opts, "resolution": "high"}, cfg, led, NOW))
        self.assertEqual(s["chunk_count"], 3)
        s = planner.summary(planner.evaluate(video, "listen", "", {**opts, "mode": "auto"}, cfg, led, NOW))
        self.assertEqual(s["send_kind"], "audio")
        self.assertLess(s["total_est"], 80_000)
        s = planner.summary(planner.evaluate(video, "watch", "", {**opts, "mode": "auto"}, cfg, led, NOW))
        self.assertEqual(s["mode"], "agentic")
        self.assertLess(s["total_est"], 130_000)
        s = planner.summary(planner.evaluate(audio, "transcribe", "", {**opts, "mode": "auto"}, cfg, led, NOW))
        self.assertEqual(s["model"], "gemini-transcribe-1")
        self.assertEqual(s["chunk_count"], 1)
        self.assertAlmostEqual(s["total_est"], 60_300, delta=60)

    def test_deep_pool_spills_over_then_waits(self):
        cfg = dict(st.DEFAULTS)
        led = quota.Ledger()
        video = {"kind": "video", "duration": 2400.0, "has_audio": True, "hash": "x"}
        opts = {"tier": "deep", "model": "auto", "mode": "static", "resolution": "low"}
        chosen = []
        for _ in range(3):
            s = planner.summary(planner.evaluate(video, "watch", "", opts, cfg, led, NOW))
            chosen.append(s["model"])
            led.send(s["model"], est=s["total_est"], ts=NOW)
            led.end(led.order[-1], True, tokens_in=s["total_est"], tokens_out=1000)
        self.assertEqual(chosen, ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash"])
        s = planner.summary(planner.evaluate(video, "watch", "", opts, cfg, led, NOW))
        self.assertEqual(s["model"], "gemini-4-hydrogen")
        self.assertAlmostEqual(s["starts_in_s"], 60.0, delta=1.5)

    def test_low_video_is_not_split_by_high_estimate(self):
        cfg = dict(st.DEFAULTS)
        led = quota.Ledger()
        video = {"kind": "video", "duration": 1800.0, "has_audio": True, "hash": "x"}
        s = planner.summary(planner.evaluate(video, "watch", "", {"tier": "scan", "model": "auto", "mode": "static",
                                                                  "resolution": "low"}, cfg, led, NOW))
        self.assertEqual(s["model"], "gemini-3.5-flash-lite")
        self.assertEqual(s["chunk_count"], 1)


class GeminiHelpersTests(unittest.TestCase):
    def test_extract_text_shapes(self):
        shapes = [{"outputs": [{"type": "text", "text": "hello"}]},
                  {"steps": [{"type": "thought"}, {"type": "model_output", "content": [{"type": "text", "text": "hello"}]}]},
                  {"output_text": "hello"}]
        for resp in shapes:
            self.assertEqual(gemini.extract_text(resp), "hello")

    def test_parse_usage(self):
        u = gemini.parse_usage({"usage": {"total_input_tokens": 100, "total_output_tokens": 20,
                                          "total_thought_tokens": 5, "total_tool_use_tokens": 7}})
        self.assertEqual((u["tokens_in"], u["tokens_out"], u["thought"], u["tool"]), (100, 20, 5, 7))

    def test_prompt_recipe_has_sections_and_chunk_note(self):
        p = prompts.build("watch", "the demo", {"index": 1, "count": 3, "start": 800, "end": 1600})
        self.assertIn("## Timeline", p["text"])
        self.assertIn("excerpt 2 of 3", p["text"])
        self.assertIn("13:50", p["text"])
        self.assertEqual(prompts.build("transcribe")["text"], "")


def _make_clip(tmp: Path) -> Path:
    ff, _ = media.tools()
    if not ff:
        raise unittest.SkipTest("ffmpeg not available")
    out = tmp / "clip.mp4"
    import subprocess
    subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                    "-i", "testsrc=size=160x120:rate=10:duration=2", "-f", "lavfi",
                    "-i", "sine=frequency=440:duration=2", "-shortest", "-c:v", "libx264",
                    "-preset", "ultrafast", "-c:a", "aac", str(out)], check=True)
    return out


class EngineMockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="senses-test-"))
        self.mock = mock_gemini.MockGemini()
        self.store = st.Store(self.tmp / "state")
        self.store.patch_config({
            "api_key": "test-key-1234", "base_url": self.mock.url, "poll_schedule_s": [0.05, 0.05, 0.05],
            "max_first_wait_s": 0.05, "foreground_timeout_s": 10, "min_cooldown_s": 0.3,
            "retry_delays_s": [0.2, 0.2, 0.2], "tick_s": 0.05, "background_threshold_tokens": 10 ** 9,
            "deep_poll_schedule_s": [0.05, 0.05, 0.05],
        })
        self.engine = Engine(self.store)
        self.engine.tick_s = 0.05
        self.engine.start()
        self.clip = _make_clip(self.tmp)

    def tearDown(self):
        self.engine.stop()
        self.mock.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def wait(self, jid, timeout=20):
        deadline = time.time() + timeout
        while time.time() < deadline:
            d = self.engine.job_detail(jid)
            if d and d["status"] in ("done", "partial", "failed", "cancelled"):
                return d
            time.sleep(0.05)
        self.fail(f"job {jid} did not finish: {json.dumps(self.engine.public_job(self.engine.jobs[jid]))[:400]}")

    def test_foreground_job_completes_and_reuses_upload(self):
        job = self.engine.submit({"media_path": str(self.clip), "intent": "watch", "tier": "scan"})
        self.assertEqual(job["intent"], "watch")
        done = self.wait(job["id"])
        self.assertEqual(done["status"], "done")
        unit = done["units"][0]
        self.assertEqual(unit["status"], "done")
        self.assertIn("## Synopsis", unit["text"])
        self.assertEqual(unit["request"]["model"], "gemini-3.5-flash-lite")
        self.assertEqual(unit["request"]["input"][0]["type"], "video")
        self.assertEqual(unit["request"]["input"][0]["mime_type"], "video/mp4")
        self.assertEqual(unit["execution"], "foreground")
        self.assertEqual(done["usage"]["tokens_in"], 1234)
        self.assertEqual(self.mock.uploads, 1)
        job2 = self.engine.submit({"media_path": str(self.clip), "intent": "watch", "tier": "scan"})
        self.assertEqual(self.wait(job2["id"])["status"], "done")
        self.assertEqual(self.mock.uploads, 1)                 # second job reused the uploaded file
        used = quota.usage(self.engine.ledger.for_model("gemini-3.5-flash-lite"), time.time(), True)
        self.assertEqual(used["rpd"], 2)
        self.assertEqual(used["tpm"], 2468)

    def test_deep_models_go_straight_to_background(self):
        job = self.engine.submit({"media_path": str(self.clip), "intent": "watch", "tier": "deep"})
        done = self.wait(job["id"])
        self.assertEqual(done["status"], "done")
        self.assertEqual(done["units"][0]["model"], "gemini-4-hydrogen")
        self.assertEqual(done["units"][0]["execution"], "background")

    def test_background_job_polls_and_counts_polls(self):
        self.store.patch_config({"background_threshold_tokens": 1, "deep_poll_schedule_s": [0.05, 0.05]})
        self.mock.poll_delay = 1
        job = self.engine.submit({"media_path": str(self.clip), "intent": "watch", "tier": "deep"})
        done = self.wait(job["id"], 25)
        self.assertEqual(done["status"], "done")
        unit = done["units"][0]
        self.assertEqual(unit["execution"], "background")
        self.assertGreaterEqual(unit["poll_count"], 2)
        self.assertTrue(unit["interaction_id"])
        polls = [a for a in self.engine.ledger.snapshot() if a["kind"] == "poll"]
        self.assertGreaterEqual(len(polls), 2)

    def test_429_fails_over_to_the_next_deep_pool(self):
        self.mock.quota_429["gemini-4-hydrogen"] = 1
        job = self.engine.submit({"media_path": str(self.clip), "intent": "watch", "tier": "deep"})
        done = self.wait(job["id"], 25)
        self.assertEqual(done["status"], "done")
        self.assertNotEqual(done["units"][0]["model"], "gemini-4-hydrogen")
        failed = [a for a in self.engine.ledger.snapshot() if a["ended"] and not a["ok"]]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["status"], 429)

    def test_503_is_retried_on_the_same_model(self):
        self.mock.fail_first.add("gemini-4-hydrogen")
        job = self.engine.submit({"media_path": str(self.clip), "intent": "watch", "tier": "deep"})
        done = self.wait(job["id"], 25)
        self.assertEqual(done["status"], "done")
        self.assertEqual(done["units"][0]["model"], "gemini-4-hydrogen")
        creates = [c for c in self.mock.calls if c[0] == "create" and c[1] == "gemini-4-hydrogen"]
        self.assertEqual(len(creates), 2)

    def test_listen_on_video_extracts_audio(self):
        job = self.engine.submit({"media_path": str(self.clip), "intent": "listen"})
        done = self.wait(job["id"])
        self.assertEqual(done["status"], "done")
        item = done["units"][0]["request"]["input"][0]
        self.assertEqual(item["type"], "audio")
        self.assertEqual(item["mime_type"], "audio/mp3")

    def test_transcribe_uses_transcribe_model_with_audio_only(self):
        job = self.engine.submit({"media_path": str(self.clip), "intent": "transcribe"})
        done = self.wait(job["id"])
        self.assertEqual(done["status"], "done")
        unit = done["units"][0]
        self.assertEqual(unit["model"], "gemini-transcribe-1")
        self.assertEqual(len(unit["request"]["input"]), 1)
        self.assertEqual(unit["request"]["system_instruction"], "")
        self.assertEqual(unit["request"]["input"][0]["type"], "audio")

    def test_missing_key_fails_clearly(self):
        self.store.patch_config({"api_key": ""})
        job = self.engine.submit({"media_path": str(self.clip), "intent": "watch", "tier": "deep"})
        done = self.wait(job["id"])
        self.assertEqual(done["status"], "failed")
        self.assertIn("API key", done["error"])


class UrlIngestTests(unittest.TestCase):
    """URL intake: one cached download into inbox, kind from type/URL/bytes, GIF as motion."""

    @classmethod
    def setUpClass(cls):
        import subprocess
        ff, _ = media.tools()
        if not ff:
            raise unittest.SkipTest("ffmpeg not available")
        cls.tmp = Path(tempfile.mkdtemp(prefix="senses-url-test-"))
        cls.anim = cls.tmp / "anim.gif"
        cls.still = cls.tmp / "still.gif"
        subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                        "-i", "testsrc=size=160x120:rate=10:duration=1", str(cls.anim)], check=True)
        subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                        "-i", "testsrc=size=160x120:rate=1:duration=0.04", "-frames:v", "1", str(cls.still)], check=True)
        cls.hits = {}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                cls.hits[self.path] = cls.hits.get(self.path, 0) + 1
                routes = {"/anim.gif": (cls.anim, "image/gif"), "/still.gif": (cls.still, "image/gif"),
                          "/octet": (cls.anim, "application/octet-stream"), "/page": (None, "text/html"),
                          "/empty": (None, "video/mp4")}
                if self.path not in routes:
                    self.send_response(404)
                    self.end_headers()
                    return
                path, ctype = routes[self.path]
                body = b"<html><body>hi</body></html>" if self.path == "/page" else (b"" if path is None else Path(path).read_bytes())
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls._old_state = os.environ.get("SENSES_STATE")
        os.environ["SENSES_STATE"] = str(cls.tmp / "state")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        if cls._old_state is None:
            os.environ.pop("SENSES_STATE", None)
        else:
            os.environ["SENSES_STATE"] = cls._old_state
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_animated_gif_url_is_cached_and_treated_as_motion(self):
        url = self.base + "/anim.gif"
        rec = media.media_record(url)
        self.assertEqual((rec["kind"], rec["ext"], rec["mime"]), ("video", ".gif", "image/gif"))
        self.assertGreater(rec["duration"], 0.5)
        self.assertEqual((rec["width"], rec["height"]), (160, 120))
        self.assertTrue(Path(rec["path"]).exists())
        self.assertIn("state", str(rec["path"]))
        again = media.media_record(url)
        self.assertEqual(again["hash"], rec["hash"])
        self.assertEqual(self.hits["/anim.gif"], 1)              # cache hit: one download in total

    def test_gif_is_converted_to_mp4_for_upload(self):
        rec = media.media_record(self.base + "/anim.gif")
        store = st.Store(self.tmp / "store")
        path, mime = media.prepare_unit(store, rec, "video", 0, 0, rec["duration"], True)
        self.assertEqual(mime, "video/mp4")
        self.assertTrue(path.endswith(".mp4"))
        self.assertGreater(Path(path).stat().st_size, 0)
        self.assertGreater(media.probe(path)["duration"], 0.5)

    def test_still_gif_is_sent_as_an_image(self):
        rec = media.media_record(self.base + "/still.gif")
        self.assertEqual((rec["kind"], rec["mime"]), ("image", "image/gif"))

    def test_extension_falls_back_to_first_bytes(self):
        rec = media.media_record(self.base + "/octet")
        self.assertEqual((rec["ext"], rec["kind"]), (".gif", "video"))

    def test_html_page_is_refused_with_a_hint(self):
        with self.assertRaises(ValueError) as ctx:
            media.media_record(self.base + "/page")
        self.assertIn("web page", str(ctx.exception))
        self.assertIn("dons links", str(ctx.exception))

    def test_http_error_and_empty_body_are_clear(self):
        with self.assertRaises(ValueError) as ctx:
            media.media_record(self.base + "/missing")
        self.assertIn("404", str(ctx.exception))
        with self.assertRaises(ValueError) as ctx:
            media.media_record(self.base + "/empty")
        self.assertIn("empty", str(ctx.exception).lower())

    def test_plan_payload_resolves_a_url_to_its_cached_file(self):
        import senses

        class Args:
            file = self.base + "/anim.gif"

        payload = senses.plan_payload(Args())
        self.assertTrue(Path(payload["media_path"]).exists())
        self.assertNotIn("http", payload["media_path"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
