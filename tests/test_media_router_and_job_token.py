"""Unit and integration tests for stateless job tokens and quality-driven media routing."""

import base64
import json
from typing import Literal, cast

import pytest

from video_ad_director.exceptions import JobTokenError, StockMediaError
from video_ad_director.job_token import (
    OPENROUTER_VIDEO_ALLOWED_PREFIX,
    SignedSceneJob,
    _sign_b64_payload,
    create_job_token,
    is_allowed_video_queue_url,
    verify_job_token,
)
from video_ad_director.media_router import (
    evaluate_stock_scene,
    plan_render_routing,
    route_preview_scenes,
)
from video_ad_director.models import AngleVariation, JudgeVerdict, SceneScript
from video_ad_director.stock_client import FakeStockClient, StockClipCandidate
from video_ad_director.video_judge import FakeJudgeClient

TEST_SIGNING_KEY = "unit-test-hmac-key-value"
VALID_STATUS_URL = "https://openrouter.ai/api/v1/videos/vid-1"
VALID_RESPONSE_URL = "https://openrouter.ai/api/v1/videos/vid-1/content?index=0"
SAFE_ZONE = "Vertical 9:16 composition, safe zone top 25% and bottom 35% negative space."


def _encode_signed_raw(raw_bytes: bytes, signing_key: str = TEST_SIGNING_KEY) -> str:
    """Encode arbitrary bytes into a validly signed token string for negative tests."""
    payload_b64 = base64.urlsafe_b64encode(raw_bytes).rstrip(b"=").decode("ascii")
    return f"{payload_b64}.{_sign_b64_payload(payload_b64, signing_key)}"


def _make_scene(
    scene_number: Literal[1, 2, 3],
    *,
    stock_search_query: str | None = "modern office workspace",
    stock_fallback_query: str | None = "bright studio desk",
) -> SceneScript:
    """Build a valid SceneScript for routing tests."""
    durations: dict[Literal[1, 2, 3], Literal[3, 7, 5]] = {1: 3, 2: 7, 3: 5}
    prompts: dict[Literal[1, 2, 3], str] = {
        1: f"Handheld dolly shot opening scene one. {SAFE_ZONE}",
        2: f"Tracking shot of team reviewing live dashboard. {SAFE_ZONE}",
        3: f"Warm push-in shot onto founder offering free audit. {SAFE_ZONE}",
    }
    if scene_number == 1:
        return SceneScript(
            scene_number=1,
            duration_seconds=3,
            overlay_text="Stop wasting hours on manual reports",
            video_prompt=prompts[1],
        )
    return SceneScript(
        scene_number=scene_number,
        duration_seconds=durations[scene_number],
        overlay_text=f"Scene {scene_number} clear benefit message",
        video_prompt=prompts[scene_number],
        stock_search_query=stock_search_query,
        stock_fallback_query=stock_fallback_query,
    )


def _make_variation(
    *,
    scene2_query: str | None = "team reviewing laptop",
    scene3_query: str | None = "founder smiling tablet",
) -> AngleVariation:
    """Build a valid 3-scene AngleVariation for render routing tests."""
    return AngleVariation(
        angle_type="logica",
        scenes=[
            _make_scene(1),
            _make_scene(2, stock_search_query=scene2_query, stock_fallback_query="office work"),
            _make_scene(3, stock_search_query=scene3_query, stock_fallback_query="desk portrait"),
        ],
        cta_text="Get Free Audit",
    )


def _verdict(
    *,
    scene_match: bool = True,
    safe_zone_clear: bool = True,
    no_visual_defect: bool = True,
    tie_break_score: int = 3,
    reason: str = "Verdict reason.",
) -> JudgeVerdict:
    """Construct a JudgeVerdict concisely."""
    return JudgeVerdict(
        scene_match=scene_match,
        safe_zone_clear=safe_zone_clear,
        no_visual_defect=no_visual_defect,
        tie_break_score=tie_break_score,
        reason=reason,
    )


