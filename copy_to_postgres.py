"""Copy everything from the local SQLite file (instance/mindtrack.db) into the online PostgreSQL database.

Use it once, if you want the accounts and check-ins from your laptop to appear in the online database.
    1. Put DATABASE_URL=... (your Neon/Supabase address) in .env
    2. python copy_to_postgres.py
It refuses to run if the online database already has users, so it can never overwrite real data.
"""
import os
import sqlite3
import sys

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
except ImportError:
    pass

import db  # noqa: E402  (must come after .env is loaded)

TABLES = {  # parents first, so the links between tables stay valid
    "users": ["id", "username", "full_name", "password_hash", "role", "student_id", "share_with_counselor", "created_at"],
    "analyses": ["id", "user_id", "statement", "label", "confidence", "crisis", "rule", "followed_up",
                 "followed_up_by", "followed_up_at", "created_at", "self_mood"],
    "assessments": ["id", "user_id", "answers", "depression", "anxiety", "stress", "flag", "created_at"],
    "notes": ["id", "student_id", "counselor_id", "body", "created_at"],
}


def main():
    if not db.USE_POSTGRES:
        sys.exit("DATABASE_URL is not set in .env, so there is no online database to copy into.")
    if not os.path.exists(db.DB_PATH):
        sys.exit(f"No local database found at {db.DB_PATH}")
    db.init_db()  # make sure the tables exist online
    src = sqlite3.connect(db.DB_PATH)
    db.migrate(src)  # older local files may miss newer columns
    dst = db.connect()
    if dst.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
        sys.exit("The online database already has users in it. Nothing was copied (to avoid mixing or overwriting data).")
    for table, cols in TABLES.items():
        rows = src.execute(f"SELECT {', '.join(cols)} FROM {table}").fetchall()
        for r in rows:
            dst.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))}) RETURNING id", r)
        # carry on numbering new rows after the copied ids
        dst.execute(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), COALESCE((SELECT MAX(id) FROM {table}), 0) + 1, false)")
        print(f"{table}: copied {len(rows)} rows")
    dst.commit()
    dst.close()
    src.close()
    print("Done. Your local data is now in the online database.")


if __name__ == "__main__":
    main()
