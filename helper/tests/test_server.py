import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

from meet_transcriber.config import Config, load_config
from meet_transcriber.constants import HELPER_HOST
from meet_transcriber.pipeline import Pipeline
from meet_transcriber.server import App, make_handler
from meet_transcriber.storage import Session, Store
from meet_transcriber.transcript import Segment, Transcript, format_segments
from meet_transcriber.transcribe import build_whisper_command, concat_wavs, convert_to_wav


class FakeTranscriber:
    def transcribe(self, wav_path, work_dir, log=None):
        self.wav_path = wav_path
        segments = [
            Segment(0, 1200, "Hello there"),
            Segment(4000, 5600, "Let's start the lesson"),
        ]
        return Transcript(segments=segments, text=format_segments(segments), source="fake")


class FakeNotion:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []

    def configured(self):
        return True

    def save(self, session, text, notes=None):
        from meet_transcriber.notion_api import NotionError, NotionSave

        self.calls.append({"meet": session.meet_url, "text": text, "notes": list(notes or [])})
        if self.fail:
            raise NotionError("Notion could not find that database.")
        return NotionSave(
            page_id="page",
            url="https://www.notion.so/page",
            student_name="Ada Lovelace",
            student_page_id="student-ada",
            status="New",
            title="Ada Lovelace - 16 Jul 2026",
        )


