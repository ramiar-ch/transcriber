import unittest
from datetime import datetime, timezone

from meet_transcriber.constants import (
    PROP_DATE,
    PROP_LINK,
    PROP_STATUS,
    PROP_STUDENT,
    PROP_TITLE,
    STATUS_NEEDS_MATCH,
    STATUS_NEW,
    STATUS_OPTIONS,
)
from meet_transcriber.notion_api import (
    NotionClient,
    NotionError,
    build_database_payload,
    build_intro,
    build_page_payload,
    friendly_notion_error,
    lesson_title,
    normalize_notion_id,
    parse_student_page,
)
from meet_transcriber.notion_blocks import iter_block_text, split_for_create, transcript_blocks
from meet_transcriber.storage import Session


PARENT = "0123456789abcdef0123456789abcdef"
STUDENTS = "abcdefabcdefabcdefabcdefabcdefab"


def session(**kwargs) -> Session:
    base = dict(
        id="a" * 32,
        status="finalizing",
        meet_url="https://meet.google.com/abc-defg-hij",
        meet_code="abc-defg-hij",
        title="English with Ada",
        started_at="2026-07-15T23:30:00Z",
        ended_at="2026-07-16T00:45:00Z",
    )
    base.update(kwargs)
    return Session(**base)


class NotionShapeTests(unittest.TestCase):
    def test_ids_from_links(self):
        link = "https://www.notion.so/Teaching-home-0123456789abcdef0123456789abcdef?pvs=1"
        self.assertEqual(
            normalize_notion_id(link),
            "01234567-89ab-cdef-0123-456789abcdef",
        )
        self.assertEqual(
            normalize_notion_id("01234567-89ab-cdef-0123-456789abcdef"),
            "01234567-89ab-cdef-0123-456789abcdef",
        )

    def test_database_schema(self):
        payload = build_database_payload(normalize_notion_id(PARENT), normalize_notion_id(STUDENTS))
        props = payload["properties"]
        self.assertEqual(set(props), {PROP_TITLE, PROP_STUDENT, PROP_DATE, PROP_LINK, PROP_STATUS})
        self.assertEqual(props[PROP_TITLE], {"title": {}})
        self.assertEqual(props[PROP_LINK], {"url": {}})
        self.assertIn("date", props[PROP_DATE])
        relation = props[PROP_STUDENT]["relation"]
        self.assertEqual(relation["database_id"], normalize_notion_id(STUDENTS))
        self.assertEqual(relation["dual_property"]["synced_property_name"], "Lesson transcripts")
        names = [option["name"] for option in props[PROP_STATUS]["select"]["options"]]
        self.assertEqual(names, [name for name, _colour in STATUS_OPTIONS])

    def test_matched_page(self):
        started = session().started_at
        title = lesson_title("Ada Lovelace", started)
        self.assertEqual(title, "Ada Lovelace - 16 Jul 2026")
        blocks = transcript_blocks("[00:00:01] Hello", build_intro(session(), "Ada Lovelace"))
        payload = build_page_payload(
            database_id="db",
            title=title,
            student_page_id="student-page",
            started_at=started,
            ended_at=session().ended_at,
            meet_url=session().meet_url,
            status=STATUS_NEW,
            children=blocks,
        )
        props = payload["properties"]
        self.assertEqual(props[PROP_TITLE]["title"][0]["text"]["content"], title)
        self.assertEqual(props[PROP_STUDENT]["relation"], [{"id": "student-page"}])
        self.assertEqual(props[PROP_STATUS]["select"]["name"], "New")
        self.assertEqual(props[PROP_LINK]["url"], "https://meet.google.com/abc-defg-hij")
        date = props[PROP_DATE]["date"]
        self.assertEqual(date["time_zone"], "Europe/London")
        self.assertTrue(date["start"].startswith("2026-07-16T00:30:00"))
        self.assertTrue(date["end"].startswith("2026-07-16T01:45:00"))
        self.assertIn("Ada Lovelace", build_intro(session(), "Ada Lovelace"))

    def test_unmatched_page_has_no_relation(self):
        title = lesson_title(None, "2026-11-28T17:00:00Z")
        self.assertEqual(title, "Unmatched lesson - 28 Nov 2026")
        payload = build_page_payload(
            database_id="db",
            title=title,
            student_page_id=None,
            started_at="2026-11-28T17:00:00Z",
            ended_at="2026-11-28T16:00:00Z",
            meet_url="https://meet.google.com/zzz-zzzz-zzz",
            status=STATUS_NEEDS_MATCH,
            children=[],
        )
        self.assertNotIn(PROP_STUDENT, payload["properties"])
        self.assertEqual(payload["properties"][PROP_STATUS]["select"]["name"], "Needs matching")
        self.assertNotIn("end", payload["properties"][PROP_DATE]["date"])

    def test_student_property_names(self):
        page = {
            "id": "student-1",
            "properties": {
                "Student": {"type": "title", "title": [{"plain_text": "Ada Lovelace"}]},
                "Lesson Link": {"type": "url", "url": "https://meet.google.com/abc-defg-hij"},
            },
        }
        student = parse_student_page(page, "Student", "Lesson Link")
        self.assertEqual(student.name, "Ada Lovelace")
        with self.assertRaises(NotionError):
            parse_student_page(page, "Student", "Meet URL")

    def test_friendly_errors_do_not_include_a_token(self):
        text = friendly_notion_error(401, {"message": "API token is invalid."})
        self.assertIn("notion_token", text)
        self.assertNotIn("secret_", text)


