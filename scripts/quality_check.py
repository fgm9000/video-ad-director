"""Check current repository quality against quality-baseline.json ratchet."""

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.quality_baseline import measure_quality

HIGHER_IS_WORSE = ("ruff_problems", "mypy_errors", "tests_skipped", "suppressions")
LOWER_IS_WORSE = ("tests_passed", "coverage_percent")


def _load_baseline(baseline_path: Path) -> dict[str, object] | None:
    """Load quality-baseline.json and validate its top-level structure."""
    if not baseline_path.exists():
        print(f"Error: {baseline_path} not found. Run scripts/quality_baseline.py first.")
        return None
    try:
        raw_data: object = json.loads(baseline_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"Error reading {baseline_path}: {exc}")
        return None
    if not isinstance(raw_data, dict):
        print(f"Error reading {baseline_path}: expected JSON object.")
        return None
    return {str(key): value for key, value in raw_data.items()}


def _as_number(value: object) -> int | float | None:
    """Return numeric metric value if valid, else None."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return value


def _evaluate_metric(key: str, base_val: int | float, curr_val: int | float) -> str:
    """Classify a metric transition as OK, WORSENED, or IMPROVED."""
    if curr_val == base_val:
        return "OK"
    is_worsened = curr_val > base_val if key in HIGHER_IS_WORSE else curr_val < base_val
    return "WORSENED" if is_worsened else "IMPROVED"


def _compare_metrics(
    baseline: dict[str, object], current: dict[str, int | float | str]
) -> tuple[list[str], list[str]] | None:
    """Compare all ratchet metrics and print summary table."""
    worsened: list[str] = []
    improved: list[str] = []
    print("\n--- Quality Ratchet Verification ---")
    for key in (*HIGHER_IS_WORSE, *LOWER_IS_WORSE):
        base_val = _as_number(baseline.get(key))
        curr_val = _as_number(current.get(key))
        if base_val is None or curr_val is None:
            print(f"Error: Missing or invalid metric '{key}' in baseline or current.")
            return None
        delta = (
            round(curr_val - base_val, 1) if isinstance(curr_val, float) else curr_val - base_val
        )
        delta_str = f"+{delta}" if delta > 0 else str(delta)
        status = _evaluate_metric(key, base_val, curr_val)
        if status == "WORSENED":
            worsened.append(key)
        elif status == "IMPROVED":
            improved.append(key)
        print(f"  {key:<18}: {base_val} -> {curr_val} ({delta_str}) [{status}]")
    print("------------------------------------\n")
    return worsened, improved


def check_quality() -> int:
    """Compare measured quality against quality-baseline.json and enforce strict ratchet."""
    baseline = _load_baseline(REPO_ROOT / "quality-baseline.json")
    if baseline is None:
        return 1
    current = measure_quality(REPO_ROOT)
    comparison = _compare_metrics(baseline, current)
    if comparison is None:
        return 1
    worsened, improved = comparison

    curr_cov = _as_number(current.get("coverage_percent"))
    curr_supp = _as_number(current.get("suppressions"))
    if curr_cov is None or curr_cov < 100.0:
        print(f"Quality ratchet failed: coverage {curr_cov} is below 100.0.", file=sys.stderr)
        return 1
    if curr_supp is None or curr_supp != 0:
        print(
            f"Quality ratchet failed: suppressions must be 0, found {curr_supp}.", file=sys.stderr
        )
        return 1
    if worsened:
        print("Quality ratchet failed: metric regression detected.", file=sys.stderr)
        for key in worsened:
            print(f"  - {key}: baseline {baseline[key]} -> current {current[key]}", file=sys.stderr)
        return 1
    if improved:
        print(
            f"Metric {improved[0]} improved: run 'uv run python scripts/quality_baseline.py' "
            "and commit the updated quality-baseline.json to tighten the ratchet.",
            file=sys.stderr,
        )
        return 1
    print("Quality ratchet passed: all metrics match quality-baseline.json exactly.")
    return 0


def main() -> None:
    """Execute quality check."""
    sys.exit(check_quality())


if __name__ == "__main__":
    main()
