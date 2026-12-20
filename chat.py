"""Floating chat assistant ("MindTrack Buddy") for students.

Safety design (explain this in the report):
1. Every message is checked by our own model (nlp.predict) and the crisis rule FIRST.
2. Crisis wording never reaches the AI. The student gets the Malaysian helplines straight
   away, and (if they share with counselors) a counselor alert is created, as in check-ins.
3. Otherwise the reply comes from Claude (Anthropic API) when ANTHROPIC_API_KEY is set,
   with a system prompt that keeps it a supportive peer, not a counsellor.
4. Without a key, or if the API fails or declines, a scripted reply chosen by the
   model's label is used, so the chat always works (e.g. during a demo with no internet).
"""
import difflib
import os
import random
import re

import nlp

MODEL = os.environ.get("CHAT_MODEL", "claude-opus-5-5")
MAX_MESSAGE_CHARS = 1000
HISTORY_TURNS = 6          # messages kept in the session (cookie size is limited to ~4 KB)
STORED_CHARS = 400         # each stored message is shortened to this length

SYSTEM_PROMPT = """You are MindTrack Buddy, a friendly peer-support chat assistant inside MindTrack, \
a wellbeing web app for university students in Malaysia.

Who you are:
- A supportive listener, like a kind senior student. You are an AI, not a counsellor, therapist or doctor. \
If asked, say so plainly.
- Never diagnose, never name a mental illness the student "has", and never give medical or medication advice. \
For those questions, suggest the university counselling unit or a doctor.

How to reply:
- Keep replies short and warm: 2 to 4 sentences, under 80 words, plain everyday English. \
The student may also write in Malay; reply in the language they use.
- Listen first. Reflect what they said, then ask one gentle question or offer one small, practical idea \
(breathing, a short walk, sleep, breaking a task into steps, talking to a friend).
- When the student seems to be struggling for a while, gently encourage them to talk to their university \
counsellor. MindTrack also has a Check in page, a Questionnaire (DASS-21) and a Get help page with helplines.
- If the student mentions suicide, self-harm, or being unsafe, tell them to call Befrienders KL 03-7627 2929 \
(24 hours), Talian Kasih 15999, or 999 in an emergency, and to reach out to someone they trust now.
- Do not use markdown, headings or lists. Do not make promises you cannot keep, such as \
"I will tell your counsellor".
- Stay on wellbeing and student life. Politely decline unrelated tasks such as writing assignments.

You can also help students use MindTrack. Its pages (top menu):
- Dashboard: summary of the past week, a 2-week mood calendar (one square per day: green Okay, yellow Worried, \
blue Low, red Need support, grey no check-in), latest questionnaire scores, recent check-ins.
- Check in: write at least 8 words about how you feel, press "Analyse my words"; the result is Okay, Worried, \
Low or Need support and is saved.
- Questionnaire: the DASS-21, 21 statements about the past week rated 0 to 3, then "See my results" for low mood, \
worry and stress scores. Retake about every two weeks.
- History: all past check-ins, filter by feeling, delete any entry.
- Profile (click your name, top right): change name, student ID, password; "Share my results with counselors" \
on or off (off means counselors cannot see them at all); delete account.
- Get help: 24-hour helplines and how to reach the university counselor.
This chat is not saved, except a message that sounds like the student is in danger."""

DISCLAIMER = "MindTrack Buddy is an automated helper, not a counsellor. In an emergency call 999 or Befrienders KL 03-7627 2929."

CRISIS_REPLY = ("I'm really sorry you're feeling this way, and I'm glad you told me. You deserve support right now "
                "from a real person. Please call one of these lines, they are free and open 24 hours. If you are "
                "in immediate danger, call 999 or go to the nearest emergency department.")

GREETINGS = ("hi", "hello", "hey", "hai", "helo", "assalamualaikum", "salam", "good morning", "good evening",
             "good afternoon", "selamat pagi", "selamat petang")

