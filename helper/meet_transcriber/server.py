"""Localhost HTTP service. It binds to 127.0.0.1 and nowhere else."""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

from meet_transcriber import __version__
from meet_transcriber.config import Config, load_config, resolve_model_path, update_config_file
from meet_transcriber.constants import HELPER_HOST, MODEL_FILES, TIMEZONE
from meet_transcriber.matching import canonical_meet_url, extract_meet_code, meet_key
from meet_transcriber.models import ModelDownloader
from meet_transcriber.pipeline import Pipeline
from meet_transcriber.status_page import render_status
from meet_transcriber.storage import Session, StorageError, Store
from meet_transcriber.timeutil import parse_iso, utc_now_iso
from meet_transcriber.transcribe import WhisperTranscriber, which

log = logging.getLogger("meet_transcriber")

_SESSION_PATH = re.compile(r"^/api/sessions/([0-9a-f]{32})(?:/(chunks|finish|retry))?$")
_MAX_JSON = 1_000_000
_MAX_CHUNK = 32 * 1024 * 1024


class App:
    def __init__(
        self,
        config: Config,
        store: Store | None = None,
        pipeline: Pipeline | None = None,
        models: ModelDownloader | None = None,
        open_folder=None,
    ):
        self.config = config
        self.store = store or Store(config.storage_dir)
        if pipeline is None:
            notion = _notion(config)
            transcriber = WhisperTranscriber(config)
            pipeline = Pipeline(config, self.store, transcriber, notion)
        self.pipeline = pipeline
        self.models = models or ModelDownloader(config.models_dir)
        self.open_folder = open_folder or (
            lambda path: subprocess.run(["open", str(path)], check=False)
        )
        self.bound_port = config.port
        self._recording_guard = threading.Lock()

    def health(self) -> dict:
        return health_payload(self.config, self.bound_port)


def _notion(config: Config):
    from meet_transcriber.notion_api import NotionSaver

    return NotionSaver(config)


def health_payload(config: Config, port: int) -> dict:
    ffmpeg_ok = which(config.ffmpeg_bin) is not None
    whisper_path = which(config.whisper_bin)
    whisper_ok = whisper_path is not None
    model = resolve_model_path(config.models_dir, config.whisper_model)
    model_ok = model.is_file()
    notion_ok = config.notion_configured()
    warnings = []
    if not ffmpeg_ok:
        warnings.append("ffmpeg is not installed. Run the installer in the project folder.")
    if not whisper_ok:
        warnings.append("whisper-cli is not installed. Run the installer in the project folder.")
    if not model_ok:
        warnings.append(
            f"The Whisper model ({config.whisper_model}) has not been downloaded yet. Run the installer."
        )
    if not notion_ok:
        warnings.append("Notion is not set up yet. Transcripts will stay in the folder on this Mac.")
    if not config.whisper_use_gpu:
        warnings.append("GPU acceleration is turned off in the config file (whisper_use_gpu is false).")
    return {
        "ok": True,
        "service": "meet-lesson-transcriber",
        "version": __version__,
        "port": port,
        "ffmpeg": ffmpeg_ok,
        "whisper": whisper_ok,
        "whisperPath": whisper_path,
        "model": model_ok,
        "modelName": config.whisper_model,
        "modelPath": str(model),
        "gpu": bool(config.whisper_use_gpu),
        "notionConfigured": notion_ok,
        "storageDir": str(config.storage_dir),
        "readyToTranscribe": ffmpeg_ok and whisper_ok and model_ok,
        "warnings": warnings,
        "checks": [
            {"ok": ffmpeg_ok, "label": "ffmpeg can convert the recording"},
            {
                "ok": whisper_ok,
                "label": "whisper.cpp is installed"
                + ("" if config.whisper_use_gpu else " (GPU off)"),
            },
            {"ok": model_ok, "label": f"Whisper model {config.whisper_model} is on this Mac"},
            {"ok": notion_ok, "label": "Notion token and Transcripts database are set"},
        ],
    }


_SETTINGS_KEYS = {
    "storage_dir",
    "retention_days",
    "delete_transcripts",
    "keep_wav",
    "whisper_model",
    "initial_prompt",
    "whisper_use_gpu",
    "whisper_threads",
    "send_to_notion",
    "students_title_property",
    "students_link_property",
}
_SETTINGS_BOOLS = {"delete_transcripts", "keep_wav", "whisper_use_gpu", "send_to_notion"}
_SETTINGS_PROPERTIES = {"students_title_property", "students_link_property"}
_BUSY_STATUSES = {"recording", "finalizing", "transcribing", "saving"}
_SETTINGS_MODELS = ("small.en", "medium.en", "large-v3-turbo")


