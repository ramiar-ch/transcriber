import json
import unittest
from datetime import datetime, timezone

from meet_transcriber.timeutil import format_london_date, format_london_range, notion_timestamp
from meet_transcriber.transcript import (
    format_clock,
    format_segments,
    load_transcript_files,
    parse_srt,
    parse_timestamped_text,
    parse_whisper_json,
    render_transcript,
    timestamp_to_ms,
)


class TimeTests(unittest.TestCase):
    def test_winter_is_gmt(self):
        moment = datetime(2026, 11, 28, 23, 30, tzinfo=timezone.utc)
        self.assertEqual(format_london_date(moment), "28 Nov 2026")
        self.assertTrue(notion_timestamp(moment).endswith("+00:00"))

    def test_summer_is_bst_and_can_cross_midnight(self):
        moment = datetime(2026, 7, 15, 23, 30, tzinfo=timezone.utc)
        self.assertEqual(format_london_date(moment), "16 Jul 2026")
        end = datetime(2026, 7, 16, 0, 45, tzinfo=timezone.utc)
        label = format_london_range(moment, end)
        self.assertIn("16 Jul 2026", label)
        self.assertIn("00:30", label)
        self.assertIn("01:45", label)
        self.assertIn("London time", label)


class ParseTests(unittest.TestCase):
    def test_whisper_json_offsets_are_milliseconds(self):
        data = {
            "transcription": [
                {
                    "timestamps": {"from": "00:00:01,200", "to": "00:00:04,000"},
                    "offsets": {"from": 1200, "to": 4000},
                    "text": " Hello there. ",
                }
            ]
        }
        segments = parse_whisper_json(data)
        self.assertEqual(segments[0].start_ms, 1200)
        self.assertEqual(segments[0].text, "Hello there.")
        self.assertEqual(format_segments(segments), "[00:00:01] Hello there.")

    def test_seconds_shape(self):
        segments = parse_whisper_json({"segments": [{"start": 1.5, "end": 2.25, "text": "Yes"}]})
        self.assertEqual(segments[0].start_ms, 1500)
        self.assertEqual(format_clock(segments[0].start_ms), "00:00:01")

    def test_srt_and_stdout(self):
        srt = "1\n00:00:00,000 --> 00:00:02,000\nGood morning\n\n2\n00:01:03,000 --> 00:01:05,500\nLet's start\n"
        segments = parse_srt(srt)
        self.assertEqual(len(segments), 2)
        self.assertEqual(segments[1].start_ms, timestamp_to_ms("00:01:03.000"))
        stdout = "[00:00:00.000 --> 00:00:02.000]   Good morning\nnoise\n"
        self.assertEqual(parse_timestamped_text(stdout)[0].text, "Good morning")

    def test_load_prefers_json_over_srt(self, tmp_path=None):
        import tempfile
        from pathlib import Path

        folder = Path(tempfile.mkdtemp())
        (folder / "whisper.json").write_text(
            json.dumps({"transcription": [{"offsets": {"from": 0, "to": 1000}, "text": "From json"}]}),
            encoding="utf-8",
        )
        (folder / "whisper.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nFrom srt\n", encoding="utf-8")
        (folder / "meta.json").write_text("{}", encoding="utf-8")
        loaded = load_transcript_files(folder, "[00:00:00.000 --> 00:00:01.000] From stdout")
        self.assertEqual(loaded.source, "whisper.json")
        self.assertIn("From json", loaded.text)

    def test_render_includes_header_and_empty_notice(self):
        text = render_transcript(["Lesson transcript", "https://meet.google.com/abc-defg-hij"], [], ["A note"])
        self.assertIn("A note", text)
        self.assertIn("No speech was detected", text)


if __name__ == "__main__":
    unittest.main()
