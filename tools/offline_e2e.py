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
import os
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

from investmentideas import exhibits, quality, report_html, report_stage, report_writer  # noqa: E402

# The placeholder writer's body is about 1,100 words; the report-length check (quality.REPORT_LENGTH, 4,800 to 6,200
# words, a major finding) is for the real writer. This tool exempts itself from that one check, by name and in its
# summary (``length_check``), rather than write 5,000 words of placeholder prose. Real runs never import this tool, so
# their range is untouched, and nothing else in the checks is relaxed.
LENGTH_EXEMPT = (0, 10 ** 9)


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
# The five saved runs live outside the repository. Point at them with --runs-root or IV_RUNS_ROOT; the default is a
# folder named IntrinsicValue-runs beside the repository.
RUNS_ROOT = Path(os.environ.get("IV_RUNS_ROOT") or (REPO.parent / "IntrinsicValue-runs"))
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


def _with_scope(documents):
    """The saved histories were collected before the scope read existed, and the scope gate stops a history that holds
    none. The five filers are US domestic 10-K operating companies, so the harness states that scope for a saved history
    that has no reading of its own (a reading it holds is kept, so a fixture can plant an out-of-scope one)."""
    documents = dict(documents)
    history = documents.get("history")
    if isinstance(history, (str, Path)):
        history = _load(history)
    if isinstance(history, dict) and "filer_scope" not in history:
        history = dict(history, filer_scope={
            "supported": True, "category": "operating",
            "reasons": ["Saved run from before the scope read existed; the offline harness states a US domestic 10-K operating "
                        "company."], "evidence": {}})
    if history is not None:
        documents["history"] = history
    return documents


def _copy_run_inputs(paths, target):
    for name in ("valuation", "assumptions", "sources"):
        value = _load(paths[name])
        (target / (name + ".json")).write_text(json.dumps(value, indent=1), encoding="utf-8")


def _directory(ticker):
    names = (ticker,) + PEERS[ticker]
    return {str(index): {"cik_str": index + 1, "ticker": name, "title": name} for index, name in enumerate(names)}


def _claim(record):
    """The exhibit's own first claim that composes a title from its facts; a plain level or label if it holds none."""
    candidates = exhibits.candidate_claims(record)
    if candidates:
        claim = candidates[0]["claim"]
        return "%s(%s)" % (claim["type"], ", ".join(claim["facts"]))
    facts = record.get("facts") or []
    fact = next((item for item in facts if item.get("id") and item.get("kind") == "level"), None)
    return "level(%s)" % fact["id"] if fact else "label()"


def _values(folder):
    """The standard method's value per share in the base, pessimistic and optimistic cases, from the saved valuation."""
    scenarios = json.loads((Path(folder) / "valuation.json").read_text(encoding="utf-8")).get("scenarios") or {}
    return {name: scenarios[name]["per_share_value"] for name in ("base", "bear", "bull")}


def _money(value):
    return "$%s" % ("{:,.0f}".format(value) if abs(value) >= 10 else "{:,.2f}".format(value))


# The placeholder writer's prose, in the dialect of house style v0.14: a bold TL;DR, an abstract of 90 to 150 words, plain
# descriptive headings of at most eight words, long-form prose with no bold and no list, the neutral voice, no conclusion
# label, no figure in a sentence but the model's own, no navigation inside a sentence and no coined term.
ABSTRACT = (
    "{company} sells its products and services to customers who can compare them with the offers of competitors, and the "
    "report asks what its share price assumes about the profit the business keeps from each sale. The method is to read the "
    "reported record, set the company beside its peers, state the forecast in the model, and then test the value against the "
    "price. The saved evidence supports a valuation that can be traced from the operating results to the model. The record "
    "and the peer comparison set the base rate for the forecast, and the cases in the model show how far the value moves when "
    "the main assumption changes. The remaining sections set out the business, the evidence, the value and the signposts.")
