"""Plain-language helpers for the STUDENT dashboard.

The model and database keep their internal labels (Normal / Anxiety / Depression / Suicidal).
This module only changes how results are shown to students, so the page is easy to read for
someone with no technical background. Counselor pages keep the internal labels.
"""
from collections import Counter
from datetime import datetime, timedelta

RISK_ORDER = ["Normal", "Anxiety", "Depression", "Suicidal"]

# internal label -> what the student sees
FRIENDLY = {
    "Normal": {"name": "Okay", "cls": "normal", "word": "okay", "face": "okay"},
    "Anxiety": {"name": "Worried", "cls": "anxiety", "word": "worried", "face": "worried"},
    "Depression": {"name": "Low", "cls": "depression", "word": "low", "face": "low"},
    "Suicidal": {"name": "Need support", "cls": "suicidal", "word": "in need of support", "face": "support"},
}

# Optional self-reported mood the student taps before writing (stored in analyses.self_mood).
# Faces live in static/img/faces/. Kept separate from the model's label so the two can be compared.
MOOD_TAP = {
    5: {"value": 5, "name": "Great", "face": "mood5"},
    4: {"value": 4, "name": "Good", "face": "mood4"},
    3: {"value": 3, "name": "So-so", "face": "mood3"},
    2: {"value": 2, "name": "Down", "face": "mood2"},
    1: {"value": 1, "name": "Struggling", "face": "mood1"},
}


def self_mood(value):
    """Validate a mood-tap value from the client: 1-5, or None when skipped or invalid."""
    try:
        v = int(value)
    except (TypeError, ValueError):
        return None
    return v if v in MOOD_TAP else None


def _self_mood_of(row):
    try:
        return MOOD_TAP.get(row["self_mood"])
    except (KeyError, IndexError):
        return None

# DASS-21 scale names and what each severity level means, in everyday words
DASS_NAMES = {"depression": "Low mood", "anxiety": "Worry", "stress": "Stress"}
DASS_MEANING = [
    "Normal means your answers are in the usual range for most people.",
    "Mild means a little higher than usual. Small habits like sleep, movement and talking to friends can help.",
    "Moderate means it is probably affecting your days. Talking to a counselor can really help.",
    "Severe means it is weighing on you a lot. Please book a session with a counselor soon.",
    "Extremely severe means it is weighing on you a lot. Please speak to a counselor or a helpline soon.",
]


def friendly(label):
    return FRIENDLY.get(label, FRIENDLY["Normal"])


def _ts(s):
    return datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S")


def _row_level(r):
    """Seriousness of one check-in, 0-3. A crisis flag always counts as the highest."""
    return 3 if r["crisis"] else RISK_ORDER.index(r["label"]) if r["label"] in RISK_ORDER else 0


def day_name(d, today):
    if d == today:
        return "Today"
    if d == today - timedelta(days=1):
        return "Yesterday"
    return f"{d.strftime('%a')}, {d.day} {d.strftime('%b')}"


def clock(dt):
    """2:26 PM style time."""
    return f"{dt.hour % 12 or 12}:{dt.strftime('%M')} {'AM' if dt.hour < 12 else 'PM'}"


def mood_calendar(rows, now=None, days=14):
    """One tile per day for the last `days` days. Each day shows its most serious check-in
    (safety-first), or None when there was no check-in that day."""
    now = now or datetime.now()
    today = now.date()
    by_day = {}
    for r in rows:
        d = _ts(r["created_at"]).date()
        if today - timedelta(days=days - 1) <= d <= today:
            by_day.setdefault(d, []).append(r)
    out = []
    for i in range(days - 1, -1, -1):
        d = today - timedelta(days=i)
        entries = by_day.get(d, [])
        tile = {"date": d.isoformat(), "dow": d.strftime("%a"), "day": d.day, "month": d.strftime("%b"),
                "title": day_name(d, today), "count": len(entries), "mood": None}
        if entries:
            worst = max(entries, key=_row_level)
            tile["mood"] = dict(friendly(RISK_ORDER[_row_level(worst)]))
        out.append(tile)
    return out


def group_by_day(rows, now=None, limit=8):
    """Most recent check-ins (newest first), grouped under readable day headings."""
    now = now or datetime.now()
    today = now.date()
    recent = sorted(rows, key=lambda r: (r["created_at"], r["id"]), reverse=True)[:limit]
    groups = []
    for r in recent:
        dt = _ts(r["created_at"])
        title = day_name(dt.date(), today)
        if not groups or groups[-1]["title"] != title:
            groups.append({"title": title, "items": []})
        label = "Suicidal" if r["crisis"] else r["label"]
        groups[-1]["items"].append({"statement": r["statement"], "time": clock(dt), "mood": friendly(label),
                                    "self": _self_mood_of(r)})
    return groups


