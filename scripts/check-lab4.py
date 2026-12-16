import argparse
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import sysconfig
from pathlib import Path

from lab4_artifacts import audit_summary, write_coverage_artifacts
from lab4_diagnostics import compare_findings, read_json, save_json, scanner_report

ROOT = Path(__file__).resolve().parents[1]
REVIEWED = Path(__file__).with_name("lab4-reviewed-diagnostics.json")


def run(name, command, artifacts, environment=None, *, report=None):
    log = artifacts / f"{name}.log"
    print(f"Running {name} ...", flush=True)
    with log.open("wb") as stream:
        try:
            if report is None:
                result = subprocess.run(
                    command, cwd=ROOT, env=environment, stdout=stream, stderr=subprocess.STDOUT, check=False,
                )
            else:
                with report.open("wb") as output:
                    result = subprocess.run(
                        command, cwd=ROOT, env=environment, stdout=output, stderr=stream, check=False,
                    )
            status = result.returncode
        except OSError as error:
            stream.write(f"{error}\n".encode())
            status = 1
    print(f"{name}: exit {status} ({log.relative_to(ROOT)})", flush=True)
    return status


def successful_tests(log, reporter):
    if reporter == "unittest":
        summary = re.search(r"^Ran (\d+) tests? in [^\n]+\n+OK[ \t]*$", log, flags=re.MULTILINE)
        return int(summary[1]) if summary else 0

    fields = re.findall(r"^# (tests|pass|fail|cancelled|skipped|todo)[ \t]+(\d+)[ \t]*$", log, flags=re.MULTILINE)
    counts = {name: int(value) for name, value in fields}
    if len(fields) != 6 or len(counts) != 6:
        return 0
    if counts["pass"] != counts["tests"] or any(counts[key] for key in ("fail", "cancelled", "skipped", "todo")):
        return 0
    return counts["pass"]


def require_tests(artifacts, name, reporter, results):
    if results[name]:
        return
    log = (artifacts / f"{name}.log").read_text(encoding="utf-8", errors="replace")
    passed = successful_tests(log, reporter)
    if not passed:
        print(f"{name}: expected successful tests and no skipped or todo cases", file=sys.stderr)
        results[name] = 1
    else:
        print(f"{name}: {passed} tests passed", flush=True)


def require_coverage(artifacts, results):
    try:
        totals = read_json(artifacts / "coverage.json")["totals"]
        counts = [totals[key] for key in ("covered_lines", "num_statements", "covered_branches", "num_branches")]
        if any(type(value) is not int or value < 0 for value in counts):
            raise ValueError("Invalid coverage counts")
        lines, statements, branches, total_branches = counts
        if not statements or lines > statements or branches > total_branches:
            raise ValueError("Invalid coverage totals")
    except (KeyError, OSError, TypeError, ValueError):
        print("Coverage threshold: coverage counts could not be verified", file=sys.stderr)
        results["coverage-threshold"] = 1
        return
    covered, total = lines + branches, statements + total_branches
    results["coverage-threshold"] = int(covered * 100 < total * 60)
    print(f"Coverage threshold: {covered}/{total} covered, minimum 60%", flush=True)


def project_is_unused(project, artifacts):
    queries = (
        ("ps", ["ps", "-a", "--filter", f"label=com.docker.compose.project={project}", "--format", "{{.Names}}"]),
        ("network", ["network", "ls", "--filter", f"label=com.docker.compose.project={project}", "--format", "{{.Name}}"]),
        ("volume", ["volume", "ls", "--filter", f"name=^{project}_postgres_data$", "--format", "{{.Name}}"]),
    )
    for resource, query in queries:
        log = artifacts / f"postgres-preflight-{resource}.log"
        status = run(log.stem, ["docker", *query], artifacts)
        if status or log.read_text(encoding="utf-8").strip():
            return False
    return True


def backend_checks(artifacts, project, results):
    if not project_is_unused(project, artifacts):
        print(f"Cannot confirm that project {project} is unused.", file=sys.stderr)
        results["postgres"] = 1
        return
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    env_file = artifacts / "compose.env"
    env_file.touch()
    environment = {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": "restoflow.settings_postgres",
        "RESTOFLOW_DJANGO_SECRET_KEY": secrets.token_hex(32),
        "RESTOFLOW_PG_PASSWORD": secrets.token_hex(32),
        "RESTOFLOW_PG_PORT": str(port),
        "RESTOFLOW_RACE_REPEATS": "1",
        "COVERAGE_FILE": str(artifacts / ".coverage"),
        "PYTHONIOENCODING": "utf-8",
    }
    compose = ["docker", "compose", "--env-file", str(env_file), "-p", project, "-f", "compose.postgres.yml"]
    config = ["--rcfile=backend/.coveragerc"]
    coverage = [sys.executable, "-B", "-m", "coverage"]
    try:
        results["postgres"] = run("postgres", [*compose, "up", "-d", "--wait", "postgres"], artifacts, environment)
        if results["postgres"]:
            return
        results["postgres-version"] = run(
            "postgres-version", [*compose, "exec", "-T", "postgres", "postgres", "--version"], artifacts, environment,
        )
        results["backend"] = run(
            "backend",
            [*coverage, "run", *config, "backend/manage.py", "test", "restaurant", "--noinput", "--verbosity", "2"],
            artifacts,
            environment,
        )
        require_tests(artifacts, "backend", "unittest", results)
        if (artifacts / ".coverage").is_file():
            for name, args in (
                ("coverage", ["report", *config]),
                ("coverage-html", ["html", *config, "--directory", str(artifacts / "htmlcov")]),
                ("coverage-json", ["json", *config, "-o", str(artifacts / "coverage.json")]),
            ):
                results[name] = run(name, [*coverage, *args], artifacts, environment)
            require_coverage(artifacts, results)
        else:
            results["coverage"] = 1
    finally:
        results["postgres-stop"] = run("postgres-stop", [*compose, "stop", "postgres"], artifacts, environment)