# Scripted replies (the main mode when no API key is set). A reply is chosen in this order:
# small talk (hi / thanks / bye) -> a topic the student mentions (exams, sleep, family...) -> the model's label.
# The same reply is never repeated within the last few bot messages.
SCRIPTED = {
    "greeting": [
        "Hi! I'm MindTrack Buddy. How are you feeling today? You can tell me about anything on your mind.",
        "Hello again! How has your day been so far?",
        "Hey, good to see you. What's on your mind today?",
    ],
    "thanks": [
        "You're welcome. I'm here whenever you want to talk.",
        "Anytime. Take care of yourself, and come back whenever you like.",
        "Glad I could help a little. Is there anything else on your mind?",
    ],
    "bye": [
        "Take care! Remember you can check in any time, and Befrienders KL (03-7627 2929) is open 24 hours if things get hard.",
        "Bye for now. Be kind to yourself today.",
        "See you soon. I hope the rest of your day goes gently.",
    ],
    "short": [  # "ok", "yes", "hmm": keep the conversation going without guessing a mood
        "I'm listening. Would you like to tell me a bit more about how you're feeling?",
        "Okay. What has been on your mind the most today?",
        "Take your time. You can write as much or as little as you like.",
    ],
    "Normal": [
        "Thanks for sharing that. It sounds like things are fairly steady for you right now. What has been the best part of your day so far?",
        "I'm glad to hear from you. Keep doing the small things that help you feel good, like rest, food and time with friends. Anything you'd like to talk through?",
        "That sounds okay. Is there anything coming up this week that you're looking forward to, or a bit nervous about?",
        "Nice. Noticing the good moments matters too. A quick check-in on the Check in page helps you see your pattern over time.",
        "Thanks for telling me. How have you been sleeping and eating lately? Those two make a big difference to how we feel.",
    ],
    "Anxiety": [
        "That sounds stressful, and it makes sense to feel worried. Try breathing in for 4 counts and out for 6, a few times. What feels like the biggest worry right now?",
        "Worry can feel heavy. Breaking a big task into one small next step often helps. What's one small thing you could do in the next hour?",
        "It sounds like your mind is very busy. Writing your worries down on paper can make them feel smaller. Which one is the loudest right now?",
        "Feeling on edge is tiring. A short walk, some water, or five minutes away from your screen can calm your body a little. Would any of those be possible now?",
        "That's a lot to hold. Try the 5-4-3-2-1 trick: name 5 things you see, 4 you hear, 3 you can touch, 2 you smell, 1 you taste. It helps bring you back to the present.",
        "You're not the only one who feels this way, many students do. If the worry keeps coming back, your university counsellor can help you find ways to manage it.",
    ],
    "Depression": [
        "I'm sorry things feel heavy right now. You don't have to carry it alone. Is there someone you trust, a friend, family member or your university counsellor, you could talk to this week?",
        "It sounds like you've been feeling low. Small things like a short walk, a proper meal or some sunlight can help a little. How long have you felt this way?",
        "Thank you for telling me. When everything feels hard, try picking just one small thing to do today, and let that be enough.",
        "That sounds really draining. Have you been able to rest, or does tiredness stay even after sleeping?",
        "I hear you. Feeling low for a while is a good reason to talk to a counsellor, it's what they're there for, and it's free for students. Would you like to know how?",
        "It's okay to not be okay. What's one thing, even a tiny one, that usually makes you feel a little better?",
    ],
    "Suicidal": [
        "It sounds like you're going through a lot. Please consider talking to someone you trust or your university counsellor soon. If things ever feel unsafe, Befrienders KL (03-7627 2929) is open 24 hours.",
        "I'm really glad you're talking about this. You deserve support from a real person. Your university counsellor or Befrienders KL (03-7627 2929, 24 hours) can help.",
    ],
}

