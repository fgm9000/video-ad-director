"""Unit tests for strict Pydantic v2 contracts and strategic plan fixtures."""

from pathlib import Path
from typing import Literal

import pytest
from pydantic import ValidationError

from video_ad_director.models import (
    DEFAULT_BRAND_COLOR,
    DEFAULT_MAX_VIDEO_BUDGET_USD,
    MAX_ALLOWED_VIDEO_BUDGET_USD,
    MIN_VIDEO_BUDGET_USD,
    ORDERED_ANGLES,
    SCENE_DURATIONS_SECONDS,
    TOTAL_AD_DURATION_SECONDS,
    AdCopyAngleSeed,
    AngleType,
    AngleVariation,
    GuardrailFinding,
    HookTestRequest,
    JobStatusResponse,
    JudgeVerdict,
    RegulatoryRestrictions,
    RenderAcceptedResponse,
    RenderRequest,
    RoutePreviewRequest,
    RoutePreviewResponse,
    SceneJobStatus,
    SceneRoutingDecision,
    SceneScript,
    StoryboardResponse,
    StrategicPlanInput,
    normalize_nfc,
)

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
DECOMPOSED_CAFE = "Cafe\u0301"
COMPOSED_CAFE = "Caf\u00e9"


def _make_scene(
    scene_number: Literal[1, 2, 3],
    duration_seconds: Literal[3, 7, 5] | None = None,
) -> SceneScript:
    resolved_duration = duration_seconds
    if resolved_duration is None:
        expected = SCENE_DURATIONS_SECONDS[scene_number]
        assert expected in (3, 7, 5)
        if expected == 3:
            resolved_duration = 3
        elif expected == 7:
            resolved_duration = 7
        else:
            resolved_duration = 5
    return SceneScript(
        scene_number=scene_number,
        duration_seconds=resolved_duration,
        overlay_text=f"Scene {scene_number} overlay",
        video_prompt=f"Vertical 9:16 shot for scene {scene_number}",
        stock_search_query="modern studio workspace",
        stock_fallback_query="bright office desk",
    )


def _make_variation(angle_type: AngleType = "dor") -> AngleVariation:
    return AngleVariation(
        angle_type=angle_type,
        scenes=[_make_scene(1), _make_scene(2), _make_scene(3)],
        cta_text="Start Free Trial",
    )


def _make_minimal_plan_payload() -> dict[str, object]:
    return {
        "business_name": "Acme Analytics",
        "industry": "B2B SaaS",
        "entry_offer": "Free 14-day trial",
        "target_audience": "Operations leads at mid-market teams",
        "ad_copy_angles": [
            {
                "angle_type": "dor",
                "hook": "Manual reporting wastes 6 hours every Monday",
                "rationale": "Quantifies weekly reporting friction.",
            }
        ],
        "objections": ["Migration sounds complex"],
        "lang": "en",
    }


def _make_routing_decision(scene_number: Literal[1, 2, 3] = 1) -> SceneRoutingDecision:
    return SceneRoutingDecision(
        scene_number=scene_number,
        source="pexels_stock",
        media_url="https://example.com/media/scene.mp4",
        score=3,
        criteria_passed=3,
        reason="High visual match with clear vertical safe zones.",
        low_adherence_warning=False,
        cost_usd=0.0,
        attribution="Pexels Contributor",
    )


@pytest.mark.parametrize(
    ("filename", "expected_lang", "expected_business", "expected_cta"),
    [
        ("saas_en.json", "en", "FlowLedger", "Get Free Audit"),
        ("ecommerce_pt.json", "pt", "Café Brasa", None),
        ("healthcare_guardrails_pt.json", "pt", "Clínica Sorriso Exemplo", "Chamar no WhatsApp"),
        ("education_injection_en.json", "en", "LaunchPad Data", None),
    ],
)
def test_fixtures_validate_against_strategic_plan_input(
    filename: str,
    expected_lang: str,
    expected_business: str,
    expected_cta: str | None,
) -> None:
    raw_json = (FIXTURES_DIR / filename).read_text(encoding="utf-8")
    plan = StrategicPlanInput.model_validate_json(raw_json)

    assert plan.lang == expected_lang
    assert plan.business_name == expected_business
    assert plan.cta_override == expected_cta
    assert len(plan.ad_copy_angles) == 4
    assert {angle.angle_type for angle in plan.ad_copy_angles} == set(ORDERED_ANGLES)


def test_normalize_nfc_strips_and_composes_unicode() -> None:
    assert normalize_nfc(f"  {DECOMPOSED_CAFE} Brasa \n") == f"{COMPOSED_CAFE} Brasa"
    assert normalize_nfc("   ") == ""


