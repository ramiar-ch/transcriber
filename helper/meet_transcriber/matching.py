"""Match a Google Meet link to a student record."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

# Classic Meet room codes look like abc-defg-hij.
_CODE = re.compile(r"[a-zA-Z]{3}-[a-zA-Z]{4}-[a-zA-Z]{3}")


@dataclass(frozen=True)
class Student:
    page_id: str
    name: str
    lesson_link: str


def extract_meet_code(value: str | None) -> str:
    if not value:
        return ""
    match = _CODE.search(value)
    return match.group(0).lower() if match else ""


def meet_key(value: str | None) -> str:
    """Stable key for a Meet link, a bare room code, or a nickname path.

    A classic room code wins over the rest of the URL, so a stored link with
    extra query parameters still matches the live call.
    """
    if not value:
        return ""
    code = extract_meet_code(value)
    if code:
        return f"code:{code}"
    text = value.strip()
    if not text:
        return ""
    parsed = urlparse(text if "://" in text else f"https://{text}")
    host = parsed.netloc.lower().removeprefix("www.")
    if host == "meet.google.com":
        path = parsed.path.strip("/").lower()
        if path:
            return f"path:{path}"
    return ""


def canonical_meet_url(value: str | None) -> str:
    key = meet_key(value)
    if key.startswith("code:"):
        return f"https://meet.google.com/{key.removeprefix('code:')}"
    if key.startswith("path:"):
        return f"https://meet.google.com/{key.removeprefix('path:')}"
    return ""


def match_student(students: list[Student], meet_url: str | None) -> Student | None:
    wanted = meet_key(meet_url)
    if not wanted:
        return None
    for student in students:
        if meet_key(student.lesson_link) == wanted:
            return student
    return None