# Topics the student mentions. For each: replies when the mood looks okay, and when it looks worried/low.
TOPICS = [
    ("exams", r"exams?|finals?|midterms?|tests?|quiz|study|studying|revision|revise|grades?|gpa|cgpa|results?|fail(ed|ing)?|peperiksaan",
     ["Good luck with your studies! Short sessions with breaks (like 25 minutes on, 5 off) often work better than long cramming. What subject is next?",
      "Sounds like a busy study time. Remember to sleep properly before exams, it helps memory more than late-night revision."],
     ["Exam stress is really common. Try planning just today: one topic, short sessions, real breaks. What's the subject worrying you most?",
      "A bad result or a hard exam doesn't define you. If you're worried about failing, your lecturer or academic advisor can talk through options. What happened?",
      "When there's too much to study, make a short list of the 3 most important topics and start with the easiest one to build momentum. Want to try that?"]),
    ("deadlines", r"assignments?|deadlines?|projects?|reports?|fyp|thesis|presentation|workload|too much work|kerja",
     ["Sounds like you've got things to do. Breaking the work into small steps with mini deadlines can make it feel lighter.",
      "Good that you're on top of things. Which task is coming up next?"],
     ["Deadlines piling up can feel overwhelming. Write every task down, then pick the one that's due first and do just 20 minutes of it. Would that help?",
      "That's a heavy workload. It's okay to ask your lecturer for help or an extension if you're struggling, many students do. What's due first?"]),
    ("sleep", r"sleep|slept|insomnia|awake|tired|exhausted|can'?t rest|nightmares?|tidur",
     ["Sleep matters a lot for mood. Keeping a regular bedtime and putting the phone away 30 minutes before bed helps.",
      "Glad you're paying attention to rest. How many hours do you usually get?"],
     ["Not sleeping well makes everything feel harder. Try a regular bedtime, no screens for 30 minutes before, and writing down worries before bed so they're out of your head.",
      "Being exhausted is tough. If your mind races at night, slow breathing (in for 4, out for 6) in bed can help. Has it been like this for long?"]),
    ("family", r"family|parents?|mum|mom|dad|father|mother|siblings?|brother|sister|home ?sick|keluarga|mak|ayah",
     ["Family can mean a lot. How are things with them lately?",
      "It's nice to stay connected with family, especially when university is busy."],
     ["Family pressure can be really hard, especially when you care what they think. Would it help to talk about what's going on?",
      "Missing home or feeling pressure from family is common for students. Is there someone at uni you can lean on, a friend or counsellor?"]),
    ("lonely", r"lonely|alone|no friends|isolated|left out|nobody (talks|likes)|friends?|kawan|sunyi",
     ["Friends make a big difference. Who have you spent time with lately?",
      "That's nice. Keeping in touch with people you like is great for your wellbeing."],
     ["Feeling lonely is painful, and more common at university than people show. Joining a club, a study group or a sports session can be an easy way to meet people. Is there something you enjoy?",
      "I'm sorry you feel alone. Even a small step, like messaging one old friend today, can help. Is there someone you could reach out to?"]),
    ("money", r"money|broke|fees?|ptptn|loan|rent|afford|financial|duit|wang",
     ["Managing money as a student is a real skill. Keeping a simple weekly budget can help.",
      "Good to keep an eye on money. Is there anything you're planning for?"],
     ["Money worries are really stressful. Your university's student affairs or financial aid office may have emergency funds or payment plans, it's worth asking. What's worrying you most?",
      "That sounds like a lot of pressure. Writing down what's coming in and going out can make it clearer, and the student affairs office can often help. Have you talked to them?"]),
    ("relationship", r"boyfriend|girlfriend|partner|break ?up|broke up|dumped|crush|relationship|ex\b",
     ["Relationships can bring a lot of joy. How are things going?",
      "Sounds like there's someone on your mind. Want to tell me more?"],
     ["Breakups and relationship problems really hurt. Give yourself time, and lean on friends you trust. How are you holding up?",
      "I'm sorry, that sounds painful. It's okay to feel sad about it. Is there someone you can talk to in person today?"]),
]
_TOPIC_RE = [(k, re.compile(r"\b(" + pat + r")\b", re.I), ok, hard) for k, pat, ok, hard in TOPICS]
_THANKS = re.compile(r"\b(thanks?|thank you|thx|ty|terima kasih|tq)\b", re.I)
_BYE = re.compile(r"^(ok(ay)? )?(bye|goodbye|see you|see ya|good ?night|gtg|got to go|i'?ll go now)\b", re.I)
_SHORT = re.compile(r"^(ok(ay)?|k|yes|yeah|yep|ya|no|nope|nah|hmm+|idk|i don'?t know|maybe|sure|fine|alright|same|lol)[.!?]*$", re.I)


