"""Check that this Mac can record, transcribe, and reach Notion."""

from __future__ import annotations

import platform
import sys

from meet_transcriber.config import load_config, resolve_model_path
from meet_transcriber.constants import HELPER_HOST
from meet_transcriber.server import health_payload
from meet_transcriber.transcribe import which


class Check:
    def __init__(self, ok: bool, label: str, detail: str = ""):
        self.ok = ok
        self.label = label
        self.detail = detail

    def line(self) -> str:
        mark = "OK" if self.ok else "FIX"
        extra = f" — {self.detail}" if self.detail else ""
        return f"[{mark}] {self.label}{extra}"


def collect_checks(config=None) -> list[Check]:
    config = config or load_config()
    checks: list[Check] = []
    machine = platform.machine().lower()
    system = platform.system()
    apple = system == "Darwin" and machine in {"arm64", "aarch64"}
    checks.append(
        Check(
            apple,
            "Apple Silicon Mac",
            "This is the supported machine."
            if apple
            else f"This computer is {system} {platform.machine()}. Transcription still runs, but Metal GPU acceleration needs an Apple Silicon Mac.",
        )
    )
    py_ok = sys.version_info >= (3, 9)
    checks.append(Check(py_ok, f"Python {sys.version.split()[0]}", "" if py_ok else "Python 3.9 or newer is required."))
    checks.append(Check(config.host == HELPER_HOST, "Helper listens on 127.0.0.1 only"))
    ffmpeg = which(config.ffmpeg_bin)
    checks.append(
        Check(
            ffmpeg is not None,
            "ffmpeg",
            ffmpeg or "Not found. Run scripts/install-mac.sh.",
        )
    )
    whisper = which(config.whisper_bin)
    checks.append(
        Check(
            whisper is not None,
            "whisper-cli (whisper.cpp)",
            whisper or "Not found. Run scripts/install-mac.sh.",
        )
    )
    if whisper and config.whisper_use_gpu:
        checks.append(
            Check(
                True,
                "GPU acceleration",
                "Metal is the whisper.cpp default on Apple Silicon. This helper does not pass --no-gpu.",
            )
        )
    elif not config.whisper_use_gpu:
        checks.append(
            Check(
                False,
                "GPU acceleration",
                "whisper_use_gpu is false in the config file, so transcription will use the CPU.",
            )
        )
    model = resolve_model_path(config.models_dir, config.whisper_model)
    checks.append(
        Check(
            model.is_file(),
            f"Whisper model {config.whisper_model}",
            str(model) if model.is_file() else f"Missing file: {model}",
        )
    )
    writable = False
    try:
        config.storage_dir.mkdir(parents=True, exist_ok=True)
        probe = config.storage_dir / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        writable = True
    except OSError as exc:
        detail = str(exc)
    else:
        detail = str(config.storage_dir)
    checks.append(Check(writable, "Lesson folder is writable", detail))
    if config.notion_token:
        try:
            from meet_transcriber.notion_api import NotionClient, NotionError

            me = NotionClient(config.notion_token, config.notion_version).me()
            name = me.get("name") or me.get("bot", {}).get("owner", {}).get("user", {}).get("name") or "integration"
            checks.append(Check(True, "Notion token", f"Accepted ({name})."))
        except NotionError as exc:
            checks.append(Check(False, "Notion token", str(exc)))
        checks.append(
            Check(
                bool(config.notion_students_db_id),
                "Students database id",
                "Set. Run setup-notion if this was not filled in." if not config.notion_students_db_id else "Set.",
            )
        )
        checks.append(
            Check(
                bool(config.notion_transcripts_db_id),
                "Transcripts database id",
                "Run scripts/setup-notion.sh to create it."
                if not config.notion_transcripts_db_id
                else "Set.",
            )
        )
    else:
        checks.append(
            Check(
                False,
                "Notion token",
                "Not set yet. Paste it into the config file when you are ready. Recording still works without it.",
            )
        )
    # Touch health_payload so doctor and the status page agree on model paths.
    health_payload(config, config.port)
    return checks


def main() -> int:
    config = load_config()
    print(f"Config file: {config.config_path}")
    print(f"Open the status page at http://127.0.0.1:{config.port} once the helper is running.")
    print()
    checks = collect_checks(config)
    for item in checks:
        print(item.line())
    core_failed = any(
        not item.ok and item.label in {"ffmpeg", "whisper-cli (whisper.cpp)", f"Whisper model {config.whisper_model}"}
        for item in checks
    )
    return 1 if core_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