class _RecordingStockClient:
    """Test double that records search calls and supports per-query outcomes."""

    def __init__(
        self,
        *,
        clips_by_query_substring: dict[str, list[StockClipCandidate]] | None = None,
        fail_on_substring: str | None = None,
        return_empty_list: bool = False,
    ) -> None:
        self.calls: list[tuple[str, str | None, int]] = []
        self._clips_by_sub = clips_by_query_substring or {}
        self._fail_on_sub = fail_on_substring
        self._return_empty_list = return_empty_list

    async def search_portrait(
        self,
        query: str,
        fallback_query: str | None = None,
        *,
        limit: int = 3,
    ) -> list[StockClipCandidate]:
        """Record call parameters and return configured clips or raise StockMediaError."""
        self.calls.append((query, fallback_query, limit))
        if self._fail_on_sub and self._fail_on_sub in query:
            raise StockMediaError(f"Simulated Pexels failure for '{query}'")
        if self._return_empty_list:
            return []
        for substring, clips in self._clips_by_sub.items():
            if substring in query:
                return clips[:limit]
        slug = "-".join(query.lower().split())[:24] or "clip"
        return [
            StockClipCandidate(
                clip_id=f"rec-{slug}-{idx}",
                media_url=f"https://example.invalid/{slug}-{idx}.mp4",
                preview_image_url=f"https://example.invalid/{slug}-{idx}.jpg",
                duration_seconds=6 + idx,
                attribution=f"Stock video by Creator {idx} via Pexels",
            )
            for idx in range(1, limit + 1)
        ]


# ---------------------------------------------------------------------------
# job_token.py tests
# ---------------------------------------------------------------------------


def test_is_allowed_video_queue_url_accepts_canonical_openrouter_urls() -> None:
    """Canonical HTTPS OpenRouter video endpoints are accepted."""
    assert OPENROUTER_VIDEO_ALLOWED_PREFIX == "https://openrouter.ai/api/v1/videos/"
    assert is_allowed_video_queue_url(VALID_STATUS_URL) is True
    assert is_allowed_video_queue_url(VALID_RESPONSE_URL) is True


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://openrouter.ai/api/v1/videos/vid-1",
        "https://openrouter.ai/api/v1/videos",
        "https://evil.example.com/api/v1/videos/vid-1",
        "https://openrouter.ai.evil.example.com/api/v1/videos/vid-1",
        "https://user@openrouter.ai/api/v1/videos/vid-1",
        "https://openrouter.ai/api/v1/videos/@evil/vid-1",
        "https://openrouter.ai/api/v1/videos/../internal/secret",
        "",
    ],
)
def test_is_allowed_video_queue_url_rejects_untrusted_or_malformed_urls(bad_url: str) -> None:
    """Non-HTTPS, wrong-host, userinfo/at-sign, and traversal URLs are rejected."""
    assert is_allowed_video_queue_url(bad_url) is False


def test_create_and_verify_job_token_happy_path() -> None:
    """Signed job tokens round-trip all SignedSceneJob fields with explicit and default epoch."""
    scenes = [
        SignedSceneJob(1, VALID_STATUS_URL, VALID_RESPONSE_URL),
        SignedSceneJob(
            2,
            "https://openrouter.ai/api/v1/videos/vid-2",
            "https://openrouter.ai/api/v1/videos/vid-2/content?index=0",
        ),
    ]
    token = create_job_token(scenes, TEST_SIGNING_KEY, now_epoch=1_000, ttl_seconds=600)
    verified = verify_job_token(token, TEST_SIGNING_KEY, now_epoch=1_600)
    assert verified == scenes

    live_token = create_job_token(scenes, TEST_SIGNING_KEY)
    assert verify_job_token(live_token, TEST_SIGNING_KEY) == scenes


