import re
from html import escape

from lab4_diagnostics import python_path, read_json, save_json


ADVISORY_ID = re.compile(r"(?:CVE-\d{4}-\d+|PYSEC-\d{4}-\d+|GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4})")
COVERAGE_METRICS = (
    "num_statements", "covered_lines", "missing_lines",
    "num_branches", "covered_branches", "missing_branches", "percent_covered",
)


def audit_summary(report, package_manager):
    if package_manager == "pip":
        dependencies = report["dependencies"]
        if not dependencies or any("skip_reason" in package for package in dependencies):
            raise ValueError("Python dependency audit is incomplete")
        advisories = [str(item["id"]) for package in dependencies for item in package["vulns"]]
        return {
            "packages": len(dependencies),
            "advisories": len(advisories),
            "ids": sorted({identifier for identifier in advisories if ADVISORY_ID.fullmatch(identifier)}),
        }
    if "error" in report:
        raise ValueError("npm audit reported an error")
    metadata = report["metadata"]
    packages = metadata["dependencies"]["total"]
    advisories = metadata["vulnerabilities"]["total"]
    if type(packages) is not int or packages <= 0 or type(advisories) is not int or advisories < 0:
        raise ValueError("npm audit is incomplete")
    return {"packages": packages, "advisories": advisories}


def write_coverage_artifacts(root, report_path, destination):
    def metrics(section):
        counts = {key: section[key] for key in COVERAGE_METRICS}
        if any(type(value) not in (int, float) or not 0 <= value < float("inf") for value in counts.values()):
            raise ValueError("Invalid coverage metrics")
        return counts

    report = read_json(report_path)
    totals = metrics(report["totals"])
    files = {}
    for filename, entry in report["files"].items():
        _, relative = python_path(root, filename)
        if not relative.startswith("backend/restaurant/") or relative in files:
            raise ValueError("Unexpected coverage source")
        files[relative] = metrics(entry["summary"])
    if not files or not totals["num_statements"]:
        raise ValueError("Empty coverage report")
    save_json(destination / "coverage.json", {"totals": totals, "files": files})
    rows = []
    for name, counts in [("TOTAL", totals), *sorted(files.items())]:
        rows.append(
            f"<tr><th scope='row'>{escape(name)}</th>"
            f"<td>{counts['covered_lines']}/{counts['num_statements']}</td>"
            f"<td>{counts['covered_branches']}/{counts['num_branches']}</td>"
            f"<td>{counts['percent_covered']:.2f}%</td></tr>"
        )
    (destination / "coverage.html").write_text(
        "<!doctype html><html lang='en'><meta charset='utf-8'><title>RestoFlow coverage</title>"
        "<style>body{font:16px system-ui;margin:2rem}th,td{padding:.35rem .7rem;border-bottom:1px solid #ccc}"
        "th{text-align:left}td{text-align:right}</style>"
        "<h1>RestoFlow backend coverage</h1><p>Required coverage: 60%. "
        "This report contains metrics without source text.</p><table><thead>"
        "<tr><th>File</th><th>Lines</th><th>Branches</th><th>Coverage</th></tr></thead><tbody>"
        + "".join(rows) + "</tbody></table></html>\n", encoding="utf-8",
    )
