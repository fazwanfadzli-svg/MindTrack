"""Helpers for the COUNSELOR pages.

Counselors keep the internal labels (Normal / Anxiety / Depression / Suicidal) because they are
trained to read them, but the pages follow the same layout ideas as the student dashboard:
a 14-day calendar, a 14-day mix with counts, and check-ins grouped by day.
Each crisis alert also says WHY it was raised, so a counselor can judge it quickly.
"""
from collections import Counter
from datetime import datetime, timedelta

import friendly
from nlp import CRISIS_THRESHOLD, RISK_ORDER

CLS = {k: v["cls"] for k, v in friendly.FRIENDLY.items()}
CHAT_PREFIX = "[Chat] "
NEW_DAYS = 14  # a student counts as "new" for this many days after registering


def shown_label(r):
    """Label to show for a check-in. A crisis flag always shows as Suicidal (safety-first)."""
    return "Suicidal" if r["crisis"] else r["label"]


def is_chat(r):
    return r["statement"].startswith(CHAT_PREFIX)


def statement(r):
    """The student's words without the internal [Chat] prefix (the source is shown as a chip)."""
    return r["statement"][len(CHAT_PREFIX):] if is_chat(r) else r["statement"]


def alert_reasons(r):
    """Short, plain reasons a check-in raised a crisis alert, for the alerts inbox and timeline."""
    if not r["crisis"]:
        return []
    out = []
    if r["rule"]:
        out.append("Safety phrase matched")
    elif r["label"] == "Suicidal":
        out.append(f"Model: most likely Suicidal ({round(r['confidence'] * 100)}%)")
    else:
        out.append(f"Model: Suicidal chance at least {round(CRISIS_THRESHOLD * 100)}%")
    out.append("From chat" if is_chat(r) else "From check-in")
    return out


def self_mood(r):
    try:
        return friendly.MOOD_TAP.get(r["self_mood"])
    except (KeyError, IndexError):
        return None


def item(r, now=None):
    """Everything a template needs for one check-in row."""
    dt = friendly._ts(r["created_at"])
    label = shown_label(r)
    return {"id": r["id"], "statement": statement(r), "label": label, "cls": CLS[label],
            "model_label": r["label"], "chat": is_chat(r), "reasons": alert_reasons(r),
            "crisis": bool(r["crisis"]), "followed_up": bool(r["followed_up"]),
            "followed_by": _get(r, "followed_up_name"), "followed_at": _get(r, "followed_up_at"),
            "self": self_mood(r), "time": friendly.clock(dt), "when": r["created_at"],
            "day": friendly.day_name(dt.date(), (now or datetime.now()).date())}


def _get(r, key):
    try:
        return r[key]
    except (KeyError, IndexError):
        return None


def timeline(rows, now=None):
    """All check-ins, newest first, grouped under readable day headings."""
    groups = []
    for r in sorted(rows, key=lambda r: (r["created_at"], r["id"]), reverse=True):
        it = item(r, now)
        if not groups or groups[-1]["title"] != it["day"]:
            groups.append({"title": it["day"], "items": []})
        groups[-1]["items"].append(it)
    return groups


def calendar(rows, now=None, days=14):
    """Same tiles as the student calendar, with internal labels and no faces."""
    tiles = friendly.mood_calendar(rows, now, days)
    names = {v["name"]: k for k, v in friendly.FRIENDLY.items()}
    for t in tiles:
        if t["mood"]:
            label = names[t["mood"]["name"]]
            t["mood"] = {"name": label, "cls": CLS[label]}
    return tiles


def mix(rows, now=None, days=14, plain=False):
    """Counts per label over the last `days` days (crisis counts as Suicidal).
    plain=True uses the everyday names (Okay / Worried / Low / Need support) for the overview."""
    now = now or datetime.now()
    start = now.date() - timedelta(days=days - 1)
    window = [r for r in rows if start <= friendly._ts(r["created_at"]).date() <= now.date()]
    counts = Counter(shown_label(r) for r in window)
    total = len(window)
    slices = [{"key": k, "name": friendly.FRIENDLY[k]["name"] if plain else k, "cls": CLS[k], "count": counts.get(k, 0),
               "pct": round(100 * counts.get(k, 0) / total) if total else 0} for k in RISK_ORDER]
    return {"days": days, "total": total, "slices": slices}


def week_line(rows, now=None):
    """'3 check-ins on 2 days in the last 7 days' style line for the student page header."""
    now = now or datetime.now()
    week = [r for r in rows if friendly._ts(r["created_at"]) >= now - timedelta(days=7)]
    if not week:
        return "No check-ins in the last 7 days."
    days = len({friendly._ts(r["created_at"]).date() for r in week})
    return (f"{len(week)} check-in{'s' if len(week) != 1 else ''} on {days} day{'s' if days != 1 else ''} "
            f"in the last 7 days.")


def is_new(created_at, now=None):
    try:
        return (now or datetime.now()) - friendly._ts(created_at) <= timedelta(days=NEW_DAYS)
    except (ValueError, TypeError):
        return False


