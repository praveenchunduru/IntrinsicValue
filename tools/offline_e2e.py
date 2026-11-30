#!/usr/bin/env python3
"""Run the saved report pipeline offline and write JSON/Markdown summaries.

The default command replays WMT, MSFT, KO, GOOGL and AAPL from the saved
2026-11-27 runs.  Model calls are deterministic local fakes and all collection
uses saved documents.  No API key is accepted or read.

Usage:
  python tools/offline_e2e.py --out /path/to/output
  python tools/offline_e2e.py --out /tmp/ko --company KO --fixtures tests/public_runner/fixtures/report
"""
from __future__ import annotations

import argparse
import gzip
import inspect
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from investmentideas import report_html, report_stage, report_writer  # noqa: E402


TICKERS = ("WMT", "MSFT", "KO", "GOOGL", "AAPL")
RUNS = {
    "WMT": "2026-11-27-WMT-confirm-ef6ca14",
    "MSFT": "2026-11-27-MSFT-approved-edde0a4",
    "KO": "2026-11-27-KO-approved-d22951b",
    "GOOGL": "2026-11-27-GOOGL-confirm-edde0a4",
    "AAPL": "2026-11-27-AAPL-balanced-c1158dc",
}
PEERS = {
    "WMT": ("COST", "KR", "TGT", "DG", "AMZN"),
    "MSFT": ("GOOGL", "ORCL", "CRM", "ADBE"),
    "KO": ("PEP", "KDP", "MNST", "MDLZ"),
    "GOOGL": ("MSFT", "META", "AMZN"),
    "AAPL": ("MSFT", "GOOGL", "DELL", "HPQ"),
}
RUNS_ROOT = Path("/Users/praveenchunduru/Library/CloudStorage/GoogleDrive-p6blue@gmail.com/My Drive/8. Claude/Projects/Investment ideas/IntrinsicValue-runs")
SCRATCH_ROOT = REPO.parent
WRITER_MODEL = "offline/evidence-writer"
REVIEW_MODEL = "offline/report-reviewer"
ERROR_VALUES = {"#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A", "#SPILL!", "#CALC!"}


class CompatibilityError(RuntimeError):
    """A public report interface no longer has the contract this tool uses."""


def _check_interfaces():
    checks = (
        (report_stage.collect_before_plan, {"folder", "state", "ticker", "collector"}),
        (report_stage.run, {"ctx"}),
        (report_writer.exhibit_title, {"record", "claim_text"}),
    )
    for function, required in checks:
        actual = set(inspect.signature(function).parameters)
        if not required <= actual:
            missing = ", ".join(sorted(required - actual))
            raise CompatibilityError(
                "%s public interface changed (missing parameter(s): %s); update tools/offline_e2e.py"
                % (function.__module__ + "." + function.__name__, missing)
            )


def _load(path):
    path = Path(path)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def _fixture_file(folder, name):
    for candidate in (folder / (name + ".json.gz"), folder / (name + ".json")):
        if candidate.is_file():
            return candidate
    return None


def _fixture_documents(root, ticker):
    folder = root / ticker if (root / ticker).is_dir() else root
    needed = ("valuation", "assumptions", "sources", "dossier", "history", "peers", "peers-latest")
    paths = {name: _fixture_file(folder, name) for name in needed}
    missing = [name for name, path in paths.items() if path is None]
    if missing:
        raise FileNotFoundError("fixture %s is missing %s" % (folder, ", ".join(missing)))
    prices = _fixture_file(folder, "prices")
    documents = {name: _load(paths[name]) for name in ("dossier", "history", "peers", "peers-latest")}
    if prices:
        documents["prices"] = _load(prices)
    return folder, paths, documents


def _saved_documents(runs_root, scratch_root, ticker):
    saved = runs_root / RUNS[ticker]
    required = {name: saved / (name + ".json") for name in ("valuation", "assumptions", "sources")}
    workbook = runs_root / "2026-11-28-pipeline-port" / "workbook-proof" / "inputs"
    documents = {
        "dossier": scratch_root / "dossier-proof" / "out" / (ticker + ".json"),
        "history": workbook / (ticker + "-history.json"),
        "peers": workbook / (ticker + "-peers.json"),
        "peers-latest": workbook / (ticker + "-peers-latest.json"),
        "chart": scratch_root / "exhibits-proof" / "data" / ticker / "chart.json",
    }
    absent = [str(path) for path in list(required.values()) + list(documents.values()) if not path.is_file()]
    if absent:
        raise FileNotFoundError("saved offline input(s) missing: " + "; ".join(absent))
    return saved, required, documents


