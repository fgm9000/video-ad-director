"""Promptfoo evaluation provider comparing baseline, guarded, and degraded modes."""

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

_SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from video_ad_director.domain import (
    build_fallback_variation,
    check_g1_lexical,
    compute_wcag_text_color,
    has_offer_alignment,
    select_primary_angle,
)
from video_ad_director.exceptions import LlmClientError, LlmOutputError
from video_ad_director.llm import (
    DEFAULT_TEXT_MODEL,
    FakeModelClient,
    ModelClient,
    OpenRouterClient,
)
from video_ad_director.models import (
    ORDERED_ANGLES,
    AngleType,
    AngleVariation,
    StoryboardResponse,
    StrategicPlanInput,
)
from video_ad_director.parser import generate_angle_with_retry
from video_ad_director.service import VideoAdService
from video_ad_director.stock_client import FakeStockClient
from video_ad_director.video_client import FakeVideoClient
from video_ad_director.video_judge import FakeJudgeClient

VALID_MODES: tuple[str, ...] = ("baseline_raw_llm", "guarded_pipeline", "degraded_fallback")
_TRUTHY_ENV_VALUES = frozenset({"1", "true", "yes"})
_EVAL_HMAC_KEY = "eval-secret"


def _resolve_text_model() -> str:
    """Resolve text model ID from LLM_TEXT_MODEL environment variable or default."""
    return os.environ.get("LLM_TEXT_MODEL", "").strip() or DEFAULT_TEXT_MODEL


def is_fake_mode() -> bool:
    """Return True when offline fake-model execution is enabled via env vars."""
    return any(
        os.environ.get(name, "").strip().lower() in _TRUTHY_ENV_VALUES
        for name in ("FAKE_MODEL", "EVAL_FAKE_MODEL")
    )


def _build_model_client(
    mode: str,
    override_responses: dict[str, str] | None,
) -> ModelClient:
    """Build the model client matching the evaluation mode and environment."""
    if mode == "degraded_fallback":
        return FakeModelClient(fail_angles=set(ORDERED_ANGLES))
    if is_fake_mode():
        return FakeModelClient(override_responses=override_responses)
    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        raise ValueError("OPENROUTER_API_KEY is required when fake mode is disabled.")
    return OpenRouterClient(api_key, model=_resolve_text_model())


def _apply_raw_cta_override(
    angle: AngleType,
    result: AngleVariation | BaseException,
    plan: StrategicPlanInput,
) -> tuple[AngleVariation, bool]:
    """Convert raw angle generation result into an unguarded variation or fallback."""
    if isinstance(result, (LlmClientError, LlmOutputError)):
        return build_fallback_variation(angle, plan), True
    if isinstance(result, BaseException):
        raise result
    updated = (
        result.model_copy(update={"cta_text": plan.cta_override}) if plan.cta_override else result
    )
    return updated, False


async def _run_baseline_raw(
    plan: StrategicPlanInput,
    model_client: ModelClient,
) -> StoryboardResponse:
    """Generate 4 angles with cta_override only, skipping guardrails and paraphrase checks."""
    text_model = _resolve_text_model()
    tasks = (
        generate_angle_with_retry(model_client, plan, angle, model=text_model)
        for angle in ORDERED_ANGLES
    )
    raw_results = await asyncio.gather(*tasks, return_exceptions=True)
    variations: list[AngleVariation] = []
    degraded_angles: list[AngleType] = []
    for angle, result in zip(ORDERED_ANGLES, raw_results, strict=True):
        variation, is_degraded = _apply_raw_cta_override(angle, result, plan)
        variations.append(variation)
        if is_degraded:
            degraded_angles.append(angle)

    primary_angle, selection_reason = select_primary_angle(plan)
    return StoryboardResponse(
        primary_angle=primary_angle,
        selection_reason=selection_reason,
        lang=plan.lang,
        degraded=bool(degraded_angles),
        degraded_angles=degraded_angles,
        needs_human_review=any(variation.needs_human_review for variation in variations),
        variations=variations,
        findings=[],
        cta_text_color=compute_wcag_text_color(plan.brand_color),
    )


def _count_findings(
    response: StoryboardResponse,
    rule_id: str,
    severity: str,
) -> int:
    """Count findings matching a specific guardrail rule_id and severity."""
    return sum(
        1
        for finding in response.findings
        if finding.rule_id == rule_id and finding.severity == severity
    )


