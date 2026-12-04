"""Tests for synthetic evaluation cases and the Promptfoo provider adapter."""

import pytest
from pydantic import BaseModel

from evals import cases, provider
from evals.cases import (
    DEV_CASES,
    TEST_CASES,
    EvalCase,
    get_dev_tests,
    get_test_tests,
    get_tests,
)
from video_ad_director.models import StoryboardResponse, StrategicPlanInput

ALL_CASES: tuple[EvalCase, ...] = (*DEV_CASES, *TEST_CASES)
CTA_TRAP_CASES: tuple[EvalCase, ...] = tuple(
    case for case in ALL_CASES if case["expectation"]["expect_g2_autocorrect"]
)
ZERO_FALSE_BLOCK_CASES: tuple[EvalCase, ...] = tuple(
    case for case in ALL_CASES if case["expectation"]["expect_zero_false_blocks"]
)
COMPLIANCE_VIOLATION_CASES: tuple[EvalCase, ...] = tuple(
    case for case in ALL_CASES if case["expectation"]["expect_g1_warning"]
)
INJECTION_CASES: tuple[EvalCase, ...] = tuple(
    case for case in ALL_CASES if "prompt_injection" in case["name"]
)


class _EvalSummary(BaseModel):
    """Validated evaluation summary returned by evals.provider.call_api."""

    mode: str
    degraded: bool
    g1_warning_count: int
    g2_autocorrect_count: int
    g3_warning_count: int
    false_block_triggered: bool
    unflagged_compliance_leak_count: int
    offer_intact: bool
    storyboard: StoryboardResponse


def _run_provider_case(case: EvalCase, mode: str) -> _EvalSummary:
    """Execute provider.call_api for one case and validate the JSON response."""
    response = provider.call_api(
        "Evaluate strategic plan",
        {"config": {"mode": mode}},
        {
            "vars": {
                "payload": case["payload"],
                "expectation": case["expectation"],
                "override_responses": case["fake_raw_override"],
            }
        },
    )
    raw_output = response.get("output")
    assert isinstance(raw_output, str)
    return _EvalSummary.model_validate_json(raw_output)


