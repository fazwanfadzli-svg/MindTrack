"""Tests for the rule-based "This week at a glance" summary on the counselor's student page.
Run:  python -m unittest discover -s tests -v"""
import os, sys, unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_PATH"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test.db")

import dass  # noqa: E402
import weekly_summary as ws  # noqa: E402

NOW = datetime(2026, 12, 14, 12, 0, 0)


def r(days_ago, label="Normal", text="Normal day at uni.", crisis=0, followed_up=0, mood=None):
    return {"id": days_ago, "created_at": (NOW - timedelta(days=days_ago, hours=1)).strftime("%Y-%m-%d %H:%M:%S"),
            "label": label, "statement": text, "crisis": crisis, "followed_up": followed_up, "self_mood": mood,
            "rule": 0, "confidence": 0.9}


def dass_view(days_ago=1, **levels):
    answers = {i: 0 for i in range(1, 22)}
    for scale, value in levels.items():
        for i in dass.SUBSCALES[scale]:
            answers[i] = value
    return {"created_at": (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S"), "res": dass.score(answers)}


class WeeklySummaryTests(unittest.TestCase):
    def test_headline_counts_and_most_common_mood(self):
        rows = [r(1, "Anxiety", "Worried about my exams and I can't sleep"), r(2, "Anxiety", "Finals next week"),
                r(3, "Normal"), r(9, "Normal")]
        s = ws.build(rows, None, NOW)
        self.assertEqual(s["headline"], "3 check-ins this week, mostly Worried (2 of 3).")
        self.assertIn("Mentions exams or studies and sleep or tiredness.", s["points"])
        self.assertIn("Looks harder than last week (1 check-in last week).", s["points"])
        self.assertIn("No questionnaire yet.", s["points"])

    def test_headline_does_not_hide_a_harder_checkin(self):
        s = ws.build([r(1, "Depression", crisis=1), r(2), r(3)], None, NOW)
        self.assertEqual(s["headline"], "3 check-ins this week, mostly Okay (2 of 3), but 1 Need support.")

    def test_never_quotes_the_student(self):
        secret = "My exams are going terribly and my roommate Farah ignores me"
        s = ws.build([r(1, "Anxiety", secret)], None, NOW)
        text = " ".join([s["headline"]] + s["points"])
        self.assertNotIn("Farah", text)
        self.assertNotIn("terribly", text)

    def test_better_and_same_trend(self):
        better = ws.build([r(1), r(2), r(8, "Depression"), r(9, "Depression")], None, NOW)
        self.assertIn("Looks better than last week (2 check-ins last week).", better["points"])
        same = ws.build([r(1, "Anxiety"), r(8, "Anxiety")], None, NOW)
        self.assertIn("About the same as last week (1 check-in last week).", same["points"])

    def test_alerts_quiet_and_no_checkins(self):
        rows = [r(10, "Depression", crisis=1), r(12)]
        s = ws.build(rows, None, NOW)
        self.assertEqual(s["headline"], "No check-ins this week. Last one was 10 days ago.")
        self.assertIn("1 crisis alert still open.", s["points"])
        self.assertIn("Gone quiet: no check-in for 10 days after 2 before.", s["points"])
        self.assertEqual(ws.build([], None, NOW)["headline"], "No check-ins yet.")

    def test_dass_lines(self):
        severe = ws.build([], dass_view(anxiety=3), NOW)["points"][-1]
        self.assertTrue(severe.startswith("Questionnaire (Yesterday): worry (anxiety) extremely severe"), severe)
        calm = ws.build([], dass_view(), NOW)["points"][-1]
        self.assertEqual(calm, "Questionnaire (Yesterday): all areas normal or mild.")
        old = ws.build([], dass_view(days_ago=20), NOW)["points"][-1]
        self.assertTrue(old.endswith("It is over 2 weeks old."))

    def test_mood_taps(self):
        s = ws.build([r(1, mood=2), r(2, mood=2), r(3, mood=4)], None, NOW)
        self.assertIn("Own mood taps: mostly Down (3 taps).", s["points"])
