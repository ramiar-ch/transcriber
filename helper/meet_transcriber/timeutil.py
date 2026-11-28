"""Europe/London formatting for lesson titles and Notion dates."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from meet_transcriber.constants import TIMEZONE

LONDON = ZoneInfo(TIMEZONE)


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=LONDON)
    return parsed


def ensure_datetime(value: datetime | str) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    parsed = parse_iso(value)
    if parsed is None:
        raise ValueError("Missing date.")
    return parsed


def to_london(value: datetime | str) -> datetime:
    return ensure_datetime(value).astimezone(LONDON)


def format_london_date(value: datetime | str) -> str:
    local = to_london(value)
    return f"{local.day} {local.strftime('%b %Y')}"


def format_london_clock(value: datetime | str) -> str:
    return to_london(value).strftime("%H:%M")


def format_london_range(start: datetime | str, end: datetime | str | None) -> str:
    start_local = to_london(start)
    start_label = f"{format_london_date(start_local)}, {format_london_clock(start_local)}"
    if end is None:
        return f"{start_label} (London time)"
    end_local = to_london(end)
    if end_local <= start_local:
        return f"{start_label} (London time)"
    if start_local.date() == end_local.date():
        return f"{start_label}–{format_london_clock(end_local)} (London time)"
    return (
        f"{start_label}–{format_london_date(end_local)}, "
        f"{format_london_clock(end_local)} (London time)"
    )


def notion_timestamp(value: datetime | str) -> str:
    return to_london(value).isoformat(timespec="seconds")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    return utc_now().replace(microsecond=0).isoformat().replace("+00:00", "Z")
