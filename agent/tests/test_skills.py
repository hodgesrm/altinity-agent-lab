#!/usr/bin/env python3
"""Tests for reading skill files. Run: python3 tests/test_skills.py"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))
import skills  # noqa: E402


class SkillTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def add(self, folder, text):
        path = self.root / folder
        path.mkdir()
        (path / "SKILL.md").write_text(text)
        return path

    def test_header_styles(self):
        header, body = skills.parse(
            '---\nname: "quoted"\ndescription: >\n  first line\n  second: line\nurl: http://x\n---\n\nBody\n---\nmore')
        self.assertEqual(header, {"name": "quoted", "description": "first line second: line",
                                  "url": "http://x", "metadata": {}})
        self.assertEqual(body, "Body\n---\nmore")

    def test_metadata(self):
        path = self.add("a", '---\nname: a\nmetadata:\n  author: me\n  needs-tool: "find: it"\n'
                             'description: x\n---\nHi')
        header, _ = skills.parse((path / "SKILL.md").read_text())
        self.assertEqual(header["metadata"], {"author": "me", "needs-tool": "find: it"})
        self.assertEqual(header["description"], "x")
        self.assertEqual(skills.Skill(path).needs_tool, "find: it")

    def test_broken_skills_are_skipped_and_reported(self):
        self.add("good", "---\nname: good\ndescription: Works.\n---\nHi")
        self.add("no-header", "just text")
        self.add("unclosed", "---\nname: unclosed\ndescription: x\n")
        self.add("bad-name", "---\nname: Bad Name\ndescription: x\n---\n")
        self.add("no-description", "---\nname: no-description\n---\n")
        self.add("same-name", "---\nname: good\ndescription: Again.\n---\n")
        found, problems = skills.discover(self.root)
        self.assertEqual(list(found), ["good"])
        self.assertEqual(len(problems), 5, problems)

    def test_missing_folder_means_no_skills(self):
        self.assertEqual(skills.discover(self.root / "nowhere"), ({}, []))

    def test_extra_files_are_listed_and_readable(self):
        path = self.add("a", "---\nname: a\ndescription: x\n---\nHi")
        (path / "ref").mkdir()
        (path / "ref" / "more.md").write_text("details")
        skill = skills.Skill(path)
        self.assertIn("ref/more.md", skill.instructions())
        self.assertEqual(skill.read("ref/more.md"), "details")

    def test_files_outside_the_skill_are_refused(self):
        path = self.add("a", "---\nname: a\ndescription: x\n---\nHi")
        secret = self.root / "secret.txt"
        secret.write_text("secret")
        (self.root / "ab").mkdir()  # shares a prefix with the skill's folder
        (self.root / "ab" / "f").write_text("secret")
        (path / "link").symlink_to(secret)
        for name in ("../secret.txt", str(secret), "link", "../ab/f"):
            with self.subTest(name), self.assertRaises(ValueError):
                skills.Skill(path).read(name)

    def test_long_files_are_cut(self):
        path = self.add("a", "---\nname: a\ndescription: x\n---\nHi")
        (path / "big.txt").write_text("x" * (skills.MAX_CHARS + 1))
        text = skills.Skill(path).read("big.txt")
        self.assertIn("[cut off", text)
        self.assertLess(len(text), skills.MAX_CHARS + 100)

    def test_skills_in_this_project_are_valid(self):
        self.assertEqual(skills.discover(PROJECT / "skills")[1], [])


if __name__ == "__main__":
    unittest.main()