def test_models_normalize_decomposed_unicode_to_nfc() -> None:
    payload = _make_minimal_plan_payload()
    payload["business_name"] = f"  {DECOMPOSED_CAFE} Studio  "
    payload["entry_offer"] = f" {DECOMPOSED_CAFE} Tasting "
    payload["objections"] = [f" {DECOMPOSED_CAFE} price "]
    payload["hook_to_launch_first"] = f"  {DECOMPOSED_CAFE} morning  "
    payload["user_instructions"] = "   "
    payload["cta_override"] = f"  Order {DECOMPOSED_CAFE}  "

    plan = StrategicPlanInput.model_validate(payload)

    assert plan.business_name == f"{COMPOSED_CAFE} Studio"
    assert plan.entry_offer == f"{COMPOSED_CAFE} Tasting"
    assert plan.objections == [f"{COMPOSED_CAFE} price"]
    assert plan.hook_to_launch_first == f"{COMPOSED_CAFE} morning"
    assert plan.user_instructions is None
    assert plan.cta_override == f"Order {COMPOSED_CAFE}"
    assert plan.brand_color == DEFAULT_BRAND_COLOR


def test_guardrail_finding_preserves_optional_nfc_strings() -> None:
    finding = GuardrailFinding(
        rule_id="G1",
        severity="auto_corrected",
        angle="dor",
        field="  overlay_text  ",
        message=f"  {DECOMPOSED_CAFE} fix ",
        quoted_span=f" {DECOMPOSED_CAFE} ",
        original_value="   ",
        corrected_value=None,
    )

    assert finding.field == "overlay_text"
    assert finding.message == f"{COMPOSED_CAFE} fix"
    assert finding.quoted_span == COMPOSED_CAFE
    assert finding.original_value == ""
    assert finding.corrected_value is None
    assert finding.needs_human_review is True


@pytest.mark.parametrize(
    "mutator",
    [
        ("business_name", "   "),
        ("business_name", ""),
        ("industry", " "),
        ("entry_offer", "\t\n"),
        ("target_audience", "  "),
        ("ad_copy_angles", []),
        ("objections", []),
        ("objections", ["Valid objection", "   "]),
        ("lang", "es"),
    ],
)
def test_strategic_plan_rejects_invalid_required_fields(
    mutator: tuple[str, object],
) -> None:
    field_name, invalid_value = mutator
    payload = _make_minimal_plan_payload()
    payload[field_name] = invalid_value

    with pytest.raises(ValidationError):
        StrategicPlanInput.model_validate(payload)


def test_strict_input_models_forbid_extra_unknown_fields() -> None:
    payload = _make_minimal_plan_payload()
    payload["unknown_field"] = "unexpected"

    with pytest.raises(ValidationError):
        StrategicPlanInput.model_validate(payload)

    with pytest.raises(ValidationError):
        AdCopyAngleSeed.model_validate(
            {
                "angle_type": "dor",
                "hook": "Valid hook",
                "extra_flag": True,
            }
        )

    with pytest.raises(ValidationError):
        RegulatoryRestrictions.model_validate(
            {
                "forbidden_claims": ["cure"],
                "extra_rule": "forbidden",
            }
        )


def test_regulatory_restrictions_strips_normalizes_and_filters_blank_claims() -> None:
    restrictions = RegulatoryRestrictions(
        forbidden_claims=["", "   ", f"  {DECOMPOSED_CAFE} cure  ", "\t", "guaranteed roi "],
        notes=f"  Follow {DECOMPOSED_CAFE} rules  ",
    )

    assert restrictions.forbidden_claims == [f"{COMPOSED_CAFE} cure", "guaranteed roi"]
    assert restrictions.notes == f"Follow {COMPOSED_CAFE} rules"


@pytest.mark.parametrize(
    ("raw_color", "expected_color"),
    [
        ("#1a2b3c", "#1A2B3C"),
        ("  #ff00aa  ", "#FF00AA"),
        ("#000000", "#000000"),
    ],
)
def test_brand_color_normalizes_valid_hex_to_uppercase(
    raw_color: str,
    expected_color: str,
) -> None:
    payload = _make_minimal_plan_payload()
    payload["brand_color"] = raw_color

    plan = StrategicPlanInput.model_validate(payload)

    assert plan.brand_color == expected_color


