"""Automated tests for the core logic. Run:  python -m unittest discover -s tests -v"""
import os, sys, unittest
from datetime import datetime, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_PATH"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test.db")

import dass, nlp, summary  # noqa: E402


def answers(default=0, **over):
    a = {i: default for i in range(1, 22)}
    a.update({int(k[1:]): v for k, v in over.items()})
    return a


class DassTests(unittest.TestCase):
    def test_all_zero_is_normal(self):
        r = dass.score(answers(0))
        self.assertTrue(all(r[s]["label"] == "Normal" for s in dass.SUBSCALES))
        self.assertFalse(r["flag"])

    def test_all_three_is_extremely_severe(self):
        r = dass.score(answers(3))
        self.assertTrue(all(r[s]["score"] == 42 and r[s]["label"] == "Extremely severe" for s in dass.SUBSCALES))
        self.assertTrue(r["flag"])

    def test_score_is_doubled(self):
        a = answers(0)
        for i in dass.SUBSCALES["depression"][:5]:
            a[i] = 1  # raw 5 -> 10 -> Mild
        self.assertEqual(dass.score(a)["depression"]["score"], 10)
        self.assertEqual(dass.score(a)["depression"]["label"], "Mild")

    def test_band_boundaries(self):
        self.assertEqual(dass.severity("depression", 9), 0)
        self.assertEqual(dass.severity("depression", 10), 1)
        self.assertEqual(dass.severity("anxiety", 8), 1)
        self.assertEqual(dass.severity("anxiety", 15), 3)
        self.assertEqual(dass.severity("stress", 34), 4)

    def test_item_21_flags(self):
        self.assertTrue(dass.score(answers(0, q21=2))["flag"])
        self.assertFalse(dass.score(answers(0, q21=1))["flag"])

    def test_every_item_belongs_to_one_scale(self):
        self.assertEqual(sorted(sum(dass.SUBSCALES.values(), [])), list(range(1, 22)))


class CrisisRuleTests(unittest.TestCase):
    def test_flags_explicit_phrases(self):
        for t in ["I want to die", "I want to kill myself", "I can't go on like this",
                  "I don't see the point in going on anymore", "everyone would be better off without me",
                  "I don’t want to live anymore"]:
            self.assertTrue(nlp.crisis_phrase(t), t)

    def test_ignores_ordinary_sentences(self):
        for t in ["I feel calm today", "I can't go on holiday this year because of exams",
                  "I don't see the point of this assignment"]:
            self.assertFalse(nlp.crisis_phrase(t), t)

    def test_flags_indirect_ideation(self):
        for t in ["I've been feeling like a burden to my parents who work so hard to pay my fees while I keep "
                  "failing, and lately I keep thinking that it would be easier for everyone if I just disappeared "
                  "and wasn't around to disappoint them anymore.",
                  "I feel like a burden to my family", "I'm such a burden on everyone",
                  "it would be easier for my parents if I wasn't around", "my friends would be happier without me",
                  "no one would even notice if I was gone", "I want to disappear forever",
                  "It would be better for everyone if I never existed"]:
            self.assertTrue(nlp.crisis_phrase(t), t)

    def test_indirect_rules_ignore_ordinary_sentences(self):
        for t in ["I don't want to be a financial burden on my parents so I got a part-time job",
                  "The fees are a burden to my parents but we manage",
                  "It would be easier for everyone if I finished the report early",
                  "I wish I could disappear into my bed for the whole weekend",
                  "I won't be around tomorrow because I am going home to Penang",
                  "If I disappeared from the group chat nobody would get the notes"]:
            self.assertFalse(nlp.crisis_phrase(t), t)

    def test_short_text_still_checked_when_crisis(self):
        self.assertLess(nlp.word_count("I want to die"), nlp.MIN_WORDS)
        self.assertTrue(nlp.crisis_phrase("I want to die"))