# ── app help: "how do I...?" questions about MindTrack itself ───────────────
# Answered with a fixed how-to and a button to the page, in both AI and scripted mode,
# so the steps and links are always correct. Checked after the crisis rule.
APP_HELP = [
    ("profile", r"profile|password|(delete|remove|close) (my )?account|change (my )?(name|student id)|log ?out|sign ?out",
     "Open your Profile (click your name at the top right). There you can change your name and student ID, "
     "change your password, choose whether counselors can see your results, or delete your account.",
     ("Open my profile", "/profile")),
    ("share", r"shar(e|ing)|privacy|private|who can see|(counsel+or|counsel+ors) (see|view|access|read)|see my (results|entries|check ?ins)",
     "You decide who sees your results. On your Profile, tick or untick 'Share my results with counselors'. "
     "When it is off, counselors cannot see your name or check-ins at all. This chat is not saved, except "
     "a message that sounds like you are in danger, so someone can help.",
     ("Change sharing setting", "/profile")),
    ("checkin", r"check ?-?ins?\b|checkin|write (a |an |my )?(entry|journal|diary)|\banaly[sz]e|\bjournal",
     "To write a check-in: open Check in, write a few sentences (at least 8 words) about how you feel today, "
     "then press 'Analyse my words'. You will see how your words read (Okay, Worried, Low or Need support), "
     "and it is saved to your dashboard.",
     ("Write a check-in", "/analyse")),
    ("questionnaire", r"questionn?aire|\bdass\b|survey|\bquiz|\btests?\b|21 questions",
     "The Questionnaire is the DASS-21: 21 short statements about the past week. Pick how much each one applied "
     "to you (0 to 3), then press 'See my results'. You get scores for low mood, worry and stress. "
     "It takes about 5 minutes; retaking it every two weeks shows how you are changing.",
     ("Take the questionnaire", "/assessment")),
    ("dashboard", r"dashboard|calendar|colou?rs?|squares?|mood (chart|graph|summary|mix)|overall mix|home ?page",
     "Your Dashboard shows how you have been. The 2-week calendar has one square per day, coloured by the "
     "strongest feeling you wrote that day: green Okay, yellow Worried, blue Low, red Need support, grey no check-in. "
     "Below it are your latest questionnaire scores and recent check-ins.",
     ("Go to my dashboard", "/dashboard")),
    ("history", r"history|past (entries|check ?ins?)|old (entries|check ?ins?)|previous (entries|check ?ins?)|delete (an |my |a )?(entry|entries|check ?ins?)",
     "History lists every check-in you have written, newest first. You can filter by feeling and press Delete "
     "to remove any entry you don't want to keep.",
     ("Open my history", "/history")),
    ("resources", r"helplines?|hotlines?|resources|get help|phone numbers?|emergency numbers?|befrienders|talian kasih|talk to (a |someone|somebody|a real)",
     "The Get help page lists free 24-hour helplines (Befrienders KL 03-7627 2929, Talian Kasih 15999, "
     "999 for emergencies), how to reach your university counselor, and small things that help.",
     ("Open Get help", "/resources")),
    ("about", r"what (is|does) (this|mindtrack|the app|this app|this website|this site)|how does (this|mindtrack|the app|it) work|"
              r"about (this|the) app|what can (you|i) do|who are you|what are you|how to use|how do i use",
     "MindTrack helps you keep an eye on your wellbeing. Write a short Check in about your day, take the "
     "Questionnaire now and then, and your Dashboard shows how you have been. Get help has helplines, and I'm "
     "here to chat. I'm an automated helper, not a counsellor.",
     ("Go to my dashboard", "/dashboard")),
]
_HELP_RE = [(key, re.compile(pat, re.I), answer, link) for key, pat, answer, link in APP_HELP]
# Words we fix when slightly misspelled ("chek in", "questionaire", "dashbord").
_HELP_VOCAB = ["check", "checkin", "questionnaire", "survey", "dashboard", "calendar", "colour", "colours",
               "history", "entries", "delete", "share", "sharing", "counselor", "counsellor", "profile",
               "password", "account", "helpline", "helplines", "hotline", "resources", "journal", "analyse",
               "privacy", "previous", "mindtrack", "emergency", "befrienders"]
