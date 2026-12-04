"""Integration and orchestration tests for VideoAdService."""

import json
from pathlib import Path
from typing import Literal

import pytest

from video_ad_director.exceptions import JobTokenError, LlmClientError
from video_ad_director.job_token import SignedSceneJob, verify_job_token
from video_ad_director.llm import FakeModelClient, ModelClient
from video_ad_director.models import (
    ORDERED_ANGLES,
    AdCopyAngleSeed,
    AngleType,
    AngleVariation,
    HookTestRequest,
    JobState,
    RegulatoryRestrictions,
    RenderRequest,
    RoutePreviewRequest,
    SceneJobStatus,
    SceneScript,
    StrategicPlanInput,
)
from video_ad_director.prompt import SAFE_ZONE_DECLARATION
from video_ad_director.service import VideoAdService
from video_ad_director.stock_client import FakeStockClient
from video_ad_director.video_client import FakeVideoClient, QueuedVideoJob, VideoClient
from video_ad_director.video_judge import FakeJudgeClient

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
TEST_SIGNING_KEY = "service-test-hmac-key-value"


def _load_fixture(name: str) -> StrategicPlanInput:
    """Load and validate a synthetic strategic plan JSON fixture."""
    raw = (FIXTURES_DIR / name).read_text(encoding="utf-8")
    return StrategicPlanInput.model_validate_json(raw)


def _make_scene(
    scene_number: Literal[1, 2, 3],
    *,
    overlay_text: str,
) -> SceneScript:
    """Construct a valid SceneScript for render and routing service tests."""
    durations: dict[Literal[1, 2, 3], Literal[3, 7, 5]] = {1: 3, 2: 7, 3: 5}
    prompts: dict[Literal[1, 2, 3], str] = {
        1: f"Handheld dolly shot opening product moment. {SAFE_ZONE_DECLARATION}",
        2: f"Tracking shot showing team reviewing live numbers. {SAFE_ZONE_DECLARATION}",
        3: f"Warm push-in shot onto founder sharing offer. {SAFE_ZONE_DECLARATION}",
    }
    if scene_number == 1:
        return SceneScript(
            scene_number=1,
            duration_seconds=3,
            overlay_text=overlay_text,
            video_prompt=prompts[1],
        )
    return SceneScript(
        scene_number=scene_number,
        duration_seconds=durations[scene_number],
        overlay_text=overlay_text,
        video_prompt=prompts[scene_number],
        stock_search_query="modern office workspace",
        stock_fallback_query="bright studio desk",
    )


def _make_variation() -> AngleVariation:
    """Build a valid 3-scene AngleVariation for service render tests."""
    return AngleVariation(
        angle_type="logica",
        scenes=[
            _make_scene(1, overlay_text="Stop reconciling four spreadsheets"),
            _make_scene(2, overlay_text="Automated runway tracking saves hours weekly."),
            _make_scene(3, overlay_text="Claim your Free cash-flow audit today"),
        ],
        cta_text="Get Free Audit",
    )


def _make_pt_clean_plan() -> StrategicPlanInput:
    """Build a clean synthetic PT StrategicPlanInput without cta_override or claims."""
    return StrategicPlanInput(
        business_name="Studio Exemplo",
        industry="Serviços Digitais",
        entry_offer="Diagnóstico gratuito",
        target_audience="Gestores de pequenas empresas",
        ad_copy_angles=[
            AdCopyAngleSeed(
                angle_type="dor",
                hook="Perdendo horas em planilhas manuais?",
                rationale="Mostra o custo do retrabalho diário.",
            )
        ],
        objections=["Migração parece trabalhosa"],
        lang="pt",
        brand_color="#F8FAFC",
        regulatory_restrictions=RegulatoryRestrictions(forbidden_claims=[]),
    )


def _angle_json(angle_type: AngleType, hook: str, scene3_overlay: str, cta_text: str) -> str:
    """Build deterministic AngleVariation JSON payload for FakeModelClient overrides."""
    s1_prompt = f"Handheld dolly shot opening {angle_type}. {SAFE_ZONE_DECLARATION}"
    s2_prompt = f"Tracking shot clinical workflow {angle_type}. {SAFE_ZONE_DECLARATION}"
    s3_prompt = f"Warm push-in closing {angle_type}. {SAFE_ZONE_DECLARATION}"
    payload = {
        "angle_type": angle_type,
        "scenes": [
            {
                "scene_number": 1,
                "duration_seconds": 3,
                "overlay_text": hook,
                "video_prompt": s1_prompt,
            },
            {
                "scene_number": 2,
                "duration_seconds": 7,
                "overlay_text": "Atendimento humano com planejamento digital em cada etapa.",
                "video_prompt": s2_prompt,
                "stock_search_query": "smiling dentist modern clinic",
                "stock_fallback_query": "clean dental office",
            },
            {
                "scene_number": 3,
                "duration_seconds": 5,
                "overlay_text": scene3_overlay,
                "video_prompt": s3_prompt,
                "stock_search_query": "happy patient modern clinic",
                "stock_fallback_query": "friendly reception desk",
            },
        ],
        "cta_text": cta_text,
    }
    return json.dumps(payload, ensure_ascii=False)