def _copy_run_inputs(paths, target):
    for name in ("valuation", "assumptions", "sources"):
        value = _load(paths[name])
        (target / (name + ".json")).write_text(json.dumps(value, indent=1), encoding="utf-8")


def _directory(ticker):
    names = (ticker,) + PEERS[ticker]
    return {str(index): {"cik_str": index + 1, "ticker": name, "title": name} for index, name in enumerate(names)}


def _claim(record):
    facts = record.get("facts") or []
    ordered = (
        (("change",), lambda f: f.get("kind") == "change" and f.get("direction") in ("up", "down")),
        (("rank",), lambda f: f.get("kind") == "extreme"),
        (("level",), lambda f: f.get("kind") == "level"),
    )
    for (kind,), predicate in ordered:
        fact = next((item for item in facts if item.get("id") and predicate(item)), None)
        if fact:
            if kind == "level" and fact.get("unit") == "pct":
                kind = "share"
            return "%s(%s)" % (kind, fact["id"])
    return "label()"


def _writer_text(folder, ticker):
    """A deterministic report body whose exhibits and words come from the saved catalog."""
    catalog = json.loads((Path(folder) / "exhibits.json").read_text(encoding="utf-8"))
    company = catalog.get("company") or ticker
    records = {row["key"]: row for row in catalog.get("exhibits", []) if row.get("status") == "available"}
    placed = set()

    def exhibit_line(key):
        record = records.get(key)
        if not record or key in placed:
            return []
        placed.add(key)
        return ["", "**Exhibit {%s}. %s**" % (key, _claim(record)), ""]

    summary = exhibit_line("summary")
    sections = [
        ("business", "The business converts customer demand into operating profit"),
        ("record", "The reported record defines the starting point"),
        ("industry", "Peer economics frame the industry comparison"),
        ("advantage", "Returns on capital test the claimed advantage"),
        ("key_variable", "One consistent operating measure anchors the forecast"),
        ("forecast", "The forecast carries the operating assumptions into cash flow"),
        ("value", "The valuation reconciles enterprise value to equity value"),
        ("price", "The market price can be tested against required economics"),
        ("management", "Management evidence belongs beside operating outcomes"),
        ("capital", "Capital allocation connects cash generation and shareholder claims"),
        ("change", "Measured signposts would change the view"),
    ]
    home = report_writer.EXHIBIT_HOMES
    lines = [
        "# %s (%s): the evidence sets the valuation case" % (company, ticker), "",
        "**The answer**", "",
        "> **The saved evidence supports a valuation case that can be checked from the operating record through the model.** The exhibits below carry the measurements.",
        ">", "> **The model and the market price are shown separately.** The financial appendix preserves the reconciliation.",
        "", "[[tiles]]", "", "Four findings support the answer:", "",
        "1. **The business evidence establishes what earns the profit (section 1).** The operating exhibits show the mix.",
        "2. **The record supplies the base rate for the forecast (section 2).** The historical exhibits show the path.",
        "3. **The valuation is tied to explicit model cases (section 7).** The appendix carries the checks.",
        "4. **The signposts make the view testable (section 11).** They identify what would change it.", "",
        "What would change our view (section 11): reported results outside the paths shown by the signposts.", "",
        "[[contents]]", "", "### The debate: whether the operating record supports the forecast", "",
        "**The evidence turns on the operating record and the assumptions carried into value.** The exhibits keep those two bodies of evidence distinct.",
    ] + summary
    definition = "Operating spread means operating profit divided by revenue, measured consistently across the record and forecast."
    for number, (kind, heading) in enumerate(sections, 1):
        lines += ["", "## %d. %s {#%s}" % (number, heading, kind), "", "**%s.**" % heading]
        if kind == "key_variable":
            lines += ["", definition]
        candidates = list(home.get(kind) or ())
        if kind == "management":
            candidates += ["management_pay"]
        selected = 0
        for key in candidates:
            addition = exhibit_line(key)
            if addition:
                lines += addition
                selected += 1
            if selected == 2:
                break
        if not selected:
            unused = next((key for key in records if key not in placed), None)
            if unused:
                lines += exhibit_line(unused)
        lines += [
            "The saved record provides the measurement used here. The exhibit keeps reported history, peer evidence and "
            "forecast assumptions in their stated categories, so an observed result is not presented as an assumption. "
            "The comparison is limited to the periods and companies the cached inputs hold. The conclusion therefore rests "
            "on the displayed evidence, while the model reconciliation remains available in the financial appendix.",
        ]
    lines += ["", "## Appendix A. Evidence map", "", "The report uses only the saved dossier, history, peer comparison and valuation inputs.", "",
              "## Appendix B. Debt, leases and working capital", ""]
    lines += exhibit_line("debt_leases")
    lines += ["", "[[financial-appendix]]", ""]
    data = {"key_variable": {"term": "operating spread", "definition": definition}, "evidence_tables": []}
    return "<<<REPORT\n%s\nREPORT>>>\n<<<DATA\n%s\nDATA>>>\n" % ("\n".join(lines), json.dumps(data))


