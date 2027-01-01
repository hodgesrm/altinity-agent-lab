#!/usr/bin/env python3
"""Tests for webshop.py. They need neither ClickHouse nor a model."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
AGENT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(AGENT))
import webshop  # noqa: E402
import skills  # noqa: E402


class FakeDatabase:
    """Records statements. Those that contain `broken` fail."""

    def __init__(self, exists=True, broken=None):
        self.exists, self.broken, self.statements = exists, broken, []

    def run(self, sql, rows=None):
        self.statements.append(sql)
        if self.broken and self.broken in sql:
            raise webshop.ShopError("Code: 1. It broke")
        return str(int(self.exists)) if sql.startswith("EXISTS") else ""


def quiet(func, *args):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        return func(*args), out.getvalue()


class ShopTests(unittest.TestCase):
    def test_failures_are_counted_and_the_rest_carries_on(self):
        with mock.patch.object(webshop, "PAUSE", 0.001):
            totals, out = quiet(webshop.run, FakeDatabase(broken="sum(amount)"), 0.05)
        self.assertEqual(totals["sales report"][0], 0)
        self.assertGreater(totals["sales report"][1], 1)
        self.assertEqual(totals["orders"][1], 0)
        self.assertEqual(out.count("It broke"), 1)  # shown once, not every time

    def test_first_run_creates_the_tables(self):
        db = FakeDatabase(exists=False)
        quiet(webshop.run, db, 0)
        self.assertEqual([s for s in db.statements if s in webshop.SETUP], webshop.SETUP)
        db = FakeDatabase()
        quiet(webshop.run, db, 0)
        self.assertNotIn(webshop.SETUP[0], db.statements)  # never deletes existing data

    def test_changes_touch_only_the_shop(self):
        statements = webshop.SETUP + [s for _, _, found in webshop.BREAKS.values() for s in found]
        for statement in statements:
            self.assertRegex(statement, r"^\s*(CREATE|DROP|ALTER|INSERT INTO) .*\bshop\b")

    def test_break_help_explains_every_change(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["webshop.py", "break", "--help"]), \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            webshop.main()
        for name, (_, effect, _) in webshop.BREAKS.items():
            self.assertRegex(out.getvalue(), rf"(?m)^  {name} +{effect.split()[0]}")

    def test_password(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            with mock.patch.object(webshop, "ENV_FILE", path):
                with self.assertRaisesRegex(webshop.ShopError, "APP_PASSWORD"):
                    webshop.password()
                path.write_text("AGENT_PASSWORD=one\nAPP_PASSWORD=two\n")
                self.assertEqual(webshop.password(), "two")

    def test_unreachable(self):
        with self.assertRaisesRegex(webshop.ShopError, "Cannot reach ClickHouse"):
            webshop.Database("http://127.0.0.1:1", "x").run("SELECT 1")

    def test_skill_lists_every_guide(self):
        found, problems = skills.discover(AGENT / "skills")
        self.assertEqual(problems, [])
        text = found["clickhouse-errors"].instructions().split("Files you can read")[0]
        for guide in (AGENT / "skills" / "clickhouse-errors").glob("*.md"):
            if guide.name != "SKILL.md":
                self.assertIn(guide.name, text)


if __name__ == "__main__":
    unittest.main()