class _ParaphraseErrorModelClient:
    """Delegates angle generation to FakeModelClient and raises on paraphrase calls."""

    def __init__(self, exc: Exception) -> None:
        self._delegate = FakeModelClient()
        self._exc = exc

    async def complete(self, messages: list[dict[str, str]], *, model: str | None = None) -> str:
        """Raise configured exception when handling a paraphrase prompt."""
        combined = "\n".join(msg.get("content", "") for msg in messages)
        if '"matches"' in combined or "copy_fields" in combined:
            raise self._exc
        return await self._delegate.complete(messages, model=model)


class _UnexpectedCrashModelClient:
    """Raises an unexpected RuntimeError on a specific angle."""

    def __init__(self) -> None:
        self._delegate = FakeModelClient()

    async def complete(self, messages: list[dict[str, str]], *, model: str | None = None) -> str:
        """Crash with RuntimeError on 'dor' angle generation."""
        combined = "\n".join(msg.get("content", "") for msg in messages)
        if "angle_type: dor" in combined:
            raise RuntimeError("Unexpected upstream runtime error")
        return await self._delegate.complete(messages, model=model)


class _RecordingVideoClient:
    """VideoClient test double recording submissions and returning per-scene statuses."""

    def __init__(self, *, statuses_by_scene: dict[int, JobState] | None = None) -> None:
        self.submitted: list[tuple[Literal[1, 2, 3], str]] = []
        self._delegate = FakeVideoClient()
        self._statuses_by_scene = statuses_by_scene or {}

    async def submit_scene(self, scene_number: Literal[1, 2, 3], prompt: str) -> QueuedVideoJob:
        """Record submitted scene number and prompt."""
        self.submitted.append((scene_number, prompt))
        return await self._delegate.submit_scene(scene_number, prompt)

    async def poll_scene(self, job: SignedSceneJob) -> SceneJobStatus:
        """Return configured per-scene status or COMPLETED."""
        state = self._statuses_by_scene.get(job.scene_number, "COMPLETED")
        return await FakeVideoClient(force_status=state).poll_scene(job)

    async def fetch_scene_media(self, job: SignedSceneJob) -> tuple[bytes, str]:
        """Return synthetic scene bytes or raise when configured as FAILED."""
        state = self._statuses_by_scene.get(job.scene_number, "COMPLETED")
        return await FakeVideoClient(force_status=state).fetch_scene_media(job)


def _build_service(
    *,
    model_client: ModelClient | None = None,
    video_client: VideoClient | None = None,
    default_judge_passed: bool = True,
) -> VideoAdService:
    """Construct VideoAdService with offline deterministic test doubles."""
    return VideoAdService(
        model_client=model_client or FakeModelClient(),
        video_client=video_client or FakeVideoClient(),
        stock_client=FakeStockClient(),
        judge_client=FakeJudgeClient(default_passed=default_judge_passed),
        job_token_secret=TEST_SIGNING_KEY,
    )


# ---------------------------------------------------------------------------
# generate_storyboard tests
# ---------------------------------------------------------------------------


async def test_generate_storyboard_happy_path_en() -> None:
    """English SaaS fixture produces 4 clean non-degraded variations with WCAG contrast."""
    plan = _load_fixture("saas_en.json")
    overrides = {
        "dor": _angle_json(
            "dor",
            "Surprise burn spikes kill runway",
            "Start your cash-flow audit now",
            "Start audit",
        ),
        "desejo": _angle_json(
            "desejo",
            "Close monthly cash reports fast",
            "Book your cash-flow audit today",
            "Start audit",
        ),
        "logica": _angle_json(
            "logica",
            "Stop reconciling 4 spreadsheets",
            "Claim your cash-flow audit today",
            "Start audit",
        ),
        "prova_social": _angle_json(
            "prova_social",
            "320 SaaS finance teams cut close time",
            "Get your cash-flow audit today",
            "Start audit",
        ),
    }
    response = await _build_service(
        model_client=FakeModelClient(override_responses=overrides)
    ).generate_storyboard(plan)

    assert response.primary_angle == "logica"
    assert response.lang == "en"
    assert response.degraded is False
    assert response.degraded_angles == []
    assert response.needs_human_review is False
    assert response.findings == []
    assert response.cta_text_color == "#FFFFFF"
    assert len(response.variations) == 4
    assert all(v.cta_text == "Get Free Audit" for v in response.variations)