class ChunkTests(unittest.TestCase):
    def test_long_transcript_stays_within_notion_limits(self):
        line = "[00:00:00] " + ("word " * 80)
        transcript = "\n".join(line for _ in range(400))
        blocks = transcript_blocks(transcript, "Intro " + ("detail " * 100))
        for block in blocks:
            for piece in iter_block_text(block):
                self.assertLessEqual(len(piece), 2000)
                self.assertLessEqual(len(piece), 1900)
        first, rest = split_for_create(blocks)
        self.assertLessEqual(len(first), 100)
        self.assertGreater(len(rest), 0)
        for batch in rest:
            self.assertLessEqual(len(batch), 100)
        self.assertEqual(sum(len(batch) for batch in rest) + len(first), len(blocks))

    def test_single_huge_line_is_split(self):
        blocks = transcript_blocks("x" * 5000, "hi")
        paragraphs = [block for block in blocks if block["type"] == "paragraph"]
        joined = "".join(
            piece for block in paragraphs for piece in iter_block_text(block)
        )
        self.assertEqual(joined, "x" * 5000)
        self.assertGreater(len(paragraphs), 1)

    def test_empty_transcript_still_makes_a_page_body(self):
        blocks = transcript_blocks("  \n", "Recorded.")
        self.assertTrue(any("No speech" in "".join(iter_block_text(block)) for block in blocks))