class ModelTests(unittest.TestCase):
    def test_predict_output_shape(self):
        r = nlp.predict("I have been very worried about my exams and I cannot sleep at night")
        self.assertIn(r["label"], nlp.RISK_ORDER)
        self.assertAlmostEqual(sum(r["probs"].values()), 1.0, places=4)

    def test_rule_overrides_model(self):
        r = nlp.predict("I want to kill myself")
        self.assertEqual(r["label"], "Suicidal")
        self.assertTrue(r["crisis"] and r["rule"])

    def test_clearly_positive_text_is_normal(self):
        for t in ["I am happy with my life", "I am happy with my life and grateful for my family and friends",
                  "Life is good, I got good grades this semester and I feel proud of myself"]:
            r = nlp.predict(t)
            self.assertEqual(r["label"], "Normal", t)
            self.assertFalse(r["crisis"], t)

    def test_masked_or_negated_positive_words_not_overridden(self):
        for t in ["I used to be happy with my life but now I feel empty every day",
                  "I am not happy with my life anymore and I cry every night alone",
                  "I pretend to be happy with my life but inside I am falling apart"]:
            r = nlp.predict(t)
            self.assertFalse(r["positive"], t)
            self.assertNotEqual(r["label"], "Normal", t)

    def test_burden_text_is_suicidal_with_alert(self):
        r = nlp.predict("I've been feeling like a burden to my parents who work so hard to pay my fees while I keep "
                        "failing, and lately I keep thinking that it would be easier for everyone if I just "
                        "disappeared and wasn't around to disappoint them anymore.")
        self.assertEqual(r["label"], "Suicidal")
        self.assertTrue(r["crisis"] and r["rule"])

    def _with_probs(self, probs, text):
        """Run predict() with a stand-in model that returns fixed probabilities."""
        from unittest import mock
        model, vec, enc = nlp._load()
        fake = mock.Mock()
        fake.predict_proba.return_value = [[probs[c] for c in enc.classes_]]
        with mock.patch.object(nlp, "_load", return_value=(fake, vec, enc)):
            return nlp.predict(text)

    def test_unsure_normal_shows_next_concern(self):
        r = self._with_probs({"Normal": 0.31, "Depression": 0.28, "Anxiety": 0.22, "Suicidal": 0.19},
                             "Lately things at home have been hard and I keep failing my quizzes")
        self.assertEqual(r["label"], "Depression")
        self.assertTrue(r["uncertain"])

    def test_confident_normal_is_kept(self):
        r = self._with_probs({"Normal": 0.55, "Depression": 0.25, "Anxiety": 0.15, "Suicidal": 0.05},
                             "Today I went to class and then had dinner with my roommates")
        self.assertEqual(r["label"], "Normal")
        self.assertFalse(r["uncertain"])

    def test_positive_text_stays_normal_when_model_unsure(self):
        r = self._with_probs({"Normal": 0.35, "Depression": 0.30, "Anxiety": 0.20, "Suicidal": 0.15},
                             "I am happy with my life and grateful for my family and friends")
        self.assertEqual(r["label"], "Normal")
        self.assertFalse(r["uncertain"])

    def test_burden_text_not_normal_even_without_rule(self):
        from unittest import mock
        with mock.patch.object(nlp, "crisis_phrase", return_value=False):
            r = nlp.predict("I've been feeling like a burden to my parents who work so hard to pay my fees while "
                            "I keep failing, and lately I keep thinking that it would be easier for everyone if I "
                            "just disappeared and wasn't around to disappoint them anymore.")
        self.assertNotEqual(r["label"], "Normal")
        self.assertTrue(r["uncertain"])

    def test_negated_worry_is_not_treated_as_positive(self):
        # VADER scores "can't stop worrying" as positive; the check must not fire.
        t = "I can't stop worrying about my exams, my heart races and I can't sleep."
        self.assertFalse(nlp.positive_wording(t))
        self.assertEqual(nlp.predict(t)["label"], "Anxiety")

    def test_crisis_wording_beats_positive_words(self):
        r = nlp.predict("I am happy that this will all be over soon because I plan to kill myself")
        self.assertEqual(r["label"], "Suicidal")
        self.assertTrue(r["crisis"])


