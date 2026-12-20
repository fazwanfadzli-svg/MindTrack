"""Tests for the one-line "Last 4 weeks" pattern on the counselor's student page.
Run:  python -m unittest discover -s tests -v"""
import os, sys, unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_PATH"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test.db")

import four_weeks as fw  # noqa: E402

NOW = datetime(2026, 12, 15, 12, 0, 0)


def r(day, label="Normal", crisis=0, text="secret words the student wrote"):
    """day = day of the month (Nov if > 15, else Dec)."""
    month = 11 if day > 15 else 12
    return {"id": month * 100 + day, "created_at": datetime(2026, month, day, 10, 0).strftime("%Y-%m-%d %H:%M:%S"),
            "label": label, "crisis": crisis, "statement": text}


class FourWeeksTests(unittest.TestCase):
    def test_example_mostly_crisis_and_recent_run(self):
        rows = [r(20, "Anxiety"), r(22, "Anxiety"), r(24, "Anxiety"), r(26, "Anxiety", crisis=1), r(28), r(1), r(5)]
        self.assertEqual(fw.build(rows, NOW),
                         "Last 4 weeks (7 check-ins): mostly Anxiety (3 of 7), 1 crisis on 26 Nov, Normal since 28 Nov.")

    def test_mostly_and_current_run_are_the_same(self):
        rows = [r(25, "Anxiety"), r(27), r(29), r(1), r(3)]
        self.assertEqual(fw.build(rows, NOW),
                         "Last 4 weeks (5 check-ins): mostly Normal (4 of 5), all Normal since 27 Nov.")

    def test_old_checkins_are_ignored(self):
        rows = [r(1, "Depression"), r(5, "Depression"), r(16, "Anxiety")]
        rows[2]["created_at"] = "2026-10-01 10:00:00"
        self.assertEqual(fw.build(rows, NOW), "Last 4 weeks (2 check-ins): all Depression.")

    def test_nothing_in_window_and_no_rows(self):
        old = r(1); old["created_at"] = "2026-10-01 10:00:00"
        self.assertEqual(fw.build([old], NOW), "Last 4 weeks: no check-ins.")
        self.assertIsNone(fw.build([], NOW))

    def test_several_crises_and_crisis_last(self):
        rows = [r(20, "Suicidal"), r(25, "Depression"), r(1, "Depression", crisis=1), r(3, "Suicidal")]
        self.assertEqual(fw.build(rows, NOW), "Last 4 weeks (4 check-ins): 3 crises, latest on 3 Dec.")

    def test_two_crises_and_single_latest(self):
        rows = [r(20, "Anxiety", crisis=1), r(22), r(23), r(2, "Anxiety", crisis=1), r(4, "Depression")]
        self.assertEqual(fw.build(rows, NOW),
                         "Last 4 weeks (5 check-ins): 2 crises (20 Nov and 2 Dec), latest Depression on 4 Dec.")

    def test_mixed_and_single(self):
        self.assertEqual(fw.build([r(1), r(3, "Anxiety")], NOW),
                         "Last 4 weeks (2 check-ins): mixed results, latest Anxiety on 3 Dec.")
        self.assertEqual(fw.build([r(3, "Anxiety")], NOW), "Last 4 weeks (1 check-in): Anxiety.")

    def test_never_shows_student_text(self):
        rows = [r(20, "Anxiety"), r(1, "Depression", crisis=1), r(3)]
        self.assertNotIn("secret", fw.build(rows, NOW))


if __name__ == "__main__":
    unittest.main()
