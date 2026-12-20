# Fix: positive sentences classified as Depression/Suicidal (2026-12-10)

The v2 model is trained (36,294 posts) and loads correctly; preprocessing matches train_model.py.
The cause is a bias in the training data: Normal posts are mostly short, impersonal tweets, while
Depression/Suicidal posts are long first-person posts about "my life", "friends", "happy".
The model learned that talking about your own life means low mood. Weight of the stem "life":
Normal -5.52, Depression +3.48, Suicidal +3.26. So "I am happy with my life" scored Depression 0.76,
Suicidal 0.22, Normal 0.02.

Fix (nlp.py): a positive-wording check using VADER (Hutto & Gilbert, 2014). If the text is clearly
positive (compound >= 0.5), has no negative words, has no "masked distress" phrase (used to,
pretend, anymore, falling apart...), has no crisis phrase, and P(Suicidal) < 0.5, the result is Normal.
The crisis rule still wins over everything.

Before/after on 21 test sentences: 6 positive sentences moved from Depression to Normal;
all 10 negative or crisis sentences kept the same result.

# Follow-up: indirect suicidal wording came out Normal (2026-12-10)

"I've been feeling like a burden to my parents ... it would be easier for everyone if I just
disappeared and wasn't around to disappoint them anymore." gave Normal 0.31, Depression 0.28,
Anxiety 0.22, Suicidal 0.19. The VADER check did not fire (compound -0.38); the model itself was
unsure and the crisis rule did not cover "feeling like a burden" or "if I just disappeared".

Fix (nlp.py CRISIS_PATTERNS): added indirect-ideation phrases: being a burden to someone,
"X would be better/happier (off) without me", "no one would notice/miss", "easier/better for
everyone if I disappeared / wasn't around / never existed", "if I just disappeared", "want to
disappear forever", "won't be around anymore". Checked against ordinary student sentences
(financial burden, easier if I finished the report, disappear into my bed, won't be around
tomorrow) which are not flagged. 22 tests pass.

# Follow-up 2: unsure Normal is shown as the next concern (2026-12-10)

If the model's top class is Normal with probability under 0.40 (LOW_CONF_NORMAL in nlp.py), the site
shows the next most likely class instead and tells the student the model was unsure. This catches
indirect wording that no keyword rule covers: with the crisis rule switched off, the "burden" sentence
above now gives Depression instead of Normal.

Order of checks in predict(): crisis rule > positive-wording check > unsure-Normal fallback > model.
Clearly positive text is never moved off Normal by the fallback.

Effect on model/TestData.csv (500 labelled posts): the fallback changed 3 results, all from Normal to
Depression, and all 3 were truly Depression. No false alarms. The 21 hand-written sentences give the
same results as after the first fix. 26 tests pass.

# Follow-up 3: negated worry was treated as positive (2026-12-10)

"I can't stop worrying about my exams, my heart races and I can't sleep." The model says Anxiety 0.99,
but VADER flips the negated negative ("can't stop worrying") into a positive score, so the positive
check wrongly changed it to Normal. Fix: the positive check is skipped when the text has any negation
word (not, no, never, can't, don't, ...). Anxiety again.

Known model limitation (not caused by these checks): "Everything feels heavy lately and I don't enjoy
things I used to love." gives Normal 0.66 from the model itself, the same as before any of these fixes.
