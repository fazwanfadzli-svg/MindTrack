"""The SQLite-to-PostgreSQL query rewrite and the shared Row type (no PostgreSQL server needed)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DATABASE_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "test.db"))
import db  # noqa: E402


class PostgresRewrite(unittest.TestCase):
    def test_placeholders(self):
        self.assertEqual(db._to_postgres("SELECT * FROM users WHERE id=? AND role=?"),
                         "SELECT * FROM users WHERE id=%s AND role=%s")

    def test_now_and_offsets(self):
        sql = db._to_postgres("SELECT 1 WHERE a >= datetime('now','localtime','-7 days') AND b < datetime('now','localtime')")
        self.assertIn("LOCALTIMESTAMP + INTERVAL '-7 days'", sql)
        self.assertNotIn("datetime(", sql)
        self.assertIn("INTERVAL '-3 hours'", db._to_postgres("SELECT datetime('now','localtime','-3 hours')"))

    def test_like_percent_and_insert(self):
        sql = db._to_postgres("SELECT CASE WHEN s LIKE '[Chat]%' THEN 1 END")
        self.assertIn("ILIKE '[Chat]%%'", sql)
        self.assertTrue(db._to_postgres("INSERT INTO notes(body) VALUES (?)").endswith("RETURNING id"))
        self.assertEqual(db._to_postgres("INSERT INTO t VALUES (?) RETURNING id").count("RETURNING"), 1)


class RowType(unittest.TestCase):
    def test_behaves_like_sqlite_row(self):
        r = db.Row(["id", "full_name", "full_name"], (3, "Nurul", "Dr. Aisyah"))
        self.assertEqual((r[0], r["id"], r["full_name"]), (3, 3, "Nurul"))
        self.assertEqual(list(r), [3, "Nurul", "Dr. Aisyah"])
        self.assertEqual(dict(db.Row(["a", "b"], (1, 2))), {"a": 1, "b": 2})
        with self.assertRaises(IndexError):
            r["missing"]


if __name__ == "__main__":
    unittest.main()