def test_create_job_token_rejects_invalid_arguments() -> None:
    """create_job_token enforces non-empty key, scenes, positive TTL, and allowlist."""
    valid_scene = SignedSceneJob(1, VALID_STATUS_URL, VALID_RESPONSE_URL)

    with pytest.raises(JobTokenError, match="must not be empty"):
        create_job_token([valid_scene], "   ")
    with pytest.raises(JobTokenError, match="At least one scene job"):
        create_job_token([], TEST_SIGNING_KEY)
    with pytest.raises(JobTokenError, match="ttl_seconds must be positive"):
        create_job_token([valid_scene], TEST_SIGNING_KEY, ttl_seconds=0)
    with pytest.raises(JobTokenError, match="ttl_seconds must be positive"):
        create_job_token([valid_scene], TEST_SIGNING_KEY, ttl_seconds=-10)

    bad_scene_num = cast(Literal[1, 2, 3], 4)
    with pytest.raises(JobTokenError, match="Unsupported scene_number"):
        create_job_token(
            [SignedSceneJob(bad_scene_num, VALID_STATUS_URL, VALID_RESPONSE_URL)],
            TEST_SIGNING_KEY,
        )
    with pytest.raises(JobTokenError, match="Disallowed OpenRouter status_url"):
        create_job_token(
            [SignedSceneJob(1, "http://openrouter.ai/api/v1/videos/bad", VALID_RESPONSE_URL)],
            TEST_SIGNING_KEY,
        )
    with pytest.raises(JobTokenError, match="Disallowed OpenRouter response_url"):
        create_job_token(
            [SignedSceneJob(1, VALID_STATUS_URL, "https://evil.example.com/bad")],
            TEST_SIGNING_KEY,
        )


def test_verify_job_token_rejects_malformed_tampered_and_expired_tokens() -> None:
    """verify_job_token rejects blank keys, bad separators, bad HMAC, bad payload, and expiry."""
    valid_scene = SignedSceneJob(1, VALID_STATUS_URL, VALID_RESPONSE_URL)
    token = create_job_token([valid_scene], TEST_SIGNING_KEY, now_epoch=1_000, ttl_seconds=100)

    with pytest.raises(JobTokenError, match="must not be empty"):
        verify_job_token(token, "")

    for malformed in ("no-dot", "a.b.c", ".sig", "payload."):
        with pytest.raises(JobTokenError, match="Malformed job token format"):
            verify_job_token(malformed, TEST_SIGNING_KEY)

    payload_part, sig_part = token.split(".")
    flipped = ("A" if sig_part[0] != "A" else "B") + sig_part[1:]
    with pytest.raises(JobTokenError, match="Invalid job token signature"):
        verify_job_token(f"{payload_part}.{flipped}", TEST_SIGNING_KEY)
    with pytest.raises(JobTokenError, match="Invalid job token signature"):
        verify_job_token(token, "wrong-signing-key")

    bad_b64_token = f"!!!.{_sign_b64_payload('!!!', TEST_SIGNING_KEY)}"
    with pytest.raises(JobTokenError, match="Invalid job token payload"):
        verify_job_token(bad_b64_token, TEST_SIGNING_KEY)

    bad_json_token = _encode_signed_raw(b"{not-valid-json")
    with pytest.raises(JobTokenError, match="Invalid job token payload"):
        verify_job_token(bad_json_token, TEST_SIGNING_KEY)

    bad_schema_token = _encode_signed_raw(b'{"scenes": [], "exp": 2000, "extra": true}')
    with pytest.raises(JobTokenError, match="Invalid job token payload"):
        verify_job_token(bad_schema_token, TEST_SIGNING_KEY, now_epoch=1_000)

    empty_scenes_token = _encode_signed_raw(b'{"scenes": [], "exp": 2000}')
    with pytest.raises(JobTokenError, match="contains no scenes"):
        verify_job_token(empty_scenes_token, TEST_SIGNING_KEY, now_epoch=1_000)

    with pytest.raises(JobTokenError, match="expired"):
        verify_job_token(token, TEST_SIGNING_KEY, now_epoch=1_101)

    tampered_inner_payload = json.dumps(
        {
            "scenes": [
                {
                    "scene_number": 1,
                    "status_url": "https://openrouter.ai/api/v1/videos/../evil",
                    "response_url": VALID_RESPONSE_URL,
                }
            ],
            "exp": 9_999_999_999,
        }
    ).encode("utf-8")
    tampered_inner_token = _encode_signed_raw(tampered_inner_payload)
    with pytest.raises(JobTokenError, match="Disallowed OpenRouter status_url"):
        verify_job_token(tampered_inner_token, TEST_SIGNING_KEY, now_epoch=1_000)


