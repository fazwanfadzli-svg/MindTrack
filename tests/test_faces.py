"""Tests for the mood faces and the optional mood tap. Run:  python -m unittest discover -s tests -v"""
import os, sqlite3, sys, tempfile, unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_PATH"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test.db")
os.environ.pop("ANTHROPIC_API_KEY", None)

from werkzeug.security import generate_password_hash  # noqa: E402

import app as webapp  # noqa: E402
import db  # noqa: E402
import friendly  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FACES = os.path.join(ROOT, "static", "img", "faces")


class FaceAssetTests(unittest.TestCase):
    def test_every_face_file_exists(self):
        names = [v["face"] for v in friendly.FRIENDLY.values()] + [m["face"] for m in friendly.MOOD_TAP.values()]
        for n in names:
            self.assertTrue(os.path.isfile(os.path.join(FACES, n + ".svg")), n)

    def test_self_mood_validation(self):
        self.assertEqual(friendly.self_mood(4), 4)
        self.assertEqual(friendly.self_mood("2"), 2)
        for bad in (None, "", 0, 6, "great", 3.7j):
            self.assertIsNone(friendly.self_mood(bad))

    def test_recent_checkins_carry_self_mood(self):
        row = {"id": 1, "label": "Anxiety", "crisis": 0, "statement": "x", "self_mood": 2,
               "created_at": "2026-12-10 10:00:00"}
        item = friendly.group_by_day([row], datetime(2026, 12, 10, 12))[0]["items"][0]
        self.assertEqual(item["self"]["name"], "Down")
        self.assertEqual(item["mood"]["face"], "worried")


class MigrationTests(unittest.TestCase):
    def test_old_database_gets_self_mood_column_and_keeps_data(self):
        path = os.path.join(tempfile.mkdtemp(), "old.db")
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE analyses (id INTEGER PRIMARY KEY, user_id INTEGER, statement TEXT, label TEXT, "
                    "confidence REAL, crisis INTEGER DEFAULT 0, rule INTEGER DEFAULT 0, followed_up INTEGER DEFAULT 0, created_at TEXT)")
        con.execute("INSERT INTO analyses(user_id, statement, label, confidence) VALUES (1, 'old entry', 'Normal', .9)")
        db.migrate(con)
        db.migrate(con)  # running twice must be harmless
        cols = [r[1] for r in con.execute("PRAGMA table_info(analyses)")]
        self.assertIn("self_mood", cols)
        self.assertEqual(con.execute("SELECT statement, self_mood FROM analyses").fetchone(), ("old entry", None))


class MoodTapRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        webapp.app.config["TESTING"] = True
        with webapp.app.app_context():
            db.execute("DELETE FROM users WHERE username='face_student'")
            cls.uid = db.execute("INSERT INTO users(username, full_name, password_hash, role) VALUES (?,?,?,?)",
                                 ("face_student", "Face Student", generate_password_hash("x" * 8), "student"))

    def client(self):
        c = webapp.app.test_client()
        with c.session_transaction() as s:
            s["uid"] = self.uid
            s["csrf"] = "t0ken"
        return c

    def post(self, c, text, mood):
        return c.post("/api/analyse", json={"text": text, "self_mood": mood}, headers={"X-CSRF-Token": "t0ken"})

    def test_mood_tap_is_stored_and_echoed(self):
        r = self.post(self.client(), "I feel calm today and I am looking forward to the weekend with my friends", 5)
        d = r.get_json()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(d["self_mood"]["name"], "Great")
        self.assertIn(d["friendly"], ("Okay", "Worried", "Low", "Need support"))
        with webapp.app.app_context():
            self.assertEqual(db.query("SELECT self_mood FROM analyses WHERE id=?", (d["id"],), one=True)["self_mood"], 5)

    def test_mood_tap_is_optional_and_invalid_values_are_ignored(self):
        c = self.client()
        text = "I have been a bit busy with assignments this week but things are fine overall"
        for mood in (None, 9, "abc"):
            d = self.post(c, text, mood).get_json()
            self.assertIsNone(d["self_mood"])

    def test_no_face_on_crisis_result(self):
        d = self.post(self.client(), "I want to kill myself", 1).get_json()
        self.assertTrue(d["crisis"])
        self.assertIsNone(d["face"])
        self.assertEqual(d["friendly"], "Need support")

    def test_dashboard_shows_faces_but_never_the_word_suicidal(self):
        c = self.client()
        self.post(c, "I want to kill myself", None)
        html = c.get("/dashboard").get_data(as_text=True)
        self.assertIn("img/faces/", html)
        self.assertNotIn("Suicidal", html)
