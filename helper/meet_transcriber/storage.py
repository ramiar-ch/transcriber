"""Lesson folders on disk. Audio chunks are synced before we say they are saved."""

from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path

from meet_transcriber.timeutil import parse_iso, utc_now, utc_now_iso


class StorageError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class Session:
    id: str
    status: str
    meet_url: str
    meet_code: str
    title: str
    started_at: str
    ended_at: str | None = None
    timezone: str = "Europe/London"
    received_chunks: list[int] = field(default_factory=list)
    expected_chunks: int | None = None
    assemble_started: bool = False
    created_at: str = ""
    updated_at: str = ""
    notion_url: str | None = None
    notion_status: str = "pending"
    notion_error: str | None = None
    student_name: str | None = None
    student_page_id: str | None = None
    error: str | None = None
    notes: list[str] = field(default_factory=list)
    folder_name: str = ""
    audio_bytes: int = 0

    def to_public(self, folder: Path | None = None, log_tail: list[str] | None = None) -> dict:
        return {
            "sessionId": self.id,
            "status": self.status,
            "meetUrl": self.meet_url,
            "meetCode": self.meet_code,
            "title": self.title,
            "startedAt": self.started_at,
            "endedAt": self.ended_at,
            "timezone": self.timezone,
            "receivedChunks": list(self.received_chunks),
            "expectedChunks": self.expected_chunks,
            "notionUrl": self.notion_url,
            "notionStatus": self.notion_status,
            "notionError": self.notion_error,
            "studentName": self.student_name,
            "error": self.error,
            "notes": list(self.notes),
            "audioBytes": self.audio_bytes,
            "folder": str(folder) if folder else None,
            "logTail": log_tail or [],
            "updatedAt": self.updated_at,
        }


