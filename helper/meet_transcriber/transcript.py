"""Turn whisper.cpp output into a timestamped lesson transcript."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

_STAMP_LINE = re.compile(
    r"\[(\d{1,2}:\d{2}:\d{2}[.,]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[.,]\d{1,3})\]\s*(.*)"
)
_SRT_TIME = re.compile(
    r"(\d{1,2}:\d{2}:\d{2}[.,]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[.,]\d{1,3})"
)


@dataclass
class Segment:
    start_ms: int
    end_ms: int
    text: str


@dataclass
class Transcript:
    segments: list[Segment] = field(default_factory=list)
    text: str = ""
    notes: list[str] = field(default_factory=list)
    source: str = ""

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "notes": self.notes,
            "text": self.text,
            "segments": [
                {"startMs": seg.start_ms, "endMs": seg.end_ms, "text": seg.text}
                for seg in self.segments
            ],
        }


def timestamp_to_ms(value: str) -> int:
    text = value.strip().replace(",", ".")
    hours, minutes, rest = text.split(":")
    if "." in rest:
        seconds, millis = rest.split(".", 1)
        millis = int(millis.ljust(3, "0")[:3])
    else:
        seconds, millis = rest, 0
    return ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + millis


def format_clock(ms: int) -> str:
    total = max(0, int(ms) // 1000)
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def format_segments(segments: list[Segment]) -> str:
    lines = []
    for segment in segments:
        text = " ".join(segment.text.split())
        if not text:
            continue
        lines.append(f"[{format_clock(segment.start_ms)}] {text}")
    return "\n".join(lines)


def render_transcript(header: list[str], segments: list[Segment], notes: list[str] | None = None) -> str:
    parts = [line for line in header if line]
    notes = [note for note in (notes or []) if note]
    if notes:
        parts.append("")
        parts.extend(notes)
    body = format_segments(segments)
    parts.append("")
    parts.append(body or "No speech was detected in this recording.")
    return "\n".join(parts).rstrip() + "\n"


def parse_whisper_json(data: dict) -> list[Segment]:
    items = data.get("transcription")
    if items is None:
        items = data.get("segments") or []
    segments: list[Segment] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        offsets = item.get("offsets") or {}
        if isinstance(offsets, dict) and "from" in offsets and "to" in offsets:
            start = int(offsets["from"])
            end = int(offsets["to"])
        elif "start" in item:
            start = int(float(item["start"]) * 1000)
            end = int(float(item.get("end", item["start"])) * 1000)
        else:
            stamps = item.get("timestamps") or {}
            start = timestamp_to_ms(str(stamps.get("from", "00:00:00,000")))
            end = timestamp_to_ms(str(stamps.get("to", "00:00:00,000")))
        if text:
            segments.append(Segment(start, end, text))
    return segments


def parse_timestamped_text(text: str) -> list[Segment]:
    segments: list[Segment] = []
    for line in text.splitlines():
        match = _STAMP_LINE.search(line.strip())
        if not match:
            continue
        spoken = match.group(3).strip()
        if not spoken:
            continue
        segments.append(
            Segment(timestamp_to_ms(match.group(1)), timestamp_to_ms(match.group(2)), spoken)
        )
    return segments


def parse_srt(text: str) -> list[Segment]:
    segments: list[Segment] = []
    blocks = re.split(r"\n\s*\n", text.strip())
    for block in blocks:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        time_index = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if time_index is None:
            continue
        match = _SRT_TIME.search(lines[time_index])
        if not match:
            continue
        spoken = " ".join(lines[time_index + 1 :]).strip()
        if not spoken:
            continue
        segments.append(
            Segment(timestamp_to_ms(match.group(1)), timestamp_to_ms(match.group(2)), spoken)
        )
    return segments


def load_transcript_files(work_dir: Path, stdout: str = "") -> Transcript:
    """Prefer whisper.cpp's JSON, then SRT, then the timestamp lines it prints."""
    json_candidates = sorted(work_dir.glob("*.json"))
    # transcript.json is our own file; whisper output is whisper.json or *.wav.json.
    for path in json_candidates:
        if path.name in {"meta.json", "transcript.json", "notion.json"}:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and (data.get("transcription") or data.get("segments")):
            segments = parse_whisper_json(data)
            return Transcript(segments=segments, text=format_segments(segments), source=path.name)
    for path in sorted(work_dir.glob("*.srt")):
        segments = parse_srt(path.read_text(encoding="utf-8", errors="replace"))
        if segments:
            return Transcript(segments=segments, text=format_segments(segments), source=path.name)
    segments = parse_timestamped_text(stdout)
    return Transcript(segments=segments, text=format_segments(segments), source="stdout" if segments else "")