# A help question usually asks something; very short messages ("chek in") count too.
_ASKING = re.compile(r"\?|\b(how|where|what|which|who|can|could|do i|does|should i|is there|are there|help|explain|mean|means|meaning|use|"
                     r"find|show|guide|teach|tell me|want to know|wanna know|cara|macam mana|bagaimana|mana|apa)\b", re.I)


def _fix_typos(text: str) -> str:
    out = []
    for w in re.findall(r"[a-z0-9'-]+", text.lower()):
        if len(w) >= 4 and w not in _HELP_VOCAB:
            m = difflib.get_close_matches(w, _HELP_VOCAB, n=1, cutoff=0.8)
            w = m[0] if m else w
        out.append(w)
    return " ".join(out)


def app_help(text: str):
    """Return {'topic', 'reply', 'link': {'label','url'}} for questions about using MindTrack, else None."""
    if not (_ASKING.search(text) or nlp.word_count(text) <= 4):
        return None
    fixed = _fix_typos(text)
    for key, rx, answer, (label, url) in _HELP_RE:
        if rx.search(fixed):
            return {"topic": key, "reply": answer, "link": {"label": label, "url": url}}
    return None


# ── feeling words ───────────────────────────────────────────────────────────
# The text model reads short messages as Normal (its Normal training posts are short tweets) and has no
# "stress" class, so "im feeling stress" looked okay. When a student names a feeling, we trust their words:
# the feeling overrides a Normal label and gets a feeling-specific reply. Typos are tolerated ("stres").
FEELINGS = [
    ("stress", "Anxiety", r"stress|stressed|stressful|stressing|pressure|pressured|tekanan",
     ["I'm sorry you've been feeling stressed. That can wear you down. Try a slow breath: in for 4, hold for 2, out for 6, a few times. What's been causing most of the stress lately?",
      "Stress builds up when there's a lot on your plate. Writing down everything on your mind, then picking just one small thing to do first, can make it feel lighter. What's weighing on you the most?",
      "That sounds tough. Even a 10-minute break away from your screen, a short walk or a drink of water can take the edge off. Is the stress from studies, or something else?"]),
    ("anxious", "Anxiety", r"anxious|anxiety|worried|worry|worrying|nervous|panic|panicking|panicky|uneasy|on edge|restless|scared|afraid|fear|risau|takut",
     ["Feeling anxious is really uncomfortable, and you're not alone in it. Try the 5-4-3-2-1 trick: name 5 things you see, 4 you hear, 3 you can touch. What's making you feel this way?",
      "I hear you. When worry takes over, slow breathing helps your body calm down: in for 4, out for 6. Is it one thing you're worried about, or lots of things at once?",
      "That sounds unsettling. Sometimes saying the worry out loud, or writing it down, makes it smaller. Do you want to tell me what's on your mind?"]),
    ("overwhelmed", "Anxiety", r"overwhelm|overwhelmed|overwhelming|too much|swamped|drowning|can'?t cope|cannot cope",
     ["Feeling overwhelmed is a sign you're carrying a lot. Let's make it smaller: what's the one thing that has to be done first?",
      "That's a lot to hold at once. It's okay to pause, breathe, and take things one at a time. What feels the heaviest right now?",
      "When everything piles up, a short list helps: write it all down, then circle just the top one or two. Would you like to try that?"]),
    ("sad", "Depression", r"sad|unhappy|upset|depressed|depressing|miserable|hopeless|empty|numb|crying|cried|heartbroken|hurt|sedih|(feel|feeling|felt|i'?m|im|i am|so|really|been|bit|kinda) down",
     ["I'm sorry you're feeling this way. It's okay to feel sad, and you don't have to go through it alone. Has something happened, or has it been building up for a while?",
      "That sounds really hard. Being gentle with yourself helps: some rest, a proper meal, or talking to someone you trust. What's been on your mind?",
      "Thank you for telling me. If you've been feeling low for more than a couple of weeks, talking to your university counsellor can really help. What do you think brought this feeling on?"]),
    ("tired", "Depression", r"tired|exhausted|exhausting|drained|fatigued|no energy|worn out|penat|letih",
     ["Being tired all the time makes everything harder. Are you getting enough sleep, or is it more of a tired-in-your-mind feeling?",
      "That sounds draining. Even short breaks, some water and a bit of daylight can help a little. Have you had any time to rest lately?",
      "I'm sorry you're feeling worn out. It's okay to slow down. What's been taking most of your energy?"]),
    ("burnout", "Depression", r"burn ?out|burnt ?out|burned ?out|burning out",
     ["Burnout is real, and it's a sign you've been pushing hard for a long time. Rest isn't lazy, it's how you recover. What's one thing you could take off your plate this week?",
      "That sounds exhausting. When you're burnt out, small breaks and saying no to extra things really matter. Have you been able to take any time off for yourself?"]),
    ("lonely", "Depression", r"lonely|alone|isolated|left out|no one to talk|sunyi",
     ["Feeling lonely really hurts, and it's more common at university than people show. Is there one person you could message today, even just to say hi?",
      "I'm glad you're talking to me. Clubs, study groups or sports sessions can be an easy way to meet people. Is there something you enjoy doing?",
      "That sounds hard. You matter, even when it doesn't feel like anyone notices. Would you like to tell me more about what's been going on?"]),
    ("angry", "Anxiety", r"angry|mad|furious|annoyed|irritated|frustrated|frustrating|pissed|marah|geram",
     ["It sounds like you're really frustrated, and that's okay to feel. Taking a few deep breaths or a short walk before reacting can help. What happened?",
      "Anger often shows something matters to you. Writing down what's bothering you can help you sort it out. Do you want to tell me about it?"]),
]
_FEEL_RE = [(k, lab, re.compile(r"\b(" + pat + r")\b", re.I), replies) for k, lab, pat, replies in FEELINGS]
_FEEL_VOCAB = ["stress", "stressed", "stressful", "anxious", "anxiety", "worried", "nervous", "overwhelmed",
               "depressed", "unhappy", "exhausted", "lonely", "frustrated", "burnout", "isolated", "hopeless",
               "miserable", "drained", "panic", "upset", "tired", "angry"]