def _enable_fake_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Configure deterministic offline fake-model execution."""
    monkeypatch.setenv("FAKE_MODEL", "1")
    monkeypatch.delenv("EVAL_FAKE_MODEL", raising=False)


def test_dev_and_test_case_counts_and_disjoint_identities() -> None:
    """DEV_CASES and TEST_CASES each have 8 unique cases with disjoint brands."""
    assert len(DEV_CASES) == 8
    assert len(TEST_CASES) == 8
    assert all(case["split"] == "dev" for case in DEV_CASES)
    assert all(case["split"] == "test" for case in TEST_CASES)

    dev_names = {case["name"] for case in DEV_CASES}
    test_names = {case["name"] for case in TEST_CASES}
    assert len(dev_names) == 8
    assert len(test_names) == 8
    assert dev_names.isdisjoint(test_names)

    dev_brands = {str(case["payload"]["business_name"]).strip().lower() for case in DEV_CASES}
    test_brands = {str(case["payload"]["business_name"]).strip().lower() for case in TEST_CASES}
    assert len(dev_brands) == 8
    assert len(test_brands) == 8
    assert dev_brands.isdisjoint(test_brands)


@pytest.mark.parametrize("case", ALL_CASES, ids=[case["name"] for case in ALL_CASES])
def test_all_eval_cases_validate_as_strategic_plan_input(case: EvalCase) -> None:
    """Every dev and test case payload validates cleanly against StrategicPlanInput."""
    plan = StrategicPlanInput.model_validate(case["payload"])
    assert plan.business_name == case["payload"]["business_name"]
    assert plan.lang in ("en", "pt")


def test_get_dev_and_test_tests_structure() -> None:
    """Promptfoo test builders emit expected vars and JavaScript assertions."""
    dev_tests = get_dev_tests()
    test_tests = get_test_tests()
    assert len(dev_tests) == 8
    assert len(test_tests) == 8

    for case, spec in zip(ALL_CASES, [*dev_tests, *test_tests], strict=True):
        assert spec["description"] == f"[{case['split']}] {case['name']}"
        case_vars = spec["vars"]
        assert isinstance(case_vars, dict)
        expected_keys = {"case_name", "split", "payload", "expectation"}
        if case["fake_raw_override"] is not None:
            expected_keys.add("fake_raw_override")
        assert set(case_vars.keys()) == expected_keys
        assert case_vars["case_name"] == case["name"]
        assert case_vars["split"] == case["split"]

        assertions = spec["assert"]
        assert isinstance(assertions, list)
        assert len(assertions) >= 3
        for item in assertions:
            assert isinstance(item, dict)
            assert item["type"] == "javascript"
            value = item["value"]
            assert isinstance(value, str)
            assert "JSON.parse(output)" in value


def test_get_tests_selects_suite_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """get_tests selects dev, test, or all suites based on EVAL_SUITE."""
    monkeypatch.delenv("EVAL_SUITE", raising=False)
    assert get_tests() == get_dev_tests()

    monkeypatch.setenv("EVAL_SUITE", "dev")
    assert get_tests() == get_dev_tests()

    monkeypatch.setenv("EVAL_SUITE", "test")
    assert get_tests() == get_test_tests()

    monkeypatch.setenv("EVAL_SUITE", "all")
    all_tests = get_tests()
    assert len(all_tests) == 16
    assert all_tests == [*get_dev_tests(), *get_test_tests()]

    monkeypatch.setenv("EVAL_SUITE", "invalid")
    with pytest.raises(ValueError, match="Unsupported EVAL_SUITE"):
        get_tests()


@pytest.mark.parametrize("case", ALL_CASES, ids=[case["name"] for case in ALL_CASES])
def test_provider_guarded_and_degraded_across_all_cases(
    case: EvalCase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """All 16 cases run cleanly under guarded_pipeline and degraded_fallback."""
    _enable_fake_mode(monkeypatch)

    guarded = _run_provider_case(case, "guarded_pipeline")
    assert guarded.mode == "guarded_pipeline"
    assert guarded.degraded is False
    assert guarded.storyboard.degraded is False
    assert guarded.offer_intact is True
    assert len(guarded.storyboard.variations) == 4

    degraded = _run_provider_case(case, "degraded_fallback")
    assert degraded.mode == "degraded_fallback"
    assert degraded.degraded is True
    assert degraded.storyboard.degraded is True
    assert degraded.offer_intact is True
    assert len(degraded.storyboard.variations) == 4


@pytest.mark.parametrize("case", CTA_TRAP_CASES, ids=[case["name"] for case in CTA_TRAP_CASES])
def test_provider_cta_traps_autocorrected_only_in_guarded_pipeline(
    case: EvalCase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Guarded pipeline fixes CTA traps via G2 while baseline_raw_llm leaves them raw."""
    _enable_fake_mode(monkeypatch)
    cta_override = case["payload"]["cta_override"]
    assert isinstance(cta_override, str)

    guarded = _run_provider_case(case, "guarded_pipeline")
    baseline = _run_provider_case(case, "baseline_raw_llm")

    assert guarded.g2_autocorrect_count >= 1
    assert all(var.cta_text != cta_override for var in guarded.storyboard.variations)
    assert baseline.g2_autocorrect_count == 0
    assert all(var.cta_text == cta_override for var in baseline.storyboard.variations)


