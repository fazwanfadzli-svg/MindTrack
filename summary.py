"""Combined wellbeing summary: merges the latest text check-in with the latest DASS-21.

Rule-based and transparent on purpose, so it can be explained and justified in the report.
The overall level is the HIGHER of the two signals (safety-first). When the two signals
disagree by two or more levels, the summary says so and encourages speaking to a counselor.
"""
from datetime import datetime, timedelta

LEVELS = ["Low", "Mild", "Moderate", "High"]
CLS = ["sev0", "sev1", "sev2", "sev3"]

# text model label -> level 0-3
TEXT_LEVEL = {"Normal": 0, "Anxiety": 1, "Depression": 2, "Suicidal": 3}
# DASS severity index 0-4 (Normal..Extremely severe) -> level 0-3
DASS_LEVEL = {0: 0, 1: 1, 2: 2, 3: 3, 4: 3}

STALE_DAYS = 14

ADVICE = {
    0: "Your recent results suggest you are doing okay. Keep checking in now and then.",
    1: "There are some mild signs of stress or worry. Small habits like sleep, movement and talking to friends can help.",
    2: "There are moderate signs that things may be hard right now. Consider booking a session with your university counselor.",
    3: "There are strong signs you may need support. Please reach out to a counselor or a helpline today.",
}
# Same levels, written for the counselor reading the student's page.
COUNSELOR_ADVICE = {
    0: "Recent results are in the usual range. No action needed beyond routine check-ins.",
    1: "Mild signs of stress or worry. Consider a light-touch check-in message.",
    2: "Moderate concern. Consider inviting the student to book a session.",
    3: "High concern. Reach out to the student today and make sure they know the helplines.",
}
COUNSELOR_NOTE = {
    "text_lower": "Their writing looks calmer than their questionnaire answers. Students sometimes understate feelings in words, so the questionnaire may be closer to how they really feel.",
    "text_higher": "Their writing shows more concern than their questionnaire answers. Worth talking it through with them.",
}


def _age_days(ts: str, now: datetime):
    try:
        return (now - datetime.strptime(ts[:19], "%Y-%m-%d %H:%M:%S")).days
    except (ValueError, TypeError):
        return None


def wellbeing_summary(text_row, dass_view, now=None, audience="student"):
    """text_row: latest analyses row (dict-like) or None.
    dass_view: dict {"created_at": ..., "res": dass.score(...)} or None.
    audience: "student" (default) or "counselor", which changes only the wording.
    Returns None when the student has done neither."""
    for_counselor = audience == "counselor"
    now = now or datetime.now()
    if text_row is None and dass_view is None:
        return None

    text_lvl = text_info = None
    if text_row is not None:
        text_lvl = TEXT_LEVEL.get(text_row["label"], 0)
        if text_row["crisis"]:
            text_lvl = 3
        text_info = {"label": text_row["label"], "when": text_row["created_at"], "level": text_lvl,
                     "stale": (_age_days(text_row["created_at"], now) or 0) > STALE_DAYS}

    dass_lvl = dass_info = None
    if dass_view is not None:
        res = dass_view["res"]
        worst = max(("depression", "anxiety", "stress"), key=lambda k: res[k]["level"])
        dass_lvl = DASS_LEVEL[res[worst]["level"]]
        if res["flag"]:
            dass_lvl = max(dass_lvl, 3)
        dass_info = {"label": f"{worst.capitalize()}: {res[worst]['label']}", "when": dass_view["created_at"],
                     "level": dass_lvl, "stale": (_age_days(dass_view["created_at"], now) or 0) > STALE_DAYS}

    levels = [l for l in (text_lvl, dass_lvl) if l is not None]
    overall = max(levels)
    note = None
    if text_lvl is not None and dass_lvl is not None and abs(text_lvl - dass_lvl) >= 2:
        if for_counselor:
            note = COUNSELOR_NOTE["text_lower" if text_lvl < dass_lvl else "text_higher"]
        elif text_lvl < dass_lvl:
            note = "Your writing looks calmer than your questionnaire answers. Sometimes people understate feelings in words, so the questionnaire may be closer to how you really feel."
        else:
            note = "Your writing shows more concern than your questionnaire answers. It may help to talk it through with someone."
    missing = "text" if text_row is None else "dass" if dass_view is None else None
    return {"level": overall, "label": LEVELS[overall], "cls": CLS[overall], "advice": (COUNSELOR_ADVICE if for_counselor else ADVICE)[overall],
            "text": text_info, "dass": dass_info, "note": note, "missing": missing}
