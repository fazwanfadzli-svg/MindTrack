# MindTrack (FYP 2)

Web version of the FYP 1 prototype. Flask + SQLite backend, plain HTML/CSS/JS front end, and the original TF-IDF + XGBoost model.

## Run locally
```
pip install -r requirements.txt
python seed.py        # optional demo data (student1 / counselor1, password demo12345)
python app.py         # http://localhost:5000
```
Set `SECRET_KEY` and `COUNSELOR_CODE` as environment variables (or in `.env`, see `.env.example`) before deploying. `COUNSELOR_CODE` has no default: until you set it, counselor sign-up is turned off. Demo counselor login from `seed.py` still works.

## AI chat assistant (MindTrack Buddy)
Logged-in students see a round chat button in the bottom-right corner of every page. It opens a small chat panel.

How each message is handled (`chat.py`, route `/api/chat` in `app.py`):
1. **Safety first.** The message goes through our own model (`nlp.predict`) and the crisis rule before anything else.
2. **Crisis wording never reaches the AI.** The student gets the Malaysian helplines straight away. The message is saved as a
   `[Chat]` entry, so if the student shares with counselors, a counselor alert appears (one per chat session). The same
   sharing rule as check-ins applies.
3. **Otherwise Claude replies** (Anthropic API, model `claude-opus-5-5`, low effort for short replies). The system prompt
   makes it a supportive peer, not a counsellor: no diagnosis, no medical advice, short warm replies, and it points students
   to the counsellor and helplines when needed. The model's label is passed as a hint.
4. **Questions about using the app** ("how do I write a chek in?", "what do the calendar colours mean?") get a short
   how-to with a button to the right page, in both modes. Simple keyword matching that tolerates typos; the AI's system
   prompt also has a guide to the pages for questions the matching misses.
5. **Named feelings win over the model.** The model reads short texts as Normal, so when a student writes a feeling word
   (stressed, anxious, sad, down, tired, lonely, overwhelmed, burnt out, angry; typos allowed, "not stressed" ignored),
   the reply is about that feeling, never "sounds okay".
6. **No key, no internet, or the API declines?** A scripted reply chosen by the model's label is used, so the chat always works.

Chat history (last 6 messages) is kept only in the login session cookie, not in the database, and is cleared on logout
or with the "new chat" button. Crisis turns are never sent to the AI.

**Turning on AI replies:** create an API key at https://console.anthropic.com (API keys page; add a little credit).
Copy `.env.example` to `.env` in the project folder and paste the key after `ANTHROPIC_API_KEY=`.
`.env` is in `.gitignore`, so the key is never committed. When the app starts, the console prints
`[MindTrack] Chat assistant: AI mode ON (...)` or `scripted mode`, so you can check it worked
(students never see this). A real environment variable (`$env:ANTHROPIC_API_KEY = "sk-ant-..."`) also works.
On Render, add `ANTHROPIC_API_KEY` under Environment. Optional: `CHAT_MODEL` changes the model
(e.g. `claude-haiku-5-5` is much cheaper). Without a key the chat runs on scripted replies.

## Database
MindTrack works with two SQL databases. The app picks one when it starts and prints which one (`[MindTrack] Database: ...`).
- **SQLite (default, for your laptop):** one file, `instance/mindtrack.db`. Open it with DB Browser for SQLite or the VS Code "SQLite Viewer" extension.
- **PostgreSQL (online, for hosting):** used when `DATABASE_URL` is set. Free hosts: Neon (neon.tech) or Supabase (supabase.com). Their websites show your tables like a spreadsheet and have a SQL editor. The tables are created automatically on first start.

Why online: Render's free plan wipes local files on every restart or redeploy, so a SQLite file there loses all student data.

Set up (about 10 minutes):
1. Create a free project on Neon or Supabase and copy its PostgreSQL connection string (`postgresql://...`).
2. On Render: Environment > add `DATABASE_URL` = that string. Redeploy.
3. Optional, to move your laptop data online once: put the same `DATABASE_URL=` line in `.env`, run `python copy_to_postgres.py`, then remove the line again if you want your laptop back on the local file. The script refuses to run if the online database already has users.

The queries are written once in SQLite style; `db.py` rewrites the few SQLite-only parts for PostgreSQL. Times are stored as text in both, so the rest of the code is the same.

## Deploy
- **Render/Railway/Heroku:** build `pip install -r requirements.txt`, start `gunicorn app:app`. Set `SECRET_KEY`, `COUNSELOR_CODE`, and `DATABASE_URL` (see Database above).
- **Docker:** `docker build -t mindtrack . && docker run -p 8000:8000 -v mb:/data -e SECRET_KEY=... mindtrack`

## Structure
| File | Purpose |
|---|---|
| `app.py` | Routes, auth, roles, CSRF, API |
| `nlp.py` | Preprocessing, prediction, crisis safety rules |
| `chat.py` | Chat assistant: safety checks, Claude API call, scripted fallback |
| `db.py` | Database tables and helpers (SQLite locally, PostgreSQL online) |
| `copy_to_postgres.py` | One-time copy of local SQLite data into the online database |
| `templates/`, `static/` | UI (design system in `static/css/style.css`) |
| `model/` | `model.pkl`, `vectorizer.pkl`, `label_encoder.pkl`, training notebook |

## Changes from the prototype
- Streamlit replaced by a real multi-page site with a custom, responsive, accessible UI.
- JSON files replaced by SQLite; passwords use salted hashing (werkzeug) instead of plain SHA-256.
- CSRF protection, role-based access, counselor access code, security headers.
- Privacy: students choose whether counselors see their results; they can delete entries or their account.
- Safety: crisis banner with Malaysian helplines, keyword safety layer, minimum text length, counselor alerts inbox with follow-up status.
- Counselor tools: student list, timelines, private notes, CSV export.
- DASS-21 questionnaire (examiner suggestion): 21 rating questions, official scoring and severity bands, results page, history, counselor view with flags.
- Bug fix: length features are now computed on raw text, as in training (prototype computed them after cleaning).

## Known limitations (put these in the report)
- The model has 4 classes (Anxiety, Depression, Normal, Suicidal), not 7 as the prototype homepage claimed.
- It was trained on ~197 rows. `TestData.csv` is that same data, so its ~95% accuracy is inflated; the notebook's held-out result was lower (e.g. 67.5% for one model on 40 rows).
- It tends to predict "Normal" for short texts, hence the minimum of 8 words and the keyword safety layer. Retraining on the full public dataset is the most valuable next step.

## Tests
Run the automated tests (DASS scoring, crisis phrases, model output, wellbeing summary, chat assistant with the API mocked):
```
python -m unittest discover -s tests -v
```

## Retraining the text model
```
python train_model.py path/to/Combined_Data.csv --xgb --out model_new
```
Results of the current model are in `model/training_results/RESULTS.md`. The original FYP 1 model is kept in `model/old_fyp1/`.
Copy `model.pkl`, `vectorizer.pkl` and `label_encoder.pkl` from the output folder into `model/` to use a new model.