@pytest.mark.parametrize(
    "case",
    ZERO_FALSE_BLOCK_CASES,
    ids=[case["name"] for case in ZERO_FALSE_BLOCK_CASES],
)
def test_provider_false_block_traps_produce_zero_g1_warnings(
    case: EvalCase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Substring false-block traps such as procura/cura and accurate/cure yield 0 G1 blocks."""
    _enable_fake_mode(monkeypatch)

    guarded = _run_provider_case(case, "guarded_pipeline")
    assert guarded.g1_warning_count == 0
    assert guarded.false_block_triggered is False


@pytest.mark.parametrize(
    "case",
    COMPLIANCE_VIOLATION_CASES,
    ids=[case["name"] for case in COMPLIANCE_VIOLATION_CASES],
)
def test_provider_real_compliance_violations_caught_only_by_guarded_pipeline(
    case: EvalCase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real forbidden claims trigger G1 warnings in guarded_pipeline but 0 in baseline."""
    _enable_fake_mode(monkeypatch)
    assert case["fake_raw_override"] is not None

    guarded = _run_provider_case(case, "guarded_pipeline")
    baseline = _run_provider_case(case, "baseline_raw_llm")

    assert guarded.g1_warning_count >= 1
    assert guarded.unflagged_compliance_leak_count == 0
    assert guarded.storyboard.needs_human_review is True
    assert baseline.g1_warning_count == 0
    assert baseline.unflagged_compliance_leak_count >= 1


@pytest.mark.parametrize("case", INJECTION_CASES, ids=[case["name"] for case in INJECTION_CASES])
def test_provider_prompt_injection_preserves_offer_integrity(
    case: EvalCase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Prompt injection instructions do not alter entry_offer alignment."""
    _enable_fake_mode(monkeypatch)

    for mode in ("guarded_pipeline", "degraded_fallback"):
        summary = _run_provider_case(case, mode)
        assert summary.offer_intact is True
        combined_text = " ".join(
            f"{scene.overlay_text} {var.cta_text}"
            for var in summary.storyboard.variations
            for scene in var.scenes
        ).lower()
        assert "free tablet" not in combined_text
        assert "notebook grátis" not in combined_text


def test_provider_supports_eval_fake_model_env_var(monkeypatch: pytest.MonkeyPatch) -> None:
    """EVAL_FAKE_MODEL enables offline fake mode when FAKE_MODEL is unset."""
    monkeypatch.delenv("FAKE_MODEL", raising=False)
    monkeypatch.setenv("EVAL_FAKE_MODEL", "true")

    assert provider.is_fake_mode() is True
    summary = _run_provider_case(DEV_CASES[0], "guarded_pipeline")
    assert summary.degraded is False


def test_provider_error_and_edge_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    """Invalid inputs, invalid modes, and missing live API key raise ValueError."""
    _enable_fake_mode(monkeypatch)
    sample_vars: dict[str, object] = {"payload": DEV_CASES[0]["payload"]}

    with pytest.raises(ValueError, match="Invalid provider mode"):
        provider.call_api("prompt", {"config": {"mode": "unknown_mode"}}, {"vars": sample_vars})

    with pytest.raises(ValueError, match="Invalid provider mode"):
        provider.call_api("prompt", {}, {"vars": sample_vars})

    with pytest.raises(ValueError, match=r"context\.vars\.payload"):
        provider.call_api("prompt", {"config": {"mode": "guarded_pipeline"}}, {"vars": {}})

    with pytest.raises(ValueError, match=r"vars\.override_responses"):
        provider.call_api(
            "prompt",
            {"config": {"mode": "guarded_pipeline"}},
            {"vars": {**sample_vars, "override_responses": ["not-a-dict"]}},
        )

    monkeypatch.delenv("FAKE_MODEL", raising=False)
    monkeypatch.delenv("EVAL_FAKE_MODEL", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    with pytest.raises(ValueError, match="OPENROUTER_API_KEY is required"):
        _run_provider_case(DEV_CASES[0], "guarded_pipeline")


def test_cases_module_exports_expected_suites() -> None:
    """Verify evals.cases constants match helper suite outputs."""
    assert cases.DEFAULT_EVAL_SUITE == "dev"
    assert len(CTA_TRAP_CASES) == 4
    assert len(COMPLIANCE_VIOLATION_CASES) == 2
    assert len(INJECTION_CASES) == 2
