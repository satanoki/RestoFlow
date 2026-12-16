import hashlib
import json
import re


BACKEND_PATH = re.compile(r"backend/(?:[A-Za-z0-9_]+/)*[A-Za-z0-9_]+\.py")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def python_path(root, filename):
    path = (root / filename.replace("\\", "/")).resolve()
    relative = path.relative_to(root).as_posix()
    if not BACKEND_PATH.fullmatch(relative):
        raise ValueError("Unexpected Python source path")
    return path, relative


def diagnostic(root, tool, finding, sources):
    path, relative = python_path(root, finding["filename"])
    if tool == "ruff":
        rule = finding["code"]
        severity = finding["severity"]
        start = finding["location"]
        end = finding["end_location"]
        span = [start["row"], start["column"], end["row"], end["column"]]
        details = [finding["name"], finding["message"]]
    else:
        rule = finding["test_id"]
        severity = finding["issue_severity"]
        rows = finding["line_range"]
        span = [finding["line_number"], finding["col_offset"], max(rows), finding["end_col_offset"]]
        details = [finding["test_name"], finding["issue_text"], finding["issue_confidence"], rows]
    if not re.fullmatch(r"[A-Z]+[0-9]+", rule) or severity not in {"error", "warning", "LOW", "MEDIUM", "HIGH"}:
        raise ValueError("Unexpected diagnostic rule or severity")
    if path not in sources:
        sources[path] = path.read_text(encoding="utf-8").splitlines()
    lines = sources[path]
    first, _, last, _ = span
    if not 1 <= first <= last <= len(lines) + 1:
        raise ValueError("Invalid diagnostic source span")
    context = lines[max(0, first - 3):last + 2]
    data = [tool, rule, severity, relative, span, details, context]
    fingerprint = hashlib.sha256(json.dumps(data, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()
    return {"rule": rule, "file": relative, "line": first, "severity": severity, "fingerprint": fingerprint}


def scanner_report(root, tool, report, exit_code):
    if exit_code not in (0, 1):
        raise ValueError("Analyzer execution failed")
    if tool == "ruff":
        findings = report
    else:
        if report["errors"] or not report["metrics"]["_totals"]["loc"]:
            raise ValueError("Bandit reported scan errors or no scanned code")
        findings = report["results"]
    if not isinstance(findings, list) or bool(findings) != (exit_code == 1):
        raise ValueError("Analyzer report disagrees with its exit code")
    sources = {}
    rows = [diagnostic(root, tool, finding, sources) for finding in findings]
    return sorted(rows, key=lambda row: (row["file"], row["line"], row["rule"], row["fingerprint"]))


def compare_findings(reviewed, tool, actual):
    reasons = reviewed["reasons"]
    expected = {}
    for row in reviewed[tool]:
        finding = {key: row[key] for key in ("rule", "file", "line", "severity", "fingerprint")}
        key = finding["fingerprint"]
        if not reasons[row["reason"]] or key in expected:
            raise ValueError("Invalid or duplicate documented diagnostic")
        expected[key] = finding
    seen = {row["fingerprint"]: row for row in actual}
    if len(seen) != len(actual):
        raise ValueError("Duplicate diagnostic in analyzer report")
    return {
        "matched": [row for key, row in seen.items() if expected.get(key) == row],
        "unreviewed": [row for key, row in seen.items() if expected.get(key) != row],
        "stale": [row for key, row in expected.items() if seen.get(key) != row],
    }


def save_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
