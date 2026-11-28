import unittest

from meet_transcriber.matching import Student, canonical_meet_url, extract_meet_code, match_student, meet_key


class MeetKeyTests(unittest.TestCase):
    def test_classic_code_ignores_query_and_case(self):
        self.assertEqual(extract_meet_code("https://meet.google.com/AbC-DeFg-HiJ?authuser=0"), "abc-defg-hij")
        self.assertEqual(
            meet_key("https://meet.google.com/abc-defg-hij?authuser=0"),
            meet_key("ABC-DEFG-HIJ"),
        )

    def test_nickname_link(self):
        self.assertEqual(
            meet_key("https://meet.google.com/lookup/My-Class"),
            "path:lookup/my-class",
        )
        self.assertEqual(
            canonical_meet_url("https://meet.google.com/lookup/My-Class"),
            "https://meet.google.com/lookup/my-class",
        )

    def test_canonical_room(self):
        self.assertEqual(
            canonical_meet_url("https://meet.google.com/abc-defg-hij?hs=122"),
            "https://meet.google.com/abc-defg-hij",
        )

    def test_empty(self):
        self.assertEqual(meet_key(""), "")
        self.assertEqual(meet_key("https://example.com/abc-defg-hij"), "code:abc-defg-hij")


class MatchTests(unittest.TestCase):
    def setUp(self):
        self.students = [
            Student("page-ada", "Ada Lovelace", "https://meet.google.com/abc-defg-hij?authuser=1"),
            Student("page-grace", "Grace Hopper", "xyz-wxyz-xyz"),
            Student("page-blank", "No link", ""),
        ]

    def test_matches_equivalent_links(self):
        found = match_student(self.students, "https://meet.google.com/abc-defg-hij")
        self.assertIsNotNone(found)
        self.assertEqual(found.name, "Ada Lovelace")

    def test_bare_code(self):
        found = match_student(self.students, "XYZ-WXYZ-XYZ")
        self.assertEqual(found.page_id, "page-grace")

    def test_no_match(self):
        self.assertIsNone(match_student(self.students, "https://meet.google.com/zzz-zzzz-zzz"))

    def test_first_student_wins_when_two_share_a_link(self):
        students = [
            Student("one", "First", "https://meet.google.com/abc-defg-hij"),
            Student("two", "Second", "https://meet.google.com/abc-defg-hij"),
        ]
        self.assertEqual(match_student(students, "abc-defg-hij").page_id, "one")

    def test_blank_links_are_not_matches(self):
        self.assertIsNone(match_student([Student("x", "Pat", "  ")], "https://meet.google.com/abc-defg-hij"))


if __name__ == "__main__":
    unittest.main()
