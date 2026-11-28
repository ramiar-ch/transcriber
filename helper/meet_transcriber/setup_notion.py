"""Create the Transcripts database in the tutor's Notion workspace."""

from __future__ import annotations

import argparse
import sys

from meet_transcriber.config import load_config, update_config_file
from meet_transcriber.notion_api import (
    NotionClient,
    NotionError,
    build_database_payload,
    normalize_notion_id,
)


def create_transcripts_database(client: NotionClient, parent_page_id: str, students_db_id: str) -> dict:
    payload = build_database_payload(parent_page_id, students_db_id)
    return client.create_database(payload)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create a Transcripts database in Notion and remember its id in the local config."
    )
    parser.add_argument("--parent", help="Link or id of the Notion page that should contain Transcripts.")
    parser.add_argument("--students", help="Link or id of the existing Students database.")
    parser.add_argument("--config", help="Path to the config file. Defaults to ~/.meet-transcriber/config.json.")
    args = parser.parse_args(argv)

    from pathlib import Path

    config = load_config(Path(args.config) if args.config else None)
    if not config.notion_token:
        print(
            "The Notion token is empty. Open the config file, paste the integration secret "
            "into notion_token, save, and run this again.",
            file=sys.stderr,
        )
        print(f"Config file: {config.config_path}", file=sys.stderr)
        return 1
    try:
        parent = normalize_notion_id(args.parent or config.notion_parent_page_id)
        students = normalize_notion_id(args.students or config.notion_students_db_id)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        print("Example: scripts/setup-notion.sh --parent 'PASTE_PAGE_LINK' --students 'PASTE_STUDENTS_LINK'", file=sys.stderr)
        return 1

    client = NotionClient(config.notion_token, config.notion_version)
    try:
        created = create_transcripts_database(client, parent, students)
    except NotionError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    database_id = created.get("id") or ""
    if not database_id:
        print("Notion did not return a database id.", file=sys.stderr)
        return 1
    path = config.config_path
    if path is None:
        print("No config file path is set.", file=sys.stderr)
        return 1
    update_config_file(
        path,
        {
            "notion_parent_page_id": parent,
            "notion_students_db_id": students,
            "notion_transcripts_db_id": database_id,
        },
    )
    url = created.get("url") or ""
    print("Created the Transcripts database.")
    print(f"Database id: {database_id}")
    if url:
        print(f"Open it: {url}")
    print(f"Saved the id into {path}")
    print("In Notion, the Students database now has a column named Lesson transcripts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