# "not stressed", "no longer anxious", "don't feel sad": a negation just before the feeling word cancels it.
_NEG_BEFORE = re.compile(r"\b(not|never|no longer|isn'?t|aren'?t|wasn'?t|don'?t|didn'?t|doesn'?t|no|less|without|hardly)"
                         r"( \w+){0,2}\s*$", re.I)

# "I was worried but now I'm fine": the feeling has passed.
_RESOLVED_AFTER = re.compile(r"\b(but|now)\b.*\b(fine|better|okay|ok|good|great|alright|calm|relieved)\b", re.I)


def _fix_feeling_typos(text: str) -> str:
    out = []
    for w in re.findall(r"[a-z0-9']+", text.lower()):
        if len(w) >= 4 and w not in _FEEL_VOCAB:
            m = difflib.get_close_matches(w, _FEEL_VOCAB, n=1, cutoff=0.8)
            w = m[0] if m else w
        out.append(w)
    return " ".join(out)


def named_feeling(text: str):
    """Return (key, label, replies) for the first negative feeling the student names, ignoring negated ones."""
    fixed = _fix_feeling_typos(text)
    for key, label, rx, replies in _FEEL_RE:
        for m in rx.finditer(fixed):
            if _NEG_BEFORE.search(fixed[:m.start()]) or _RESOLVED_AFTER.search(fixed[m.end():]):
                continue
            return key, label, replies
    return None


