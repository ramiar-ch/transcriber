"""Turn a finished recording into a local transcript and a Notion page."""

from __future__ import annotations

import json
import logging
import queue as queue_mod
import subprocess
import threading
import time
from pathlib import Path

from meet_transcriber.notion_api import NotionError, NotionSaver
from meet_transcriber.storage import Session, StorageError, Store
from meet_transcriber.timeutil import format_london_range, parse_iso
from meet_transcriber.transcript import Transcript, render_transcript
from meet_transcriber.transcribe import TranscribeError, prepare_wav

log = logging.getLogger("meet_transcriber")


class Worker:
    def __init__(self, handler):
        self._handler = handler
        self._queue: queue_mod.Queue = queue_mod.Queue()
        self._guard = threading.Lock()
        self._inflight: set[str] = set()
        self._thread = threading.Thread(target=self._run, name="transcriber", daemon=False)

    def start(self) -> None:
        if not self._thread.is_alive():
            self._thread.start()

    def submit(self, session_id: str) -> None:
        with self._guard:
            if session_id in self._inflight:
                return
            self._inflight.add(session_id)
        self._queue.put(session_id)

    def busy(self) -> bool:
        with self._guard:
            return bool(self._inflight)

    def shutdown(self) -> None:
        self._queue.put(None)
        if self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join()

    def _run(self) -> None:
        while True:
            session_id = self._queue.get()
            if session_id is None:
                return
            try:
                self._handler(session_id)
            except Exception:
                log.exception("Lesson %s failed", session_id)
            finally:
                with self._guard:
                    self._inflight.discard(session_id)