PROSE = {
    "business": (
        "{company} earns its profit from the products and services it sells and from the way it delivers them to customers. "
        "The business is described here in plain units: what is sold, to whom, through which channels, and what each part of "
        "revenue contributes to operating profit.",
        "The unit that earns the profit is the one the rest of the report measures. Later sections test whether the record "
        "supports the forecast for that unit, so the description stays close to what the filings report."),
    "record": (
        "The reported record sets the starting point for the forecast. It shows how revenue, operating profit and the "
        "expense lines have moved across the years the filings cover, and it shows what the company earned on the capital "
        "it employed.",
        "A forecast that leaves the range of the record needs a stated cause. The exhibits keep reported history apart from "
        "assumptions, so an observed result is not presented as a forecast and a forecast is not presented as a result."),
    "year": (
        "The year so far is read from the latest quarters against the company's own measures. It shows whether the recent "
        "results sit inside the range of the record or outside it.",
        "The comparison is limited to the periods the saved filings hold. Where the latest quarters differ from the forecast, "
        "the difference is a reason to revisit the assumption rather than to explain it away."),
    "industry": (
        "The industry sets the terms on which {company} competes. Peers that sell similar products show what a business of "
        "this kind earns, how much it invests to earn it, and how far the leaders stay ahead of the rest.",
        "The peer figures come from the same filings and the same definitions as the company's own. A gap between the company "
        "and its peers is read as evidence about the business only when the definitions match."),
    "advantage": (
        "An advantage is claimed only where an observable result shows it. The test is whether the company earns more on its "
        "capital than its peers do, and whether it has done so over a period long enough to rule out one good year.",
        "A benefit to customers and a barrier to rivals are shown by a measured result, comparing like with like. Where the "
        "evidence does not separate the company from its peers, the forecast gives no credit for an advantage."),
    "key_variable": (
        "OPERATING_SPREAD_DEFINITION",
        "The forecast turns on this one operating measure, and it is measured the same way for the record, for the peers "
        "and for the forecast.",
        "Every reading of the measure that the evidence holds is placed beside its window and basis. The strongest fact "
        "against the view is stated with the arithmetic done, and the section then says why the view stands or does not."),
    "forecast": (
        "The forecast states what it assumes for growth, margins and the expense lines, and it keeps those assumptions apart "
        "from what results from them. An outcome of the forecast is called an outcome, and an assumption is called an "
        "assumption.",
        "Each scenario is built from the same operating record and differs from the others in a stated assumption. The "
        "forecast carries those assumptions into cash flow, and the model shows the cash flow year by year."),
    "value": (
        "The value per share on the standard method is the base case of the model, with the pessimistic and optimistic cases "
        "beside it. The method discounts the cash flows of the forecast and reconciles enterprise value to equity value.",
        "The method is tested one convention at a time, and each test shows what the value is worth under that convention. "
        "The financial appendix carries the checks that tie the model to the reported statements."),
    "price": (
        "The market price can be read as a statement about the forecast. Solving for the operating profit that the price "
        "needs shows what the market assumes, and the comparison with the record shows how demanding that assumption is.",
        "The gap between the value and the price is split by method, by rates and by operating profit, each from the same "
        "version of the method, so the reader can see which assumption accounts for the difference."),
    "management": (
        "Management evidence belongs beside operating results. The report reads pay, ownership and the board from the proxy "
        "statement, and it sets management's stated targets against what the company delivered.",
        "A target is credited only when the results support it. Incentives are described as the filings describe them, "
        "without a judgment about the people involved."),
    "capital": (
        "Capital allocation connects the cash the business generates to the claims on it. The report follows where the cash "
        "went: investment in the business, dividends, share repurchases and debt.",
        "Share repurchases are read against the values in the model, because a repurchase below value adds to the value of "
        "the remaining shares and a repurchase above value subtracts from it."),
    "change": (
        "The standard method gives a value that the saved evidence supports, and the report compares that value with the "
        "market price in the sections on value and price. The conclusion rests on the operating record, on the peer "
        "comparison and on the forecast in the model.",
        "Reported results outside the paths in the signposts would change the view. Each signpost is an observable condition "
        "with its current reading beside it, and the risks are the events that would move a reading outside its path."),
}
HEADINGS = (
    ("business", "The business and how it earns profit"),
    ("record", "The reported record"),
    ("year", "The year so far"),
    ("industry", "The industry and its peers"),
    ("advantage", "The advantage and its evidence"),
    ("key_variable", "The measure the forecast turns on"),
    ("forecast", "The forecast and what it assumes"),
    ("value", "The value per share"),
    ("price", "What the price assumes"),
    ("management", "Management and the board"),
    ("capital", "Capital allocation"),
    ("change", "What would change the view"),
)