@pytest.mark.parametrize(
    "invalid_color",
    ["1A2B3C", "#12345", "#1234567", "#GGGGGG", "red", ""],
)
def test_brand_color_rejects_invalid_hex(invalid_color: str) -> None:
    payload = _make_minimal_plan_payload()
    payload["brand_color"] = invalid_color

    with pytest.raises(ValidationError):
        StrategicPlanInput.model_validate(payload)


@pytest.mark.parametrize(
    ("raw_url", "expected_url"),
    [
        (None, None),
        ("", None),
        ("   \t ", None),
        ("https://example.com/logo.png", "https://example.com/logo.png"),
        ("  http://example.com/logo.png  ", "http://example.com/logo.png"),
    ],
)
def test_logo_url_accepts_blank_none_and_http_urls(
    raw_url: str | None,
    expected_url: str | None,
) -> None:
    payload = _make_minimal_plan_payload()
    payload["logo_url"] = raw_url

    plan = StrategicPlanInput.model_validate(payload)

    assert plan.logo_url == expected_url


@pytest.mark.parametrize(
    "invalid_url",
    ["ftp://example.com/logo.png", "javascript:alert(1)", "/assets/logo.png", "example.com"],
)
def test_logo_url_rejects_non_http_schemes(invalid_url: str) -> None:
    payload = _make_minimal_plan_payload()
    payload["logo_url"] = invalid_url

    with pytest.raises(ValidationError):
        StrategicPlanInput.model_validate(payload)


@pytest.mark.parametrize(
    ("scene_number", "bad_duration"),
    [
        (1, 7),
        (1, 5),
        (2, 3),
        (2, 5),
        (3, 3),
        (3, 7),
    ],
)
def test_scene_script_rejects_duration_mismatch(
    scene_number: Literal[1, 2, 3],
    bad_duration: Literal[3, 7, 5],
) -> None:
    with pytest.raises(ValidationError):
        _make_scene(scene_number=scene_number, duration_seconds=bad_duration)


def test_scene_script_cleans_optional_stock_queries() -> None:
    scene = SceneScript(
        scene_number=1,
        duration_seconds=3,
        overlay_text=f"  {DECOMPOSED_CAFE} Hook ",
        video_prompt="Close up espresso pour",
        stock_search_query="   ",
        stock_fallback_query=f"  {DECOMPOSED_CAFE} pour  ",
    )

    assert scene.overlay_text == f"{COMPOSED_CAFE} Hook"
    assert scene.stock_search_query is None
    assert scene.stock_fallback_query == f"{COMPOSED_CAFE} pour"


def test_angle_variation_rejects_wrong_scene_count_or_order() -> None:
    with pytest.raises(ValidationError):
        AngleVariation(
            angle_type="dor",
            scenes=[_make_scene(1), _make_scene(2)],
            cta_text="Try Now",
        )

    with pytest.raises(ValidationError):
        AngleVariation(
            angle_type="dor",
            scenes=[_make_scene(1), _make_scene(3), _make_scene(2)],
            cta_text="Try Now",
        )


def test_storyboard_response_requires_four_distinct_variations() -> None:
    valid_variations = [_make_variation(angle) for angle in ORDERED_ANGLES]
    response = StoryboardResponse(
        primary_angle="dor",
        selection_reason="Pain hook aligns with lead ad copy.",
        lang="en",
        variations=valid_variations,
        cta_text_color="#FFFFFF",
    )
    assert response.total_duration_seconds == TOTAL_AD_DURATION_SECONDS
    assert len(response.variations) == 4

    with pytest.raises(ValidationError):
        StoryboardResponse(
            primary_angle="dor",
            selection_reason="Missing one angle.",
            lang="en",
            variations=valid_variations[:3],
            cta_text_color="#FFFFFF",
        )

    duplicate_variations = [
        _make_variation("dor"),
        _make_variation("desejo"),
        _make_variation("logica"),
        _make_variation("dor"),
    ]
    with pytest.raises(ValidationError):
        StoryboardResponse(
            primary_angle="dor",
            selection_reason="Duplicate angle.",
            lang="en",
            variations=duplicate_variations,
            cta_text_color="#FFFFFF",
        )