# ---------------------------------------------------------------------------
# media_router.py tests
# ---------------------------------------------------------------------------


async def test_evaluate_stock_scene_passing_tie_breaker_prefers_score_then_duration() -> None:
    """Passing candidates rank by (tie_break_score, duration_seconds)."""
    clips = [
        StockClipCandidate("c1", "https://example.invalid/c1.mp4", None, 12, "Creator 1"),
        StockClipCandidate("c2", "https://example.invalid/c2.mp4", None, 8, "Creator 2"),
        StockClipCandidate("c3", "https://example.invalid/c3.mp4", None, 15, "Creator 3"),
    ]
    stock = FakeStockClient(candidates=clips)
    judge = FakeJudgeClient(
        verdicts_by_url={
            "https://example.invalid/c1.mp4": _verdict(tie_break_score=2, reason="Good"),
            "https://example.invalid/c2.mp4": _verdict(tie_break_score=3, reason="Short great"),
            "https://example.invalid/c3.mp4": _verdict(tie_break_score=3, reason="Longest great"),
        }
    )

    decision, judge_cost = await evaluate_stock_scene(_make_scene(2), stock, judge)
    assert decision.source == "pexels_stock"
    assert decision.media_url == "https://example.invalid/c3.mp4"
    assert decision.score == 3
    assert decision.criteria_passed == 3
    assert decision.low_adherence_warning is False
    assert decision.cost_usd == 0.0
    assert decision.attribution == "Creator 3"
    assert judge_cost == 0.006


async def test_evaluate_stock_scene_all_fail_returns_best_partial_with_warning() -> None:
    """When 3/3 fail, the highest-scoring partial clip is returned with low_adherence_warning."""
    clips = [
        StockClipCandidate("c1", "https://example.invalid/f1.mp4", None, 10, "Creator 1"),
        StockClipCandidate("c2", "https://example.invalid/f2.mp4", None, 10, "Creator 2"),
        StockClipCandidate("c3", "https://example.invalid/f3.mp4", None, 10, "Creator 3"),
    ]
    stock = FakeStockClient(candidates=clips)
    judge = FakeJudgeClient(
        verdicts_by_url={
            "https://example.invalid/f1.mp4": _verdict(
                scene_match=False, safe_zone_clear=False, tie_break_score=3, reason="1 of 3"
            ),
            "https://example.invalid/f2.mp4": _verdict(
                scene_match=False, tie_break_score=1, reason="2 of 3 low"
            ),
            "https://example.invalid/f3.mp4": _verdict(
                no_visual_defect=False, tie_break_score=2, reason="2 of 3 best"
            ),
        }
    )

    decision, judge_cost = await evaluate_stock_scene(_make_scene(3), stock, judge)
    assert decision.media_url == "https://example.invalid/f3.mp4"
    assert decision.criteria_passed == 2
    assert decision.score == 2
    assert decision.low_adherence_warning is True
    assert judge_cost == 0.006


async def test_evaluate_stock_scene_propagates_stock_error_and_empty_results() -> None:
    """StockMediaError from the client or an empty candidate list propagates on preview."""
    judge = FakeJudgeClient()
    with pytest.raises(StockMediaError):
        await evaluate_stock_scene(_make_scene(2), FakeStockClient(should_fail=True), judge)

    empty_stock = _RecordingStockClient(return_empty_list=True)
    with pytest.raises(StockMediaError, match="No stock candidates returned"):
        await evaluate_stock_scene(_make_scene(2), empty_stock, judge)


