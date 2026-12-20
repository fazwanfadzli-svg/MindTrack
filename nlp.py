"""Text classification wrapper (v2: TF-IDF + Logistic Regression trained with train_model.py).

The original FYP 1 model is kept in model/old_fyp1/ for comparison."""
import os
import pickle
import re
import warnings

import numpy as np
from nltk.stem import PorterStemmer
from scipy.sparse import hstack
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

warnings.filterwarnings("ignore")

MODEL_DIR = os.path.join(os.path.dirname(__file__), "model")
_stemmer = PorterStemmer()
_cache = {}

# Higher number = higher concern. Used for the mood trend chart.
RISK_ORDER = ["Normal", "Anxiety", "Depression", "Suicidal"]

# Safety-first rule: flag as crisis if P(Suicidal) is at least this value,
# even when another class has the highest probability.
CRISIS_THRESHOLD = 0.30


def _load():
    if not _cache:
        for key, fname in (("model", "model.pkl"), ("vec", "vectorizer.pkl"), ("enc", "label_encoder.pkl")):
            with open(os.path.join(MODEL_DIR, fname), "rb") as f:
                _cache[key] = pickle.load(f)
    return _cache["model"], _cache["vec"], _cache["enc"]


def clean_and_stem(text: str) -> str:
    """Same cleaning steps as the training notebook (sections 3.1 - 3.4)."""
    text = text.lower()
    text = re.sub(r"http[s]?://\S+", "", text)
    text = re.sub(r"\[.*?\]\(.*?\)", "", text)
    text = re.sub(r"@\w+", "", text)
    text = re.sub(r"[^\w\s]", "", text)
    return " ".join(_stemmer.stem(t) for t in re.findall(r"\w+", text))


def numeric_features(raw: str):
    """Length features, computed on the RAW text exactly as in training.

    (The prototype computed these after punctuation was stripped, which made
    the sentence count always 1 and mismatched the training data.)
    """
    chars = len(raw)
    sents = len([s for s in re.split(r"[.!?]+", raw) if s.strip()]) or 1
    return chars, sents


# Explicit and indirect self-harm / suicide phrases. The model is weakest on short text and
# on indirect wording (e.g. 'easier for everyone if I disappeared'), so a transparent
# rule layer acts as a safety net and always wins over the model.
CRISIS_PATTERNS = re.compile(
    r"\b(kill(ing)? myself|end(ing)? (my|it all|my own) life|take my own life|want(ed)? to die|wanna die|"
    r"suicid\w*|don'?t want to (live|be alive|exist|wake up)|do not want to (live|be alive)|"
    r"better off (dead|without me)|no (reason|point) (to|in) (live|living|going on|continuing)|"
    r"(see|find|have|there'?s|there is) (no|any|little) (point|reason) (to|in|for) (live|living|going on|continuing|anything|life)|"
    r"(see|find) the point (in|of) (live|living|going on|continuing)|"
    r"(can'?t|cannot|can not|don'?t want to|do not want to) (go on|carry on|keep going)(?=\s*(anymore|any more|any longer|like this|[.,!?]|$))|"
    r"(can'?t|cannot|can not) do this (anymore|any more|any longer)|"
    r"(feel like|feeling like|felt like|i'?m|i am|am|being|i'?ve become|i have become) (just |only )?(a |such a |nothing but a )?"
    r"burden (to|on|for) (everyone|everybody|every one|anyone|people|them|him|her|my \w+)|"
    r"(everyone|everybody|they|people|my \w+) (would|will) be (better|happier) (off )?without me|"
    r"(nobody|no one|no-one) (would|will) (even )?(miss|care|notice)|"
    # Indirect ideation: wishing to be absent/gone rather than naming death.
    r"(easier|better) for (everyone|everybody|them|him|her|my \w+) if i (just |simply )?"
    r"(disappeared|vanished|was gone|were gone|wasn'?t (here|around|alive)|weren'?t (here|around|alive)|was not (here|around|alive)|"
    r"didn'?t exist|did not exist|was dead|were dead|died|never existed)|"
    r"if i (just |simply )?(disappeared|vanished|was gone|were gone|didn'?t exist|never existed|was dead|were dead)"
    r"(?= (and|forever|for good)|\s*[.,!?]|$)|"
    r"(want to|wanna|wish i could|wish to|going to|gonna) (just )?(disappear|vanish) (forever|for good|from (this|the) world|and never come back)|"
    r"(wasn'?t|weren'?t|was not|were not|won'?t be|will not be|not be|no longer be) (here|around|alive) (anymore|any more|any longer|forever)|"
    r"wish (i was|i were|i could be) (dead|gone)|wish i (wouldn'?t|would not) wake up|"
    r"(hurt|harm|cut) myself|self[- ]?harm|end it all|not worth living)\b", re.I)