def week_summary(rows, now=None):
    """A one-line, plain-language summary of the last 7 days."""
    now = now or datetime.now()
    since = now - timedelta(days=7)
    week = [r for r in rows if _ts(r["created_at"]) >= since]
    if not week:
        return {"headline": "You haven't checked in this week.",
                "detail": "Writing a few lines about your day helps you notice patterns over time.", "n": 0}
    counts = Counter("Suicidal" if r["crisis"] else r["label"] for r in week)
    # most common feeling; ties go to the more serious one
    top = max(counts, key=lambda k: (counts[k], RISK_ORDER.index(k)))
    days = len({_ts(r["created_at"]).date() for r in week})
    times = "once" if len(week) == 1 else "twice" if len(week) == 2 else f"{len(week)} times"
    day_txt = "1 day" if days == 1 else f"{days} different days"
    lead = f"You checked in {times} this week, on {day_txt}."
    if top == "Normal":
        headline = "This week you mostly felt okay."
        detail = "That's good to see. Keep doing the things that help you feel steady."
    elif top == "Anxiety":
        headline = "This week you mostly felt worried."
        detail = "That's very common, especially around exams and deadlines. Slow breathing or a short walk can help."
    elif top == "Depression":
        headline = "This week you mostly felt low."
        detail = "You don't have to carry this alone. Talking to a friend or a counselor can make it lighter."
    else:
        headline = "This week has been really hard for you."
        detail = "Please reach out to someone today. Help is free and available 24 hours."
    return {"headline": headline, "detail": detail, "lead": lead, "n": len(week), "top": top}


def dass_view(res):
    """Friendly rows for the latest DASS-21 result, plus one sentence about the highest level."""
    items = [{"key": k, "name": DASS_NAMES[k], "label": res[k]["label"], "level": res[k]["level"]}
             for k in ("depression", "anxiety", "stress")]
    worst = max(items, key=lambda i: i["level"])
    return {"items": items, "worst": worst, "meaning": DASS_MEANING[worst["level"]], "flag": res.get("flag", False)}


def nice_date(s, now=None):
    """'2026-12-10 14:26:06' -> 'Today' / 'Yesterday' / 'Wed, 10 Dec'."""
    try:
        return day_name(_ts(s).date(), (now or datetime.now()).date())
    except (ValueError, TypeError):
        return s


# ── guidance for first-time and returning students ───────────────────────────
WELCOME_BACK_DAYS = 3   # show "welcome back" when the last check-in is this many days old
RETAKE_DAYS = 14        # suggest retaking the DASS-21 after two weeks (it asks about the past week)


def _days_since(ts, now):
    return (now.date() - _ts(ts).date()).days


def guidance(rows, assess, now=None):
    """Gentle in-app prompts. rows: the student's check-ins (any order); assess: latest DASS view or None.
    Returns {"onboarding": None | {"steps": [...], "done": n}, "welcome_back": None | days,
             "retake": None | days}."""
    now = now or datetime.now()
    has_text, has_dass = bool(rows), assess is not None
    onboarding = None
    if not (has_text and has_dass):
        steps = [
            {"title": "Write how you feel today", "text": "A few sentences about your day is enough.", "done": has_text, "action": "analyse", "button": "Write a check-in"},
            {"title": "Take the 3-minute questionnaire", "text": "21 quick questions about your mood, worry and stress.", "done": has_dass, "action": "assessment", "button": "Start questionnaire"},
            {"title": "Come back each day", "text": "Your mood calendar fills in as you go, so you can see your weeks at a glance.", "done": False, "action": None, "button": None},
        ]
        onboarding = {"steps": steps, "done": sum(s["done"] for s in steps)}
    welcome_back = None
    if has_text:
        last = max(r["created_at"] for r in rows)
        gap = _days_since(last, now)
        if gap >= WELCOME_BACK_DAYS:
            welcome_back = gap
    retake = None
    if has_dass:
        age = _days_since(assess["created_at"], now)
        if age > RETAKE_DAYS:
            retake = age
    return {"onboarding": onboarding, "welcome_back": welcome_back, "retake": retake}


def mood_mix(rows, now=None, days=14):
    """Counts per friendly label over the last `days` days (same window as the mood calendar).
    Crisis-flagged check-ins count as 'Need support'. 'top' is the most common feeling;
    ties go to the more serious one, so the summary never plays down a hard time."""
    now = now or datetime.now()
    start = now.date() - timedelta(days=days - 1)
    window = [r for r in rows if start <= _ts(r["created_at"]).date() <= now.date()]
    counts = Counter("Suicidal" if r["crisis"] else r["label"] for r in window)
    total = len(window)
    slices = [{"name": FRIENDLY[k]["name"], "cls": FRIENDLY[k]["cls"], "face": FRIENDLY[k]["face"], "count": counts.get(k, 0),
               "pct": round(100 * counts.get(k, 0) / total) if total else 0} for k in RISK_ORDER]
    top = None
    if total:
        k = max(counts, key=lambda k: (counts[k], RISK_ORDER.index(k)))
        top = {"name": FRIENDLY[k]["name"], "cls": FRIENDLY[k]["cls"], "face": FRIENDLY[k]["face"], "count": counts[k]}
    return {"days": days, "total": total, "slices": slices, "top": top}