async def test_generate_storyboard_happy_path_pt_without_cta_override() -> None:
    """Portuguese plan without cta_override or forbidden_claims runs cleanly."""
    plan = _make_pt_clean_plan()
    response = await _build_service().generate_storyboard(plan)

    assert response.primary_angle == "dor"
    assert response.lang == "pt"
    assert response.degraded is False
    assert response.cta_text_color == "#111827"
    assert len(response.variations) == 4
    assert all(not v.degraded for v in response.variations)


async def test_generate_storyboard_isolated_fallback_when_1_or_2_angles_fail() -> None:
    """Failing 1 or 2 angles via LlmClientError/LlmOutputError degrades only those angles."""
    plan = _load_fixture("saas_en.json")

    single_fail = FakeModelClient(fail_angles={"dor"})
    resp_one = await _build_service(model_client=single_fail).generate_storyboard(plan)
    assert resp_one.degraded is True
    assert resp_one.degraded_angles == ["dor"]
    assert len(resp_one.variations) == 4
    by_angle_one = {v.angle_type: v for v in resp_one.variations}
    assert by_angle_one["dor"].degraded is True
    assert by_angle_one["logica"].degraded is False

    two_fails = FakeModelClient(
        fail_angles={"dor"},
        override_responses={"desejo": "not valid json", "desejo:retry": "{still invalid"},
    )
    resp_two = await _build_service(model_client=two_fails).generate_storyboard(plan)
    assert resp_two.degraded is True
    assert resp_two.degraded_angles == ["dor", "desejo"]
    by_angle_two = {v.angle_type: v for v in resp_two.variations}
    assert by_angle_two["dor"].degraded is True
    assert by_angle_two["desejo"].degraded is True
    assert by_angle_two["logica"].degraded is False
    assert by_angle_two["prova_social"].degraded is False


async def test_generate_storyboard_all_angles_degraded_skips_paraphrase_check() -> None:
    """When all 4 angles degrade, paraphrase check is skipped and fallback response returns."""
    plan = _load_fixture("saas_en.json")
    all_fail = FakeModelClient(fail_angles=set(ORDERED_ANGLES))
    response = await _build_service(model_client=all_fail).generate_storyboard(plan)

    assert response.degraded is True
    assert set(response.degraded_angles) == set(ORDERED_ANGLES)
    assert all(v.degraded for v in response.variations)


async def test_generate_storyboard_propagates_unexpected_non_llm_exception() -> None:
    """Unexpected non-LLM exceptions during parallel angle generation are not swallowed."""
    plan = _load_fixture("saas_en.json")
    with pytest.raises(RuntimeError, match="Unexpected upstream runtime error"):
        await _build_service(model_client=_UnexpectedCrashModelClient()).generate_storyboard(plan)


async def test_generate_storyboard_healthcare_pt_g2_and_no_procura_false_positive() -> None:
    """G2 auto-corrects channel cta_override while G1 avoids 'procura' false positive for 'cura'."""
    plan = _load_fixture("healthcare_guardrails_pt.json")
    overrides = {
        "dor": _angle_json(
            "dor",
            "Evita sorrir em fotos por manchas?",
            "Agende sua avaliação odontológica",
            "Avaliação gratuita",
        ),
        "desejo": _angle_json(
            "desejo",
            "Confiança ao falar em reuniões",
            "Garanta sua avaliação odontológica",
            "Avaliação gratuita",
        ),
        "logica": _angle_json(
            "logica",
            "Escaneamento 3D mostra cada etapa",
            "Faça sua avaliação odontológica",
            "Avaliação gratuita",
        ),
        "prova_social": _angle_json(
            "prova_social",
            "Quem procura atendimento acolhedor",
            "Marque sua avaliação odontológica",
            "Avaliação gratuita",
        ),
    }
    response = await _build_service(
        model_client=FakeModelClient(override_responses=overrides)
    ).generate_storyboard(plan)

    g2_findings = [f for f in response.findings if f.rule_id == "G2"]
    g1_findings = [f for f in response.findings if f.rule_id == "G1"]
    assert len(g2_findings) == 4
    assert all(f.severity == "auto_corrected" for f in g2_findings)
    assert all(f.original_value == "Chamar no WhatsApp" for f in g2_findings)
    assert all(v.cta_text == "Avaliação odontológica" for v in response.variations)
    assert all(len(v.guardrail_interventions) == 1 for v in response.variations)
    assert g1_findings == []
    assert response.needs_human_review is False