def fake_prepare(sources, wav_path, work_dir, log_fn):
    wav_path.write_bytes(b"RIFF" + b"\x00" * 60)
    return []


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = Config(
            port=0,
            host=HELPER_HOST,
            storage_dir=self.root / "lessons",
            models_dir=self.root / "models",
            retention_days=30,
            keep_wav=True,
            whisper_bin="whisper-cli",
            whisper_model="medium.en",
            ffmpeg_bin="ffmpeg",
            notion_token="secret_test",
            notion_transcripts_db_id="trans",
            notion_students_db_id="students",
            config_path=self.root / "config.json",
        )
        self.opened = []
        self.notion = FakeNotion()
        self.store = Store(self.config.storage_dir)
        self.pipeline = Pipeline(
            self.config,
            self.store,
            FakeTranscriber(),
            self.notion,
            prepare_audio=fake_prepare,
        )
        self.pipeline.chunk_wait_seconds = 0
        self.app = App(self.config, self.store, self.pipeline, open_folder=lambda path: self.opened.append(Path(path)))
        self.httpd = ThreadingHTTPServer((HELPER_HOST, 0), make_handler(self.app))
        self.app.bound_port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.pipeline.worker.shutdown()
        self.tmp.cleanup()

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.app.bound_port}{path}"

    def request(self, path, data=None, headers=None, method=None):
        req = urllib.request.Request(self.url(path), data=data, headers=headers or {}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                raw = response.read()
                return response.status, json.loads(raw.decode() or "null")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode()
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                payload = {"raw": raw}
            return exc.code, payload

    def test_binds_localhost_and_reports_health(self):
        self.assertEqual(self.httpd.server_address[0], "127.0.0.1")
        status, health = self.request("/health")
        self.assertEqual(status, 200)
        self.assertTrue(health["ok"])
        self.assertIn("model", health)
        self.assertIn("gpu", health)

    def test_blocks_foreign_origin(self):
        payload = json.dumps(
            {"meetUrl": "https://meet.google.com/abc-defg-hij", "startedAt": "2026-11-28T17:00:00Z"}
        ).encode()
        status, body = self.request(
            "/api/sessions",
            data=payload,
            headers={"Content-Type": "application/json", "Origin": "https://evil.example"},
            method="POST",
        )
        self.assertEqual(status, 403)
        self.assertIn("blocked", body["error"].lower())

    def test_record_transcribe_and_save(self):
        created = self._start()
        session_id = created["sessionId"]
        for index, blob in enumerate([b"chunk-a", b"chunk-b"]):
            status, body = self.request(
                f"/api/sessions/{session_id}/chunks",
                data=blob,
                headers={"Content-Type": "application/octet-stream", "X-Chunk-Index": str(index)},
                method="POST",
            )
            self.assertEqual(status, 200, body)
        # A retried chunk with the same bytes is accepted and not doubled.
        status, body = self.request(
            f"/api/sessions/{session_id}/chunks",
            data=b"chunk-a",
            headers={"Content-Type": "application/octet-stream", "X-Chunk-Index": "0"},
            method="POST",
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["audioBytes"], len(b"chunk-a") + len(b"chunk-b"))

        status, body = self.request(
            f"/api/sessions/{session_id}/finish",
            data=json.dumps({"endedAt": "2026-11-28T18:00:00Z", "expectedChunks": 2}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        self.assertEqual(status, 200)
        final = self._wait(session_id)
        self.assertEqual(final["status"], "done", final)
        self.assertEqual(final["notionStatus"], "saved")
        self.assertEqual(final["notionUrl"], "https://www.notion.so/page")
        self.assertEqual(final["studentName"], "Ada Lovelace")
        transcript = (self.store.folder(session_id) / "transcript.txt").read_text(encoding="utf-8")
        self.assertIn("[00:00:00] Hello there", transcript)
        self.assertIn("[00:00:04] Let's start the lesson", transcript)
        self.assertEqual(self.notion.calls[0]["meet"], "https://meet.google.com/abc-defg-hij")

    def test_gap_is_noted_and_notion_failure_keeps_the_transcript(self):
        self.notion.fail = True
        created = self._start()
        session_id = created["sessionId"]
        for index in (0, 2):
            status, _body = self.request(
                f"/api/sessions/{session_id}/chunks",
                data=f"part-{index}".encode(),
                headers={"X-Chunk-Index": str(index), "Content-Type": "application/octet-stream"},
                method="POST",
            )
            self.assertEqual(status, 200)
        self.request(
            f"/api/sessions/{session_id}/finish",
            data=json.dumps({"endedAt": "2026-11-28T18:00:00Z", "expectedChunks": 3}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        final = self._wait(session_id)
        self.assertEqual(final["status"], "done", final)
        self.assertEqual(final["notionStatus"], "error")
        self.assertTrue((self.store.folder(session_id) / "transcript.txt").is_file())
        self.assertTrue(any("chunk 1" in note for note in self.notion.calls[0]["notes"]))

    def test_token_is_required_when_configured(self):
        self.config.helper_token = "s3cret"
        status, body = self.request(
            "/api/sessions",
            data=json.dumps({"meetUrl": "https://meet.google.com/abc-defg-hij"}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        self.assertEqual(status, 401)
        status, body = self.request(
            "/api/sessions",
            data=json.dumps(
                {"meetUrl": "https://meet.google.com/abc-defg-hij", "startedAt": "2026-11-28T17:00:00Z"}
            ).encode(),
            headers={"Content-Type": "application/json", "X-Helper-Token": "s3cret"},
            method="POST",
        )
        self.assertEqual(status, 200, body)

    def test_second_recording_is_rejected(self):
        self._start()
        status, body = self.request(
            "/api/sessions",
            data=json.dumps(
                {"meetUrl": "https://meet.google.com/zzz-zzzz-zzz", "startedAt": "2026-11-28T19:00:00Z"}
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        self.assertEqual(status, 409, body)

    def _post_json(self, path, payload, headers=None):
        return self.request(
            path,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", **(headers or {})},
            method="POST",
        )

    def raw_get(self, path):
        with urllib.request.urlopen(self.url(path), timeout=5) as response:
            return response.status, response.read().decode()

    def test_get_settings_hides_secrets(self):
        status, raw = self.raw_get("/api/settings")
        self.assertEqual(status, 200)
        body = json.loads(raw)
        self.assertIn("settings", body)
        self.assertIn("readOnly", body)
        self.assertNotIn("secret_test", raw)
        self.assertNotIn('"trans"', raw)
        self.assertNotIn('"students"', raw)
        self.assertNotIn("notion_token", raw)
        self.assertNotIn("helper_token", raw)
        self.assertNotIn("_db_id", raw)
        self.assertIn("port", body["readOnly"])
        self.assertIn("notionConfigured", body["readOnly"])
        self.assertIn("models", body["readOnly"])

    def test_post_settings_mutates_config_and_persists(self):
        status, body = self._post_json(
            "/api/settings",
            {"retention_days": 45, "keep_wav": True, "whisper_threads": 4, "initial_prompt": "Piano lesson."},
        )
        self.assertEqual(status, 200, body)
        self.assertEqual(self.config.retention_days, 45)
        self.assertTrue(self.config.keep_wav)
        self.assertEqual(self.config.whisper_threads, 4)
        self.assertEqual(self.config.initial_prompt, "Piano lesson.")
        saved = json.loads((self.root / "config.json").read_text())
        self.assertEqual(saved["retention_days"], 45)
        self.assertEqual(saved["keep_wav"], True)
        self.assertEqual(saved["whisper_threads"], 4)
        self.assertNotIn("secret_test", json.dumps(saved))

    def test_post_settings_rejects_bad_input(self):
        status, body = self._post_json("/api/settings", {"no_such_key": 1})
        self.assertEqual(status, 400)
        self.assertIn("Unknown setting", body["error"])
        status, body = self._post_json("/api/settings", {"whisper_model": "not-a-model"})
        self.assertEqual(status, 400)
        status, body = self._post_json("/api/settings", {"retention_days": -3})
        self.assertEqual(status, 400)
        status, body = self._post_json("/api/settings", {"storage_dir": "relative/folder"})
        self.assertEqual(status, 400)

    def test_post_settings_busy_rule(self):
        self._start()
        status, body = self._post_json("/api/settings", {"retention_days": 10})
        self.assertEqual(status, 409, body)
        status, body = self._post_json("/api/settings", {"send_to_notion": False})
        self.assertEqual(status, 200, body)
        self.assertFalse(self.config.send_to_notion)

    def test_post_settings_foreign_origin_blocked(self):
        status, body = self.request(
            "/api/settings",
            data=json.dumps({"keep_wav": True}).encode(),
            headers={"Content-Type": "application/json", "Origin": "https://evil.example"},
            method="POST",
        )
        self.assertEqual(status, 403)

    def test_storage_dir_change_moves_lessons(self):
        created = self._start()
        session_id = created["sessionId"]
        self.request(
            f"/api/sessions/{session_id}/finish",
            data=json.dumps({"endedAt": "2026-07-16T00:30:00Z", "expectedChunks": 0}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        self._wait(session_id)
        old_folder = self.store.folder(session_id)
        new_root = self.root / "new-lessons"
        status, body = self._post_json("/api/settings", {"storage_dir": str(new_root)})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["moved"], 1)
        self.assertFalse(old_folder.exists())
        self.assertTrue((new_root / old_folder.name).is_dir())
        self.assertEqual(Path(self.config.storage_dir), new_root)
        status, listing = self.request("/api/sessions")
        self.assertEqual(status, 200)
        folders = [item["folder"] for item in listing["sessions"]]
        self.assertIn(str(new_root / old_folder.name), folders)

    def test_storage_dir_collision_moves_nothing(self):
        created = self._start()
        session_id = created["sessionId"]
        old_folder = self.store.folder(session_id)
        new_root = self.root / "elsewhere"
        (new_root / old_folder.name).mkdir(parents=True)
        status, body = self._post_json("/api/settings", {"storage_dir": str(new_root)})
        self.assertEqual(status, 409, body)
        self.assertTrue(old_folder.is_dir())
        self.assertEqual(Path(self.config.storage_dir), self.root / "lessons")

    def test_send_to_notion_off_skips_notion(self):
        self._post_json("/api/settings", {"send_to_notion": False})
        created = self._start()
        session_id = created["sessionId"]
        self.request(
            f"/api/sessions/{session_id}/chunks",
            data=b"audio",
            headers={"X-Chunk-Index": "0", "Content-Type": "application/octet-stream"},
            method="POST",
        )
        self.request(
            f"/api/sessions/{session_id}/finish",
            data=json.dumps({"endedAt": "2026-07-16T00:30:00Z", "expectedChunks": 1}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        final = self._wait(session_id)
        self.assertEqual(final["status"], "done", final)
        self.assertEqual(final["notionStatus"], "skipped")
        self.assertEqual(self.notion.calls, [])

    def test_open_folder_uses_the_injected_callable(self):
        status, body = self._post_json("/api/open-folder", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(self.opened, [self.config.storage_dir])

    def _start(self):
        status, body = self.request(
            "/api/sessions",
            data=json.dumps(
                {
                    "meetUrl": "https://meet.google.com/abc-defg-hij?authuser=0",
                    "title": "English with Ada",
                    "startedAt": "2026-07-15T23:30:00Z",
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        self.assertEqual(status, 200, body)
        return body

    def _wait(self, session_id):
        import time

        last = {}
        for _ in range(80):
            status, last = self.request(f"/api/sessions/{session_id}")
            self.assertEqual(status, 200)
            if last["status"] in {"done", "error"}:
                return last
            time.sleep(0.05)
        self.fail(f"timed out: {last}")


class StorageTests(unittest.TestCase):
    def test_retention_deletes_audio_and_keeps_transcript(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            session = store.create(
                Session(
                    id="b" * 32,
                    status="recording",
                    meet_url="https://meet.google.com/abc-defg-hij",
                    meet_code="abc-defg-hij",
                    title="",
                    started_at="2020-01-01T10:00:00Z",
                )
            )
            store.add_chunk(session.id, 0, b"audio")
            store.update(session.id, status="done", ended_at="2020-01-01T11:00:00Z")
            folder = store.folder(session.id)
            (folder / "recording.webm").write_bytes(b"webm")
            (folder / "transcript.txt").write_text("kept\n", encoding="utf-8")
            removed = store.apply_retention(90, delete_transcripts=False)
            self.assertTrue(any(path.endswith("recording.webm") for path in removed))
            self.assertFalse((folder / "recording.webm").exists())
            self.assertFalse(list((folder / "chunks").glob("*.webm")))
            self.assertTrue((folder / "transcript.txt").is_file())

    def test_retention_zero_keeps_everything(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            session = store.create(
                Session(
                    id="c" * 32,
                    status="done",
                    meet_url="https://meet.google.com/abc-defg-hij",
                    meet_code="abc-defg-hij",
                    title="",
                    started_at="2020-01-01T10:00:00Z",
                    ended_at="2020-01-01T11:00:00Z",
                )
            )
            target = store.folder(session.id) / "recording.webm"
            target.write_bytes(b"keep")
            self.assertEqual(store.apply_retention(0), [])
            self.assertTrue(target.is_file())

    def test_open_recording_is_not_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            session = store.create(
                Session(
                    id="d" * 32,
                    status="recording",
                    meet_url="https://meet.google.com/abc-defg-hij",
                    meet_code="abc-defg-hij",
                    title="",
                    started_at=(datetime.now(timezone.utc) - timedelta(days=400)).isoformat(),
                )
            )
            store.add_chunk(session.id, 0, b"still-recording")
            store.apply_retention(1)
            self.assertTrue(store.chunk_paths(session.id))


class CommandTests(unittest.TestCase):
    def test_gpu_stays_on_by_default_and_command_is_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = Config(
                storage_dir=root,
                models_dir=root,
                whisper_bin="whisper-cli",
                whisper_model="medium.en",
                whisper_use_gpu=True,
            )
            command = build_whisper_command(config, root / "audio.wav", root / "whisper")
            self.assertNotIn("--no-gpu", command)
            self.assertNotIn("-ng", command)
            joined = " ".join(command)
            self.assertNotIn("http://", joined)
            self.assertNotIn("https://", joined)
            self.assertIn("ggml-medium.en.bin", joined)
            config.whisper_use_gpu = False
            self.assertIn("--no-gpu", build_whisper_command(config, root / "audio.wav", root / "whisper"))

    def test_config_refuses_a_public_bind(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"host": "0.0.0.0", "port": 17321, "notion_token": "secret"}), encoding="utf-8")
            loaded = load_config(path)
            self.assertEqual(loaded.host, "127.0.0.1")
            self.assertEqual(loaded.notion_token, "secret")

    def test_example_config_loads(self):
        example = Path(__file__).resolve().parents[2] / "config.example.json"
        loaded = load_config(example)
        self.assertEqual(loaded.host, "127.0.0.1")
        self.assertEqual(loaded.whisper_model, "medium.en")
        self.assertTrue(loaded.whisper_use_gpu)
        self.assertEqual(loaded.notion_token, "")


class FfmpegTests(unittest.TestCase):
    def test_convert_and_concat(self):
        ffmpeg = "ffmpeg"
        if os.system("command -v ffmpeg >/dev/null 2>&1") != 0:
            self.skipTest("ffmpeg is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = root / "a.wav"
            second = root / "b.wav"
            import subprocess

            for target, freq in ((first, 440), (second, 880)):
                completed = subprocess.run(
                    [
                        ffmpeg,
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-y",
                        "-f",
                        "lavfi",
                        "-i",
                        f"sine=frequency={freq}:duration=0.4",
                        "-ac",
                        "1",
                        "-ar",
                        "16000",
                        "-c:a",
                        "pcm_s16le",
                        str(target),
                    ],
                    capture_output=True,
                    text=True,
                )
                if completed.returncode != 0:
                    self.skipTest(completed.stderr)
            converted = root / "converted.wav"
            convert_to_wav(ffmpeg, first, converted)
            self.assertGreater(converted.stat().st_size, 1000)
            joined = root / "joined.wav"
            concat_wavs(ffmpeg, [first, second], joined)
            self.assertGreater(joined.stat().st_size, first.stat().st_size)
            from meet_transcriber.transcribe import prepare_wav

            prepared = root / "prepared.wav"
            prepare_wav(ffmpeg, [first, second], prepared, root)
            self.assertGreater(prepared.stat().st_size, first.stat().st_size)


class ModelDownloaderTests(unittest.TestCase):
    def _response(self, data, gate=None):
        outer = self

        class Response:
            def __init__(self):
                self.headers = {"Content-Length": str(len(data))}
                self._sent = False

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, size=-1):
                if gate is not None:
                    gate.wait(5)
                if self._sent:
                    return b""
                self._sent = True
                return data

        return Response()

    def test_download_writes_the_model_file(self):
        from meet_transcriber.models import ModelDownloader

        with tempfile.TemporaryDirectory() as tmp:
            payload = b"m" * 2048
            downloader = ModelDownloader(Path(tmp), opener=lambda url: self._response(payload), min_bytes=100)
            self.assertEqual(downloader.start("small.en"), "started")
            for _ in range(100):
                if downloader.progress()["state"] == "done":
                    break
                time.sleep(0.02)
            progress = downloader.progress()
            self.assertEqual(progress["state"], "done", progress)
            self.assertEqual(progress["bytes"], len(payload))
            self.assertEqual(progress["total"], len(payload))
            self.assertTrue((Path(tmp) / "ggml-small.en.bin").is_file())
            self.assertEqual(downloader.start("small.en"), "exists")

    def test_too_small_download_is_an_error(self):
        from meet_transcriber.models import ModelDownloader

        with tempfile.TemporaryDirectory() as tmp:
            downloader = ModelDownloader(Path(tmp), opener=lambda url: self._response(b"tiny"), min_bytes=100)
            downloader.start("small.en")
            for _ in range(100):
                if downloader.progress()["state"] != "downloading":
                    break
                time.sleep(0.02)
            progress = downloader.progress()
            self.assertEqual(progress["state"], "error", progress)
            self.assertIn("too small", progress["error"])
            self.assertFalse((Path(tmp) / "ggml-small.en.bin").exists())
            self.assertFalse((Path(tmp) / "ggml-small.en.bin.partial").exists())

    def test_unknown_model_and_busy(self):
        from meet_transcriber.models import ModelDownloader
        from meet_transcriber.storage import StorageError

        with tempfile.TemporaryDirectory() as tmp:
            downloader = ModelDownloader(Path(tmp), opener=lambda url: self._response(b"x" * 200), min_bytes=100)
            with self.assertRaises(ValueError):
                downloader.start("nope")
            gate = threading.Event()
            slow = ModelDownloader(Path(tmp), opener=lambda url: self._response(b"x" * 200, gate=gate), min_bytes=100)
            slow.start("small.en")
            try:
                for _ in range(100):
                    if slow.progress()["state"] == "downloading":
                        break
                    time.sleep(0.02)
                with self.assertRaises(StorageError) as ctx:
                    slow.start("medium.en")
                self.assertEqual(ctx.exception.status, 409)
            finally:
                gate.set()
                slow._thread.join(5)


class ExtensionManifestTests(unittest.TestCase):
    def test_manifest_and_files(self):
        root = Path(__file__).resolve().parents[2] / "extension"
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["manifest_version"], 3)
        self.assertIn("tabCapture", manifest["permissions"])
        self.assertIn("offscreen", manifest["permissions"])
        self.assertNotIn("content_scripts", manifest)
        self.assertNotIn("options_ui", manifest)
        self.assertTrue(any("meet.google.com" in item for item in manifest["host_permissions"]))
        self.assertTrue(any("127.0.0.1" in item for item in manifest["host_permissions"]))
        for name in (
            "background.js",
            "offscreen.html",
            "offscreen.js",
            "popup.html",
            "popup.js",
            "popup.css",
            "shared.js",
            "mic.html",
            "icons/icon128.png",
        ):
            self.assertTrue((root / name).is_file(), name)
        readme = Path(__file__).resolve().parents[2] / "README.md"
        text = readme.read_text(encoding="utf-8").lower()
        self.assertIn("tell", text)
        self.assertIn("recorded", text)

    def test_javascript_parses(self):
        import shutil
        import subprocess

        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        root = Path(__file__).resolve().parents[2] / "extension"
        for path in sorted(root.glob("*.js")):
            if path.name.endswith(".test.js"):
                continue
            subprocess.run([node, "--check", str(path)], check=True)
        subprocess.run([node, "--test", str(root / "shared.test.js")], check=True)


if __name__ == "__main__":
    unittest.main()
