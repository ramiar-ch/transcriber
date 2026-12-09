"""Load the local config file. Secrets stay on this Mac and are never committed."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, fields
from pathlib import Path

from meet_transcriber.constants import DEFAULT_PORT, HELPER_HOST, MODEL_FILES, NOTION_VERSION


def default_config_path() -> Path:
    override = os.environ.get("MEET_TRANSCRIBER_CONFIG")
    if override:
        return Path(os.path.expanduser(override))
    return Path.home() / ".meet-transcriber" / "config.json"


@dataclass
class Config:
    port: int = DEFAULT_PORT
    host: str = HELPER_HOST
    storage_dir: Path = Path("~/MeetTranscripts")
    retention_days: int = 90
    delete_transcripts: bool = False
    keep_wav: bool = False
    whisper_bin: str = "whisper-cli"
    whisper_model: str = "medium.en"
    models_dir: Path = Path("~/.meet-transcriber/models")
    ffmpeg_bin: str = "ffmpeg"
    language: str = "en"
    whisper_threads: int = 0
    whisper_use_gpu: bool = True
    initial_prompt: str = "English one-to-one lesson. A tutor and a student talking."
    notion_token: str = ""
    notion_transcripts_db_id: str = ""
    notion_students_db_id: str = ""
    notion_parent_page_id: str = ""
    students_title_property: str = "Student"
    students_link_property: str = "Lesson Link"
    send_to_notion: bool = True
    helper_token: str = ""
    notion_version: str = NOTION_VERSION
    config_path: Path | None = None

    def notion_configured(self) -> bool:
        return bool(self.notion_token.strip() and self.notion_transcripts_db_id.strip())

    def students_configured(self) -> bool:
        return bool(self.notion_token.strip() and self.notion_students_db_id.strip())


def _resolve_path(value: str | Path, base: Path) -> Path:
    path = Path(os.path.expanduser(str(value)))
    if not path.is_absolute():
        path = base / path
    return path


def resolve_model_path(models_dir: Path, name: str) -> Path:
    raw = os.path.expanduser(name)
    candidate = Path(raw)
    if candidate.is_file():
        return candidate
    filename = MODEL_FILES.get(name)
    if filename is None:
        filename = name if name.endswith(".bin") else f"ggml-{name}.bin"
    direct = models_dir / filename
    return direct


def load_config(path: Path | None = None) -> Config:
    config_path = path or default_config_path()
    data: dict = {}
    if config_path.is_file():
        data = json.loads(config_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"{config_path} must contain a JSON object.")
    base = config_path.parent if config_path.parent.as_posix() not in ("", ".") else Path.cwd()
    host = str(data.get("host", HELPER_HOST))
    if host not in {HELPER_HOST, "localhost"}:
        # Hard rule: the helper is not reachable from the network.
        host = HELPER_HOST
    else:
        host = HELPER_HOST

    def as_path(key: str, default: str) -> Path:
        return _resolve_path(data.get(key, default), base)

    return Config(
        port=int(data.get("port", DEFAULT_PORT)),
        host=host,
        storage_dir=as_path("storage_dir", "~/MeetTranscripts"),
        retention_days=int(data.get("retention_days", 90)),
        delete_transcripts=bool(data.get("delete_transcripts", False)),
        keep_wav=bool(data.get("keep_wav", False)),
        whisper_bin=str(data.get("whisper_bin", "whisper-cli")),
        whisper_model=str(data.get("whisper_model", "medium.en")),
        models_dir=as_path("models_dir", "~/.meet-transcriber/models"),
        ffmpeg_bin=str(data.get("ffmpeg_bin", "ffmpeg")),
        language=str(data.get("language", "en")),
        whisper_threads=int(data.get("whisper_threads", 0)),
        whisper_use_gpu=bool(data.get("whisper_use_gpu", True)),
        initial_prompt=str(data.get("initial_prompt", Config.initial_prompt)),
        notion_token=str(data.get("notion_token", "")).strip(),
        notion_transcripts_db_id=str(data.get("notion_transcripts_db_id", "")).strip(),
        notion_students_db_id=str(data.get("notion_students_db_id", "")).strip(),
        notion_parent_page_id=str(data.get("notion_parent_page_id", "")).strip(),
        students_title_property=str(data.get("students_title_property", "Student")),
        students_link_property=str(data.get("students_link_property", "Lesson Link")),
        send_to_notion=bool(data.get("send_to_notion", True)),
        helper_token=str(data.get("helper_token", "")).strip(),
        notion_version=str(data.get("notion_version", NOTION_VERSION)),
        config_path=config_path if config_path.is_file() else config_path,
    )


def update_config_file(path: Path, updates: dict) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if not isinstance(data, dict):
        data = {}
    known = {item.name for item in fields(Config)} - {"host", "config_path", "notion_version"}
    for key, value in updates.items():
        if key not in known and not key.startswith("_"):
            continue
        data[key] = value
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return data