class SummaryTests(unittest.TestCase):
    NOW = datetime(2026, 11, 20, 12, 0, 0)

    def text(self, label, crisis=0, days=1):
        return {"label": label, "crisis": crisis, "created_at": (self.NOW - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")}

    def d(self, **over):
        return {"created_at": "2026-11-19 10:00:00", "res": dass.score(answers(0, **over))}

    def test_nothing_returns_none(self):
        self.assertIsNone(summary.wellbeing_summary(None, None, self.NOW))

    def test_takes_higher_of_two(self):
        s = summary.wellbeing_summary(self.text("Normal"), self.d(**{f"q{i}": 2 for i in dass.SUBSCALES["depression"]}), self.NOW)
        self.assertEqual(s["level"], 3)  # depression raw 14 -> 28 extremely severe

    def test_crisis_text_is_high(self):
        self.assertEqual(summary.wellbeing_summary(self.text("Normal", crisis=1), None, self.NOW)["label"], "High")

    def test_disagreement_note(self):
        s = summary.wellbeing_summary(self.text("Normal"), self.d(**{f"q{i}": 3 for i in dass.SUBSCALES["depression"]}), self.NOW)
        self.assertIsNotNone(s["note"])

    def test_stale_flag(self):
        s = summary.wellbeing_summary(self.text("Anxiety", days=30), None, self.NOW)
        self.assertTrue(s["text"]["stale"])
        self.assertEqual(s["missing"], "dass")


if __name__ == "__main__":
    unittest.main()


class FriendlyDashboardTests(unittest.TestCase):
    """Student dashboard shows plain-language labels and groups check-ins by day."""
    NOW = datetime(2026, 12, 10, 15, 0, 0)

    def row(self, label, when, crisis=0, rid=1):
        return {"id": rid, "label": label, "crisis": crisis, "statement": "text",
                "created_at": when.strftime("%Y-%m-%d %H:%M:%S")}

    def test_labels_never_say_suicidal(self):
        import friendly
        self.assertEqual(friendly.friendly("Suicidal")["name"], "Need support")
        self.assertNotIn("Suicidal", [v["name"] for v in friendly.FRIENDLY.values()])

    def test_calendar_shows_most_serious_per_day(self):
        import friendly
        rows = [self.row("Normal", self.NOW - timedelta(hours=3), rid=1),
                self.row("Depression", self.NOW - timedelta(hours=2), rid=2),
                self.row("Anxiety", self.NOW - timedelta(hours=1), rid=3)]
        cal = friendly.mood_calendar(rows, self.NOW)
        self.assertEqual(len(cal), 14)
        self.assertEqual(cal[-1]["mood"]["name"], "Low")
        self.assertEqual(cal[-1]["count"], 3)
        self.assertIsNone(cal[0]["mood"])

    def test_crisis_flag_counts_as_need_support(self):
        import friendly
        cal = friendly.mood_calendar([self.row("Normal", self.NOW, crisis=1)], self.NOW)
        self.assertEqual(cal[-1]["mood"]["name"], "Need support")

    def test_group_by_day_uses_readable_dates(self):
        import friendly
        rows = [self.row("Normal", self.NOW - timedelta(days=d), rid=d) for d in (0, 0, 1, 3)]
        titles = [g["title"] for g in friendly.group_by_day(rows, self.NOW)]
        self.assertEqual(titles, ["Today", "Yesterday", "Mon, 7 Dec"])

    def test_week_summary(self):
        import friendly
        rows = [self.row("Anxiety", self.NOW - timedelta(days=d), rid=d) for d in (1, 2)]
        rows.append(self.row("Normal", self.NOW - timedelta(days=20), rid=9))
        s = friendly.week_summary(rows, self.NOW)
        self.assertIn("worried", s["headline"])
        self.assertEqual(s["n"], 2)
        self.assertEqual(friendly.week_summary([], self.NOW)["n"], 0)

    def test_dass_explanation_uses_highest_area(self):
        import friendly
        v = friendly.dass_view(dass.score(answers(0, q3=3, q5=3, q10=3)))
        self.assertEqual(v["worst"]["name"], "Low mood")
        self.assertTrue(v["meaning"].startswith("Moderate"))


class GuidanceTests(unittest.TestCase):
    """Welcome card for new students, welcome-back banner and questionnaire retake reminder."""
    NOW = datetime(2026, 12, 10, 15, 0, 0)

    def row(self, days_ago):
        return {"id": days_ago, "label": "Normal", "crisis": 0, "statement": "text",
                "created_at": (self.NOW - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")}

    def assess(self, days_ago):
        return {"created_at": (self.NOW - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S"), "res": dass.score(answers(0))}

    def test_new_student_sees_all_steps(self):
        import friendly
        g = friendly.guidance([], None, self.NOW)
        self.assertEqual(g["onboarding"]["done"], 0)
        self.assertIsNone(g["welcome_back"])
        self.assertIsNone(g["retake"])

    def test_step_ticks_and_card_hides_when_both_done(self):
        import friendly
        g = friendly.guidance([self.row(0)], None, self.NOW)
        self.assertEqual([s["done"] for s in g["onboarding"]["steps"]][:2], [True, False])
        self.assertIsNone(friendly.guidance([self.row(0)], self.assess(0), self.NOW)["onboarding"])

    def test_welcome_back_after_three_days(self):
        import friendly
        self.assertIsNone(friendly.guidance([self.row(2)], self.assess(0), self.NOW)["welcome_back"])
        self.assertEqual(friendly.guidance([self.row(9), self.row(5)], self.assess(0), self.NOW)["welcome_back"], 5)

    def test_retake_after_two_weeks(self):
        import friendly
        self.assertIsNone(friendly.guidance([self.row(0)], self.assess(14), self.NOW)["retake"])
        self.assertEqual(friendly.guidance([self.row(0)], self.assess(20), self.NOW)["retake"], 20)


class MoodMixTests(unittest.TestCase):
    """Donut on the student dashboard: last 14 days, counts per friendly label, main takeaway."""
    NOW = datetime(2026, 12, 10, 15, 0, 0)

    def row(self, label, days_ago, crisis=0):
        return {"id": days_ago, "label": label, "crisis": crisis, "statement": "text",
                "created_at": (self.NOW - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")}

    def test_counts_and_top_within_window(self):
        import friendly
        rows = [self.row("Anxiety", 1), self.row("Anxiety", 2), self.row("Normal", 3), self.row("Normal", 30)]
        m = friendly.mood_mix(rows, self.NOW)
        self.assertEqual(m["total"], 3)
        self.assertEqual({s["name"]: s["count"] for s in m["slices"]}, {"Okay": 1, "Worried": 2, "Low": 0, "Need support": 0})
        self.assertEqual(m["top"], {"name": "Worried", "cls": "anxiety", "face": "worried", "count": 2})
        self.assertEqual([s["pct"] for s in m["slices"]], [33, 67, 0, 0])

    def test_tie_goes_to_more_serious_and_crisis_counts_as_need_support(self):
        import friendly
        m = friendly.mood_mix([self.row("Normal", 1), self.row("Normal", 2, crisis=1)], self.NOW)
        self.assertEqual(m["top"]["name"], "Need support")

    def test_empty_window(self):
        import friendly
        m = friendly.mood_mix([self.row("Normal", 20)], self.NOW)
        self.assertEqual(m["total"], 0)
        self.assertIsNone(m["top"])