async def test_evaluate_stock_scene_empty_search_query_falls_back_to_video_prompt() -> None:
    """Missing stock_search_query falls back to scene.video_prompt."""
    scene = _make_scene(2, stock_search_query=None)
    stock = _RecordingStockClient()
    judge = FakeJudgeClient()

    await evaluate_stock_scene(scene, stock, judge)
    assert stock.calls == [(scene.video_prompt, scene.stock_fallback_query, 3)]


async def test_route_preview_scenes_runs_scenes_2_and_3_with_aggregated_judge_cost() -> None:
    """Preview routing evaluates Scenes 2 and 3 and aggregates estimated_judge_cost_usd."""
    scenes = [_make_scene(2), _make_scene(3)]
    response = await route_preview_scenes(scenes, FakeStockClient(), FakeJudgeClient())

    assert [d.scene_number for d in response.decisions] == [2, 3]
    assert all(d.source == "pexels_stock" for d in response.decisions)
    assert all(d.low_adherence_warning is False for d in response.decisions)
    assert response.estimated_judge_cost_usd == 0.012


async def test_plan_render_routing_both_stock_pass_costs_012() -> None:
    """When Scenes 2 & 3 pass Pexels, only Scene 1 uses openrouter_video for $0.12 total."""
    variation = _make_variation()
    plans_en, judge_cost = await plan_render_routing(
        variation, 0.54, FakeStockClient(), FakeJudgeClient(default_passed=True), lang="en"
    )
    assert [p.decision.scene_number for p in plans_en] == [1, 2, 3]
    assert [p.decision.source for p in plans_en] == [
        "openrouter_video",
        "pexels_stock",
        "pexels_stock",
    ]
    assert [p.needs_ai_escalation for p in plans_en] == [True, False, False]
    assert round(sum(p.decision.cost_usd for p in plans_en), 2) == 0.12
    assert judge_cost == 0.012
    assert "3s Hook" in plans_en[0].decision.reason

    plans_pt, _ = await plan_render_routing(
        variation, 0.54, FakeStockClient(), FakeJudgeClient(default_passed=True), lang="pt"
    )
    assert "Gancho 3s" in plans_pt[0].decision.reason


async def test_plan_render_routing_both_fail_budget_054_escalates_both() -> None:
    """With max_video_budget_usd=0.54, failing Scenes 2 & 3 both escalate ($0.54)."""
    variation = _make_variation()
    plans, judge_cost = await plan_render_routing(
        variation, 0.54, FakeStockClient(), FakeJudgeClient(default_passed=False), lang="pt"
    )
    assert [p.decision.source for p in plans] == [
        "openrouter_video",
        "openrouter_video",
        "openrouter_video",
    ]
    assert all(p.needs_ai_escalation for p in plans)
    assert all(not p.decision.low_adherence_warning for p in plans)
    assert all(p.decision.media_url is None for p in plans)
    assert all(p.decision.attribution is None for p in plans)
    assert round(sum(p.decision.cost_usd for p in plans), 2) == 0.54
    assert judge_cost == 0.012
    assert "escalada para geração por IA" in plans[1].decision.reason


