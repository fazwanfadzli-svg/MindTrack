"""Tests for the counselor sign-up code, the "gone quiet" flag and the optional crisis email.
Email is always mocked: no real messages are sent.
Run:  python -m unittest discover -s tests -v"""
import os, sys, unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_PATH"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test.db")

from werkzeug.security import generate_password_hash  # noqa: E402

import app as webapp  # noqa: E402
import counselor  # noqa: E402
import db  # noqa: E402
import notify  # noqa: E402

SMTP_ENV = {"SMTP_HOST": "smtp.example.com", "SMTP_PORT": "587", "SMTP_USER": "bot@example.com",
            "SMTP_PASSWORD": "app-password", "ALERT_EMAIL_TO": "a@example.com, b@example.com",
            "APP_URL": "https://mindtrack.example.com/"}
NO_SMTP = {k: "" for k in SMTP_ENV}


class CounselorCodeTests(unittest.TestCase):
    def register(self, code):
        c = webapp.app.test_client()
        with c.session_transaction() as s:
            s["csrf"] = "t0ken"
        name = f"sx_c{abs(hash(code)) % 10**6}"
        with webapp.app.app_context():
            db.execute("DELETE FROM users WHERE username=?", (name,))
        return c.post("/register", data={"csrf": "t0ken", "role": "counselor", "username": name, "full_name": "Dr Test",
                                         "password": "password1", "confirm": "password1", "counselor_code": code})

    def test_no_code_set_means_counselor_signup_is_off(self):
        with mock.patch.object(webapp, "COUNSELOR_CODE", ""):
            r = self.register("")
            self.assertEqual(r.status_code, 400)
            self.assertIn(b"Counselor sign-up is not set up yet", r.data)
            self.assertIn(b"turned off on this server", webapp.app.test_client().get("/register").data)

    def test_old_default_code_no_longer_works(self):
        with mock.patch.object(webapp, "COUNSELOR_CODE", "my-own-secret-123"):
            self.assertIn(b"Invalid counselor access code", self.register("COUNSELOR2026").data)
            self.assertEqual(self.register("my-own-secret-123").status_code, 302)

    def test_readme_and_examples_hold_no_real_code(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for f in ("README.md", ".env.example", "render.yaml", "app.py"):
            with open(os.path.join(root, f), encoding="utf-8") as fh:
                self.assertNotIn("COUNSELOR2026", fh.read(), f)


class GoneQuietTests(unittest.TestCase):
    NOW = datetime(2026, 12, 14, 12, 0, 0)

    def r(self, days_ago, label="Normal", crisis=0):
        return {"created_at": (self.NOW - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S"),
                "label": label, "crisis": crisis, "followed_up": 0}

    def test_quiet_after_seven_days(self):
        self.assertIsNone(counselor.gone_quiet([self.r(6), self.r(9)], self.NOW))
        q = counselor.gone_quiet([self.r(8), self.r(12, "Depression"), self.r(10)], self.NOW)
        self.assertEqual((q["days"], q["count"]), (8, 3))

    def test_one_checkin_is_not_quiet(self):
        self.assertIsNone(counselor.gone_quiet([self.r(20)], self.NOW))
        self.assertFalse(counselor.is_quiet(1, self.r(20)["created_at"], self.NOW))
        self.assertTrue(counselor.is_quiet(3, self.r(9)["created_at"], self.NOW))

    def test_attention_line_and_level(self):
        people = [{"id": 1}, {"id": 2}]
        rows = {1: [self.r(9, "Depression"), self.r(12)], 2: [self.r(9), self.r(11)]}
        need = {n["s"]["id"]: n for n in counselor.attention(people, rows, set(), {}, self.NOW)}
        self.assertTrue(need[1]["quiet"])
        self.assertEqual(need[1]["line"], "Gone quiet: no check-in for 9 days (checked in 2 times before, last one low).")
        self.assertEqual(need[1]["status"], "Check in soon")   # quiet after a low check-in
        self.assertEqual(need[2]["status"], "Keep an eye on")  # quiet after okay check-ins


class CrisisEmailTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        webapp.app.config["TESTING"] = True
        with webapp.app.app_context():
            db.execute("DELETE FROM users WHERE username IN ('sx_share','sx_private')")
            pw = generate_password_hash("x" * 8)
            cls.share = db.execute("INSERT INTO users(username, full_name, password_hash, role, share_with_counselor) VALUES (?,?,?,?,1)",
                                   ("sx_share", "Ali Share", pw, "student"))
            cls.private = db.execute("INSERT INTO users(username, full_name, password_hash, role, share_with_counselor) VALUES (?,?,?,?,0)",
                                     ("sx_private", "Siti Private", pw, "student"))

    def client(self, uid):
        c = webapp.app.test_client()
        with c.session_transaction() as s:
            s["uid"] = uid
            s["csrf"] = "t0ken"
        return c

    def checkin(self, uid, text):
        return self.client(uid).post("/api/analyse", json={"text": text}, headers={"X-CSRF-Token": "t0ken"})

    def setUp(self):
        webapp.app.config["ALERT_EMAILS_IN_TESTS"] = True  # notify.crisis_alert is mocked in these tests

    def tearDown(self):
        webapp.app.config["ALERT_EMAILS_IN_TESTS"] = False

    def test_test_suite_never_emails_by_default(self):
        webapp.app.config["ALERT_EMAILS_IN_TESTS"] = False
        with mock.patch.object(notify, "crisis_alert") as alert:
            self.checkin(self.share, "I want to kill myself, I can't do this anymore")
        alert.assert_not_called()

    def test_off_without_settings(self):
        with mock.patch.dict(os.environ, NO_SMTP), mock.patch("smtplib.SMTP") as smtp:
            self.assertFalse(notify.enabled())
            self.assertFalse(notify.crisis_alert("Ali", 1, "chat", "now", background=False))
            smtp.assert_not_called()

    def test_message_has_name_and_link_but_never_the_text(self):
        with mock.patch.dict(os.environ, SMTP_ENV):
            msg = notify.build_message(notify.settings(), "Ali Share", 7, "check-in", "14 Dec 2026")
        body = msg.get_content()
        self.assertEqual(msg["To"], "a@example.com, b@example.com")
        self.assertIn("Ali Share", msg["Subject"])
        self.assertIn("https://mindtrack.example.com/counselor/students/7", body)
        self.assertIn("does not include what the student wrote", body)

    def test_sends_with_login(self):
        with mock.patch.dict(os.environ, SMTP_ENV), mock.patch("smtplib.SMTP") as smtp:
            self.assertTrue(notify.crisis_alert("Ali", 1, "chat", "now", background=False))
        server = smtp.return_value.__enter__.return_value
        server.starttls.assert_called_once()
        server.login.assert_called_once_with("bot@example.com", "app-password")
        server.send_message.assert_called_once()

    def test_email_failure_never_breaks_the_app(self):
        with mock.patch.dict(os.environ, SMTP_ENV), mock.patch("smtplib.SMTP", side_effect=OSError("no network")):
            self.assertTrue(notify.crisis_alert("Ali", 1, "chat", "now", background=False))

    def test_crisis_checkin_emails_only_for_sharing_students(self):
        text = "I want to kill myself, I can't do this anymore"
        with mock.patch.object(notify, "crisis_alert") as alert:
            self.assertEqual(self.checkin(self.share, text).status_code, 200)
            self.checkin(self.private, text)
            self.checkin(self.share, "I had a calm and productive day finishing my assignment with friends")
        self.assertEqual(alert.call_count, 1)
        self.assertEqual(alert.call_args[0][:3], ("Ali Share", self.share, "check-in"))

    def test_chat_crisis_emails_once(self):
        c = self.client(self.share)
        with mock.patch.object(notify, "crisis_alert") as alert:
            for _ in range(2):
                c.post("/api/chat", json={"message": "I want to kill myself"}, headers={"X-CSRF-Token": "t0ken"})
        self.assertEqual(alert.call_count, 1)
        self.assertEqual(alert.call_args[0][2], "chat")
