"""Tests for the counselor pages (overview, students, student page, alerts, follow-up, CSV).
Run:  python -m unittest discover -s tests -v"""
import os, sys, unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_PATH"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test.db")

from werkzeug.security import generate_password_hash  # noqa: E402

import app as webapp  # noqa: E402
import counselor  # noqa: E402
import db  # noqa: E402
import summary  # noqa: E402

PW = generate_password_hash("x" * 8)


class CounselorHelperTests(unittest.TestCase):
    def row(self, **kw):
        base = {"id": 1, "statement": "I feel fine", "label": "Normal", "confidence": 0.9, "crisis": 0, "rule": 0,
                "followed_up": 0, "self_mood": None, "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        return base | kw

    def test_reasons_explain_each_kind_of_alert(self):
        self.assertEqual(counselor.alert_reasons(self.row()), [])
        rule = counselor.alert_reasons(self.row(crisis=1, rule=1, label="Suicidal", statement="[Chat] x"))
        self.assertEqual(rule, ["Safety phrase matched", "From chat"])
        model = counselor.alert_reasons(self.row(crisis=1, label="Suicidal", confidence=0.43))
        self.assertEqual(model, ["Model: most likely Suicidal (43%)", "From check-in"])
        threshold = counselor.alert_reasons(self.row(crisis=1, label="Depression"))
        self.assertIn("Suicidal chance at least 30%", threshold[0])

    def test_chat_prefix_is_hidden_and_crisis_shows_as_suicidal(self):
        it = counselor.item(self.row(crisis=1, label="Depression", statement="[Chat] help", self_mood=2))
        self.assertEqual(it["statement"], "help")
        self.assertEqual(it["label"], "Suicidal")
        self.assertEqual(it["self"]["name"], "Down")

    def test_mix_uses_internal_labels(self):
        m = counselor.mix([self.row(), self.row(crisis=1, label="Depression"), self.row(label="Anxiety")])
        self.assertEqual({s["name"]: s["count"] for s in m["slices"]},
                         {"Normal": 1, "Anxiety": 1, "Depression": 0, "Suicidal": 1})

    def test_csv_formula_guard(self):
        self.assertEqual(counselor.csv_safe("=HYPERLINK()"), "'=HYPERLINK()")
        self.assertEqual(counselor.csv_safe("Ali"), "Ali")
        self.assertEqual(counselor.csv_safe(3), 3)

    def test_summary_speaks_to_counselor(self):
        s = summary.wellbeing_summary(self.row(crisis=1), None, audience="counselor")
        self.assertNotIn("you", s["advice"].lower().split())
        self.assertIn("Reach out to the student", s["advice"])


class PlainOverviewTests(unittest.TestCase):
    NOW = datetime(2026, 12, 14, 12, 0, 0)

    def r(self, days_ago, label="Normal", crisis=0, followed_up=0):
        from datetime import timedelta
        return {"created_at": (self.NOW - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S"),
                "label": label, "crisis": crisis, "followed_up": followed_up}

    def test_week_compare_counts_and_arrows(self):
        rows = [self.r(1, "Anxiety"), self.r(2, "Anxiety"), self.r(3, "Anxiety"), self.r(9, "Anxiety"), self.r(10)]
        cards = {c["key"]: c for c in counselor.week_compare(rows, self.NOW)["cards"]}
        self.assertEqual((cards["Anxiety"]["n"], cards["Anxiety"]["diff"], cards["Anxiety"]["arrow"]), (3, 2, "↑"))
        self.assertEqual(cards["Anxiety"]["tone"], "bad")
        self.assertEqual(cards["Normal"]["tone"], "bad")  # fewer okay check-ins is not good news
        self.assertEqual(cards["Anxiety"]["name"], "Worried")

    def test_attention_ranks_and_explains(self):
        people = [{"id": 1, "full_name": "A"}, {"id": 2, "full_name": "B"}, {"id": 3, "full_name": "C"}, {"id": 4, "full_name": "D"}]
        rows = {1: [self.r(1, "Anxiety"), self.r(2, "Anxiety"), self.r(3, "Anxiety"), self.r(9, "Anxiety")],
                2: [self.r(1, "Depression", crisis=1)], 3: [self.r(1)]}
        need = counselor.attention(people, rows, set(), {2: 1}, self.NOW)
        self.assertEqual([n["s"]["id"] for n in need][:2], [2, 1])
        self.assertEqual(need[0]["status"], "Act today")
        self.assertIn("1 crisis alert not followed up yet", need[0]["line"])
        self.assertEqual(need[1]["line"], "3 worried check-ins this week, up from 1.")
        lines = {n["s"]["id"]: n["line"] for n in need}
        self.assertEqual(lines[3], "1 check-in this week, all okay.")
        self.assertEqual(lines[4], "Joined but has not checked in yet.")


class CounselorRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        webapp.app.config["TESTING"] = True
        with webapp.app.app_context():
            db.execute("DELETE FROM users WHERE username LIKE 'ct\\_%' ESCAPE '\\'")
            add = lambda u, n, role, share=1: db.execute(
                "INSERT INTO users(username, full_name, password_hash, role, share_with_counselor) VALUES (?,?,?,?,?)",
                (u, n, PW, role, share))
            cls.s1 = add("ct_share", "Ali Share", "student")
            cls.fresh = add("ct_fresh", "Brand New", "student")
            cls.hidden = add("ct_hidden", "Siti Hidden", "student", 0)
            cls.couns = add("ct_couns", "Dr. Lim Wei", "counselor")
            cls.alert = db.execute("INSERT INTO analyses(user_id,statement,label,confidence,crisis,rule,self_mood) VALUES (?,?,?,?,1,1,2)",
                                   (cls.s1, "[Chat] I want to disappear", "Suicidal", 0.4))

    def client(self, uid):
        c = webapp.app.test_client()
        with c.session_transaction() as s:
            s["uid"] = uid
            s["csrf"] = "t0ken"
        return c

    def test_new_student_without_checkins_is_visible(self):
        c = self.client(self.couns)
        self.assertIn(b"Brand New", c.get("/counselor/students").data)
        self.assertIn(b"Brand New", c.get("/counselor").data)  # "New students" card
        self.assertEqual(c.get(f"/counselor/students/{self.fresh}").status_code, 200)

    def test_student_who_does_not_share_stays_hidden(self):
        c = self.client(self.couns)
        self.assertNotIn(b"Siti Hidden", c.get("/counselor/students").data)
        self.assertEqual(c.get(f"/counselor/students/{self.hidden}").status_code, 404)

    def test_alert_shows_reason_source_and_self_mood(self):
        page = self.client(self.couns).get("/counselor").data
        for text in (b"Safety phrase matched", b"From chat", b"Student said: Down", b"I want to disappear"):
            self.assertIn(text, page)
        self.assertNotIn(b"[Chat]", page)

    def test_student_page_has_no_student_only_links(self):
        page = self.client(self.couns).get(f"/counselor/students/{self.s1}").data
        self.assertNotIn(b'href="/assessment"', page)
        self.assertNotIn(b"you may need support", page)
        self.assertIn(b"mood-cal", page)
        self.assertIn(b"Last 4 weeks", page)  # four weeks line replaces the trend chart
        self.assertNotIn(b'id="trend"', page)

    def test_followup_records_who_and_can_be_undone(self):
        c = self.client(self.couns)
        c.post(f"/counselor/alerts/{self.alert}/followup", data={"csrf": "t0ken"})
        with webapp.app.app_context():
            r = db.query("SELECT * FROM analyses WHERE id=?", (self.alert,), one=True)
        self.assertEqual((r["followed_up"], r["followed_up_by"]), (1, self.couns))
        self.assertIsNotNone(r["followed_up_at"])
        self.assertIn(b"Followed up by Dr. Lim Wei", c.get("/counselor/alerts?show=done").data)
        c.post(f"/counselor/alerts/{self.alert}/followup", data={"csrf": "t0ken", "undo": "1"})
        with webapp.app.app_context():
            r = db.query("SELECT * FROM analyses WHERE id=?", (self.alert,), one=True)
        self.assertEqual((r["followed_up"], r["followed_up_by"]), (0, None))

    def test_csv_has_new_columns(self):
        body = self.client(self.couns).get("/counselor/export.csv").data.decode()
        self.assertIn("source", body.splitlines()[0])
        self.assertIn("chat", body)

    def test_avatar_uses_name_not_title(self):
        self.assertIn(b'class="avatar">L<', self.client(self.couns).get("/counselor").data)

    def test_chart_picker_filters_to_one_student(self):
        c = self.client(self.couns)
        page = c.get("/counselor").data
        self.assertIn(b'<option value="">All students</option>', page)
        self.assertIn(b"Brand New", page)
        self.assertNotIn(b"Siti Hidden", page)  # not sharing, so not in the dropdown either
        one = c.get(f"/counselor?student={self.fresh}").data
        self.assertIn(b"Showing <strong>Brand New</strong> only", one)
        self.assertIn(b"No check-ins in the last 14 days", one)  # Brand New has no check-ins
        # a hidden or unknown id falls back to all students
        self.assertIn(b"Showing all students", c.get(f"/counselor?student={self.hidden}").data)
        self.assertIn(b"Showing all students", c.get("/counselor?student=abc").data)

    def test_overview_uses_plain_words(self):
        page = self.client(self.couns).get("/counselor").data
        for text in (b"Who needs attention", b"This week compared with last week", b"Need support", b"Act today"):
            self.assertIn(text, page)
        self.assertNotIn(b'id="daily"', page)  # the technical bar chart is gone

    def test_students_cannot_open_counselor_pages(self):
        self.assertEqual(self.client(self.s1).get("/counselor/alerts").status_code, 403)