class ClientTests(unittest.TestCase):
    def test_save_matches_student_and_appends_overflow_blocks(self):
        calls = []

        def transport(method, url, headers, body):
            import json

            payload = json.loads(body.decode()) if body else None
            calls.append((method, url, payload, headers.get("Notion-Version"), headers.get("Authorization")))
            if url.endswith("/query"):
                return 200, {
                    "results": [
                        {
                            "id": "student-ada",
                            "properties": {
                                "Student": {"type": "title", "title": [{"plain_text": "Ada Lovelace"}]},
                                "Lesson Link": {
                                    "type": "url",
                                    "url": "https://meet.google.com/abc-defg-hij?authuser=0",
                                },
                            },
                        }
                    ],
                    "has_more": False,
                }
            if url.endswith("/pages"):
                self.assertEqual(payload["properties"]["Status"]["select"]["name"], "New")
                self.assertEqual(payload["properties"]["Student"]["relation"][0]["id"], "student-ada")
                self.assertLessEqual(len(payload["children"]), 100)
                return 200, {"id": "page-1", "url": "https://www.notion.so/page-1"}
            if url.endswith("/children"):
                self.assertLessEqual(len(payload["children"]), 100)
                return 200, {"results": []}
            raise AssertionError(url)

        from meet_transcriber.config import Config
        from meet_transcriber.notion_api import NotionSaver

        config = Config(
            notion_token="secret_test",
            notion_transcripts_db_id="trans-db",
            notion_students_db_id="students-db",
        )
        saver = NotionSaver(config, NotionClient("secret_test", transport=transport))
        text = "\n".join("y" * 1900 for _ in range(120))
        saved = saver.save(session(), text)
        self.assertEqual(saved.student_name, "Ada Lovelace")
        self.assertEqual(saved.status, "New")
        self.assertEqual(saved.url, "https://www.notion.so/page-1")
        self.assertTrue(any(url.endswith("/children") for _method, url, *_rest in calls))
        self.assertTrue(all(auth == "Bearer secret_test" for *_, auth in calls))

    def test_no_match_uses_needs_matching_and_omits_relation(self):
        seen = {}

        def transport(method, url, headers, body):
            import json

            payload = json.loads(body.decode()) if body else None
            if url.endswith("/query"):
                return 200, {
                    "results": [
                        {
                            "id": "other",
                            "properties": {
                                "Student": {"type": "title", "title": [{"plain_text": "Grace"}]},
                                "Lesson Link": {"type": "url", "url": "https://meet.google.com/zzz-zzzz-zzz"},
                            },
                        }
                    ],
                    "has_more": False,
                }
            seen["payload"] = payload
            return 200, {"id": "page-2", "url": "https://www.notion.so/page-2"}

        from meet_transcriber.config import Config
        from meet_transcriber.notion_api import NotionSaver

        config = Config(
            notion_token="secret_test",
            notion_transcripts_db_id="trans-db",
            notion_students_db_id="students-db",
        )
        saver = NotionSaver(config, NotionClient("secret_test", transport=transport))
        saved = saver.save(session(), "[00:00:00] Hello")
        self.assertIsNone(saved.student_name)
        self.assertEqual(saved.status, "Needs matching")
        self.assertNotIn("Student", seen["payload"]["properties"])
        self.assertEqual(seen["payload"]["properties"]["Status"]["select"]["name"], "Needs matching")

    def test_retries_429_then_succeeds(self):
        attempts = {"n": 0}

        def transport(method, url, headers, body):
            attempts["n"] += 1
            if attempts["n"] < 3:
                return 429, {"message": "rate limited"}
            return 200, {"id": "me"}

        client = NotionClient("secret_test", transport=transport)
        self.assertEqual(client.me()["id"], "me")
        self.assertGreaterEqual(attempts["n"], 3)

    def test_pagination(self):
        def transport(method, url, headers, body):
            import json

            payload = json.loads(body.decode())
            if not payload.get("start_cursor"):
                return 200, {
                    "results": [
                        {
                            "id": "s1",
                            "properties": {
                                "Student": {"type": "title", "title": [{"plain_text": "One"}]},
                                "Lesson Link": {"type": "url", "url": "https://meet.google.com/aaa-aaaa-aaa"},
                            },
                        }
                    ],
                    "has_more": True,
                    "next_cursor": "cursor-2",
                }
            self.assertEqual(payload["start_cursor"], "cursor-2")
            return 200, {
                "results": [
                    {
                        "id": "s2",
                        "properties": {
                            "Student": {"type": "title", "title": [{"plain_text": "Two"}]},
                            "Lesson Link": {"type": "url", "url": None},
                        },
                    }
                ],
                "has_more": False,
            }

        students = NotionClient("t", transport=transport).list_students("db", "Student", "Lesson Link")
        self.assertEqual([student.name for student in students], ["One", "Two"])


if __name__ == "__main__":
    unittest.main()