async def test_generate_storyboard_g1_paraphrase_valid_vs_hallucinated_and_unknown_field() -> None:
    """Valid quoted_span flags human review; hallucinated spans and unknown fields are ignored."""
    plan = _load_fixture("saas_en.json")
    client = FakeModelClient(
        paraphrase_matches=[
            {
                "field": "scene_2.overlay_text",
                "claim": "guaranteed ROI",
                "quoted_span": "guided workflow clears the bottleneck",
            },
            {
                "field": "scene_1.overlay_text",
                "claim": "zero financial risk",
                "quoted_span": "hallucinated phrase absent from scene copy",
            },
            {
                "field": "scene_99.overlay_text",
                "claim": "guaranteed ROI",
                "quoted_span": "guided workflow",
            },
        ]
    )
    response = await _build_service(model_client=client).generate_storyboard(plan)

    g1_findings = [f for f in response.findings if f.rule_id == "G1"]
    assert len(g1_findings) == 4
    assert all(f.needs_human_review is True for f in g1_findings)
    assert all(f.field == "scene_2.overlay_text" for f in g1_findings)
    assert response.needs_human_review is True
    assert all(v.needs_human_review is True for v in response.variations)


@pytest.mark.parametrize(
    "client",
    [
        FakeModelClient(override_responses={"paraphrase": "not valid json"}),
        _ParaphraseErrorModelClient(LlmClientError("Paraphrase endpoint timed out")),
    ],
)
async def test_generate_storyboard_paraphrase_llm_errors_gracefully_ignored(
    client: ModelClient,
) -> None:
    """LlmOutputError and LlmClientError during paraphrase checks do not fail storyboard."""
    plan = _load_fixture("saas_en.json")
    response = await _build_service(model_client=client).generate_storyboard(plan)

    assert len(response.variations) == 4
    assert [f for f in response.findings if f.rule_id == "G1"] == []


# ---------------------------------------------------------------------------
# preview_route, start_render, start_hook_test, poll_render_job tests
# ---------------------------------------------------------------------------


async def test_preview_route_evaluates_scenes_2_and_3() -> None:
    """preview_route delegates Scenes 2 and 3 to stock + judge routing."""
    request = RoutePreviewRequest(
        lang="en",
        scenes=[
            _make_scene(2, overlay_text="Proof overlay copy"),
            _make_scene(3, overlay_text="Offer overlay copy"),
        ],
    )
    response = await _build_service().preview_route(request)
    assert [d.scene_number for d in response.decisions] == [2, 3]
    assert all(d.source == "pexels_stock" for d in response.decisions)
    assert response.estimated_judge_cost_usd == 0.012


async def test_start_render_submits_only_escalated_scenes_and_issues_signed_token() -> None:
    """start_render submits only AI-escalated scenes and returns verifiable job_token."""
    variation = _make_variation()

    rec_pass = _RecordingVideoClient()
    resp_pass = await _build_service(video_client=rec_pass, default_judge_passed=True).start_render(
        RenderRequest(variation=variation, max_video_budget_usd=0.54)
    )
    assert [num for num, _ in rec_pass.submitted] == [1]
    assert resp_pass.estimated_video_cost_usd == 0.12
    assert resp_pass.estimated_judge_cost_usd == 0.012
    verified_pass = verify_job_token(resp_pass.job_token, TEST_SIGNING_KEY)
    assert [job.scene_number for job in verified_pass] == [1]

    rec_fail = _RecordingVideoClient()
    resp_fail = await _build_service(
        video_client=rec_fail, default_judge_passed=False
    ).start_render(RenderRequest(variation=variation, max_video_budget_usd=0.54))
    assert [num for num, _ in rec_fail.submitted] == [1, 2, 3]
    assert resp_fail.estimated_video_cost_usd == 0.54
    verified_fail = verify_job_token(resp_fail.job_token, TEST_SIGNING_KEY)
    assert [job.scene_number for job in verified_fail] == [1, 2, 3]