def analyze_sources(artifacts, tools_python, results):
    commands = {
        "ruff": ["check", "--isolated", "--no-cache", "--output-format", "json", "--output-file"],
        "bandit": ["-r", "backend", "-f", "json", "-o"],
    }
    summary = {}
    for tool, cli in commands.items():
        report = artifacts / f"{tool}.json"
        command = [tools_python, "-B", "-m", tool, *cli, str(report)]
        if tool == "ruff":
            command.append("backend")
        status = run(tool, command, artifacts)
        try:
            findings = scanner_report(ROOT, tool, read_json(report), status)
            comparison = compare_findings(read_json(REVIEWED), tool, findings)
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            print(f"{tool}: analyzer report could not be verified", file=sys.stderr)
            summary[tool] = {"error": "Invalid analyzer output or reviewed list"}
            results[tool] = 1
            continue
        summary[tool] = comparison
        results[tool] = int(bool(comparison["unreviewed"] or comparison["stale"]))
        print(f"{tool}: {len(comparison['matched'])} reviewed, "
              f"{len(comparison['unreviewed'])} unreviewed, {len(comparison['stale'])} stale", flush=True)
    return summary


def audit_dependencies(artifacts, tools_python, npm, results):
    installed = sorted({sysconfig.get_path(name) for name in ("platlib", "purelib")})
    locations = [part for path in installed for part in ("--path", path)]
    pip = [tools_python, "-B", "-m", "pip_audit", "--progress-spinner", "off", "--timeout", "15",
           "--cache-dir", str(artifacts / "pip-audit-cache"), "--format", "json"]
    npm_audit = [npm, "--prefix", "frontend", "audit", "--json", "--registry=https://registry.npmjs.org"]
    audits = {
        "pip-audit-installed": ("pip", [*pip, *locations], False),
        "pip-audit-compose": ("pip", [*pip, "--no-deps", "--disable-pip", "-r", "backend/requirements-compose.txt"], False),
        "npm-audit": ("npm", npm_audit, True),
    }
    summary = {}
    for name, (manager, command, stdout) in audits.items():
        report = artifacts / f"{name}.json"
        if stdout:
            status = run(name, command, artifacts, report=report)
        else:
            status = run(name, [*command, "--output", str(report)], artifacts)
        try:
            audit = audit_summary(read_json(report), manager)
            if status not in (0, 1) or bool(audit["advisories"]) != (status == 1):
                raise ValueError("Audit report disagrees with its exit code")
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            print(f"{name}: dependency audit could not be verified", file=sys.stderr)
            summary[name] = {"error": "Invalid or incomplete dependency audit"}
            results[name] = 1
            continue
        summary[name] = audit
        results[name] = status
    return summary


def tools_interpreter(path):
    return str(Path(path).absolute())


def main():
    parser = argparse.ArgumentParser(description="Run local RestoFlow Lab 4 checks.")
    parser.add_argument("--tools-python", default=sys.executable, help="Python with Ruff, Bandit and pip-audit installed")
    parser.add_argument("--ci-artifacts", type=Path, help="Write shareable reports without source or raw logs")
    args = parser.parse_args()
    node = shutil.which("node")
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not node or not npm:
        parser.error("Node.js and npm must be available on PATH")
    tools_python = tools_interpreter(args.tools_python)
    run_id = secrets.token_hex(6)
    project = f"restoflow-lab4-{run_id}"
    artifacts = ROOT / ".local-compose" / "lab4" / run_id
    artifacts.mkdir(parents=True)
    print(f"PostgreSQL project: {project}. Reports: {artifacts.relative_to(ROOT)}", flush=True)

    results = {}
    results["diagnostic-tests"] = run(
        "diagnostic-tests",
        [sys.executable, "-B", "-m", "unittest", "discover", "-s", "scripts", "-p", "test_lab4_diagnostics.py"],
        artifacts,
    )
    require_tests(artifacts, "diagnostic-tests", "unittest", results)
    backend_checks(artifacts, project, results)
    tests = [str(path.relative_to(ROOT)) for path in sorted((ROOT / "frontend" / "tests").glob("*.test.cjs"))]
    if not tests:
        print("No client regression files were found.", file=sys.stderr)
        results["frontend-tests"] = 1
    else:
        results["frontend-tests"] = run("frontend-tests", [node, "--test", "--test-reporter=tap", *tests], artifacts)
        require_tests(artifacts, "frontend-tests", "tap", results)
    for task in ("typecheck", "build"):
        results[task] = run(task, [npm, "--prefix", "frontend", "run", task], artifacts)
    diagnostics = analyze_sources(artifacts, tools_python, results)
    audits = audit_dependencies(artifacts, tools_python, npm, results)
    save_json(artifacts / "diagnostics-summary.json", diagnostics)
    save_json(artifacts / "audit-summary.json", audits)
    if args.ci_artifacts:
        destination = args.ci_artifacts.resolve()
        destination.mkdir(parents=True, exist_ok=True)
        save_json(destination / "diagnostics.json", diagnostics)
        save_json(destination / "dependency-audit.json", audits)
        try:
            write_coverage_artifacts(ROOT, artifacts / "coverage.json", destination)
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            print("Shareable coverage report could not be generated", file=sys.stderr)
            results["coverage-artifact"] = 1
        save_json(destination / "results.json", results)
    return int(any(results.values()))


if __name__ == "__main__":
    sys.exit(main())
