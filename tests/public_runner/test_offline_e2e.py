"""Focused offline smoke test for tools/offline_e2e.py."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "offline_e2e.py"
FIXTURES = ROOT / "tests" / "public_runner" / "fixtures" / "report"


class OfflineE2ETests(unittest.TestCase):
    def test_ko_fixture_writes_complete_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            # PDF printing is covered by the five-company command.  Keep this merge-gate smoke test
            # comfortably below one minute, and make it portable to hosts without Chrome.
            command = [sys.executable, str(TOOL), "--out", tmp, "--company", "KO", "--fixtures", str(FIXTURES),
                       "--no-pdf", "--no-soffice", "--base-workbook"]
            done = subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True, timeout=58)
            self.assertIn(done.returncode, (0, 1), done.stdout + done.stderr)
            payload = json.loads((Path(tmp) / "summary.json").read_text(encoding="utf-8"))
            row = payload["companies"][0]
            expected = {
                "company", "status", "pdf_pages", "body_pages", "exhibits", "charts", "tables", "bold_share",
                "free_check_findings", "unresolved_figures", "workbook_master_check", "workbook_formula_errors",
                "workbook_evaluator", "run_seconds",
            }
            self.assertTrue(expected <= set(row), sorted(expected - set(row)))
            self.assertEqual(row["company"], "KO")
            self.assertTrue(row["status"])
            self.assertEqual(done.returncode == 0, row["status"] == "ok")
            self.assertTrue((Path(tmp) / "summary.md").is_file())
            self.assertTrue((Path(tmp) / "KO" / "model.xlsx").is_file())


if __name__ == "__main__":
    unittest.main()