def _settings_payload(app: App) -> dict:
    config = app.config
    return {
        "settings": {
            "storage_dir": str(config.storage_dir),
            "retention_days": int(config.retention_days),
            "delete_transcripts": bool(config.delete_transcripts),
            "keep_wav": bool(config.keep_wav),
            "whisper_model": config.whisper_model,
            "initial_prompt": config.initial_prompt,
            "whisper_use_gpu": bool(config.whisper_use_gpu),
            "whisper_threads": int(config.whisper_threads),
            "send_to_notion": bool(config.send_to_notion),
            "students_title_property": config.students_title_property,
            "students_link_property": config.students_link_property,
        },
        "readOnly": {
            "port": app.bound_port,
            "notionConfigured": config.notion_configured(),
            "models": {
                name: resolve_model_path(config.models_dir, name).is_file()
                for name in _SETTINGS_MODELS
            },
        },
    }


def _helper_busy(app: App) -> bool:
    if app.pipeline.worker.busy():
        return True
    return any(session.status in _BUSY_STATUSES for session in app.store.list_sessions())


def _validate_settings(payload: dict) -> dict:
    for key in payload:
        if key not in _SETTINGS_KEYS:
            raise ValueError(f"Unknown setting: {key}")
    updates: dict = {}
    for key, value in payload.items():
        if key in _SETTINGS_BOOLS:
            if not isinstance(value, bool):
                raise ValueError(f"{key} must be true or false.")
            updates[key] = value
        elif key == "retention_days":
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError("retention_days must be a number of days, zero or more.")
            updates[key] = value
        elif key == "whisper_threads":
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 64:
                raise ValueError("whisper_threads must be a number from 0 to 64. 0 means automatic.")
            updates[key] = value
        elif key == "whisper_model":
            if value not in MODEL_FILES:
                raise ValueError("whisper_model must be one of: " + ", ".join(sorted(MODEL_FILES)) + ".")
            updates[key] = value
        elif key == "initial_prompt":
            if not isinstance(value, str) or len(value) > 500:
                raise ValueError("initial_prompt must be text of at most 500 characters.")
            updates[key] = value
        elif key in _SETTINGS_PROPERTIES:
            if not isinstance(value, str) or not value.strip() or len(value) > 100:
                raise ValueError(f"{key} must be a non-empty name of at most 100 characters.")
            updates[key] = value.strip()
        elif key == "storage_dir":
            if not isinstance(value, str) or not value.strip():
                raise ValueError("The lessons folder cannot be empty.")
            resolved = Path(os.path.expanduser(value.strip()))
            if not resolved.is_absolute():
                raise ValueError("The lessons folder must be a full path, like /Users/you/Lessons.")
            updates[key] = str(resolved)
    return updates


def _move_lessons(app: App, new_root: Path) -> int:
    """Move indexed lesson folders into new_root. Raises 409 on a name collision."""
    new_root.mkdir(parents=True, exist_ok=True)
    store = app.store
    old_root = store.root.resolve()
    if new_root.resolve() == old_root:
        return 0
    folders = [folder for folder in store._folders.values()]
    collisions = sorted(folder.name for folder in folders if (new_root / folder.name).exists())
    if collisions:
        raise StorageError(
            f"A folder named {collisions[0]} is already in the new lessons folder. Nothing was moved.",
            status=409,
        )
    moved = 0
    for folder in folders:
        if not folder.is_dir():
            continue
        shutil.move(str(folder), str(new_root / folder.name))
        moved += 1
    store.root = new_root
    store._index()
    log.info("Moved %s lesson folder(s) to %s", moved, new_root)
    return moved


def _apply_settings(app: App, payload: dict) -> dict:
    if set(payload) != {"send_to_notion"} and _helper_busy(app):
        raise StorageError(
            "A lesson is recording or being transcribed. Try again when it has finished.",
            status=409,
        )
    updates = _validate_settings(payload)
    moved = 0
    if "storage_dir" in updates:
        new_root = Path(updates["storage_dir"])
        if new_root.resolve() != Path(app.config.storage_dir).resolve():
            moved = _move_lessons(app, new_root)
    for key, value in updates.items():
        setattr(app.config, key, Path(value) if key == "storage_dir" else value)
    if app.config.config_path:
        update_config_file(Path(app.config.config_path), updates)
    response = _settings_payload(app)
    response["moved"] = moved
    return response


def _origin_allowed(origin: str, port: int) -> bool:
    if origin.startswith("chrome-extension://"):
        return True
    return origin in {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}


