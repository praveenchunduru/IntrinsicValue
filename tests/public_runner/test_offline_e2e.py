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
    def test_ko_fixture_produces_a_reviewed_report_and_a_workbook_that_passes_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            # PDF printing is covered by the five-company command.  Keep this merge-gate smoke test
            # comfortably below one minute, and make it portable to hosts without Chrome.
            command = [sys.executable, str(TOOL), "--out", tmp, "--company", "KO", "--fixtures", str(FIXTURES),
                       "--no-pdf", "--no-soffice", "--base-workbook"]
            done = subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True, timeout=58)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            payload = json.loads((Path(tmp) / "summary.json").read_text(encoding="utf-8"))
            row = payload["companies"][0]
            expected = {
                "company", "status", "pdf_pages", "body_pages", "exhibits", "charts", "tables", "bold_share",
                "free_check_findings", "unresolved_figures", "workbook_master_check", "workbook_formula_errors",
                "workbook_evaluator", "run_seconds",
            }
            self.assertTrue(expected <= set(row), sorted(expected - set(row)))
            self.assertEqual(row["company"], "KO")
            self.assertEqual(row["status"], "ok", row)
            self.assertEqual(row["report_status"], "reviewed", row)
            self.assertIn("report_review_0", row["model_calls"])
            self.assertEqual(row["free_check_findings"]["blocker"], 0, row)
            self.assertEqual(row["free_check_findings"]["major"], 0, row)
            self.assertEqual(row["unresolved_figures"], 0, row)
            self.assertEqual(row["workbook_master_check"], "OK", row)
            self.assertEqual(row["workbook_formula_errors"], 0, row)
            self.assertTrue((Path(tmp) / "summary.md").is_file())
            for artifact in ("report.md", "report.html", "model.xlsx"):
                self.assertTrue((Path(tmp) / "KO" / artifact).is_file(), artifact)


if __name__ == "__main__":
    unittest.main()
