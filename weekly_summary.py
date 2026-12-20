"""Rule-based "This week at a glance" summary for the counselor's student page.

No AI: every sentence comes from a simple, explainable rule, so it is free and can be justified
in the report. It never quotes what the student wrote; topics are only named (e.g. "exams").
Self-contained on purpose: to remove the feature, delete this file, templates/counselor/_weekly.html,
and the two lines marked "weekly summary" in app.py and templates/counselor/student.html.
"""
from collections import Counter
from datetime import datetime, timedelta

import chat
import counselor
import friendly
from nlp import RISK_ORDER

# chat.py's topic keywords, named the way a counselor would say them
TOPIC_NAMES = {"exams": "exams or studies", "deadlines": "assignments and deadlines", "sleep": "sleep or tiredness",
               "family": "family", "lonely": "friends or loneliness", "money": "money", "relationship": "relationships"}
SCALES = {"depression": "low mood (depression)", "anxiety": "worry (anxiety)", "stress": "stress"}


def _ts(r):
    return friendly._ts(r["created_at"])


def _and(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def topics(rows):
    """Topics mentioned in these check-ins, most mentioned first (names only, never the words)."""
    seen = Counter()
    for r in rows:
        text = counselor.statement(r)
        for key, rx, _ok, _hard in chat._TOPIC_RE:
            if rx.search(text):
                seen[key] += 1
    return [TOPIC_NAMES[k] for k, _ in seen.most_common(3)]


def build(rows, latest_dass=None, now=None):
    """rows: the student's check-ins; latest_dass: {"created_at", "res"} or None.
    Returns {"headline": str, "points": [str, ...]}."""
    now = now or datetime.now()
    week = [r for r in rows if _ts(r) >= now - timedelta(days=7)]
    before = [r for r in rows if now - timedelta(days=14) <= _ts(r) < now - timedelta(days=7)]
    points = []

    open_alerts = sum(1 for r in rows if r["crisis"] and not r["followed_up"])
    if open_alerts:
        points.append(f"{open_alerts} crisis alert{'s' if open_alerts != 1 else ''} still open.")

    if week:
        n = len(week)
        counts = Counter(counselor.shown_label(r) for r in week)
        top = max(counts, key=lambda k: (counts[k], RISK_ORDER.index(k)))  # ties go to the more serious
        headline = f"{n} check-in{'s' if n != 1 else ''} this week, mostly {friendly.FRIENDLY[top]['name']}"
        headline += f" ({counts[top]} of {n})" if n > 1 else ""
        # never let "mostly Okay" hide a harder check-in in the same week
        worse = [f"{counts[k]} {friendly.FRIENDLY[k]['name']}" for k in reversed(RISK_ORDER)
                 if RISK_ORDER.index(k) > RISK_ORDER.index(top) and counts.get(k)]
        headline += (", but " + _and(worse) if worse else "") + "."
        if before:
            lvl = lambda rs: sum(RISK_ORDER.index(counselor.shown_label(r)) for r in rs) / len(rs)
            diff = lvl(week) - lvl(before)
            trend = ("Looks harder than last week" if diff >= 0.5 else
                     "Looks better than last week" if diff <= -0.5 else "About the same as last week")
            points.append(f"{trend} ({len(before)} check-in{'s' if len(before) != 1 else ''} last week).")
        else:
            points.append("No check-ins the week before, so no trend yet.")
        t = topics(week)
        if t:
            points.append(f"Mentions {_and(t)}.")
        taps = [friendly.MOOD_TAP[r["self_mood"]]["name"] for r in week if counselor.self_mood(r)]
        if taps:
            common = Counter(taps).most_common(1)[0][0]
            points.append(f"Own mood taps: mostly {common} ({len(taps)} tap{'s' if len(taps) != 1 else ''}).")
    elif rows:
        last = max(rows, key=lambda r: r["created_at"])
        days = (now.date() - _ts(last).date()).days
        headline = f"No check-ins this week. Last one was {days} day{'s' if days != 1 else ''} ago."
    else:
        headline = "No check-ins yet."

    quiet = counselor.gone_quiet(rows, now)
    if quiet:
        points.append(f"Gone quiet: no check-in for {quiet['days']} days after {quiet['count']} before.")

    if latest_dass:
        res = latest_dass["res"]
        when = friendly.nice_date(latest_dass["created_at"], now)
        high = [f"{SCALES[k]} {res[k]['label'].lower()}" for k in ("depression", "anxiety", "stress") if res[k]["level"] >= 2]
        old = (now - friendly._ts(latest_dass["created_at"])).days > 14
        dass = (f"Questionnaire ({when}): {_and(high)}." if high else
                f"Questionnaire ({when}): all areas normal or mild.")
        if res.get("flag") and not high:
            dass = f"Questionnaire ({when}): flagged on the 'life felt meaningless' question."
        points.append(dass + (" It is over 2 weeks old." if old else ""))
    else:
        points.append("No questionnaire yet.")
    return {"headline": headline, "points": points}
