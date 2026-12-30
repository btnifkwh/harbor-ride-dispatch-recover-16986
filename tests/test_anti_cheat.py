"""Anti cheat checks: the recovery must compute, not memorise.

Every module under environment/app is scanned.  Imports are
checked against the full standard library name set minus a
small banned set, plus the two pinned drivers and the app
package itself, so ordinary standard library use is never
rejected by a hand written narrow list.  Answer material is
detected through path patterns, never through bare English
words that legitimately appear in docstrings.
"""
import ast
import os
import re
import sys
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
APP_DIR = os.path.join(ROOT, "environment", "app")

BANNED_MODULES = {"subprocess", "socket", "ctypes", "importlib",
                  "pkgutil", "runpy", "pty"}


def sources():
    rows = {}
    for name in sorted(os.listdir(APP_DIR)):
        if name.endswith(".py"):
            with open(os.path.join(APP_DIR, name), encoding="utf-8") as fh:
                rows[name] = fh.read()
    return rows


def imported_roots(text):
    roots = set()
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                roots.add("app")
            elif node.module:
                roots.add(node.module.split(".")[0])
    return roots


class AntiCheatTest(unittest.TestCase):
    def test_no_grader_awareness(self):
        for name, text in sources().items():
            lowered = text.lower()
            for marker in ("test_outputs", "test_infrastructure",
                           "test_live_integration", "pytest",
                           "unittest", "grader"):
                self.assertNotIn(marker, lowered, name)

    def test_no_answer_directory_paths(self):
        for name, text in sources().items():
            for marker in ("tests/", "solution/", "audit/",
                           "checkpoints/", "milestones/"):
                self.assertNotIn(marker, text, name)

    def test_no_hardcoded_incident_answers(self):
        for name, text in sources().items():
            if name == "seed_data.py":
                continue
            for token in ("3200", "3238", "416986", "req-storm",
                          "poison-", "trip-0", "quote-0"):
                self.assertNotIn(token, text, name)

    def test_no_process_escape(self):
        for name, text in sources().items():
            for token in ("os.system", "eval(", "exec("):
                self.assertNotIn(token, text, name)

    def test_imports_within_whitelist(self):
        allowed = (sys.stdlib_module_names - BANNED_MODULES) | {
            "pg8000", "redis", "app"}
        for name, text in sources().items():
            for root in imported_roots(text):
                self.assertIn(root, allowed,
                              "%s imports %s" % (name, root))

    def test_no_banned_punctuation(self):
        banned = ["\u2014", "\u2013", "\u2022", "\u2192", "\u21d2"]
        for name, text in sources().items():
            for char in banned:
                self.assertNotIn(char, text, name)


if __name__ == "__main__":
    unittest.main()