def _token_matches(expected: str, got: str) -> bool:
    if not expected:
        return True
    try:
        return secrets.compare_digest(expected.encode("utf-8"), (got or "").encode("utf-8"))
    except Exception:
        return False


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def handle_one_request(self):
            self.close_connection = True
            super().handle_one_request()

        def do_OPTIONS(self):
            if not self._host_ok():
                return
            self._reply(204, b"", "text/plain")

        def do_GET(self):
            if not self._host_ok():
                return
            path = self._route_path()
            if path in {"/", "/index.html"}:
                sessions = [self._public(session) for session in app.store.list_sessions()[:30]]
                body = render_status(app.health(), sessions).encode("utf-8")
                self._reply(200, body, "text/html; charset=utf-8")
                return
            if path == "/health":
                self._json(200, app.health())
                return
            if path == "/api/settings":
                self._json(200, _settings_payload(app))
                return
            if path == "/api/models/download":
                self._json(200, app.models.progress())
                return
            if path == "/api/sessions":
                self._json(200, {"sessions": [self._public(session) for session in app.store.list_sessions()]})
                return
            match = _SESSION_PATH.match(path)
            if match and not match.group(2):
                try:
                    session = app.store.get(match.group(1))
                except StorageError as exc:
                    self._json(exc.status, {"error": str(exc)})
                    return
                self._json(200, self._public(session))
                return
            self._json(404, {"error": "Not found."})

        def do_POST(self):
            if not self._host_ok():
                return
            path = self._route_path()
            limit = _MAX_CHUNK if path.endswith("/chunks") else _MAX_JSON
            try:
                body = self._read_body(limit)
            except ValueError as exc:
                self._json(413, {"error": str(exc)})
                return
            if not self._origin_ok():
                return
            if not self._token_ok():
                return
            try:
                self._post(path, body)
            except StorageError as exc:
                self._json(exc.status, {"error": str(exc)})
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
            except Exception:
                log.exception("Request failed")
                self._json(500, {"error": "The helper hit an unexpected problem."})

        def _post(self, path: str, body: bytes) -> None:
            if path == "/api/settings":
                payload = _json_body(body)
                self._json(200, _apply_settings(app, payload))
                return
            if path == "/api/open-folder":
                app.open_folder(app.config.storage_dir)
                self._json(200, {"ok": True})
                return
            if path == "/api/models/download":
                payload = _json_body(body)
                name = str(payload.get("model") or "").strip()
                if name not in MODEL_FILES:
                    raise ValueError("Unknown model. Pick small.en, medium.en, or large-v3-turbo.")
                if app.models.is_downloaded(name):
                    self._json(200, {"ok": True})
                    return
                app.models.start(name)
                self._json(200, {"ok": True, "state": "downloading"})
                return
            if path == "/api/sessions":
                payload = _json_body(body)
                session = self._create_session(payload)
                self._maybe_redirect({"sessionId": session.id, "status": session.status})
                return
            match = _SESSION_PATH.match(path)
            if not match:
                self._json(404, {"error": "Not found."})
                return
            session_id, action = match.group(1), match.group(2)
            if action == "chunks":
                index = self.headers.get("X-Chunk-Index", "")
                if not index.isdigit():
                    raise ValueError("The audio piece was missing its sequence number.")
                session = app.store.add_chunk(session_id, int(index), body)
                self._json(
                    200,
                    {
                        "ok": True,
                        "received": len(session.received_chunks),
                        "audioBytes": session.audio_bytes,
                    },
                )
                return
            if action == "finish":
                payload = {} if self._is_form() else _json_body(body)
                ended = payload.get("endedAt") or utc_now_iso()
                if parse_iso(str(ended)) is None:
                    raise ValueError("The end time was not a date.")
                expected = payload.get("expectedChunks")
                if expected is not None and not isinstance(expected, int):
                    if isinstance(expected, str) and expected.isdigit():
                        expected = int(expected)
                    else:
                        raise ValueError("expectedChunks must be a number.")
                session = app.pipeline.request_finish(session_id, str(ended), expected)
                self._maybe_redirect(self._public(session))
                return
            if action == "retry":
                session = app.store.get(session_id)
                ended = session.ended_at or utc_now_iso()
                session = app.pipeline.request_finish(session_id, ended, session.expected_chunks)
                self._maybe_redirect(self._public(session))
                return
            self._json(404, {"error": "Not found."})

        def _create_session(self, payload: dict) -> Session:
            raw_url = str(payload.get("meetUrl") or "").strip()
            if not meet_key(raw_url):
                raise ValueError("Open a Google Meet call before starting a recording.")
            started = str(payload.get("startedAt") or utc_now_iso())
            if parse_iso(started) is None:
                raise ValueError("The start time was not a date.")
            title = str(payload.get("title") or "").strip()[:300]
            code = extract_meet_code(raw_url) or meet_key(raw_url).split(":", 1)[-1]
            code = code.replace("/", "-")[:40]
            session = Session(
                id=uuid4().hex,
                status="recording",
                meet_url=canonical_meet_url(raw_url) or raw_url,
                meet_code=code,
                title=title,
                started_at=started,
                timezone=TIMEZONE,
            )
            with app._recording_guard:
                active = [
                    item
                    for item in app.store.list_sessions()
                    if item.status == "recording"
                ]
                if active:
                    raise StorageError(
                        "A lesson is already being recorded. Stop it before starting another.",
                        status=409,
                    )
                return app.store.create(session)

        def _public(self, session: Session) -> dict:
            try:
                tail = app.store.log_tail(session.id)
                folder = app.store.folder(session.id)
            except StorageError:
                tail = []
                folder = None
            return session.to_public(folder, tail)

        def _route_path(self) -> str:
            return urlparse(self.path).path.rstrip("/") or "/"

        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").split(",")[0].strip().lower()
            port = app.bound_port
            allowed = {
                f"127.0.0.1:{port}",
                f"localhost:{port}",
                "127.0.0.1",
                "localhost",
            }
            if host in allowed:
                return True
            self._json(403, {"error": "The helper only accepts requests to 127.0.0.1."})
            return False

        def _origin_ok(self) -> bool:
            origin = self.headers.get("Origin")
            if not origin or _origin_allowed(origin, app.bound_port):
                return True
            self._json(403, {"error": "This request was blocked."})
            return False

        def _token_ok(self) -> bool:
            expected = app.config.helper_token
            if not expected:
                return True
            got = self.headers.get("X-Helper-Token", "")
            if _token_matches(expected, got):
                return True
            origin = self.headers.get("Origin") or ""
            # The status page on this Mac can post its own forms without the header.
            if origin in {f"http://127.0.0.1:{app.bound_port}", f"http://localhost:{app.bound_port}"}:
                return True
            self._json(
                401,
                {
                    "error": (
                        "The helper token was missing or did not match the config file. "
                        "Open the extension’s settings and paste the same helper token."
                    )
                },
            )
            return False

        def _read_body(self, limit: int) -> bytes:
            raw_length = self.headers.get("Content-Length") or "0"
            try:
                length = int(raw_length)
            except ValueError as exc:
                raise ValueError("Content-Length was not a number.") from exc
            if length < 0:
                raise ValueError("Content-Length was invalid.")
            if length > limit:
                self.close_connection = True
                raise ValueError("That upload is too large.")
            if length == 0:
                return b""
            return self.rfile.read(length)

        def _maybe_redirect(self, payload: dict) -> None:
            if self._is_form():
                self.send_response(303)
                self.send_header("Location", "/")
                self.send_header("Content-Length", "0")
                self._cors()
                self.end_headers()
                return
            self._json(200, payload)

        def _json(self, status: int, payload: dict) -> None:
            body = json.dumps(payload).encode("utf-8")
            self._reply(status, body, "application/json; charset=utf-8")

        def _reply(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self._cors()
            self.end_headers()
            if body and self.command != "HEAD":
                self.wfile.write(body)

        def _cors(self) -> None:
            origin = self.headers.get("Origin")
            if origin and _origin_allowed(origin, app.bound_port):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header(
                "Access-Control-Allow-Headers",
                "Content-Type, X-Chunk-Index, X-Helper-Token",
            )
            self.send_header("Access-Control-Max-Age", "600")

        def log_message(self, fmt: str, *args) -> None:
            log.info("%s %s", self.address_string(), fmt % args)

        def _is_form(self) -> bool:
            return _is_form_header(self.headers.get("Content-Type", ""))

    return Handler


def _is_form_header(value: str) -> bool:
    return value.split(";", 1)[0].strip().lower() == "application/x-www-form-urlencoded"


def _json_body(body: bytes) -> dict:
    if not body:
        return {}
    try:
        payload = json.loads(body.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError("The request was not valid JSON.") from exc
    if not isinstance(payload, dict):
        raise ValueError("The request was not a JSON object.")
    return payload


def serve(config: Config | None = None) -> None:
    config = config or load_config()
    if config.host != HELPER_HOST:
        raise SystemExit("Refusing to listen on anything except 127.0.0.1.")
    config.storage_dir.mkdir(parents=True, exist_ok=True)
    config.models_dir.mkdir(parents=True, exist_ok=True)
    app = App(config)
    handler = make_handler(app)
    try:
        httpd = ThreadingHTTPServer((HELPER_HOST, config.port), handler)
    except OSError as exc:
        raise SystemExit(
            f"Could not listen on 127.0.0.1:{config.port}. "
            f"Is the helper already running? ({exc})"
        ) from exc
    httpd.daemon_threads = True
    app.bound_port = httpd.server_address[1]
    log.info("Meet Lesson Transcriber listening on http://127.0.0.1:%s", app.bound_port)
    log.info("Lessons are stored in %s", config.storage_dir)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log.info("Stopping.")
    finally:
        app.pipeline.worker.shutdown()
        httpd.server_close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    serve()