def _writer_text(folder, ticker):
    """A deterministic report body in the house dialect, whose exhibits come from the saved catalog."""
    catalog = json.loads((Path(folder) / "exhibits.json").read_text(encoding="utf-8"))
    company = catalog.get("company") or ticker
    records = {row["key"]: row for row in catalog.get("exhibits", []) if row.get("status") == "available"}
    values = _values(folder)
    base, bear, bull = (_money(values[name]) for name in ("base", "bear", "bull"))
    placed = set()

    def exhibit_line(key):
        record = records.get(key)
        if not record or key in placed:
            return []
        placed.add(key)
        return ["", "**Exhibit {%s}. %s**" % (key, _claim(record)), ""]

    definition = ("Operating spread means operating profit divided by revenue, measured the same way across the record and "
                  "the forecast.")
    lines = [
        "# %s (%s): %s a share on the standard method" % (company, ticker, base), "",
        "> **TL;DR:** **The saved evidence supports a valuation that can be checked from the operating record through the "
        "model.** **The model and the market price are shown apart, so each can be read on its own.** **The base case is "
        "worth %s a share on the standard method.**" % base,
        ">",
        "> The standard method gives %s a share, against %s in the pessimistic case and %s in the optimistic case." % (base, bear, bull),
        "", "[[tiles]]", "", ABSTRACT.format(company=company), "",
        "### The debate: whether the operating record supports the forecast", "",
        "The value turns on whether the operating record supports the forecast carried into the model.", "",
        "[[contents]]",
    ] + exhibit_line("summary")
    home = report_writer.EXHIBIT_HOMES
    headings = dict(HEADINGS)
    for number, (kind, _) in enumerate(HEADINGS, 1):
        lines += ["", "## %d. %s {#%s}" % (number, headings[kind], kind), ""]
        paragraphs = [text.format(company=company) for text in PROSE[kind]]
        paragraphs = [definition if text == "OPERATING_SPREAD_DEFINITION" else text for text in paragraphs]
        lines += [paragraphs[0], ""]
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
        for text in paragraphs[1:]:
            lines += ["", text]
    lines += ["", "## Appendix A. Timeline", "",
              "The saved dossier, history, peer comparison and valuation inputs date each event the report relies on.", "",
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
            return json.dumps({"verdict":"pass","findings":[],"central_weakness":{"claim":"Fixture only. The sales path is uncertain.","computed_effect":"Not computed by the test double.","memo_handles_it":"yes"}})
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
        documents = _with_scope(documents)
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
    quality.REPORT_LENGTH = LENGTH_EXEMPT
    rows = []
    for ticker in args.company or TICKERS:
        print("[%s] offline report pipeline" % ticker, flush=True)
        rows.append(run_one(ticker, out, fixtures=args.fixtures, runs_root=args.runs_root,
                            scratch_root=args.scratch_root, pdf=not args.no_pdf, recalc=not args.no_soffice,
                            report_cases=not args.base_workbook,
                            progress=lambda message, t=ticker: print("[%s] %s" % (t, message), flush=True)))
    payload = {"schema": "intrinsicvalue.offline-e2e-summary/1", "length_check": "exempt: placeholder writer", "companies": rows}
    (out / "summary.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    table = markdown_table(rows)
    (out / "summary.md").write_text(table, encoding="utf-8")
    print(table, end="")
    return 0 if all(row["status"] == "ok" for row in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
