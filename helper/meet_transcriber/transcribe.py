"""Convert lesson audio and transcribe it with a local whisper.cpp binary.

No network calls happen here. Metal GPU use is the whisper.cpp default on
Apple Silicon; this module does not pass --no-gpu unless the config asks it to.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
from pathlib import Path

from meet_transcriber.config import Config, resolve_model_path
from meet_transcriber.transcript import Transcript, format_segments, load_transcript_files


class TranscribeError(Exception):
    pass


def which(command: str) -> str | None:
    if not command:
        return None
    path = Path(command)
    if path.is_file() and os_access(path):
        return str(path)
    return shutil.which(command)


def os_access(path: Path) -> bool:
    return os.access(path, os.X_OK) if path.is_file() else False


def build_whisper_command(config: Config, wav_path: Path, output_base: Path) -> list[str]:
    binary = which(config.whisper_bin) or config.whisper_bin
    model = resolve_model_path(config.models_dir, config.whisper_model)
    command = [
        binary,
        "-m",
        str(model),
        "-f",
        str(wav_path),
        "-l",
        config.language or "en",
        "-oj",
        "-osrt",
        "-otxt",
        "-of",
        str(output_base),
    ]
    if config.whisper_threads and config.whisper_threads > 0:
        command.extend(["-t", str(config.whisper_threads)])
    prompt = (config.initial_prompt or "").strip()
    if prompt:
        command.extend(["--prompt", prompt])
    if not config.whisper_use_gpu:
        command.append("--no-gpu")
    return command


def convert_to_wav(ffmpeg_bin: str, source: Path, wav_path: Path) -> None:
    binary = which(ffmpeg_bin) or ffmpeg_bin
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        binary,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source),
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(wav_path),
    ]
    completed = subprocess.run(command, capture_output=True, text=True)
    if completed.returncode != 0 or not wav_path.is_file():
        detail = (completed.stderr or completed.stdout or "ffmpeg failed").strip()
        raise TranscribeError(f"Could not convert audio ({source.name}). {detail}")


def concat_wavs(ffmpeg_bin: str, parts: list[Path], destination: Path) -> None:
    if not parts:
        raise TranscribeError("There was no audio to join.")
    if len(parts) == 1:
        if parts[0] != destination:
            destination.write_bytes(parts[0].read_bytes())
        return
    listing = destination.with_suffix(".concat.txt")
    lines = []
    for part in parts:
        escaped = str(part).replace("'", r"'\''")
        lines.append(f"file '{escaped}'")
    listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
    binary = which(ffmpeg_bin) or ffmpeg_bin
    command = [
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
    ]
    completed = subprocess.run(command, capture_output=True, text=True)
    if completed.returncode != 0 or not destination.is_file():
        detail = (completed.stderr or completed.stdout or "ffmpeg failed").strip()
        raise TranscribeError(f"Could not join the recording. {detail}")


def _concat_to_wav(ffmpeg_bin: str, sources: list[Path], wav_path: Path, listing: Path) -> None:
    lines = []
    for source in sources:
        escaped = str(source).replace("'", r"'\''")
        lines.append(f"file '{escaped}'")
    listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
    binary = which(ffmpeg_bin) or ffmpeg_bin
    command = [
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
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(wav_path),
    ]
    completed = subprocess.run(command, capture_output=True, text=True)
    if completed.returncode != 0 or not wav_path.is_file() or wav_path.stat().st_size < 44:
        detail = (completed.stderr or completed.stdout or "ffmpeg failed").strip()
        raise TranscribeError(detail or "Could not join the recording.")


def prepare_wav(
    ffmpeg_bin: str,
    sources: list[Path],
    wav_path: Path,
    work_dir: Path,
    log=None,
) -> list[str]:
    """Join the saved pieces into one 16 kHz mono WAV.

    One ffmpeg pass is tried first. If a piece is damaged, each piece is
    converted on its own and the readable ones are joined. The lesson still
    transcribes.
    """
    notes: list[str] = []
    if not sources:
        raise TranscribeError("No audio was saved for this lesson.")
    if len(sources) == 1:
        convert_to_wav(ffmpeg_bin, sources[0], wav_path)
        return notes
    try:
        _concat_to_wav(ffmpeg_bin, sources, wav_path, work_dir / "pieces.concat.txt")
        return notes
    except TranscribeError as exc:
        if log:
            log(f"Could not join the recording in one pass. Trying each piece. {exc}")
    part_dir = work_dir / "wav-parts"
    part_dir.mkdir(parents=True, exist_ok=True)
    wavs: list[Path] = []
    for source in sources:
        part = part_dir / f"{source.stem}.wav"
        try:
            convert_to_wav(ffmpeg_bin, source, part)
        except TranscribeError as exc:
            notes.append(f"Skipped a damaged audio piece ({source.name}).")
            if log:
                log(str(exc))
            continue
        wavs.append(part)
    if not wavs:
        raise TranscribeError("None of the saved audio could be read.")
    concat_wavs(ffmpeg_bin, wavs, wav_path)
    for part in wavs:
        if part != wav_path and part.exists():
            part.unlink()
    try:
        part_dir.rmdir()
    except OSError:
        pass
    return notes


def _run_command(command: list[str], log=None) -> subprocess.CompletedProcess[str]:
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert process.stdout is not None
    assert process.stderr is not None
    stderr_lines: list[str] = []

    def read_stderr() -> None:
        for line in process.stderr:
            stderr_lines.append(line)
            if log:
                log(line.rstrip())

    reader = threading.Thread(target=read_stderr, daemon=True)
    reader.start()
    stdout = process.stdout.read()
    return_code = process.wait()
    reader.join(timeout=5)
    stderr = "".join(stderr_lines)
    return subprocess.CompletedProcess(command, return_code, stdout, stderr)


class WhisperTranscriber:
    def __init__(self, config: Config):
        self.config = config

    def transcribe(self, wav_path: Path, work_dir: Path, log=None) -> Transcript:
        model = resolve_model_path(self.config.models_dir, self.config.whisper_model)
        if which(self.config.whisper_bin) is None and not Path(self.config.whisper_bin).is_file():
            raise TranscribeError(
                "whisper-cli is not installed. On this Mac, run scripts/install-mac.sh again."
            )
        if not model.is_file():
            raise TranscribeError(
                f"The Whisper model file is missing ({model.name}). "
                "Run scripts/install-mac.sh to download it."
            )
        if not wav_path.is_file() or wav_path.stat().st_size < 44:
            raise TranscribeError("The recording was empty, so there was nothing to transcribe.")

        output_base = work_dir / "whisper"
        command = build_whisper_command(self.config, wav_path, output_base)
        if log:
            log("Starting local transcription with whisper.cpp.")
        completed = _run_command(command, log=log)
        if completed.returncode != 0 and "--prompt" in command:
            # Older binaries reject the prompt flag. Retry once without it.
            if "prompt" in (completed.stderr or "").lower():
                if log:
                    log("This whisper.cpp build ignored the prompt. Trying again without it.")
                trimmed = []
                skip = False
                for part in command:
                    if skip:
                        skip = False
                        continue
                    if part == "--prompt":
                        skip = True
                        continue
                    trimmed.append(part)
                completed = _run_command(trimmed, log=log)
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "whisper-cli failed").strip()
            last = detail[-1200:]
            raise TranscribeError(f"Whisper could not transcribe this lesson. {last}")

        # whisper.cpp names JSON from -of. Copy the canonical name if needed.
        produced = Path(str(output_base) + ".json")
        if produced.is_file():
            target = work_dir / "whisper.json"
            if produced != target:
                target.write_text(produced.read_text(encoding="utf-8"), encoding="utf-8")
        transcript = load_transcript_files(work_dir, completed.stdout or "")
        transcript.text = format_segments(transcript.segments)
        if log:
            count = len(transcript.segments)
            log(f"Transcription finished with {count} timestamped lines.")
        return transcript
