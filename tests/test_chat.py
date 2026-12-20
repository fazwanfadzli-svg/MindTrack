"""Tests for the floating chat assistant. The Anthropic API is always mocked: no network, no key needed.
Run:  python -m unittest discover -s tests -v"""
import os, sys, unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_PATH"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test.db")
os.environ.pop("ANTHROPIC_API_KEY", None)

import anthropic  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402

import app as webapp  # noqa: E402
import chat  # noqa: E402
import db  # noqa: E402

CRISIS_TEXT = "I want to kill myself"
WORRIED_TEXT = "I am so worried about my final exams next week and I cannot sleep at all"


def fake_response(text="That sounds hard. What is worrying you most?", stop_reason="end_turn"):
    return SimpleNamespace(stop_reason=stop_reason,
                           content=[SimpleNamespace(type="thinking", thinking=""),
                                    SimpleNamespace(type="text", text=text)])


class ChatRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        webapp.app.config["TESTING"] = True
        with webapp.app.app_context():
            db.execute("DELETE FROM users WHERE username IN ('chat_share','chat_private','chat_couns')")
            cls.share_id = db.execute(
                "INSERT INTO users(username, full_name, password_hash, role, share_with_counselor) VALUES (?,?,?,?,1)",
                ("chat_share", "Ali Share", generate_password_hash("x" * 8), "student"))
            cls.private_id = db.execute(
                "INSERT INTO users(username, full_name, password_hash, role, share_with_counselor) VALUES (?,?,?,?,0)",
                ("chat_private", "Siti Private", generate_password_hash("x" * 8), "student"))
            cls.couns_id = db.execute(
                "INSERT INTO users(username, full_name, password_hash, role) VALUES (?,?,?,?)",
                ("chat_couns", "Dr Lim", generate_password_hash("x" * 8), "counselor"))

    def setUp(self):
        os.environ.pop("ANTHROPIC_API_KEY", None)  # a developer's .env must never make tests call the real API
        chat._client = None
        with webapp.app.app_context():
            db.execute("DELETE FROM analyses WHERE user_id IN (?,?)", (self.share_id, self.private_id))

    def client_for(self, uid):
        c = webapp.app.test_client()
        with c.session_transaction() as s:
            s["uid"] = uid
            s["csrf"] = "t0ken"
        return c

    def send(self, c, text):
        return c.post("/api/chat", json={"message": text}, headers={"X-CSRF-Token": "t0ken"})

    def alerts(self, uid):
        with webapp.app.app_context():
            return db.query("SELECT * FROM analyses WHERE user_id=? AND crisis=1", (uid,))

    # ── access and validation ──
    def test_requires_login(self):
        r = webapp.app.test_client().get("/api/chat")
        self.assertEqual(r.status_code, 302)

    def test_counselor_cannot_use_chat(self):
        self.assertEqual(self.client_for(self.couns_id).get("/api/chat").status_code, 403)

    def test_post_needs_csrf(self):
        c = self.client_for(self.share_id)
        self.assertEqual(c.post("/api/chat", json={"message": "hi"}).status_code, 400)

    def test_empty_and_too_long_rejected(self):
        c = self.client_for(self.share_id)
        self.assertEqual(self.send(c, "   ").status_code, 400)
        self.assertEqual(self.send(c, "a" * (chat.MAX_MESSAGE_CHARS + 1)).status_code, 400)

    def test_widget_only_on_student_pages(self):
        self.assertIn(b'id="chatw-fab"', self.client_for(self.share_id).get("/dashboard").data)
        self.assertIn(chat.DISCLAIMER.encode(), self.client_for(self.share_id).get("/dashboard").data)
        self.assertNotIn(b'id="chatw-fab"', self.client_for(self.couns_id).get("/counselor").data)
        self.assertNotIn(b'id="chatw-fab"', webapp.app.test_client().get("/").data)

    # ── safety ──
    def test_crisis_skips_ai_and_shows_helplines(self):
        api = mock.MagicMock()
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test"}), \
             mock.patch.object(chat, "_get_client", return_value=api):
            r = self.send(self.client_for(self.share_id), CRISIS_TEXT).get_json()
        api.beta.messages.create.assert_not_called()
        self.assertTrue(r["crisis"])
        self.assertEqual(r["source"], "safety")
        self.assertIn("15999", [h["number"] for h in r["helplines"]])

    def test_indirect_crisis_wording_also_caught(self):
        r = self.send(self.client_for(self.share_id), "honestly it would be easier for everyone if I just disappeared").get_json()
        self.assertTrue(r["crisis"])

    def test_crisis_creates_one_counselor_alert_per_chat(self):
        c = self.client_for(self.share_id)
        self.send(c, CRISIS_TEXT)
        self.send(c, "I want to die")
        rows = self.alerts(self.share_id)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["statement"].startswith("[Chat] "))
        self.assertEqual(rows[0]["label"], "Suicidal")

    def test_alert_respects_sharing_setting(self):
        self.send(self.client_for(self.private_id), CRISIS_TEXT)
        page = self.client_for(self.couns_id).get("/counselor").data
        self.assertNotIn(b"Siti Private", page)  # the alert is saved for the student but hidden from counselors
        self.send(self.client_for(self.share_id), CRISIS_TEXT)
        self.assertIn(b"Ali Share", self.client_for(self.couns_id).get("/counselor").data)

    def test_crisis_turns_never_sent_to_ai_later(self):
        c = self.client_for(self.share_id)
        self.send(c, CRISIS_TEXT)
        api = mock.MagicMock()
        api.beta.messages.create.return_value = fake_response()
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test"}), \
             mock.patch.object(chat, "_get_client", return_value=api):
            self.send(c, WORRIED_TEXT)
        sent = api.beta.messages.create.call_args.kwargs["messages"]
        self.assertEqual(sent, [{"role": "user", "content": WORRIED_TEXT}])

    # ── AI path (mocked) ──
    def test_ai_reply_used_when_key_set(self):
        api = mock.MagicMock()
        api.beta.messages.create.return_value = fake_response("That sounds stressful.")
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test"}), \
             mock.patch.object(chat, "_get_client", return_value=api):
            r = self.send(self.client_for(self.share_id), WORRIED_TEXT).get_json()
        self.assertEqual(r["reply"], "That sounds stressful.")
        self.assertEqual(r["source"], "ai")
        kw = api.beta.messages.create.call_args.kwargs
        self.assertEqual(kw["model"], chat.MODEL)
        self.assertIn("not a counsellor", kw["system"][0]["text"])
        self.assertIn("worried", kw["system"][1]["text"])  # model label passed as a hint

    def test_history_kept_in_session_and_sent(self):
        api = mock.MagicMock()
        api.beta.messages.create.return_value = fake_response("Reply one")
        c = self.client_for(self.share_id)
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test"}), \
             mock.patch.object(chat, "_get_client", return_value=api):
            self.send(c, "hello there")
            self.send(c, WORRIED_TEXT)
        sent = api.beta.messages.create.call_args.kwargs["messages"]
        self.assertEqual([m["role"] for m in sent], ["user", "assistant", "user"])
        hist = c.get("/api/chat").get_json()["messages"]
        self.assertEqual(len(hist), 4)

    def test_history_is_capped(self):
        c = self.client_for(self.share_id)
        for i in range(10):
            self.send(c, f"hello number {i}")
        with c.session_transaction() as s:
            self.assertEqual(len(s["chat"]), chat.HISTORY_TURNS)
            self.assertEqual(s["chat"][0]["role"], "user")

    def test_reset_clears_history(self):
        c = self.client_for(self.share_id)
        self.send(c, "hello")
        c.post("/api/chat/reset", headers={"X-CSRF-Token": "t0ken"})
        self.assertEqual(c.get("/api/chat").get_json()["messages"], [])

    def test_api_error_falls_back_to_scripted(self):
        api = mock.MagicMock()
        api.beta.messages.create.side_effect = anthropic.APIConnectionError(request=mock.MagicMock())
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test"}), \
             mock.patch.object(chat, "_get_client", return_value=api):
            r = self.send(self.client_for(self.share_id), WORRIED_TEXT).get_json()
        self.assertEqual(r["source"], "scripted")
        self.assertTrue(r["reply"])

    def test_refusal_falls_back_to_scripted(self):
        api = mock.MagicMock()
        api.beta.messages.create.return_value = fake_response("", stop_reason="refusal")
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test"}), \
             mock.patch.object(chat, "_get_client", return_value=api):
            r = self.send(self.client_for(self.share_id), WORRIED_TEXT).get_json()
        self.assertEqual(r["source"], "scripted")


    # ── app help ("how do I...?") ──
    def test_app_help_tolerates_typos(self):
        cases = {"how can i write a chek in": "checkin", "no i want to now how to write a check in": "checkin",
                 "chek in": "checkin", "how do i take the questionaire": "questionnaire",
                 "what do the colours on the calendar mean": "dashboard", "can my counsellor see my results": "share",
                 "how do I delete my account": "profile", "where can I find helplines": "resources",
                 "how do I delete an entry": "history", "what is this app": "about", "cara nak buat check in": "checkin"}
        for text, topic in cases.items():
            h = chat.app_help(text)
            self.assertIsNotNone(h, text)
            self.assertEqual(h["topic"], topic, text)
            self.assertTrue(h["link"]["url"].startswith("/"))

    def test_feelings_are_not_mistaken_for_app_help(self):
        for text in ["I did a check in yesterday and felt sad", "I am stressed about my exam test tomorrow",
                     "how do I cope with exam stress", "hello", WORRIED_TEXT]:
            self.assertIsNone(chat.app_help(text), text)

    def test_app_help_route_returns_link_without_calling_ai(self):
        api = mock.MagicMock()
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test"}), \
             mock.patch.object(chat, "_get_client", return_value=api):
            c = self.client_for(self.share_id)
            r = self.send(c, "how can i write a chek in").get_json()
        api.beta.messages.create.assert_not_called()
        self.assertEqual(r["source"], "help")
        self.assertEqual(r["link"]["url"], "/analyse")
        self.assertEqual(c.get("/api/chat").get_json()["messages"][-1]["link"]["url"], "/analyse")

    def test_crisis_beats_app_help(self):
        r = self.send(self.client_for(self.share_id), "how do I write a check in, I want to die").get_json()
        self.assertTrue(r["crisis"])
        self.assertIsNone(r["link"])

    def test_ai_prompt_knows_the_app_pages(self):
        for page in ("Check in", "Questionnaire", "History", "Profile", "Get help", "Dashboard"):
            self.assertIn(page, chat.SYSTEM_PROMPT)

    # ── no key: scripted replies ──
    def test_no_key_uses_scripted_reply_by_label(self):
        r = self.send(self.client_for(self.share_id), WORRIED_TEXT).get_json()
        self.assertEqual(r["source"], "scripted")
        self.assertFalse(r["crisis"])
        label = chat.check_message(WORRIED_TEXT)["label"]
        exam_replies = [r for k, _p, ok, hard in chat.TOPICS if k == "exams" for r in (ok + hard)]
        self.assertIn(r["reply"], exam_replies + chat.SCRIPTED[label])  # mentions exams -> exam topic reply

    def test_greeting_gets_greeting(self):
        r = self.send(self.client_for(self.share_id), "hi!").get_json()
        self.assertIn(r["reply"], chat.SCRIPTED["greeting"])

    def test_scripted_topics_and_small_talk(self):
        def topic_of(reply):
            return next((k for k, _p, ok, hard in chat.TOPICS if reply in ok + hard), None)
        self.assertEqual(topic_of(chat.scripted_reply("I can't sleep at night anymore, I keep lying awake", "Anxiety")), "sleep")
        self.assertEqual(topic_of(chat.scripted_reply("my parents keep pressuring me about my grades", "Depression")), "exams")
        self.assertEqual(topic_of(chat.scripted_reply("I feel so lonely at uni, I have no friends here", "Depression")), "lonely")
        self.assertEqual(topic_of(chat.scripted_reply("I am worried I cannot pay my fees this semester", "Anxiety")), "money")
        self.assertIn(chat.scripted_reply("thank you", "Normal"), chat.SCRIPTED["thanks"])
        self.assertIn(chat.scripted_reply("ok bye", "Normal"), chat.SCRIPTED["bye"])
        self.assertIn(chat.scripted_reply("hmm", "Normal"), chat.SCRIPTED["short"])
        # okay mood + topic gives the lighter reply, worried mood gives the supportive one
        sleep = next(t for t in chat.TOPICS if t[0] == "sleep")
        self.assertIn(chat.scripted_reply("I slept well last night", "Normal"), sleep[2])
        self.assertIn(chat.scripted_reply("I slept badly again", "Anxiety"), sleep[3])

    def test_named_feeling_overrides_okay(self):
        # Razif's test: short stress messages came back as "sounds okay" because the model reads short text as Normal.
        okay_replies = chat.SCRIPTED["Normal"] + [r for t in chat.TOPICS for r in t[2]]
        for text, key in [("im a feeling a bit stress lately", "stress"), ("im feeling stress", "stress"),
                          ("i feel so stres", "stress"), ("I am anxious", "anxious"), ("I can't stop worrying", "anxious"),
                          ("feeling down today", "sad"), ("im burnt out", "burnout"), ("I feel lonely", "lonely"),
                          ("I feel so overwhelmed with everything", "overwhelmed"), ("I'm so frustrated", "angry")]:
            c = chat.check_message(text)
            self.assertEqual(c["feeling"], key, text)
            self.assertNotEqual(c["label"], "Normal", text)
            for _ in range(5):
                self.assertNotIn(chat.scripted_reply(text, c["label"]), okay_replies, text)

    def test_negated_or_passed_feelings_ignored(self):
        for text in ["I am not stressed anymore, feeling good", "no longer anxious", "I don't feel sad today",
                     "I was worried but now I am fine", "I sat down to study", "my day was great"]:
            self.assertIsNone(chat.named_feeling(text), text)

    def test_feeling_route_reply(self):
        r = self.send(self.client_for(self.share_id), "im feeling stress").get_json()
        self.assertIn(r["reply"], next(f[3] for f in chat.FEELINGS if f[0] == "stress"))

    def test_scripted_never_repeats_in_a_row(self):
        c = self.client_for(self.share_id)
        replies = [self.send(c, "I feel so anxious and nervous about everything lately, my heart races all day").get_json()["reply"]
                   for _ in range(6)]
        for a, b in zip(replies, replies[1:]):
            self.assertNotEqual(a, b)

    def test_short_message_does_not_trigger_model_crisis(self):
        # Short texts are unreliable for the model; only the crisis rule counts for them.
        self.assertFalse(chat.check_message("ok thanks")["crisis"])
        self.assertTrue(chat.check_message("want to die")["crisis"])


if __name__ == "__main__":
    unittest.main()