MIN_WORDS = 8

# Positive-wording check (VADER sentiment lexicon, Hutto & Gilbert 2014).
# Why it is needed: in the training data, Normal posts are mostly short, impersonal
# tweets, while Depression/Suicidal posts are long first-person Reddit posts about
# "my life", "friends", "happy" etc. The model therefore learned that talking about
# your own life means low mood (the word "life" pushes hard away from Normal), so
# "I am happy with my life" came out as Depression/Suicidal. When the wording is
# clearly positive with no negative words at all, we trust the wording instead.
_vader = SentimentIntensityAnalyzer()
POSITIVE_COMPOUND = 0.5      # VADER compound score needed to count as clearly positive
POSITIVE_MAX_SUICIDAL = 0.5  # never override a strong Suicidal signal from the model
# Low-confidence Normal: when the model picks Normal but is unsure, show the next most
# likely class instead (safety first: a missed concern costs more than a false one).
LOW_CONF_NORMAL = 0.40
# Phrases that turn positive words into distress and that VADER does not score as negative.
_MASKED_DISTRESS = re.compile(
    r"\b(used to|pretend\w*|fake|faking|anymore|any more|no longer|on the outside|inside i|"
    r"falling apart|act(ing)? (happy|fine|okay|ok)|smil\w* but)\b", re.I)
# Negation words. VADER turns a negated negative into a positive ("can't stop worrying"
# scores as positive), so the positive check is skipped whenever the text has a negation.
_NEGATION = re.compile(
    r"\b(not|no|never|nothing|nobody|none|cannot|can'?t|don'?t|doesn'?t|didn'?t|won'?t|isn'?t|"
    r"aren'?t|wasn'?t|weren'?t|couldn'?t|shouldn'?t|wouldn'?t|haven'?t|hasn'?t|hardly|without)\b", re.I)


def word_count(text: str) -> int:
    return len(re.findall(r"\w+", text))


def crisis_phrase(text: str) -> bool:
    return bool(CRISIS_PATTERNS.search(text.replace("\u2019", "'")))


def positive_wording(text: str) -> bool:
    """True when the text is clearly positive: high VADER score, no negative words,
    no negation, and no 'masked distress' phrases such as 'I used to be happy' or 'I pretend'."""
    t = text.replace("\u2019", "'")
    sc = _vader.polarity_scores(t)
    return (sc["compound"] >= POSITIVE_COMPOUND and sc["neg"] == 0
            and not _MASKED_DISTRESS.search(t) and not _NEGATION.search(t))


def predict(text: str) -> dict:
    model, vec, enc = _load()
    # v2 model (retrained on the full dataset): TF-IDF only, no text-length features.
    X = vec.transform([clean_and_stem(text)])
    proba = model.predict_proba(X)[0]
    classes = list(enc.classes_)
    probs = {c: float(p) for c, p in zip(classes, proba)}
    top = max(probs, key=probs.get)
    model_label = top
    confidence = probs[top]
    rule = crisis_phrase(text)
    p_suicidal = probs.get("Suicidal", 0.0)
    positive = (not rule and top != "Normal" and p_suicidal < POSITIVE_MAX_SUICIDAL
                and positive_wording(text))
    uncertain = False
    if rule:  # explicit crisis wording always wins over the model
        top = "Suicidal"
        crisis = True
    elif positive:  # clearly positive wording wins over the model's topic bias
        top = "Normal"
        confidence = _vader.polarity_scores(text)["compound"]
        crisis = False
    else:
        if top == "Normal" and probs[top] < LOW_CONF_NORMAL and not positive_wording(text):
            # Unsure Normal: show the most likely concern instead.
            top = max((c for c in probs if c != "Normal"), key=probs.get)
            confidence = probs[top]
            uncertain = True
        crisis = top == "Suicidal" or p_suicidal >= CRISIS_THRESHOLD
    return {
        "label": top,
        "confidence": confidence,
        "probs": probs,
        "crisis": bool(crisis),
        "rule": bool(rule),
        "positive": bool(positive),
        "uncertain": bool(uncertain),
        "model_label": model_label,
    }
