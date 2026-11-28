"""Split a transcript into Notion blocks that stay inside API limits."""

from __future__ import annotations

from meet_transcriber.constants import NOTION_BLOCK_BATCH, NOTION_TEXT_CHUNK, NOTION_TEXT_LIMIT


def rich_text(content: str, limit: int = NOTION_TEXT_CHUNK) -> list[dict]:
    if limit < 1 or limit > NOTION_TEXT_LIMIT:
        raise ValueError(f"Rich text pieces must be between 1 and {NOTION_TEXT_LIMIT} characters.")
    text = "" if content is None else str(content)
    if text == "":
        return [{"type": "text", "text": {"content": ""}}]
    parts = [text[index : index + limit] for index in range(0, len(text), limit)]
    return [{"type": "text", "text": {"content": part}} for part in parts]


def paragraph_block(content: str) -> dict:
    return {
        "object": "block",
        "type": "paragraph",
        "paragraph": {"rich_text": rich_text(content)},
    }


def heading_block(content: str, level: int = 2) -> dict:
    kind = f"heading_{level}"
    return {
        "object": "block",
        "type": kind,
        kind: {"rich_text": rich_text(content)},
    }


def callout_block(content: str) -> dict:
    return {
        "object": "block",
        "type": "callout",
        "callout": {
            "rich_text": rich_text(content),
            "icon": {"type": "emoji", "emoji": "🎙️"},
            "color": "gray_background",
        },
    }


def divider_block() -> dict:
    return {"object": "block", "type": "divider", "divider": {}}


def group_lines(text: str, max_len: int = NOTION_TEXT_CHUNK) -> list[str]:
    """Group transcript lines into chunks that each fit in one Notion paragraph."""
    pieces: list[str] = []
    for line in (text or "").splitlines():
        line = line.rstrip()
        if not line:
            continue
        while len(line) > max_len:
            pieces.append(line[:max_len])
            line = line[max_len:]
        if line:
            pieces.append(line)
    if not pieces and text and text.strip():
        raw = text.strip()
        pieces = [raw[index : index + max_len] for index in range(0, len(raw), max_len)]

    groups: list[str] = []
    current = ""
    for piece in pieces:
        candidate = piece if not current else f"{current}\n{piece}"
        if len(candidate) <= max_len:
            current = candidate
        else:
            if current:
                groups.append(current)
            current = piece
    if current:
        groups.append(current)
    return groups


def transcript_blocks(transcript: str, intro: str) -> list[dict]:
    blocks: list[dict] = [
        heading_block("Lesson transcript"),
        callout_block(intro or "Lesson transcript."),
        divider_block(),
    ]
    groups = group_lines(transcript)
    if not groups:
        blocks.append(paragraph_block("No speech was detected in this recording."))
        return blocks
    for group in groups:
        blocks.append(paragraph_block(group))
    return blocks


def split_for_create(blocks: list[dict], batch: int = NOTION_BLOCK_BATCH) -> tuple[list[dict], list[list[dict]]]:
    if batch < 1:
        raise ValueError("Batch size must be at least 1.")
    first = blocks[:batch]
    rest = blocks[batch:]
    batches = [rest[index : index + batch] for index in range(0, len(rest), batch)]
    return first, batches


def iter_block_text(block: dict) -> list[str]:
    body = block.get(block.get("type", ""), {})
    if not isinstance(body, dict):
        return []
    return [
        item.get("text", {}).get("content", "")
        for item in body.get("rich_text", [])
        if isinstance(item, dict)
    ]
