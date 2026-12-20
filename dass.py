"""DASS-21 (Depression Anxiety Stress Scales, Lovibond & Lovibond, 1995).

The DASS-21 is in the public domain and free to use. Scoring follows the official
manual: add the items of each 7-item subscale, then multiply by 2 so scores are
comparable with the full 42-item DASS.
"""

OPTIONS = [
    (0, "Did not apply to me at all"),
    (1, "Applied to me to some degree, or some of the time"),
    (2, "Applied to me to a considerable degree, or a good part of the time"),
    (3, "Applied to me very much, or most of the time"),
]

# (item number, text). Items are numbered 1-21 as in the official form.
ITEMS = [
    (1, "I found it hard to wind down"),
    (2, "I was aware of dryness of my mouth"),
    (3, "I couldn't seem to experience any positive feeling at all"),
    (4, "I experienced breathing difficulty (e.g. excessively rapid breathing, breathlessness in the absence of physical exertion)"),
    (5, "I found it difficult to work up the initiative to do things"),
    (6, "I tended to over-react to situations"),
    (7, "I experienced trembling (e.g. in the hands)"),
    (8, "I felt that I was using a lot of nervous energy"),
    (9, "I was worried about situations in which I might panic and make a fool of myself"),
    (10, "I felt that I had nothing to look forward to"),
    (11, "I found myself getting agitated"),
    (12, "I found it difficult to relax"),
    (13, "I felt down-hearted and blue"),
    (14, "I was intolerant of anything that kept me from getting on with what I was doing"),
    (15, "I felt I was close to panic"),
    (16, "I was unable to become enthusiastic about anything"),
    (17, "I felt I wasn't worth much as a person"),
    (18, "I felt that I was rather touchy"),
    (19, "I was aware of the action of my heart in the absence of physical exertion (e.g. sense of heart rate increase, heart missing a beat)"),
    (20, "I felt scared without any good reason"),
    (21, "I felt that life was meaningless"),
]

SUBSCALES = {
    "depression": [3, 5, 10, 13, 16, 17, 21],
    "anxiety":    [2, 4, 7, 9, 15, 19, 20],
    "stress":     [1, 6, 8, 11, 12, 14, 18],
}

# Upper bound (inclusive) of each severity band, from the DASS manual.
LEVELS = ["Normal", "Mild", "Moderate", "Severe", "Extremely severe"]
CUTOFFS = {
    "depression": [9, 13, 20, 27],
    "anxiety":    [7, 9, 14, 19],
    "stress":     [14, 18, 25, 33],
}


def severity(scale: str, score: int) -> int:
    """Return 0-4 (Normal ... Extremely severe)."""
    for i, top in enumerate(CUTOFFS[scale]):
        if score <= top:
            return i
    return 4


def score(answers: dict) -> dict:
    """answers: {item_number: 0..3}. Returns scores and severity index per scale."""
    out = {}
    for scale, items in SUBSCALES.items():
        total = sum(answers[i] for i in items) * 2
        out[scale] = {"score": total, "level": severity(scale, total), "label": LEVELS[severity(scale, total)]}
    # Item 21 ("life was meaningless") or any severe+ band triggers the support message.
    out["flag"] = answers[21] >= 2 or any(out[s]["level"] >= 3 for s in SUBSCALES)
    return out
