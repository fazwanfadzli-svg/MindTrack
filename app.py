"""MindTrack - mental health text analysis platform (FYP 2).

Run locally:   python app.py
Production:    gunicorn app:app
"""
import csv
import io
import os
import secrets
from datetime import datetime
from functools import wraps

from flask import (Flask, Response, abort, flash, g, jsonify, redirect,
                   render_template, request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import json
import sys

# Load settings such as ANTHROPIC_API_KEY from a .env file next to this file (see .env.example).
# Real environment variables win over the file. Must run before `import chat`.
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
except ImportError:
    pass

import chat
import counselor
import dass
import db
import friendly
import nlp
import notify
import summary
import four_weeks  # four weeks (one-line pattern under the calendar, see four_weeks.py)
import weekly_summary  # weekly summary (optional feature, see weekly_summary.py)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-only-change-me")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("COOKIE_SECURE") == "1"  # set to 1 when served over HTTPS
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
# Counselor sign-up code: a shared secret that only the counseling unit knows. Anyone who has it
# can create a counselor account and see every shared student, so it has NO default value.
# Set it in .env (see .env.example). When it is missing, counselor sign-up is switched off.
COUNSELOR_CODE = os.environ.get("COUNSELOR_CODE", "").strip()
if COUNSELOR_CODE.upper().startswith("CHANGE-ME"):  # the placeholder from .env.example / render.yaml
    COUNSELOR_CODE = ""
MAX_CHARS = 5000
app.teardown_appcontext(db.close_db)
db.init_db()
# Developer-only notice in the console (never shown to students).
if not COUNSELOR_CODE:
    print("[MindTrack] WARNING: COUNSELOR_CODE is not set, so counselor sign-up is turned off. "
          "Add COUNSELOR_CODE=<your secret code> to .env to turn it on.", file=sys.stderr, flush=True)
print(f"[MindTrack] Database: {db.KIND}", file=sys.stderr, flush=True)
print(f"[MindTrack] Crisis email alerts: {'ON' if notify.enabled() else 'off (no SMTP_HOST / ALERT_EMAIL_TO in .env)'}",
      file=sys.stderr, flush=True)
print(f"[MindTrack] Chat assistant: {'AI mode ON (' + chat.MODEL + ')' if chat.ai_enabled() else 'scripted mode (no ANTHROPIC_API_KEY set)'}",
      file=sys.stderr, flush=True)

STATUS = {
    "Normal":     {"cls": "normal",     "title": "Doing okay",
                   "advice": "Your words reflect a steady state of mind. Keep up the habits that work for you, and check in again whenever you like."},
    "Anxiety":    {"cls": "anxiety",    "title": "Signs of anxiety",
                   "advice": "Your words show signs of worry or restlessness. Slow breathing, a short walk or talking to someone you trust can help. Your university counselor is also there for you."},
    "Depression": {"cls": "depression", "title": "Signs of low mood",
                   "advice": "Your words suggest a heavy or low mood. You do not have to carry this alone. Consider booking a session with a counselor or speaking to a friend or family member."},
    "Suicidal":   {"cls": "suicidal",   "title": "Needs support now",
                   "advice": "Your words suggest you may be in a lot of pain. Please reach out to someone right now. Help is available 24 hours."},
}
HELPLINES = [
    {"name": "Befrienders KL", "number": "03-7627 2929", "note": "24 hours, free, confidential"},
    {"name": "Talian Kasih", "number": "15999", "note": "24 hours, national support line"},
    {"name": "Emergency", "number": "999", "note": "If you are in immediate danger"},
]


# ── helpers ──────────────────────────────────────────────────────────────────
@app.before_request
def load_user():
    g.user = None
    uid = session.get("uid")
    if uid:
        g.user = db.query("SELECT * FROM users WHERE id=?", (uid,), one=True)
        if g.user is None:
            session.clear()


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


@app.before_request
def check_csrf():
    if request.method == "POST":
        sent = request.form.get("csrf") or request.headers.get("X-CSRF-Token")
        if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
            abort(400, "Your session expired. Please go back and try again.")


@app.after_request
def security_headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    return resp


def short_name(full):
    parts = full.split()
    return parts[1] if len(parts) > 1 and parts[0].lower().rstrip(".") in ("dr", "prof", "mr", "ms", "mrs", "sir", "puan", "encik") else parts[0]


app.jinja_env.globals.update(csrf_token=csrf_token, short_name=short_name, STATUS=STATUS, HELPLINES=HELPLINES,
                             RISK_ORDER=nlp.RISK_ORDER, CHAT_DISCLAIMER=chat.DISCLAIMER,
                             FRIENDLY=friendly.FRIENDLY, MOOD_TAP=friendly.MOOD_TAP)
app.jinja_env.filters["nice_date"] = friendly.nice_date


def login_required(role=None):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if g.user is None:
                flash("Please log in to continue.", "info")
                return redirect(url_for("login", next=request.path))
            if role and g.user["role"] != role:
                abort(403)
            return fn(*a, **kw)
        return wrapper
    return deco


def home_for(user):
    return url_for("counselor_overview") if user["role"] == "counselor" else url_for("dashboard")


def safe_next(target):
    return target if target and target.startswith("/") and not target.startswith("//") else None


# ── public pages ─────────────────────────────────────────────────────────────
@app.route("/")
def index():
    if g.user:
        return redirect(home_for(g.user))
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        f = request.form
        username = f.get("username", "").strip()
        full_name = f.get("full_name", "").strip()
        password = f.get("password", "")
        role = f.get("role", "student")
        errors = []
        if not (3 <= len(username) <= 30) or not username.replace("_", "").replace(".", "").isalnum():
            errors.append("Username must be 3-30 characters (letters, numbers, . or _).")
        if not full_name:
            errors.append("Please enter your full name.")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters.")
        if password != f.get("confirm", ""):
            errors.append("Passwords do not match.")
        if role not in ("student", "counselor"):
            role = "student"
        if role == "counselor" and not COUNSELOR_CODE:
            errors.append("Counselor sign-up is not set up yet. Please ask the system administrator.")
        elif role == "counselor" and not secrets.compare_digest(f.get("counselor_code", ""), COUNSELOR_CODE):
            errors.append("Invalid counselor access code.")
        if not errors and db.query("SELECT 1 FROM users WHERE username=?", (username,), one=True):
            errors.append("That username is already taken.")
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("register.html", form=f, counselor_signup=bool(COUNSELOR_CODE)), 400
        uid = db.execute(
            "INSERT INTO users(username, full_name, password_hash, role, student_id, share_with_counselor) VALUES (?,?,?,?,?,?)",
            (username, full_name, generate_password_hash(password), role,
             f.get("student_id", "").strip() if role == "student" else "",
             1 if f.get("share") else 0),
        )
        session.clear()
        session["uid"] = uid
        flash("Welcome to MindTrack! Your account is ready.", "success")
        return redirect(url_for("index"))
    return render_template("register.html", form={}, counselor_signup=bool(COUNSELOR_CODE))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = db.query("SELECT * FROM users WHERE username=?", (request.form.get("username", "").strip(),), one=True)
        if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
            session.clear()
            session["uid"] = user["id"]
            return redirect(safe_next(request.args.get("next")) or home_for(user))
        flash("Incorrect username or password.", "error")
        return render_template("login.html"), 401
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


@app.route("/resources")
def resources():
    return render_template("resources.html")


def alert_counselors(source):
    """Email counselors about a new crisis alert (optional, see notify.py). Only for students who share,
    the same rule as the counselor pages."""
    if app.config.get("TESTING") and not app.config.get("ALERT_EMAILS_IN_TESTS"):
        return  # never email real counselors from the test suite, even if .env has SMTP settings
    if g.user["share_with_counselor"]:
        notify.crisis_alert(g.user["full_name"], g.user["id"], source, datetime.now().strftime("%d %b %Y, %I:%M %p"))


# ── student pages ────────────────────────────────────────────────────────────
@app.route("/dashboard")
@login_required("student")
def dashboard():
    rows = db.query("SELECT * FROM analyses WHERE user_id=? ORDER BY created_at, id", (g.user["id"],))
    arow = db.query("SELECT * FROM assessments WHERE user_id=? ORDER BY created_at DESC, id DESC LIMIT 1", (g.user["id"],), one=True)
    assess = assessment_view(arow) if arow else None
    # Student view uses plain-language labels (Okay / Worried / Low / Need support); see friendly.py
    return render_template("dashboard.html", total=len(rows), latest=rows[-1] if rows else None,
                           assess=assess, dass_f=friendly.dass_view(assess["res"]) if assess else None,
                           week=friendly.week_summary(rows), calendar=friendly.mood_calendar(rows),
                           groups=friendly.group_by_day(rows), mix=friendly.mood_mix(rows),
                           guide=friendly.guidance(rows, assess),
                           wb=summary.wellbeing_summary(rows[-1] if rows else None, assess))


@app.route("/analyse")
@login_required("student")
def analyse():
    return render_template("analyse.html", max_chars=MAX_CHARS)


@app.route("/api/analyse", methods=["POST"])
@login_required("student")
def api_analyse():
    text = (request.get_json(silent=True) or {}).get("text", "").strip()
    if len(text) > MAX_CHARS:
        return jsonify(error=f"Please keep your text under {MAX_CHARS} characters."), 400
    # Explicit crisis wording is always analysed, however short.
    if not nlp.crisis_phrase(text) and nlp.word_count(text) < nlp.MIN_WORDS:
        return jsonify(error=f"Please write at least {nlp.MIN_WORDS} words. Short texts give unreliable results."), 400
    mood = friendly.self_mood((request.get_json(silent=True) or {}).get("self_mood"))
    res = nlp.predict(text)
    rid = db.execute(
        "INSERT INTO analyses(user_id, statement, label, confidence, crisis, rule, self_mood) VALUES (?,?,?,?,?,?,?)",
        (g.user["id"], text, res["label"], res["confidence"], 1 if res["crisis"] else 0, 1 if res["rule"] else 0, mood))
    if res["crisis"]:
        alert_counselors("check-in")
    meta = STATUS[res["label"]]
    fr = friendly.friendly("Suicidal" if res["crisis"] else res["label"])
    return jsonify(id=rid, label=res["label"], cls=meta["cls"], title=meta["title"], advice=meta["advice"],
                   friendly=fr["name"], face=None if res["crisis"] else fr["face"],  # no faces on crisis results
                   names={k: v["name"] for k, v in friendly.FRIENDLY.items()},
                   self_mood=friendly.MOOD_TAP.get(mood),
                   confidence=res["confidence"], probs=res["probs"], crisis=res["crisis"], rule=res["rule"],
                   positive=res["positive"], uncertain=res["uncertain"], model_label=res["model_label"], helplines=HELPLINES)



# ── floating chat assistant (see chat.py for the safety design) ─────────────
@app.route("/api/chat", methods=["GET", "POST"])
@login_required("student")
def api_chat():
    history = session.get("chat", [])
    if request.method == "GET":  # the panel loads earlier messages when a new page opens
        return jsonify(messages=[{"role": m["role"], "content": m["content"], "crisis": bool(m.get("crisis")),
                                  "link": m.get("link")} for m in history], ai=chat.ai_enabled())
    text = ((request.get_json(silent=True) or {}).get("message") or "").strip()
    if not text:
        return jsonify(error="Please type a message."), 400
    if len(text) > chat.MAX_MESSAGE_CHARS:
        return jsonify(error=f"Please keep messages under {chat.MAX_MESSAGE_CHARS} characters."), 400

    check = chat.check_message(text)  # our model + crisis rule always run first
    link = None
    if check["crisis"]:
        # Crisis: skip the AI completely and show helplines. Save it like a check-in so a counselor
        # sees an alert (only if the student shares with counselors, the same rule as check-ins).
        # One alert per chat session is enough to prompt a follow-up.
        if not session.get("chat_alerted"):
            res = check["res"]
            db.execute("INSERT INTO analyses(user_id, statement, label, confidence, crisis, rule) VALUES (?,?,?,?,?,?)",
                       (g.user["id"], "[Chat] " + text, "Suicidal", res["confidence"] if res["label"] == "Suicidal"
                        else res["probs"].get("Suicidal", 0.0), 1, 1 if res["rule"] else 0))
            session["chat_alerted"] = True
            alert_counselors("chat")
        reply, source = chat.CRISIS_REPLY, "safety"
    elif (helped := chat.app_help(text)):  # "how do I...?" questions about the app get a how-to and a link
        reply, source, link = helped["reply"], "help", helped["link"]
    else:
        reply = chat.ai_reply(history, text, check["label"])
        source = "ai" if reply else "scripted"
        if not reply:
            reply = chat.scripted_reply(text, check["label"], history)

    turn = {"crisis": True} if check["crisis"] else {}
    bot = dict(turn, role="assistant", content=reply, **({"link": link} if link else {}))
    session["chat"] = chat.trim_history(history + [dict(turn, role="user", content=text), bot])
    return jsonify(reply=reply, crisis=check["crisis"], source=source, link=link,
                   helplines=HELPLINES if check["crisis"] else [])


@app.route("/api/chat/reset", methods=["POST"])
@login_required("student")
def api_chat_reset():
    session.pop("chat", None)
    return jsonify(ok=True)


# ── DASS-21 questionnaire ────────────────────────────────────────────────────
def assessment_view(row):
    """Turn a DB row into scores with severity labels for templates."""
    answers = {int(k): v for k, v in json.loads(row["answers"]).items()}
    res = dass.score(answers)
    return {"id": row["id"], "created_at": row["created_at"], "res": res}


@app.route("/assessment", methods=["GET", "POST"])
@login_required("student")
def assessment():
    if request.method == "POST":
        answers = {}
        for num, _ in dass.ITEMS:
            v = request.form.get(f"q{num}", "")
            if v not in ("0", "1", "2", "3"):
                flash("Please answer every question.", "error")
                return render_template("assessment.html", items=dass.ITEMS, options=dass.OPTIONS,
                                       form=request.form), 400
            answers[num] = int(v)
        res = dass.score(answers)
        rid = db.execute(
            "INSERT INTO assessments(user_id, answers, depression, anxiety, stress, flag) VALUES (?,?,?,?,?,?)",
            (g.user["id"], json.dumps(answers), res["depression"]["score"], res["anxiety"]["score"],
             res["stress"]["score"], 1 if res["flag"] else 0))
        return redirect(url_for("assessment_result", rid=rid))
    return render_template("assessment.html", items=dass.ITEMS, options=dass.OPTIONS, form={})


@app.route("/assessment/<int:rid>")
@login_required("student")
def assessment_result(rid):
    row = db.query("SELECT * FROM assessments WHERE id=? AND user_id=?", (rid, g.user["id"]), one=True)
    if row is None:
        abort(404)
    past = db.query("SELECT * FROM assessments WHERE user_id=? ORDER BY created_at DESC, id DESC LIMIT 10", (g.user["id"],))
    return render_template("assessment_result.html", a=assessment_view(row), past=[assessment_view(r) for r in past])


@app.route("/history")
@login_required("student")
def history():
    label = request.args.get("label", "")
    sql, args = "SELECT * FROM analyses WHERE user_id=?", [g.user["id"]]
    if label in nlp.RISK_ORDER:
        sql += " AND label=?"
        args.append(label)
    rows = db.query(sql + " ORDER BY created_at DESC, id DESC", args)
    return render_template("history.html", rows=rows, label=label)


@app.route("/history/<int:rid>/delete", methods=["POST"])
@login_required("student")
def delete_analysis(rid):
    db.execute("DELETE FROM analyses WHERE id=? AND user_id=?", (rid, g.user["id"]))
    flash("Entry deleted.", "info")
    return redirect(url_for("history"))


@app.route("/profile", methods=["GET", "POST"])
@login_required()
def profile():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "details":
            name = request.form.get("full_name", "").strip()
            if not name:
                flash("Name cannot be empty.", "error")
            else:
                share = 1 if request.form.get("share") else g.user["share_with_counselor"] if g.user["role"] == "counselor" else 0
                db.execute("UPDATE users SET full_name=?, student_id=?, share_with_counselor=? WHERE id=?",
                           (name, request.form.get("student_id", g.user["student_id"]).strip(), share, g.user["id"]))
                flash("Profile updated.", "success")
        elif action == "password":
            if not check_password_hash(g.user["password_hash"], request.form.get("current", "")):
                flash("Current password is incorrect.", "error")
            elif len(request.form.get("new", "")) < 8:
                flash("New password must be at least 8 characters.", "error")
            elif request.form.get("new") != request.form.get("confirm"):
                flash("New passwords do not match.", "error")
            else:
                db.execute("UPDATE users SET password_hash=? WHERE id=?",
                           (generate_password_hash(request.form["new"]), g.user["id"]))
                flash("Password changed.", "success")
        elif action == "delete":
            if check_password_hash(g.user["password_hash"], request.form.get("current", "")):
                db.execute("DELETE FROM users WHERE id=?", (g.user["id"],))
                session.clear()
                flash("Your account and all your data were deleted.", "info")
                return redirect(url_for("index"))
            flash("Password incorrect. Account not deleted.", "error")
        return redirect(url_for("profile"))
    return render_template("profile.html")


# ── counselor pages ──────────────────────────────────────────────────────────
# Counselors see a student only if the student chose to share (users.share_with_counselor = 1).
SHARED = "u.role='student' AND u.share_with_counselor=1"
ALERT_SQL = f"""SELECT a.*, u.full_name, u.username, u.student_id, f.full_name followed_up_name
    FROM analyses a JOIN users u ON u.id=a.user_id LEFT JOIN users f ON f.id=a.followed_up_by
    WHERE {SHARED} AND a.crisis=1"""


def latest_dass_flags():
    """Students whose LATEST questionnaire is flagged (high score or item 21), newest first."""
    rows = db.query(f"""SELECT s.*, u.full_name, u.username, u.student_id FROM assessments s JOIN users u ON u.id=s.user_id
        WHERE {SHARED} AND s.id = (SELECT id FROM assessments WHERE user_id=u.id ORDER BY created_at DESC, id DESC LIMIT 1)
        AND s.flag=1 ORDER BY s.created_at DESC""")
    out = []
    for r in rows:
        v = assessment_view(r)
        worst = max(("depression", "anxiety", "stress"), key=lambda k: v["res"][k]["level"])
        reasons = []
        if v["res"][worst]["level"] >= 3:
            reasons.append(f"{worst.capitalize()}: {v['res'][worst]['label']}")
        if json.loads(r["answers"]).get("21", 0) >= 2:
            reasons.append("Item 21 (life felt meaningless) answered 2 or more")
        out.append({"r": r, "reasons": reasons})
    return out


@app.route("/counselor")
@login_required("counselor")
def counselor_overview():
    stats = db.query(f"""SELECT COUNT(*) students,
        (SELECT COUNT(*) FROM analyses a JOIN users u ON u.id=a.user_id WHERE {SHARED}) analyses,
        (SELECT COUNT(*) FROM analyses a JOIN users u ON u.id=a.user_id WHERE {SHARED} AND a.crisis=1 AND a.followed_up=0) open_alerts,
        (SELECT COUNT(DISTINCT a.user_id) FROM analyses a JOIN users u ON u.id=a.user_id WHERE {SHARED} AND a.created_at >= datetime('now','localtime','-7 days')) active
        FROM users u WHERE {SHARED}""", one=True)
    alerts = [counselor.item(r) | {"student": r} for r in db.query(
        ALERT_SQL + " AND a.followed_up=0 ORDER BY a.created_at DESC LIMIT 10")]
    recent_done = [counselor.item(r) | {"student": r} for r in db.query(
        ALERT_SQL + " AND a.followed_up=1 ORDER BY COALESCE(a.followed_up_at, a.created_at) DESC LIMIT 3")]
    # New sign-ups (last 14 days), including students who have not checked in yet
    new_students = db.query(f"""SELECT u.id, u.full_name, u.username, u.student_id, u.created_at,
        (SELECT COUNT(*) FROM analyses WHERE user_id=u.id) n FROM users u
        WHERE {SHARED} AND u.created_at >= datetime('now','localtime','-{counselor.NEW_DAYS} days')
        ORDER BY u.created_at DESC LIMIT 6""")
    # Charts: all students, or one student picked in the searchable dropdown (?student=<id>)
    picker = [dict(r) for r in db.query(
        f"SELECT u.id, u.full_name, u.username, u.student_id FROM users u WHERE {SHARED} ORDER BY lower(u.full_name)")]
    chosen = next((p for p in picker if str(p["id"]) == request.args.get("student", "")), None)
    only = " AND u.id=?" if chosen else ""
    args = (chosen["id"],) if chosen else ()
    rows = db.query(f"SELECT a.* FROM analyses a JOIN users u ON u.id=a.user_id WHERE {SHARED}{only}", args)
    dass_flags = latest_dass_flags()
    # "Who needs attention": every sharing student (or the one picked), ranked, in plain words
    by_student = {}
    for r in rows:
        by_student.setdefault(r["user_id"], []).append(r)
    open_by = {}
    for r in rows:
        if r["crisis"] and not r["followed_up"]:
            open_by[r["user_id"]] = open_by.get(r["user_id"], 0) + 1
    people = [chosen] if chosen else picker
    need = counselor.attention(people, by_student, {d["r"]["user_id"] for d in dass_flags}, open_by)
    return render_template("counselor/overview.html", stats=stats, alerts=alerts, recent_done=recent_done,
                           dass_flags=dass_flags, new_students=new_students,
                           picker=picker, chosen=chosen, mix=counselor.mix(rows, plain=True),
                           week=counselor.week_compare(rows), need=need)


@app.route("/counselor/alerts")
@login_required("counselor")
def counselor_alerts():
    show = request.args.get("show", "open")
    where = {"open": " AND a.followed_up=0", "done": " AND a.followed_up=1"}.get(show, "")
    alerts = [counselor.item(r) | {"student": r} for r in db.query(ALERT_SQL + where + " ORDER BY a.created_at DESC")]
    return render_template("counselor/alerts.html", alerts=alerts, show=show)


@app.route("/counselor/students")
@login_required("counselor")
def counselor_students():
    q = request.args.get("q", "").strip()
    rows = db.query(f"""SELECT u.id, u.full_name, u.username, u.student_id, u.created_at,
        COUNT(a.id) n, MAX(a.created_at) last_at,
        (SELECT CASE WHEN crisis=1 THEN 'Suicidal' ELSE label END FROM analyses WHERE user_id=u.id ORDER BY created_at DESC, id DESC LIMIT 1) last_label,
        (SELECT self_mood FROM analyses WHERE user_id=u.id ORDER BY created_at DESC, id DESC LIMIT 1) last_self,
        SUM(CASE WHEN a.crisis=1 AND a.followed_up=0 THEN 1 ELSE 0 END) open_alerts,
        (SELECT flag FROM assessments WHERE user_id=u.id ORDER BY created_at DESC, id DESC LIMIT 1) dass_flag
        FROM users u LEFT JOIN analyses a ON a.user_id=u.id
        WHERE {SHARED} AND (u.full_name LIKE ? OR u.username LIKE ? OR u.student_id LIKE ?)
        GROUP BY u.id ORDER BY open_alerts DESC, dass_flag DESC NULLS LAST, COALESCE(MAX(a.created_at), u.created_at) DESC""", (f"%{q}%",) * 3)
    hidden = db.query("SELECT COUNT(*) n FROM users WHERE role='student' AND share_with_counselor=0", one=True)["n"]
    return render_template("counselor/students.html", rows=rows, q=q, hidden=hidden, is_new=counselor.is_new,
                           is_quiet=counselor.is_quiet)


@app.route("/counselor/students/<int:sid>", methods=["GET", "POST"])
@login_required("counselor")
def counselor_student(sid):
    student = db.query(f"SELECT * FROM users u WHERE u.id=? AND {SHARED}", (sid,), one=True)
    if student is None:
        abort(404)
    if request.method == "POST":
        body = request.form.get("body", "").strip()
        if body:
            db.execute("INSERT INTO notes(student_id, counselor_id, body) VALUES (?,?,?)", (sid, g.user["id"], body[:2000]))
            flash("Note saved.", "success")
        return redirect(url_for("counselor_student", sid=sid))
    rows = db.query("""SELECT a.*, f.full_name followed_up_name FROM analyses a LEFT JOIN users f ON f.id=a.followed_up_by
        WHERE a.user_id=? ORDER BY a.created_at, a.id""", (sid,))
    notes = db.query("SELECT n.*, c.full_name cname FROM notes n JOIN users c ON c.id=n.counselor_id WHERE n.student_id=? ORDER BY n.created_at DESC", (sid,))
    assessments = [assessment_view(r) for r in db.query(
        "SELECT * FROM assessments WHERE user_id=? ORDER BY created_at DESC, id DESC LIMIT 10", (sid,))]
    wb = summary.wellbeing_summary(rows[-1] if rows else None, assessments[0] if assessments else None, audience="counselor")
    open_alerts = sum(1 for r in rows if r["crisis"] and not r["followed_up"])
    return render_template("counselor/student.html", s=student, total=len(rows), notes=notes, pattern=four_weeks.build(rows),  # four weeks
                           assessments=assessments, wb=wb, open_alerts=open_alerts,
                           calendar=counselor.calendar(rows), mix=counselor.mix(rows),
                           groups=counselor.timeline(rows), week=counselor.week_line(rows),
                           is_new=counselor.is_new(student["created_at"]), quiet=counselor.gone_quiet(rows),
                           weekly=weekly_summary.build(rows, assessments[0] if assessments else None))  # weekly summary


@app.route("/counselor/alerts/<int:rid>/followup", methods=["POST"])
@login_required("counselor")
def followup(rid):
    undo = request.form.get("undo") == "1"
    if undo:
        db.execute(f"""UPDATE analyses SET followed_up=0, followed_up_by=NULL, followed_up_at=NULL
            WHERE id=? AND user_id IN (SELECT id FROM users u WHERE {SHARED})""", (rid,))
        flash("Alert moved back to open.", "success")
    else:
        db.execute(f"""UPDATE analyses SET followed_up=1, followed_up_by=?, followed_up_at=datetime('now','localtime')
            WHERE id=? AND followed_up=0 AND user_id IN (SELECT id FROM users u WHERE {SHARED})""", (g.user["id"], rid))
        flash("Alert marked as followed up.", "success")
    return redirect(request.form.get("back") if safe_next(request.form.get("back")) else url_for("counselor_overview"))


@app.route("/counselor/export.csv")
@login_required("counselor")
def export_csv():
    rows = db.query(f"""SELECT a.created_at, u.username, u.full_name, u.student_id,
        CASE WHEN a.statement LIKE '[Chat]%' THEN 'chat' ELSE 'check-in' END source, a.label,
        ROUND(CAST(a.confidence AS NUMERIC),3) confidence, a.crisis, a.rule, a.self_mood, a.followed_up, f.full_name, a.followed_up_at
        FROM analyses a JOIN users u ON u.id=a.user_id LEFT JOIN users f ON f.id=a.followed_up_by
        WHERE {SHARED} ORDER BY a.created_at DESC""")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["time", "username", "name", "student_id", "source", "label", "confidence", "crisis_flag",
                "safety_phrase", "self_mood_1to5", "followed_up", "followed_up_by", "followed_up_at"])
    w.writerows([[counselor.csv_safe(v) for v in r] for r in rows])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=mindtrack_export.csv"})


# ── errors ───────────────────────────────────────────────────────────────────
@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
def client_error(e):
    return render_template("error.html", e=e), e.code


@app.errorhandler(500)
def server_error(e):
    return render_template("error.html", e=e), 500


if os.environ.get("SEED_DEMO") == "1":  # beta/demo hosting: make sure demo accounts exist
    import seed
    seed.seed_if_empty(app)


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1", port=int(os.environ.get("PORT", 5000)))