def csv_safe(v):
    """Stop spreadsheet apps from running text that starts with = + - @ as a formula."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@"):
        return "'" + v
    return v


# ── plain-language overview for counselors without a technical background ──────
# Uses the same everyday words as the student dashboard (Okay / Worried / Low / Need support).
PLAIN = {k: v["name"] for k, v in friendly.FRIENDLY.items()}
PLAIN_WORD = {"Normal": "okay", "Anxiety": "worried", "Depression": "low", "Suicidal": "needing support"}


def _checkins_of(k, n):
    """'3 worried check-ins', '1 low check-in', '2 check-ins needing support'."""
    word = "check-in" if n == 1 else "check-ins"
    return f"{n} {word} needing support" if k == "Suicidal" else f"{n} {PLAIN_WORD[k]} {word}"
LEVEL_WORD = ["Doing okay", "Keep an eye on", "Check in soon", "Act today"]


QUIET_DAYS = 7      # "gone quiet": no check-in for this many days...
QUIET_MIN_CHECKINS = 2  # ...from a student who had checked in at least this many times before


def gone_quiet(rows, now=None):
    """A student who used to check in but has stopped. Silence can be a warning sign, so counselors
    see it. Returns None, or {"days": days since last check-in, "count": check-ins before, "last": last row}."""
    if len(rows) < QUIET_MIN_CHECKINS:
        return None
    now = now or datetime.now()
    last = max(rows, key=lambda r: r["created_at"])
    days = (now.date() - friendly._ts(last["created_at"]).date()).days
    if days < QUIET_DAYS:
        return None
    return {"days": days, "count": len(rows), "last": last, "last_plain": PLAIN_WORD[shown_label(last)]}


def is_quiet(n, last_at, now=None):
    """Same rule as gone_quiet, from a check-in count and the last check-in time (students table)."""
    if n < QUIET_MIN_CHECKINS or not last_at:
        return False
    return ((now or datetime.now()).date() - friendly._ts(last_at).date()).days >= QUIET_DAYS


def _week_counts(rows, start, end):
    return Counter(shown_label(r) for r in rows if start <= friendly._ts(r["created_at"]) < end)


def week_compare(rows, now=None):
    """This week (last 7 days) vs the week before, per plain label, with the change."""
    now = now or datetime.now()
    this = _week_counts(rows, now - timedelta(days=7), now + timedelta(seconds=1))
    last = _week_counts(rows, now - timedelta(days=14), now - timedelta(days=7))
    cards = []
    for k in RISK_ORDER:
        n, before = this.get(k, 0), last.get(k, 0)
        diff = n - before
        # "better" depends on the card: more Okay is good, more of anything else is not
        good = diff > 0 if k == "Normal" else diff < 0
        cards.append({"key": k, "name": PLAIN[k], "cls": CLS[k], "n": n, "before": before, "diff": diff,
                      "arrow": "↑" if diff > 0 else "↓" if diff < 0 else "",
                      "tone": "same" if diff == 0 else "good" if good else "bad",
                      "says": ("same as last week" if diff == 0 else
                               f"{abs(diff)} {'more' if diff > 0 else 'fewer'} than last week ({before})")})
    return {"cards": cards, "total": sum(this.values()), "total_before": sum(last.values())}


def _times(n):
    return f"{n} {'check-in' if n == 1 else 'check-ins'}"


def attention(students, rows_by_student, dass_flagged, open_alerts, now=None):
    """Students ranked by how soon a counselor should look at them, each with one plain sentence.
    students: rows with id, full_name, username, student_id.
    rows_by_student: {id: [analyses rows]}; dass_flagged: set of ids whose latest DASS is flagged;
    open_alerts: {id: number of crisis alerts not yet followed up}.
    Level 3 = act today, 2 = check in soon, 1 = keep an eye on, 0 = doing okay."""
    now = now or datetime.now()
    out = []
    for s in students:
        rows = rows_by_student.get(s["id"], [])
        this = _week_counts(rows, now - timedelta(days=7), now + timedelta(seconds=1))
        last = _week_counts(rows, now - timedelta(days=14), now - timedelta(days=7))
        alerts = open_alerts.get(s["id"], 0)
        worst = max((RISK_ORDER.index(k) for k in this), default=None)
        parts, level = [], 0
        if alerts:
            level = 3
            parts.append(f"{alerts} crisis alert{'s' if alerts != 1 else ''} not followed up yet")
        if worst is not None and worst > 0:
            k = RISK_ORDER[worst]
            n, before = this[k], last.get(k, 0)
            trend = ("up from " + str(before)) if n > before else ("down from " + str(before)) if n < before else "same as last week"
            parts.append(f"{_checkins_of(k, n)} this week, {trend}")
            level = max(level, worst)
        if s["id"] in dass_flagged:
            parts.append("questionnaire shows high distress")
            level = max(level, 2)
        if not rows:
            parts.append("joined but has not checked in yet")
        quiet = gone_quiet(rows, now)
        if quiet:
            q = f"gone quiet: no check-in for {quiet['days']} days (checked in {quiet['count']} times before"
            parts.append(q + (f", last one {quiet['last_plain']})" if shown_label(quiet["last"]) != "Normal" else ")"))
            # quiet after a hard time is more worrying than quiet after an okay one
            level = max(level, 2 if RISK_ORDER.index(shown_label(quiet["last"])) >= 2 else 1)
        elif rows and not this and not parts:
            parts.append("no check-in this week")
        elif worst == 0 and not parts:
            parts.append(f"{_times(sum(this.values()))} this week, all okay")
        if not parts:
            parts.append("nothing new")
        line = "; ".join(parts)
        empty = level == 0 and not rows  # nothing to judge yet
        out.append({"s": s, "level": level, "quiet": bool(quiet), "status": "No check-ins yet" if empty else LEVEL_WORD[level],
                    "cls": "none" if empty else CLS[RISK_ORDER[level]], "line": line[0].upper() + line[1:] + ".",
                    "rank": (level, alerts, sum(this.get(k, 0) for k in RISK_ORDER[1:]))})
    out.sort(key=lambda a: a["rank"], reverse=True)
    return out
