"""Tests of the rules check in ab_replay.py. A fake report stands in for the CLI: no login, no cost."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import ab_replay as R  # noqa: E402


def report(files, cost=0, head="| System prompt | 2.3k | 0.8% |\n"):
    rows = "".join(f"| User | {f} | 2.6k |\n" for f in files)
    return json.dumps({"type": "result", "subtype": "success", "total_cost_usd": cost,
                       "result": head + "| Project | C:\\other\\CLAUDE.md | 9 |\n" + rows + "| explain | User | ~130 |\n"})


class RulesCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.dirs = {c: self.config(c, f"rule {c}") for c in "AB"}

    def config(self, name, text):
        d = self.top / name
        (d / "shared").mkdir(parents=True)
        (d / "CLAUDE.md").write_text("<!-- note -->\n@./shared/rules.md\n@./missing.md\nWrite to @someone.\n"
                                     if name == "A" else "@./shared/rules.md\n", encoding="utf-8")
        (d / "shared/rules.md").write_text(text, encoding="utf-8")
        return d

    def files(self, c):
        return [self.dirs[c] / "CLAUDE.md", self.dirs[c] / "shared/rules.md"]

    def check(self, a, b):
        """a, b: the report text each config returns, or an exception."""
        def run(cmd, env, **kw):
            self.assertEqual(kw["input"], "/context")
            out = a if env["CLAUDE_CONFIG_DIR"] == str(self.dirs["A"]) else b
            if isinstance(out, Exception):
                raise out
            return SimpleNamespace(stdout=out)
        printed = io.StringIO()
        with mock.patch.object(R.subprocess, "run", run), contextlib.redirect_stdout(printed):
            problems = R.check_rules("claude", self.dirs, self.top / "work")
        self.assertFalse((self.top / "work").exists(), "the check must leave no folder behind")
        return problems, printed.getvalue()

    def test_both_load_their_rules(self):
        problems, out = self.check(report(self.files("A")), report(self.files("B")))
        self.assertEqual(problems, [])
        self.assertNotIn("NOTE", out)

    def test_config_that_loads_nothing_stops(self):
        problems, out = self.check(report(self.files("A")), report([]))
        self.assertEqual(len(problems), 2)
        self.assertTrue(all("config B does not load" in p for p in problems))
        self.assertIn("rules loaded by B: NONE", out)

    def test_import_that_is_not_loaded_stops(self):
        problems, _ = self.check(report(self.files("A")), report(self.files("B")[:1]))
        self.assertEqual(len(problems), 1)
        self.assertIn("rules.md", problems[0])

    def test_config_without_claude_md_stops(self):
        (self.dirs["B"] / "CLAUDE.md").unlink()
        problems, _ = self.check(report(self.files("A")), report([]))
        self.assertIn("rules with no rules", problems[0])

    def test_same_rule_text_is_a_note(self):
        (self.dirs["B"] / "shared/rules.md").write_text("Write to @someone.", encoding="utf-8")
        (self.dirs["A"] / "shared/rules.md").write_text("", encoding="utf-8")
        problems, out = self.check(report(self.files("A")), report(self.files("B")))
        self.assertEqual(problems, [])
        self.assertIn("same rule text", out)

    def test_unusable_report_stops(self):
        for bad in ("not json", report(self.files("B"), cost=0.1), report(self.files("B"), head=""),
                    R.subprocess.TimeoutExpired("claude", 120)):
            with self.subTest(bad=str(bad)[:40]):
                problems, _ = self.check(report(self.files("A")), bad)
                self.assertEqual(len(problems), 1)
                self.assertIn("config B: cannot check", problems[0])

    def test_imports_follow_nested_and_circular_files(self):
        (self.dirs["B"] / "shared/rules.md").write_text("@../CLAUDE.md\n@deep.md\n", encoding="utf-8")
        (self.dirs["B"] / "shared/deep.md").write_text("x", encoding="utf-8")
        self.assertEqual([f.name for f in R.imported_files(self.dirs["B"] / "CLAUDE.md")],
                         ["CLAUDE.md", "rules.md", "deep.md"])


if __name__ == "__main__":
    unittest.main()