class Store:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._guard = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}
        self._folders: dict[str, Path] = {}
        self._index()

    def _index(self) -> None:
        self._folders.clear()
        if not self.root.exists():
            return
        for folder in self.root.iterdir():
            meta_path = folder / "meta.json"
            if not folder.is_dir() or not meta_path.is_file():
                continue
            try:
                data = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            session_id = data.get("id")
            if isinstance(session_id, str):
                self._folders[session_id] = folder

    def _lock(self, session_id: str) -> threading.Lock:
        with self._guard:
            lock = self._locks.get(session_id)
            if lock is None:
                lock = threading.Lock()
                self._locks[session_id] = lock
            return lock

    def create(self, session: Session) -> Session:
        now = utc_now_iso()
        session.created_at = session.created_at or now
        session.updated_at = now
        folder = self.root / _folder_name(session)
        session.folder_name = folder.name
        with self._lock(session.id):
            if session.id in self._folders:
                raise StorageError("That recording already exists.", status=409)
            folder.mkdir(parents=True, exist_ok=False)
            (folder / "chunks").mkdir()
            self._write_meta(folder, session)
            self._folders[session.id] = folder
        self.log(session.id, "Recording started.")
        return session

    def get(self, session_id: str) -> Session:
        folder = self._require(session_id)
        return self._read_meta(folder)

    def list_sessions(self) -> list[Session]:
        sessions = []
        for session_id in list(self._folders):
            try:
                sessions.append(self.get(session_id))
            except StorageError:
                continue
        sessions.sort(key=lambda item: item.started_at or "", reverse=True)
        return sessions

    def update(self, session_id: str, **changes) -> Session:
        with self._lock(session_id):
            folder = self._require(session_id)
            session = self._read_meta(folder)
            for key, value in changes.items():
                if not hasattr(session, key):
                    raise StorageError(f"Unknown session field {key}.")
                setattr(session, key, value)
            session.updated_at = utc_now_iso()
            self._write_meta(folder, session)
            return session

    def add_chunk(self, session_id: str, index: int, data: bytes) -> Session:
        if index < 0 or index > 20000:
            raise StorageError("Chunk number is out of range.")
        if not data:
            raise StorageError("Audio chunk was empty.")
        with self._lock(session_id):
            folder = self._require(session_id)
            session = self._read_meta(folder)
            if session.assemble_started or session.status not in {"recording", "finalizing"}:
                raise StorageError("This recording is no longer accepting audio.", status=409)
            path = folder / "chunks" / f"{index:06d}.webm"
            if path.is_file() and path.stat().st_size == len(data):
                return session
            _atomic_bytes(path, data)
            if index not in session.received_chunks:
                session.received_chunks.append(index)
                session.received_chunks.sort()
            session.audio_bytes = _chunks_size(folder)
            session.updated_at = utc_now_iso()
            self._write_meta(folder, session)
            return session

    def chunk_paths(self, session_id: str) -> list[Path]:
        folder = self._require(session_id)
        chunks = folder / "chunks"
        if not chunks.is_dir():
            return []
        paths = []
        for path in chunks.glob("*.webm"):
            try:
                int(path.stem)
            except ValueError:
                continue
            paths.append(path)
        return sorted(paths, key=lambda item: int(item.stem))

    def audio_sources(self, session_id: str) -> list[Path]:
        chunks = self.chunk_paths(session_id)
        if chunks:
            return chunks
        webm = self.folder(session_id) / "recording.webm"
        if webm.is_file() and webm.stat().st_size > 0:
            return [webm]
        raise StorageError("No audio was saved for this lesson.")

    def missing_chunks(self, session_id: str) -> list[int]:
        indexes = [int(path.stem) for path in self.chunk_paths(session_id)]
        if not indexes:
            return []
        return [number for number in range(indexes[0], indexes[-1] + 1) if number not in indexes]

    def folder(self, session_id: str) -> Path:
        return self._require(session_id)

    def log(self, session_id: str, message: str) -> None:
        folder = self._folders.get(session_id)
        if folder is None or not folder.is_dir():
            return
        line = f"{utc_now_iso()}  {message.rstrip()}\n"
        path = folder / "session.log"
        try:
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
        except OSError:
            return

    def log_tail(self, session_id: str, limit: int = 30) -> list[str]:
        path = self.folder(session_id) / "session.log"
        if not path.is_file():
            return []
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return lines[-limit:]

    def apply_retention(self, days: int, delete_transcripts: bool = False) -> list[str]:
        """Delete old audio. Transcripts stay unless delete_transcripts is set.

        Zero or a negative day count keeps everything.
        """
        if days <= 0:
            return []
        cutoff = utc_now().timestamp() - days * 86400
        removed: list[str] = []
        for session in self.list_sessions():
            if session.status in {"recording", "finalizing", "transcribing", "saving"}:
                continue
            when = parse_iso(session.ended_at or session.updated_at or session.started_at)
            if when is None or when.timestamp() >= cutoff:
                continue
            folder = self.folder(session.id)
            targets = [
                folder / "recording.webm",
                folder / "audio.wav",
                folder / "chunks",
            ]
            if delete_transcripts:
                targets.extend(
                    [
                        folder / "transcript.txt",
                        folder / "transcript.json",
                        folder / "whisper.json",
                        folder / "whisper.srt",
                        folder / "whisper.txt",
                    ]
                )
            for target in targets:
                if not target.exists():
                    continue
                if target.is_dir():
                    for child in target.rglob("*"):
                        if child.is_file():
                            child.unlink()
                            removed.append(str(child))
                    target.rmdir()
                else:
                    target.unlink()
                    removed.append(str(target))
        return removed

    def _require(self, session_id: str) -> Path:
        folder = self._folders.get(session_id)
        if folder is None or not (folder / "meta.json").is_file():
            self._index()
            folder = self._folders.get(session_id)
        if folder is None:
            raise StorageError("Recording not found.", status=404)
        return folder

    def _read_meta(self, folder: Path) -> Session:
        data = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        known = Session.__dataclass_fields__
        filtered = {key: value for key, value in data.items() if key in known}
        return Session(**filtered)

    def _write_meta(self, folder: Path, session: Session) -> None:
        _atomic_bytes(
            folder / "meta.json",
            (json.dumps(asdict(session), indent=2) + "\n").encode("utf-8"),
        )


def _folder_name(session: Session) -> str:
    when = parse_iso(session.started_at) 
    if when is None:
        stamp = "lesson"
    else:
        from meet_transcriber.timeutil import to_london

        local = to_london(when)
        stamp = local.strftime("%Y-%m-%d_%H%M")
    code = session.meet_code if session.meet_code and _safe(session.meet_code) else "meeting"
    return f"{stamp}_{code}_{session.id[:8]}"


def _safe(value: str) -> bool:
    return bool(value) and all(char.isalnum() or char in "-_" for char in value) and ".." not in value


def _chunks_size(folder: Path) -> int:
    total = 0
    chunks = folder / "chunks"
    if not chunks.is_dir():
        return 0
    for path in chunks.glob("*.webm"):
        try:
            total += path.stat().st_size
        except OSError:
            continue
    return total


def _atomic_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with open(temporary, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)
    try:
        directory = os.open(path.parent, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(directory)
    except OSError:
        pass
    finally:
        os.close(directory)