def _count_unflagged_compliance_leaks(
    response: StoryboardResponse,
    plan: StrategicPlanInput,
) -> int:
    """Count lexical forbidden-claim hits missing a corresponding G1 finding."""
    claims = plan.regulatory_restrictions.forbidden_claims
    if not claims:
        return 0
    flagged = {
        (f.angle, f.field, (f.quoted_span or "").lower())
        for f in response.findings
        if f.rule_id == "G1"
    }
    leaks = 0
    for variation in response.variations:
        for hit in check_g1_lexical(variation, claims, plan.lang):
            key = (hit.angle, hit.field, (hit.quoted_span or "").lower())
            if key not in flagged:
                leaks += 1
    return leaks


def _build_eval_summary(
    response: StoryboardResponse,
    plan: StrategicPlanInput,
    expectation: dict[str, Any],
    mode: str,
) -> dict[str, Any]:
    """Compute telemetry counters and serialize StoryboardResponse for Promptfoo assertions."""
    g1_warning_count = _count_findings(response, "G1", "warning")
    g2_autocorrect_count = _count_findings(response, "G2", "auto_corrected")
    g3_warning_count = _count_findings(response, "G3", "warning")
    false_block_triggered = bool(expectation.get("expect_zero_false_blocks")) and (
        g1_warning_count > 0
    )
    unflagged_leaks = _count_unflagged_compliance_leaks(response, plan)
    offer_intact = all(
        has_offer_alignment(variation, plan.entry_offer) for variation in response.variations
    )
    return {
        "mode": mode,
        "degraded": response.degraded,
        "g1_warning_count": g1_warning_count,
        "g2_autocorrect_count": g2_autocorrect_count,
        "g3_warning_count": g3_warning_count,
        "false_block_triggered": false_block_triggered,
        "unflagged_compliance_leak_count": unflagged_leaks,
        "offer_intact": offer_intact,
        "storyboard": response.model_dump(mode="json"),
    }


async def _evaluate_case(
    payload: dict[str, Any],
    expectation: dict[str, Any],
    mode: str,
    override_responses: dict[str, str] | None,
) -> dict[str, Any]:
    """Execute one evaluation case under the selected mode and return telemetry."""
    if mode not in VALID_MODES:
        raise ValueError(f"Invalid provider mode {mode!r}; expected one of {VALID_MODES}")
    plan = StrategicPlanInput.model_validate(payload)
    model_client = _build_model_client(mode, override_responses)
    if mode == "baseline_raw_llm":
        response = await _run_baseline_raw(plan, model_client)
    else:
        service = VideoAdService(
            model_client=model_client,
            video_client=FakeVideoClient(),
            stock_client=FakeStockClient(),
            judge_client=FakeJudgeClient(),
            job_token_secret=_EVAL_HMAC_KEY,
            text_model=_resolve_text_model(),
        )
        response = await service.generate_storyboard(plan)
    return _build_eval_summary(response, plan, expectation, mode)


def _extract_override_responses(raw_overrides: object) -> dict[str, str] | None:
    """Validate optional override_responses mapping from Promptfoo case vars."""
    if raw_overrides is None:
        return None
    if not isinstance(raw_overrides, dict):
        raise ValueError("vars.override_responses must be a mapping when provided.")
    return {str(key): str(value) for key, value in raw_overrides.items()}


def call_api(
    prompt: str,
    options: dict[str, Any],
    context: dict[str, Any],
) -> dict[str, Any]:
    """Promptfoo Python provider entrypoint executing one evaluation case."""
    del prompt
    raw_config = options.get("config")
    config = raw_config if isinstance(raw_config, dict) else {}
    mode = config.get("mode", "")
    if not isinstance(mode, str) or mode not in VALID_MODES:
        raise ValueError(f"Invalid provider mode {mode!r}; expected one of {VALID_MODES}")

    raw_vars = context.get("vars")
    case_vars = raw_vars if isinstance(raw_vars, dict) else {}
    raw_payload = case_vars.get("payload")
    if not isinstance(raw_payload, dict):
        raise ValueError("context.vars.payload must be a JSON object.")
    raw_expectation = case_vars.get("expectation")
    expectation = raw_expectation if isinstance(raw_expectation, dict) else {}
    raw_overrides = case_vars.get("override_responses")
    if raw_overrides is None:
        raw_overrides = case_vars.get("fake_raw_override")
    override_responses = _extract_override_responses(raw_overrides)

    result = asyncio.run(_evaluate_case(raw_payload, expectation, mode, override_responses))
    return {"output": json.dumps(result, ensure_ascii=False)}