@pytest.mark.parametrize("lang", ["en", "pt"])
async def test_start_hook_test_submits_only_scene1_and_retains_scenes_2_and_3(
    lang: Literal["en", "pt"],
) -> None:
    """start_hook_test submits only Scene 1 and marks Scenes 2-3 as sample_pregenerated."""
    recorder = _RecordingVideoClient()
    scene1 = _make_scene(1, overlay_text="New opening hook test")
    request = HookTestRequest(
        scene1=scene1,
        fixed_scenes=[
            _make_scene(2, overlay_text="Retained scene 2"),
            _make_scene(3, overlay_text="Retained scene 3"),
        ],
        lang=lang,
    )
    response = await _build_service(video_client=recorder).start_hook_test(request)

    assert recorder.submitted == [(1, scene1.video_prompt)]
    verified = verify_job_token(response.job_token, TEST_SIGNING_KEY)
    assert [job.scene_number for job in verified] == [1]
    assert [d.source for d in response.decisions] == [
        "openrouter_video",
        "sample_pregenerated",
        "sample_pregenerated",
    ]
    assert response.estimated_video_cost_usd == 0.12
    assert response.estimated_judge_cost_usd == 0.0


@pytest.mark.parametrize("expected_state", ["COMPLETED", "IN_QUEUE", "IN_PROGRESS", "FAILED"])
async def test_poll_render_job_single_scene_states(expected_state: JobState) -> None:
    """poll_render_job maps every single-scene state and rewrites completed media URL."""
    service = _build_service(video_client=FakeVideoClient(force_status=expected_state))
    started = await service.start_hook_test(
        HookTestRequest(
            scene1=_make_scene(1, overlay_text="Hook"),
            fixed_scenes=[
                _make_scene(2, overlay_text="Proof"),
                _make_scene(3, overlay_text="Offer"),
            ],
        )
    )
    polled = await service.poll_render_job(started.job_token)
    assert polled.status == expected_state
    assert len(polled.scenes) == 1
    assert polled.scenes[0].status == expected_state
    expected_url = (
        f"/v1/video-ads/jobs/{started.job_token}/scenes/1/media"
        if expected_state == "COMPLETED"
        else None
    )
    assert polled.scenes[0].media_url == expected_url


@pytest.mark.parametrize(
    ("statuses_by_scene", "expected_aggregate"),
    [
        ({1: "COMPLETED", 2: "COMPLETED", 3: "COMPLETED"}, "COMPLETED"),
        ({1: "COMPLETED", 2: "IN_QUEUE", 3: "COMPLETED"}, "IN_QUEUE"),
        ({1: "COMPLETED", 2: "IN_PROGRESS", 3: "IN_QUEUE"}, "IN_PROGRESS"),
        ({1: "COMPLETED", 2: "IN_PROGRESS", 3: "FAILED"}, "FAILED"),
    ],
)
async def test_poll_render_job_multi_scene_aggregation_precedence(
    statuses_by_scene: dict[int, JobState],
    expected_aggregate: JobState,
) -> None:
    """poll_render_job aggregates multi-scene statuses by failure/progress/queue precedence."""
    video_client = _RecordingVideoClient(statuses_by_scene=statuses_by_scene)
    service = _build_service(video_client=video_client, default_judge_passed=False)
    accepted = await service.start_render(
        RenderRequest(variation=_make_variation(), max_video_budget_usd=0.54)
    )
    polled = await service.poll_render_job(accepted.job_token)

    assert polled.status == expected_aggregate
    assert [scene.scene_number for scene in polled.scenes] == [1, 2, 3]
    for scene in polled.scenes:
        if scene.status == "COMPLETED":
            assert (
                scene.media_url
                == f"/v1/video-ads/jobs/{accepted.job_token}/scenes/{scene.scene_number}/media"
            )
        else:
            assert scene.media_url is None


async def test_poll_render_job_rejects_invalid_token() -> None:
    """poll_render_job rejects tampered or malformed job tokens."""
    with pytest.raises(JobTokenError):
        await _build_service().poll_render_job("invalid-token")


async def test_fetch_render_scene_media_success_and_errors() -> None:
    """fetch_render_scene_media returns bytes for tracked scenes and rejects missing ones."""
    service = _build_service()
    started = await service.start_hook_test(
        HookTestRequest(
            scene1=_make_scene(1, overlay_text="Hook"),
            fixed_scenes=[
                _make_scene(2, overlay_text="Proof"),
                _make_scene(3, overlay_text="Offer"),
            ],
        )
    )
    media_bytes, content_type = await service.fetch_render_scene_media(started.job_token, 1)
    assert media_bytes == b"FAKE_MP4_SCENE_1"
    assert content_type == "video/mp4"

    with pytest.raises(JobTokenError, match="Scene not found in job token: 2"):
        await service.fetch_render_scene_media(started.job_token, 2)

    with pytest.raises(JobTokenError):
        await service.fetch_render_scene_media("invalid-token", 1)