class FakeCall:
    """The report stage's model-call adapter; it never opens a provider connection."""

    def __init__(self, folder, ticker):
        self.folder = Path(folder)
        self.ticker = ticker
        self.stages = []

    def __call__(self, name, model, prompt, tokens=6000, web=False, prefix=None, reserve_cached=False):
        self.stages.append(name)
        if name.startswith("report_draft"):
            return _writer_text(self.folder, self.ticker)
        if name.startswith("report_fix") or name.startswith("report_edits"):
            return json.dumps({"edits": []})
        if name.startswith("report_review"):
            return json.dumps({"verdict": "pass", "findings": []})
        if name.startswith("report_finding_check"):
            return json.dumps({"checks": []})
        raise RuntimeError("offline fake has no response for model stage %s" % name)


def _soffice():
    found = shutil.which("soffice")
    mac = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    return found or (str(mac) if mac.is_file() else None)


def _xlsx_cells(path):
    """Return {(sheet, ref): (value, formula, error)} using only OOXML."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    rel_id = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    with zipfile.ZipFile(path) as archive:
        book = ET.fromstring(archive.read("xl/workbook.xml"))
        rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        targets = {row.get("Id"): row.get("Target") for row in rels}
        strings = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            strings = ["".join(t.text or "" for t in item.iter(ns + "t")) for item in root]
        result = {}
        for sheet in book.find(ns + "sheets"):
            part = targets[sheet.get(rel_id)].lstrip("/")
            if not part.startswith("xl/"):
                part = "xl/" + part
            for cell in ET.fromstring(archive.read(part)).iter(ns + "c"):
                kind = cell.get("t")
                value_node = cell.find(ns + "v")
                text = value_node.text if value_node is not None else None
                if kind == "s" and text is not None:
                    value = strings[int(text)]
                elif kind == "inlineStr":
                    value = "".join(t.text or "" for t in cell.iter(ns + "t"))
                elif kind in ("str", "e"):
                    value = text
                elif kind == "b":
                    value = text == "1"
                else:
                    try:
                        value = float(text) if text not in (None, "") else None
                    except ValueError:
                        value = text
                result[(sheet.get("name"), cell.get("r"))] = (value, cell.find(ns + "f") is not None, kind == "e")
        return result


def _workbook_check(path, *, recalc=True):
    source = Path(path)
    evaluator = "builder"
    soffice = _soffice() if recalc else None
    if soffice:
        evaluator = "libreoffice"
        with tempfile.TemporaryDirectory(prefix="intrinsicvalue-soffice-") as tmp:
            root = Path(tmp)
            profile = root / "profile"
            converted = root / "converted"
            converted.mkdir()
            command = [soffice, "-env:UserInstallation=" + profile.as_uri(), "--headless", "--convert-to", "xlsx",
                       "--outdir", str(converted), str(source)]
            done = subprocess.run(command, capture_output=True, text=True, timeout=300)
            candidate = converted / source.name
            if done.returncode or not candidate.is_file():
                detail = (done.stderr or done.stdout or "no recalculated workbook was written").strip().splitlines()[-1]
                raise RuntimeError("LibreOffice recalc failed: " + detail[:300])
            cells = _xlsx_cells(candidate)
    else:
        cells = _xlsx_cells(source)
    keys = json.loads(Path(str(source) + ".keys.json").read_text(encoding="utf-8"))
    master_row = (keys.get("SU") or {}).get("master") or keys.get("mrow")
    master = cells.get(("Summary", "E%s" % master_row), (None, False, False))[0]
    errors = sum(1 for value, formula, error in cells.values() if formula and (error or value in ERROR_VALUES))
    return {"master_check": master, "formula_errors": errors, "evaluator": evaluator}


def _pdf_counts(folder):
    pdf = folder / "report.pdf"
    if not pdf.is_file():
        return None, None
    read = report_html.read_print(pdf)
    pages = read.get("pages")
    appendix = min((page for name, page in (read.get("sections") or {}).items()
                    if str(name).startswith(("appendix", "financial"))), default=None)
    return pages, (appendix - 1 if appendix else pages)


def _summarize(ticker, folder, record, seconds, calls, *, recalc=True, requested_pdf=True):
    markdown = (folder / "report.md").read_text(encoding="utf-8")
    checks = json.loads((folder / "report-checks.json").read_text(encoding="utf-8"))
    by_severity = {"blocker": 0, "major": 0, "minor": 0}
    unresolved = 0
    for finding in checks.get("checks") or []:
        count = max(1, len(finding.get("items") or []))
        severity = finding.get("severity")
        if severity in by_severity:
            by_severity[severity] += count
        if finding.get("id") == "number-untraced":
            unresolved += count
    pages, body_pages = _pdf_counts(folder)
    workbook = _workbook_check(folder / "model.xlsx", recalc=recalc)
    failures = []
    title_problems = [problem for title in checks.get("titles") or [] for problem in title.get("problems") or []]
    if any("claim holds only type, facts, variant, precision; not noun" in problem for problem in title_problems):
        failures.append("CompatibilityError: report_writer.exhibit_title passes the obsolete noun field to exhibits.compose_title")
    if requested_pdf and not (folder / "report.pdf").is_file():
        failures.append(record.get("print") or "PDF requested but the report stage did not write report.pdf")
    model = record.get("model") or {}
    if model.get("status") not in (None, "built"):
        failures.append("workbook %s: %s" % (model.get("status"), model.get("reason") or "; ".join(model.get("failing_checks") or [])))
    return {
        "company": ticker,
        "status": " | ".join(failures) if failures else "ok",
        "report_status": record.get("status"),
        "pdf_pages": pages,
        "body_pages": body_pages,
        "exhibits": len(re.findall(r"^\*\*Exhibit \d+\.", markdown, re.M)),
        "charts": len(re.findall(r"^\[\[chart:", markdown, re.M)),
        "tables": len(re.findall(r"^\[\[table:", markdown, re.M)),
        "bold_share": report_html.bold_share(markdown)["share"],
        "free_check_findings": by_severity,
        "unresolved_figures": unresolved,
        "workbook_master_check": workbook["master_check"],
        "workbook_formula_errors": workbook["formula_errors"],
        "workbook_evaluator": workbook["evaluator"],
        "run_seconds": round(seconds, 3),
        "model_calls": calls,
    }


def _failure(ticker, error, seconds):
    return {
        "company": ticker, "status": "%s: %s" % (type(error).__name__, str(error)), "report_status": None,
        "pdf_pages": None, "body_pages": None, "exhibits": 0, "charts": 0, "tables": 0, "bold_share": None,
        "free_check_findings": {"blocker": 0, "major": 0, "minor": 0}, "unresolved_figures": 0,
        "workbook_master_check": None, "workbook_formula_errors": None, "workbook_evaluator": None,
        "run_seconds": round(seconds, 3), "model_calls": [],
    }


def run_one(ticker, out, *, fixtures=None, runs_root=RUNS_ROOT, scratch_root=SCRATCH_ROOT, pdf=True, recalc=True,
            report_cases=True, progress=print):
    started = time.monotonic()
    target = Path(out) / ticker
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    try:
        if fixtures:
            _, paths, documents = _fixture_documents(Path(fixtures), ticker)
        else:
            _, paths, documents = _saved_documents(Path(runs_root), Path(scratch_root), ticker)
        _copy_run_inputs(paths, target)
        state = {"ticker": ticker, "plan_peers": [{"ticker": peer, "reason": "saved comparable company"}
                                                    for peer in PEERS[ticker]]}
        collector = report_stage.SavedCollector(documents, directory=_directory(ticker))
        report_stage.collect_before_plan(target, state, ticker, collector=collector, progress=progress)
        call = FakeCall(target, ticker)
        original_extras = report_stage.workbook_extras
        if not report_cases:
            report_stage.workbook_extras = lambda catalog, valuation, assumptions: ({}, [])
        try:
            record = report_stage.run({
                "folder": target, "state": state, "ticker": ticker,
                "plan": _load(target / "assumptions.json"), "result": _load(target / "valuation.json"),
                "call": call, "strong": WRITER_MODEL, "reviewer": REVIEW_MODEL, "max_revisions": 0,
                "collector": collector, "pdf": bool(pdf), "fonts": False, "progress": progress,
            })
        finally:
            report_stage.workbook_extras = original_extras
        (target / "state.json").write_text(json.dumps(state, indent=1, default=str), encoding="utf-8")
        return _summarize(ticker, target, record, time.monotonic() - started, call.stages, recalc=recalc,
                          requested_pdf=bool(pdf))
    except Exception as error:  # one company's exact failure must not suppress the other four
        return _failure(ticker, error, time.monotonic() - started)


def _display(value):
    return "-" if value is None else str(value)


def markdown_table(rows):
    headings = ("Company", "Status", "PDF/body pages", "Exhibits C/T", "Bold", "Free B/M/m", "Unresolved", "Workbook", "Seconds")
    lines = ["| " + " | ".join(headings) + " |", "|" + "|".join("---" for _ in headings) + "|"]
    for row in rows:
        f = row["free_check_findings"]
        workbook = "%s; %s errors (%s)" % (_display(row["workbook_master_check"]),
                                              _display(row["workbook_formula_errors"]), _display(row["workbook_evaluator"]))
        values = (row["company"], row["status"].replace("|", "\\|"), "%s/%s" % (_display(row["pdf_pages"]), _display(row["body_pages"])),
                  "%s %s/%s" % (row["exhibits"], row["charts"], row["tables"]),
                  "-" if row["bold_share"] is None else "%.1f%%" % (100 * row["bold_share"]),
                  "%s/%s/%s" % (f["blocker"], f["major"], f["minor"]), row["unresolved_figures"], workbook,
                  "%.3f" % row["run_seconds"])
        lines.append("| " + " | ".join(str(value) for value in values) + " |")
    return "\n".join(lines) + "\n"


def _parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, help="output folder for company folders and summaries")
    parser.add_argument("--company", action="append", choices=TICKERS, help="run one or more companies; default: all five")
    parser.add_argument("--fixtures", help="fixture root (used by the focused KO test)")
    parser.add_argument("--runs-root", default=str(RUNS_ROOT), help="root holding the five saved runs")
    parser.add_argument("--scratch-root", default=str(SCRATCH_ROOT), help="root holding cached dossier and price fixtures")
    parser.add_argument("--no-pdf", action="store_true", help="render HTML but do not invoke local Chrome")
    parser.add_argument("--no-soffice", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--base-workbook", action="store_true", help=argparse.SUPPRESS)
    return parser


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        _check_interfaces()
    except CompatibilityError as error:
        print("offline E2E compatibility error: %s" % error, file=sys.stderr)
        return 2
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for ticker in args.company or TICKERS:
        print("[%s] offline report pipeline" % ticker, flush=True)
        rows.append(run_one(ticker, out, fixtures=args.fixtures, runs_root=args.runs_root,
                            scratch_root=args.scratch_root, pdf=not args.no_pdf, recalc=not args.no_soffice,
                            report_cases=not args.base_workbook,
                            progress=lambda message, t=ticker: print("[%s] %s" % (t, message), flush=True)))
    payload = {"schema": "intrinsicvalue.offline-e2e-summary/1", "companies": rows}
    (out / "summary.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    table = markdown_table(rows)
    (out / "summary.md").write_text(table, encoding="utf-8")
    print(table, end="")
    return 0 if all(row["status"] == "ok" for row in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