def ai_enabled() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def check_message(text: str) -> dict:
    """Run our own safety checks before anything else. Short messages ("hi") are too short
    for the model, so for them only the crisis rule counts (as on the Check in page)."""
    res = nlp.predict(text)
    long_enough = nlp.word_count(text) >= nlp.MIN_WORDS
    crisis = res["rule"] or (long_enough and res["crisis"])
    label = res["label"] if long_enough or res["rule"] else "Normal"
    feeling = named_feeling(text)
    if feeling and label == "Normal":  # the student named a feeling: trust their words over the model
        label = feeling[1]
    return {"crisis": bool(crisis), "label": label, "feeling": feeling[0] if feeling else None, "res": res}


def _pick(options: list, history: list) -> str:
    """Random choice that avoids anything the bot said in its last 4 messages."""
    recent = {m["content"] for m in history[-8:] if m.get("role") == "assistant"}
    fresh = [o for o in options if o[:STORED_CHARS] not in recent]
    if not fresh:  # all used recently: at least never repeat the very last reply
        last = next((m["content"] for m in reversed(history) if m.get("role") == "assistant"), None)
        fresh = [o for o in options if o[:STORED_CHARS] != last] or options
    return random.choice(fresh)


def scripted_reply(text: str, label: str, history: list | None = None) -> str:
    history = history or []
    t = text.lower().strip(" !.?")
    if nlp.word_count(text) <= 3 and any(t.startswith(g) for g in GREETINGS):
        return _pick(SCRIPTED["greeting"], history)
    if _THANKS.search(text) and nlp.word_count(text) <= 6:
        return _pick(SCRIPTED["thanks"], history)
    if _BYE.search(t):
        return _pick(SCRIPTED["bye"], history)
    if _SHORT.match(t):
        return _pick(SCRIPTED["short"], history)
    feeling = named_feeling(text)
    if feeling and label == "Normal":
        label = feeling[1]  # never answer "sounds okay" to a named negative feeling
    for _key, rx, ok, hard in _TOPIC_RE:
        if rx.search(text):  # "stressed about exams" -> supportive exam reply
            return _pick(ok if label == "Normal" else hard, history)
    if feeling:
        return _pick(feeling[2], history)
    return _pick(SCRIPTED.get(label, SCRIPTED["Normal"]), history)


_client = None


def _get_client():
    global _client
    if _client is None:
        import anthropic  # imported lazily so the app still runs if the package is missing
        _client = anthropic.Anthropic(timeout=30.0, max_retries=1)
    return _client


def ai_reply(history: list, text: str, label: str) -> str | None:
    """Ask Claude for a reply. Returns None if the API is not set up, fails or declines,
    so the caller can fall back to a scripted reply."""
    if not ai_enabled():
        return None
    try:
        import anthropic
    except ImportError:
        return None
    mood = {"Normal": "okay", "Anxiety": "worried", "Depression": "low", "Suicidal": "in need of support"}.get(label, "okay")
    # Crisis turns are never sent to the AI (they were answered with helplines only).
    messages = [{"role": m["role"], "content": m["content"]} for m in history if not m.get("crisis")]
    messages.append({"role": "user", "content": text})
    try:
        response = _get_client().beta.messages.create(
            model=MODEL,
            max_tokens=2000,
            system=[{"type": "text", "text": SYSTEM_PROMPT},
                    {"type": "text", "text": f"MindTrack's text model reads the student's latest message as: {mood}. "
                                             "Use this only as a hint; never mention the model or a label."}],
            messages=messages,
            output_config={"effort": "low"},          # short chat replies do not need deep thinking
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",                       # if the model declines, the API retries on a fallback model
        )
    except anthropic.APIError:
        return None
    if response.stop_reason == "refusal":
        return None
    reply = " ".join(b.text for b in response.content if b.type == "text").strip()
    return reply or None


def trim_history(history: list) -> list:
    return [dict(m, content=m["content"][:STORED_CHARS]) for m in history][-HISTORY_TURNS:]