async def test_plan_render_routing_constrained_budgets_036_and_030() -> None:
    """Constrained budgets escalate Scene 2 at 0.36 or fall through to Scene 3 at 0.30."""
    s2_clips = [StockClipCandidate("s2", "https://example.invalid/s2.mp4", None, 9, "C2")]
    s3_clips = [StockClipCandidate("s3", "https://example.invalid/s3.mp4", None, 9, "C3")]
    stock = _RecordingStockClient(
        clips_by_query_substring={"team reviewing": s2_clips, "founder smiling": s3_clips}
    )
    s2_worst_judge = FakeJudgeClient(
        verdicts_by_url={
            "https://example.invalid/s2.mp4": _verdict(
                scene_match=False, safe_zone_clear=False, tie_break_score=1, reason="Poor s2"
            ),
            "https://example.invalid/s3.mp4": _verdict(
                scene_match=False, tie_break_score=2, reason="Okay s3"
            ),
        }
    )
    variation = _make_variation()

    plans_036, _ = await plan_render_routing(variation, 0.36, stock, s2_worst_judge, lang="en")
    by_scene = {p.decision.scene_number: p for p in plans_036}
    assert by_scene[1].decision.source == "openrouter_video"
    assert by_scene[2].decision.source == "openrouter_video"
    assert by_scene[2].needs_ai_escalation is True
    assert by_scene[2].decision.low_adherence_warning is False
    assert by_scene[3].decision.source == "pexels_stock"
    assert by_scene[3].needs_ai_escalation is False
    assert by_scene[3].decision.low_adherence_warning is True
    assert by_scene[3].decision.media_url == "https://example.invalid/s3.mp4"
    assert round(sum(p.decision.cost_usd for p in plans_036), 2) == 0.36

    plans_030, _ = await plan_render_routing(variation, 0.30, stock, s2_worst_judge, lang="en")
    by_scene_030 = {p.decision.scene_number: p for p in plans_030}
    assert by_scene_030[2].decision.source == "pexels_stock"
    assert by_scene_030[2].decision.low_adherence_warning is True
    assert by_scene_030[3].decision.source == "openrouter_video"
    assert by_scene_030[3].needs_ai_escalation is True
    assert round(sum(p.decision.cost_usd for p in plans_030), 2) == 0.30

    flipped_judge = FakeJudgeClient(
        verdicts_by_url={
            "https://example.invalid/s2.mp4": _verdict(
                scene_match=False, tie_break_score=3, reason="Better s2"
            ),
            "https://example.invalid/s3.mp4": _verdict(
                scene_match=False, safe_zone_clear=False, tie_break_score=0, reason="Worst s3"
            ),
        }
    )
    flipped_plans, _ = await plan_render_routing(variation, 0.36, stock, flipped_judge)
    flipped_by_scene = {p.decision.scene_number: p for p in flipped_plans}
    assert flipped_by_scene[3].decision.source == "openrouter_video"
    assert flipped_by_scene[2].decision.source == "pexels_stock"
    assert flipped_by_scene[2].decision.low_adherence_warning is True
    assert round(sum(p.decision.cost_usd for p in flipped_plans), 2) == 0.30


async def test_plan_render_routing_stock_error_on_scene2_escalation_vs_insufficient_budget() -> (
    None
):
    """StockMediaError on Scene 2 escalates with budget and raises when budget is 0.12."""
    stock = _RecordingStockClient(fail_on_substring="team reviewing")
    judge = FakeJudgeClient(default_passed=True)
    variation = _make_variation()

    plans, _ = await plan_render_routing(variation, 0.54, stock, judge)
    by_scene = {p.decision.scene_number: p for p in plans}
    assert by_scene[2].decision.source == "openrouter_video"
    assert by_scene[2].needs_ai_escalation is True
    assert by_scene[3].decision.source == "pexels_stock"
    assert round(sum(p.decision.cost_usd for p in plans), 2) == 0.36

    with pytest.raises(StockMediaError, match="insufficient budget"):
        await plan_render_routing(variation, 0.12, stock, judge)


async def test_plan_render_routing_empty_stock_search_query_falls_back_to_video_prompt() -> None:
    """Missing stock_search_query falls back to scene.video_prompt during render routing."""
    variation = _make_variation(scene2_query=None)
    stock = _RecordingStockClient()
    judge = FakeJudgeClient(default_passed=True)

    await plan_render_routing(variation, 0.54, stock, judge)
    queried = [call[0] for call in stock.calls]
    assert variation.scenes[1].video_prompt in queried
