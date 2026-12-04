"""Generate quality baseline metrics for the repository."""

import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

_SUPPRESSION_PARTS = (
    "#" + r"\s*noqa",
    "#" + r"\s*type:\s*ignore",
    r"pragma:\s*no\s*" + "cover",
    "#" + r"\s*pylint:\s*disable",
    "@" + "ts-ignore",
)
SUPPRESSION_PATTERN = re.compile(r"(?:" + "|".join(_SUPPRESSION_PARTS) + ")")
PYTEST_COUNT = re.compile(r"(\d+) (passed|skipped|failed|errors?)\b")
SCAN_TARGETS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("src", ("*.py",)),
    ("tests", ("*.py",)),
    ("evals", ("*.py",)),
    ("scripts", ("*.py",)),
    ("web", ("*.js", "*.ts")),
)


def _run_tool(
    cmd: list[str], repo_root: Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a repository CLI tool and capture text output."""
    return subprocess.run(cmd, cwd=repo_root, capture_output=True, text=True, env=env, check=False)


def _parse_pytest_counts(stdout: str) -> tuple[int, int]:
    """Read passed and skipped counts from the pytest summary line."""
    lines = [line for line in stdout.splitlines() if PYTEST_COUNT.search(line)]
    summary = lines[-1] if lines else ""
    counts = {kind: int(number) for number, kind in PYTEST_COUNT.findall(summary)}
    return counts.get("passed", 0), counts.get("skipped", 0)


def _read_coverage_percent(cov_json_path: Path) -> float:
    """Read rounded coverage percentage from pytest-cov JSON report."""
    if not cov_json_path.exists():
        raise RuntimeError("coverage json report was not generated.")
    raw_cov: object = json.loads(cov_json_path.read_text(encoding="utf-8"))
    if not isinstance(raw_cov, dict):
        raise RuntimeError("Expected a JSON object from coverage report.")
    totals: object = raw_cov.get("totals", {})
    if not isinstance(totals, dict):
        return 0.0
    raw_pct: object = totals.get("percent_covered", 0.0)
    if not isinstance(raw_pct, int | float) or isinstance(raw_pct, bool):
        return 0.0
    return round(float(raw_pct), 1)


def _count_dir_suppressions(dir_path: Path, globs: tuple[str, ...]) -> int:
    """Count suppression markers in files matching the given globs under dir_path."""
    if not dir_path.exists():
        return 0
    total = 0
    for glob_pattern in globs:
        for file_path in dir_path.rglob(glob_pattern):
            text = file_path.read_text(encoding="utf-8", errors="ignore")
            total += len(SUPPRESSION_PATTERN.findall(text))
    return total


def measure_ruff(repo_root: Path) -> int:
    """Measure total ruff lint and format problems."""
    lint_proc = _run_tool(
        [sys.executable, "-m", "ruff", "check", ".", "--output-format=json"], repo_root
    )
    if lint_proc.returncode not in (0, 1):
        raise RuntimeError(
            f"ruff check failed with code {lint_proc.returncode}:\n{lint_proc.stderr}"
        )
    try:
        raw_data: object = json.loads(lint_proc.stdout) if lint_proc.stdout.strip() else []
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Failed to parse ruff output: {exc}") from exc
    if not isinstance(raw_data, list):
        raise RuntimeError("Expected a JSON list from ruff check output.")

    fmt_proc = _run_tool([sys.executable, "-m", "ruff", "format", "--check", "."], repo_root)
    if fmt_proc.returncode not in (0, 1):
        raise RuntimeError(
            f"ruff format --check failed ({fmt_proc.returncode}):\n{fmt_proc.stderr}"
        )
    format_problems = 1 if fmt_proc.returncode != 0 else 0
    return len(raw_data) + format_problems


def measure_mypy(repo_root: Path) -> int:
    """Measure number of mypy type check errors."""
    proc = _run_tool([sys.executable, "-m", "mypy"], repo_root)
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"mypy failed with code {proc.returncode}:\n{proc.stderr}")
    error_lines = [line for line in proc.stdout.splitlines() if ": error:" in line]
    if proc.returncode == 1 and not error_lines:
        raise RuntimeError(f"mypy exited with code 1 but no error lines found:\n{proc.stdout}")
    return len(error_lines)


def measure_tests_and_coverage(repo_root: Path) -> tuple[int, int, float]:
    """Measure tests passed, tests skipped, and coverage percent using pytest."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        cov_json_path = tmp_path / "coverage.json"
        env = os.environ.copy()
        env["COVERAGE_FILE"] = str(tmp_path / ".coverage")
        cmd = [
            sys.executable,
            "-m",
            "pytest",
            "--cov=video_ad_director",
            f"--cov-report=json:{cov_json_path}",
            "-q",
        ]
        proc = _run_tool(cmd, repo_root, env=env)
        (repo_root / ".coverage").unlink(missing_ok=True)
        if proc.returncode != 0:
            raise RuntimeError(
                f"pytest suite must be green ({proc.returncode}):\n{proc.stdout}\n{proc.stderr}"
            )
        passed_count, skipped_count = _parse_pytest_counts(proc.stdout)
        return passed_count, skipped_count, _read_coverage_percent(cov_json_path)


def measure_suppressions(repo_root: Path) -> int:
    """Count suppression markers across Python and web source directories."""
    return sum(
        _count_dir_suppressions(repo_root / target_dir, globs) for target_dir, globs in SCAN_TARGETS
    )


def measure_quality(repo_root: Path) -> dict[str, int | float | str]:
    """Measure all 6 quality ratchet metrics and record the generation date."""
    tests_passed, tests_skipped, coverage_percent = measure_tests_and_coverage(repo_root)
    return {
        "ruff_problems": measure_ruff(repo_root),
        "mypy_errors": measure_mypy(repo_root),
        "tests_passed": tests_passed,
        "tests_skipped": tests_skipped,
        "coverage_percent": coverage_percent,
        "suppressions": measure_suppressions(repo_root),
        "generated_at": date.today().isoformat(),
    }


def main() -> None:
    """Measure quality metrics and record baseline to quality-baseline.json."""
    print("Measuring repository quality metrics...")
    metrics = measure_quality(REPO_ROOT)
    baseline_path = REPO_ROOT / "quality-baseline.json"
    baseline_path.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    print(f"Recorded quality baseline to {baseline_path}:")
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