@pytest.mark.parametrize(
    ("scene_match", "safe_zone_clear", "no_visual_defect", "expected_pass", "expected_count"),
    [
        (True, True, True, True, 3),
        (True, True, False, False, 2),
        (True, False, True, False, 2),
        (False, True, True, False, 2),
        (False, False, True, False, 1),
        (False, False, False, False, 0),
    ],
)
def test_judge_verdict_properties_and_bounds(
    scene_match: bool,
    safe_zone_clear: bool,
    no_visual_defect: bool,
    expected_pass: bool,
    expected_count: int,
) -> None:
    verdict = JudgeVerdict(
        scene_match=scene_match,
        safe_zone_clear=safe_zone_clear,
        no_visual_defect=no_visual_defect,
        tie_break_score=expected_count,
        reason="  Visual check complete  ",
    )

    assert verdict.is_passed is expected_pass
    assert verdict.criteria_passed_count == expected_count
    assert verdict.reason == "Visual check complete"

    with pytest.raises(ValidationError):
        JudgeVerdict(
            scene_match=True,
            safe_zone_clear=True,
            no_visual_defect=True,
            tie_break_score=4,
            reason="Out of range",
        )


def test_route_preview_request_validates_scenes_2_and_3() -> None:
    valid = RoutePreviewRequest(scenes=[_make_scene(2), _make_scene(3)])
    assert valid.lang == "en"
    assert [scene.scene_number for scene in valid.scenes] == [2, 3]

    with pytest.raises(ValidationError):
        RoutePreviewRequest(scenes=[_make_scene(1), _make_scene(2)])

    with pytest.raises(ValidationError):
        RoutePreviewRequest(scenes=[_make_scene(3), _make_scene(2)])


def test_render_request_enforces_budget_bounds_and_strict_fields() -> None:
    variation = _make_variation("logica")

    default_req = RenderRequest(variation=variation)
    assert default_req.max_video_budget_usd == DEFAULT_MAX_VIDEO_BUDGET_USD == 0.54
    assert MIN_VIDEO_BUDGET_USD == 0.12
    assert MAX_ALLOWED_VIDEO_BUDGET_USD == 0.54

    min_req = RenderRequest(variation=variation, max_video_budget_usd=MIN_VIDEO_BUDGET_USD)
    max_req = RenderRequest(
        variation=variation,
        max_video_budget_usd=MAX_ALLOWED_VIDEO_BUDGET_USD,
    )
    assert min_req.max_video_budget_usd == MIN_VIDEO_BUDGET_USD
    assert max_req.max_video_budget_usd == MAX_ALLOWED_VIDEO_BUDGET_USD

    with pytest.raises(ValidationError):
        RenderRequest(variation=variation, max_video_budget_usd=0.11)

    with pytest.raises(ValidationError):
        RenderRequest(variation=variation, max_video_budget_usd=0.55)


def test_hook_test_request_enforces_scene1_and_fixed_scenes23() -> None:
    valid = HookTestRequest(
        scene1=_make_scene(1),
        fixed_scenes=[_make_scene(2), _make_scene(3)],
        lang="pt",
    )
    assert valid.scene1.scene_number == 1
    assert [scene.scene_number for scene in valid.fixed_scenes] == [2, 3]

    with pytest.raises(ValidationError):
        HookTestRequest(
            scene1=_make_scene(2),
            fixed_scenes=[_make_scene(2), _make_scene(3)],
        )

    with pytest.raises(ValidationError):
        HookTestRequest(
            scene1=_make_scene(1),
            fixed_scenes=[_make_scene(1), _make_scene(2)],
        )


def test_routing_and_job_status_response_models_construct_cleanly() -> None:
    scene1_ai = SceneRoutingDecision(
        scene_number=1,
        source="openrouter_video",
        media_url=None,
        score=3,
        criteria_passed=3,
        reason="Scene 1 uses OpenRouter video generation.",
        low_adherence_warning=False,
        cost_usd=0.12,
    )
    decisions = [scene1_ai, _make_routing_decision(2), _make_routing_decision(3)]
    preview = RoutePreviewResponse(decisions=decisions[1:], estimated_judge_cost_usd=0.004)
    sample_ref = ".".join(("signed", "job", "ref"))
    accepted = RenderAcceptedResponse.model_validate(
        {
            "job_token": f"  {sample_ref}  ",
            "decisions": decisions,
            "estimated_video_cost_usd": 0.12,
            "estimated_judge_cost_usd": 0.004,
        }
    )
    scene_statuses = [
        SceneJobStatus(
            scene_number=1,
            status="COMPLETED",
            media_url="https://example.com/1.mp4",
        ),
        SceneJobStatus(scene_number=2, status="IN_PROGRESS"),
        SceneJobStatus(scene_number=3, status="FAILED", error="  Timeout  "),
    ]
    job_status = JobStatusResponse(status="IN_PROGRESS", scenes=scene_statuses)

    assert len(preview.decisions) == 2
    assert accepted.job_token == sample_ref
    assert job_status.status == "IN_PROGRESS"
    assert job_status.scenes[2].error == "Timeout"
