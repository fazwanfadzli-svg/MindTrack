"""Optional: fill the database with demo accounts and sample check-ins.
Usage: python seed.py      (demo logins: student1 / counselor1, password 'demo12345')
"""
import random
from datetime import datetime, timedelta

from werkzeug.security import generate_password_hash

import json

import dass
import db
import nlp

SAMPLES = [
    "I feel calm today and I'm looking forward to the weekend with my friends.",
    "I can't stop worrying about my exams, my heart races and I can't sleep.",
    "Everything feels heavy lately and I don't enjoy things I used to love.",
    "Had a productive day, finished my assignment early and went for a run.",
    "I feel so restless and nervous about the presentation tomorrow.",
    "I feel empty and tired all the time, nothing seems to matter anymore.",
    "I don't see the point in going on anymore, I feel like a burden to everyone.",
]



def seed(app):
    """Wipe the database and fill it with demo accounts and sample data."""
    with app.app_context():
        con = db.get_db()
        for table in ("notes", "assessments", "analyses", "users"):
            con.execute(f"DELETE FROM {table}")
        pw = generate_password_hash("demo12345")
        con.execute("INSERT INTO users(username,full_name,password_hash,role) VALUES ('counselor1','Dr. Aisyah Rahman',?, 'counselor')", (pw,))
        students = [("student1", "Fazwan Fadzli", "2317181", 1), ("nurul", "Nurul Huda", "2318822", 1),
                    ("amir", "Amir Hakim", "2316410", 1), ("private1", "Private Student", "2319999", 0)]
        random.seed(7)
        for uname, name, sid, share in students:
            uid = con.execute("INSERT INTO users(username,full_name,password_hash,role,student_id,share_with_counselor) VALUES (?,?,?,?,?,?)",
                              (uname, name, pw, "student", sid, share)).lastrowid
            for i in range(random.randint(5, 9)):
                t = random.choice(SAMPLES)
                r = nlp.predict(t)
                when = (datetime.now() - timedelta(days=20 - i * 2, hours=random.randint(0, 8))).strftime("%Y-%m-%d %H:%M:%S")
                mood = random.choice([None, 1, 2, 3, 4, 5])  # optional mood tap, like real students
                con.execute("INSERT INTO analyses(user_id,statement,label,confidence,crisis,rule,self_mood,created_at) VALUES (?,?,?,?,?,?,?,?)",
                            (uid, t, r["label"], r["confidence"], 1 if r["crisis"] else 0, 1 if r["rule"] else 0, mood, when))
            # a sample questionnaire result for each demo student
            ans = {i: random.choice([0, 0, 1, 1, 2, 3]) for i in range(1, 22)}
            r = dass.score(ans)
            con.execute("INSERT INTO assessments(user_id,answers,depression,anxiety,stress,flag) VALUES (?,?,?,?,?,?)",
                        (uid, json.dumps(ans), r["depression"]["score"], r["anxiety"]["score"], r["stress"]["score"], 1 if r["flag"] else 0))
        # a crisis message from the floating chat (saved the same way app.py does)
        nurul = con.execute("SELECT id FROM users WHERE username='nurul'").fetchone()[0]
        con.execute("INSERT INTO analyses(user_id,statement,label,confidence,crisis,rule,created_at) "
                    "VALUES (?,?,?,?,1,1,datetime('now','localtime','-3 hours'))",
                    (nurul, "[Chat] honestly everyone would be better off without me", "Suicidal", 0.41))
        # one alert already followed up, with a note, so the demo shows both states
        couns = con.execute("SELECT id FROM users WHERE username='counselor1'").fetchone()[0]
        amir = con.execute("SELECT id FROM users WHERE username='amir'").fetchone()[0]
        first = con.execute("SELECT id FROM analyses WHERE user_id=? AND crisis=1 ORDER BY created_at LIMIT 1", (amir,)).fetchone()
        if first:
            con.execute("UPDATE analyses SET followed_up=1, followed_up_by=?, followed_up_at=datetime('now','localtime','-5 days') WHERE id=?",
                        (couns, first[0]))
            con.execute("INSERT INTO notes(student_id,counselor_id,body) VALUES (?,?,?)",
                        (amir, couns, "Called Amir after the alert. Feeling better, booked a session for next week."))
        # a brand-new student with no activity yet (shows under "New students")
        con.execute("INSERT INTO users(username,full_name,password_hash,role,student_id,share_with_counselor) VALUES (?,?,?,?,?,1)",
                    ("hana", "Hana Iskandar", pw, "student", "2320417"))
        con.commit()
        print("Seeded demo data. Logins: student1 / counselor1, password: demo12345")


def seed_if_empty(app):
    """Used on hosts with a temporary disk (e.g. Render free): recreate demo accounts when the DB is empty."""
    with app.app_context():
        if db.query("SELECT 1 FROM users LIMIT 1", one=True) is None:
            pass
        else:
            return
    seed(app)


if __name__ == "__main__":
    from app import app
    seed(app)