class Pipeline:
    def __init__(self, config, store: Store, transcriber, notion: NotionSaver, prepare_audio=None):
        self.config = config
        self.store = store
        self.transcriber = transcriber
        self.notion = notion
        self.prepare_audio = prepare_audio or self._prepare_audio
        self.chunk_wait_seconds = 8
        self.worker = Worker(self.process)
        self.worker.start()
        self.recover()

    def recover(self) -> None:
        for session in self.store.list_sessions():
            if session.status in {"finalizing", "transcribing", "saving"}:
                self.store.log(session.id, "Resuming a lesson that was interrupted.")
                self.worker.submit(session.id)

    def request_finish(self, session_id: str, ended_at: str | None, expected_chunks: int | None) -> Session:
        session = self.store.get(session_id)
        if session.status == "recording":
            changes = {"status": "finalizing", "ended_at": ended_at}
            if expected_chunks is not None:
                changes["expected_chunks"] = int(expected_chunks)
            session = self.store.update(session_id, **changes)
            self.worker.submit(session_id)
            return session
        if session.status == "error":
            session = self.store.update(session_id, status="finalizing", error=None, ended_at=ended_at or session.ended_at)
            self.worker.submit(session_id)
            return session
        if session.status == "done" and session.notion_status != "saved":
            self.worker.submit(session_id)
            return session
        if session.status in {"finalizing", "transcribing", "saving"}:
            self.worker.submit(session_id)
        return self.store.get(session_id)

    def process(self, session_id: str) -> None:
        try:
            session = self.store.get(session_id)
        except StorageError as exc:
            log.warning("%s", exc)
            return
        folder = self.store.folder(session_id)
        transcript_path = folder / "transcript.txt"
        if session.status == "done" and session.notion_status == "saved":
            return
        if transcript_path.is_file() and transcript_path.stat().st_size > 0 and session.status in {
            "done",
            "saving",
            "finalizing",
        }:
            self._save_notion(session_id, transcript_path.read_text(encoding="utf-8"))
            return
        try:
            self._wait_for_chunks(session_id)
            self.store.update(session_id, assemble_started=True, status="finalizing", error=None)
            self._transcribe(session_id)
        except (TranscribeError, StorageError, OSError) as exc:
            self.store.update(session_id, status="error", error=str(exc))
            self.store.log(session_id, str(exc))
            return
        except Exception as exc:
            self.store.update(session_id, status="error", error=f"Something went wrong while transcribing. {exc}")
            self.store.log(session_id, str(exc))
            return

    def _wait_for_chunks(self, session_id: str) -> None:
        deadline = time.time() + self.chunk_wait_seconds
        while time.time() < deadline:
            session = self.store.get(session_id)
            expected = session.expected_chunks
            if expected is None or len(session.received_chunks) >= expected:
                return
            time.sleep(0.2)
        session = self.store.get(session_id)
        if session.expected_chunks is not None and len(session.received_chunks) < session.expected_chunks:
            self.store.log(
                session_id,
                "Still missing some audio pieces. Transcribing what arrived.",
            )

    def _prepare_audio(self, sources: list[Path], wav_path: Path, work_dir: Path, log_fn) -> list[str]:
        return prepare_wav(self.config.ffmpeg_bin, sources, wav_path, work_dir, log=log_fn)

    def _transcribe(self, session_id: str) -> None:
        folder = self.store.folder(session_id)
        sources = self.store.audio_sources(session_id)
        wav_path = folder / "audio.wav"
        notes: list[str] = []
        missing = self.store.missing_chunks(session_id)
        if missing:
            shown = ", ".join(str(number) for number in missing[:8])
            notes.append(
                f"Some audio did not arrive (chunk {shown}). A short part of the lesson may be missing."
            )
            self.store.log(session_id, notes[-1])
        self.store.log(session_id, f"Preparing {len(sources)} audio piece(s).")
        notes.extend(self.prepare_audio(sources, wav_path, folder, lambda line: self.store.log(session_id, line)))
        self.store.update(session_id, status="transcribing", notes=notes)
        self.store.log(session_id, "Transcribing on this Mac. An hour-long lesson can take several minutes.")
        result = self.transcriber.transcribe(wav_path, folder, lambda line: self.store.log(session_id, line))
        if not isinstance(result, Transcript):
            raise TranscribeError("The transcriber returned an unexpected result.")
        result.notes = [*notes, *result.notes]
        session = self.store.get(session_id)
        header = _header(session)
        text = render_transcript(header, result.segments, result.notes)
        (folder / "transcript.txt").write_text(text, encoding="utf-8")
        (folder / "transcript.json").write_text(
            json.dumps(result.to_dict(), indent=2) + "\n",
            encoding="utf-8",
        )
        self._keep_playback_copy(session_id, sources)
        if not self.config.keep_wav and wav_path.exists():
            wav_path.unlink()
        self.store.update(session_id, status="saving", notes=result.notes)
        self._save_notion(session_id, text)

    def _keep_playback_copy(self, session_id: str, sources: list[Path]) -> None:
        folder = self.store.folder(session_id)
        destination = folder / "recording.webm"
        chunks = [source for source in sources if source.parent.name == "chunks"]
        if not chunks:
            return
        if len(chunks) == 1:
            if not destination.exists():
                destination.write_bytes(chunks[0].read_bytes())
        else:
            try:
                # Each piece is its own WebM file. ffmpeg joins them into one recording
                # the tutor can play back. If that fails, the pieces stay on disk.
                listing = folder / "webm-concat.txt"
                lines = []
                for chunk in chunks:
                    escaped = str(chunk).replace("'", r"'\''")
                    lines.append(f"file '{escaped}'")
                listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
                from meet_transcriber.transcribe import which

                binary = which(self.config.ffmpeg_bin) or self.config.ffmpeg_bin
                completed = subprocess.run(
                    [
                        binary,
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-y",
                        "-f",
                        "concat",
                        "-safe",
                        "0",
                        "-i",
                        str(listing),
                        "-c",
                        "copy",
                        str(destination),
                    ],
                    capture_output=True,
                    text=True,
                )
                listing.unlink(missing_ok=True)
                if completed.returncode != 0:
                    self.store.log(session_id, "Kept the audio in separate pieces because joining them failed.")
                    if destination.exists() and destination.stat().st_size == 0:
                        destination.unlink()
                    return
            except OSError as exc:
                self.store.log(session_id, f"Kept the audio pieces. {exc}")
                return
        # The single webm is the local audio copy. Drop the pieces to save space.
        if destination.is_file() and destination.stat().st_size > 0:
            chunk_dir = folder / "chunks"
            if chunk_dir.is_dir():
                for chunk in chunk_dir.glob("*.webm"):
                    chunk.unlink()
                try:
                    chunk_dir.rmdir()
                except OSError:
                    pass

    def _save_notion(self, session_id: str, transcript_text: str) -> None:
        session = self.store.get(session_id)
        try:
            if not self.config.send_to_notion:
                self.store.update(
                    session_id,
                    status="done",
                    notion_status="skipped",
                    notion_error="Sending to Notion is turned off. The transcript is saved on this Mac.",
                )
                self.store.log(session_id, "Transcript saved on this Mac. Sending to Notion is turned off.")
            elif not self.notion.configured():
                self.store.update(
                    session_id,
                    status="done",
                    notion_status="skipped",
                    notion_error="Notion is not set up yet. The transcript is saved on this Mac.",
                )
                self.store.log(session_id, "Transcript saved on this Mac. Notion is not set up yet.")
            else:
                self.store.update(session_id, status="saving")
                self.store.log(session_id, "Sending the transcript to Notion.")
                saved = self.notion.save(session, transcript_text, session.notes)
                self.store.update(
                    session_id,
                    status="done",
                    notion_status="saved",
                    notion_url=saved.url,
                    notion_error=None,
                    student_name=saved.student_name,
                    student_page_id=saved.student_page_id,
                )
                self.store.log(session_id, f"Saved to Notion for {saved.student_name or 'an unmatched lesson'}.")
                notion_meta = {
                    "url": saved.url,
                    "pageId": saved.page_id,
                    "title": saved.title,
                    "status": saved.status,
                    "studentName": saved.student_name,
                }
                (self.store.folder(session_id) / "notion.json").write_text(
                    json.dumps(notion_meta, indent=2) + "\n",
                    encoding="utf-8",
                )
        except NotionError as exc:
            self.store.update(
                session_id,
                status="done",
                notion_status="error",
                notion_error=str(exc),
            )
            self.store.log(session_id, str(exc))
        removed: list[str] = []
        try:
            removed = self.store.apply_retention(self.config.retention_days, self.config.delete_transcripts)
        except OSError as exc:
            self.store.log(session_id, f"Could not apply retention. {exc}")
        if removed:
            self.store.log(session_id, f"Removed {len(removed)} old audio file(s).")


def _header(session: Session) -> list[str]:
    started = parse_iso(session.started_at)
    ended = parse_iso(session.ended_at) if session.ended_at else None
    when = format_london_range(started, ended) if started else ""
    lines = ["Lesson transcript", when, session.meet_url]
    if session.title:
        lines.append(session.title)
    return [line for line in lines if line]
