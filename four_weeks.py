"""One plain line about the last 4 weeks, shown under the 2-week calendar on the counselor's student page.

Replaces the old "Trend over time" line chart, which drew the labels as if they were a scale
(Normal -> Anxiety -> Depression -> Suicidal) and repeated what the calendar and donut already show.
Rule-based, no AI, and it never shows what the student wrote.
Example: "Last 4 weeks (9 check-ins): mostly Anxiety (5 of 9), 1 crisis on 26 Nov, Normal since 28 Nov."
To remove it, delete this file and the lines marked "four weeks" in app.py and templates/counselor/student.html.
"""
from collections import Counter
from datetime import datetime, timedelta

import counselor
import friendly
from nlp import RISK_ORDER

DAYS = 28


def _day(r):
    d = friendly._ts(r["created_at"])
    return f"{d.day} {d.strftime('%b')}"


def _and(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def build(rows, now=None):
    """rows: the student's check-ins (any order). Returns one sentence, or None if they have none at all."""
    if not rows:
        return None
    now = now or datetime.now()
    window = sorted((r for r in rows if friendly._ts(r["created_at"]) >= now - timedelta(days=DAYS)),
                    key=lambda r: (r["created_at"], r["id"]))
    if not window:
        return "Last 4 weeks: no check-ins."
    n = len(window)
    labels = [counselor.shown_label(r) for r in window]
    counts = Counter(labels)
    head = f"Last 4 weeks ({n} check-in{'s' if n != 1 else ''}): "

    if len(counts) == 1:
        only = labels[0]
        if only == "Suicidal":
            return head + ("1 crisis" if n == 1 else "all crises") + f", latest on {_day(window[-1])}."
        return head + (f"{only}." if n == 1 else f"all {only}.")

    parts = []
    top = max(counts, key=lambda k: (counts[k], RISK_ORDER.index(k)))  # ties go to the more serious
    if top != "Suicidal":  # crises get their own part below
        parts.append(f"mostly {top} ({counts[top]} of {n})" if counts[top] > 1 else "mixed results")

    crises = [r for r, lab in zip(window, labels) if lab == "Suicidal"]
    if crises:
        c = len(crises)
        if c == 1:
            parts.append(f"1 crisis on {_day(crises[0])}")
        elif c == 2:
            parts.append(f"2 crises ({_day(crises[0])} and {_day(crises[1])})")
        else:
            parts.append(f"{c} crises, latest on {_day(crises[-1])}")

    # how things look right now: the run of the same result at the end
    last = labels[-1]
    run = 1
    while run < n and labels[-run - 1] == last:
        run += 1
    start = window[-run]
    if last == "Suicidal":
        pass  # already named in the crisis part
    elif run >= 2:
        parts.append(f"{'all ' if last == top else ''}{last} since {_day(start)}")
    else:
        parts.append(f"latest {last} on {_day(start)}")
    return head + ", ".join(parts) + "."
