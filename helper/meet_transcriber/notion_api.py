"""Notion official API: match a student and save a transcript page.

This is the only networked part of a lesson. Audio never goes to Notion;
the finished transcript text does.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlparse

from meet_transcriber.constants import (
    NOTION_API,
    NOTION_VERSION,
    PROP_DATE,
    PROP_LINK,
    PROP_STATUS,
    PROP_STUDENT,
    PROP_TITLE,
    STATUS_NEEDS_MATCH,
    STATUS_NEW,
    STATUS_OPTIONS,
)
from meet_transcriber.matching import Student, match_student
from meet_transcriber.notion_blocks import split_for_create, transcript_blocks
from meet_transcriber.timeutil import format_london_date, notion_timestamp, parse_iso

Transport = Callable[[str, str, dict, bytes | None], tuple[int, dict | list | str]]


class NotionError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


@dataclass
class NotionSave:
    page_id: str
    url: str
    student_name: str | None
    student_page_id: str | None
    status: str
    title: str


def normalize_notion_id(value: str) -> str:
    raw = (value or "").strip()
    if not raw:
        raise ValueError("A Notion link or ID is required.")
    if raw.startswith("http://") or raw.startswith("https://"):
        path = urlparse(raw).path
    else:
        path = raw
    slug = path.rstrip("/").split("/")[-1].replace("-", "")
    match = re.search(r"([0-9a-fA-F]{32})$", slug)
    if match is None:
        compact = re.sub(r"[^0-9a-fA-F]", "", raw)
        match = re.search(r"([0-9a-fA-F]{32})$", compact)
    if match is None:
        raise ValueError(
            "That does not look like a Notion link. In Notion, use Copy link and paste the whole link."
        )
    compact = match.group(1).lower()
    return f"{compact[0:8]}-{compact[8:12]}-{compact[12:16]}-{compact[16:20]}-{compact[20:32]}"


def _plain(items: list | None) -> str:
    if not items:
        return ""
    return "".join(str(item.get("plain_text", "")) for item in items if isinstance(item, dict)).strip()


def read_property_text(prop: dict | None) -> str:
    if not isinstance(prop, dict):
        return ""
    kind = prop.get("type")
    if kind == "url":
        return str(prop.get("url") or "").strip()
    if kind == "title":
        return _plain(prop.get("title"))
    if kind == "rich_text":
        return _plain(prop.get("rich_text"))
    if kind == "email":
        return str(prop.get("email") or "").strip()
    return ""


def parse_student_page(page: dict, title_prop: str, link_prop: str) -> Student:
    properties = page.get("properties") or {}
    if title_prop not in properties:
        raise NotionError(
            f"The Students database has no property named {title_prop!r}. "
            "In the config file, set students_title_property to the column that holds the student's name."
        )
    if link_prop not in properties:
        raise NotionError(
            f"The Students database has no property named {link_prop!r}. "
            "In the config file, set students_link_property to the column that holds the Google Meet link."
        )
    return Student(
        page_id=page.get("id", ""),
        name=read_property_text(properties.get(title_prop)) or "Student",
        lesson_link=read_property_text(properties.get(link_prop)),
    )


def lesson_title(student_name: str | None, started_at: str) -> str:
    label = format_london_date(started_at)
    if student_name:
        title = f"{student_name} - {label}"
    else:
        title = f"Unmatched lesson - {label}"
    return title[:200]


def build_intro(session, student_name: str | None, notes: list[str] | None = None) -> str:
    started = parse_iso(session.started_at)
    ended = parse_iso(session.ended_at) if session.ended_at else None
    from meet_transcriber.timeutil import format_london_range

    when = format_london_range(started, ended) if started else "an unknown time"
    lines = [f"Recorded {when}."]
    if session.meet_url:
        lines.append(f"Meet link: {session.meet_url}")
    if session.title:
        lines.append(f"Meeting title: {session.title}")
    if student_name:
        lines.append(f"Student: {student_name}")
    else:
        lines.append("No student matched this Meet link. The status is Needs matching.")
    for note in notes or []:
        if note:
            lines.append(note)
    return "\n".join(lines)


def build_page_payload(
    *,
    database_id: str,
    title: str,
    student_page_id: str | None,
    started_at: str,
    ended_at: str | None,
    meet_url: str,
    status: str,
    children: list[dict],
) -> dict:
    properties: dict = {
        PROP_TITLE: {"title": [{"type": "text", "text": {"content": title[:200]}}]},
        PROP_LINK: {"url": meet_url or None},
        PROP_STATUS: {"select": {"name": status}},
    }
    start = notion_timestamp(started_at)
    date_value: dict = {"start": start, "time_zone": "Europe/London"}
    if ended_at:
        end = notion_timestamp(ended_at)
        if end > start:
            date_value["end"] = end
    properties[PROP_DATE] = {"date": date_value}
    if student_page_id:
        properties[PROP_STUDENT] = {"relation": [{"id": student_page_id}]}
    return {
        "parent": {"database_id": database_id},
        "icon": {"type": "emoji", "emoji": "🎙️"},
        "properties": properties,
        "children": children,
    }


def build_database_payload(parent_page_id: str, students_db_id: str) -> dict:
    return {
        "parent": {"type": "page_id", "page_id": parent_page_id},
        "title": [{"type": "text", "text": {"content": "Transcripts"}}],
        "properties": {
            PROP_TITLE: {"title": {}},
            PROP_STUDENT: {
                "relation": {
                    "database_id": students_db_id,
                    "type": "dual_property",
                    "dual_property": {"synced_property_name": "Lesson transcripts"},
                }
            },
            PROP_DATE: {"date": {}},
            PROP_LINK: {"url": {}},
            PROP_STATUS: {
                "select": {
                    "options": [{"name": name, "color": colour} for name, colour in STATUS_OPTIONS]
                }
            },
        },
    }


def friendly_notion_error(status: int, payload) -> str:
    message = ""
    if isinstance(payload, dict):
        message = str(payload.get("message") or "")
    if status == 401:
        return (
            "Notion rejected the integration token. Open the config file and check notion_token. "
            "It is the secret from notion.so/my-integrations."
        )
    if status == 403:
        return (
            "Notion refused this request. Share the Students database and the parent page "
            "with the integration (open the page, …, Connections)."
        )
    if status == 404:
        return (
            "Notion could not find that page or database. Share it with the integration and "
            "check the links you pasted. " + message
        ).strip()
    if status == 429:
        return "Notion is busy. Wait a moment and try again."
    detail = f" {message}" if message else ""
    return f"Notion returned an error ({status}).{detail}"


def urllib_transport(method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, dict | list | str]:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read()
            status = response.status
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
    if not raw:
        return status, {}
    try:
        return status, json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError:
        return status, raw.decode("utf-8", errors="replace")


class NotionClient:
    def __init__(self, token: str, version: str = NOTION_VERSION, transport: Transport | None = None):
        self.token = token.strip()
        self.version = version
        self.transport = transport or urllib_transport

    def _request(self, method: str, path: str, payload: dict | None = None, retries: int = 4):
        if not self.token:
            raise NotionError(
                "Notion is not set up yet. Paste the integration token into the config file."
            )
        url = path if path.startswith("http") else f"{NOTION_API}{path}"
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Notion-Version": self.version,
            "Content-Type": "application/json",
        }
        delay = 1.0
        last_status = None
        last_payload: dict | list | str = {}
        for attempt in range(retries):
            status, last_payload = self.transport(method, url, headers, body)
            last_status = status
            if status == 429 or status >= 500:
                if attempt == retries - 1:
                    break
                time.sleep(delay)
                delay = min(delay * 2, 8)
                continue
            if status >= 400:
                raise NotionError(friendly_notion_error(status, last_payload), status=status)
            return last_payload
        raise NotionError(friendly_notion_error(last_status or 0, last_payload), status=last_status)

    def me(self) -> dict:
        result = self._request("GET", "/users/me", None)
        return result if isinstance(result, dict) else {}

    def query_database(self, database_id: str, payload: dict | None = None) -> dict:
        result = self._request("POST", f"/databases/{database_id}/query", payload or {})
        return result if isinstance(result, dict) else {}

    def create_page(self, payload: dict) -> dict:
        result = self._request("POST", "/pages", payload)
        return result if isinstance(result, dict) else {}

    def append_children(self, block_id: str, children: list[dict]) -> dict:
        result = self._request("PATCH", f"/blocks/{block_id}/children", {"children": children})
        return result if isinstance(result, dict) else {}

    def create_database(self, payload: dict) -> dict:
        result = self._request("POST", "/databases", payload)
        return result if isinstance(result, dict) else {}

    def list_students(self, database_id: str, title_prop: str, link_prop: str) -> list[Student]:
        students: list[Student] = []
        cursor = None
        while True:
            payload: dict = {"page_size": 100}
            if cursor:
                payload["start_cursor"] = cursor
            data = self.query_database(database_id, payload)
            for page in data.get("results") or []:
                if page.get("archived") or page.get("in_trash"):
                    continue
                students.append(parse_student_page(page, title_prop, link_prop))
            if not data.get("has_more"):
                break
            cursor = data.get("next_cursor")
            if not cursor:
                break
        return students


class NotionSaver:
    def __init__(self, config, client: NotionClient | None = None):
        self.config = config
        self.client = client or NotionClient(config.notion_token, config.notion_version)

    def configured(self) -> bool:
        return self.config.notion_configured()

    def save(self, session, transcript_text: str, notes: list[str] | None = None) -> NotionSave:
        if not self.configured():
            raise NotionError(
                "Notion is not set up yet. Add the token and run scripts/setup-notion.sh."
            )
        student = None
        if self.config.students_configured():
            students = self.client.list_students(
                self.config.notion_students_db_id,
                self.config.students_title_property,
                self.config.students_link_property,
            )
            student = match_student(students, session.meet_url)
        name = student.name if student else None
        status = STATUS_NEW if student else STATUS_NEEDS_MATCH
        title = lesson_title(name, session.started_at)
        intro = build_intro(session, name, notes)
        blocks = transcript_blocks(transcript_text, intro)
        first, rest = split_for_create(blocks)
        payload = build_page_payload(
            database_id=self.config.notion_transcripts_db_id,
            title=title,
            student_page_id=student.page_id if student else None,
            started_at=session.started_at,
            ended_at=session.ended_at,
            meet_url=session.meet_url,
            status=status,
            children=first,
        )
        page = self.client.create_page(payload)
        page_id = page.get("id") or ""
        if not page_id:
            raise NotionError("Notion did not return a page id.")
        for batch in rest:
            self.client.append_children(page_id, batch)
        url = page.get("url") or f"https://www.notion.so/{page_id.replace('-', '')}"
        return NotionSave(
            page_id=page_id,
            url=url,
            student_name=name,
            student_page_id=student.page_id if student else None,
            status=status,
            title=title,
        )
