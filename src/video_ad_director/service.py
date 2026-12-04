"""High-level orchestration service for storyboard generation, routing, and video rendering."""

import asyncio

from video_ad_director.domain import (
    apply_guardrails,
    build_fallback_variation,
    build_g1_paraphrase_finding,
    compute_wcag_text_color,
    select_primary_angle,
)
from video_ad_director.exceptions import JobTokenError, LlmClientError, LlmOutputError
from video_ad_director.job_token import SignedSceneJob, create_job_token, verify_job_token
from video_ad_director.llm import DEFAULT_TEXT_MODEL, ModelClient
from video_ad_director.media_router import plan_render_routing, route_preview_scenes
from video_ad_director.models import (
    ORDERED_ANGLES,
    AngleType,
    AngleVariation,
    GuardrailFinding,
    HookTestRequest,
    JobState,
    JobStatusResponse,
    Language,
    RenderAcceptedResponse,
    RenderRequest,
    RoutePreviewRequest,
    RoutePreviewResponse,
    SceneJobStatus,
    SceneRoutingDecision,
    StoryboardResponse,
    StrategicPlanInput,
)
from video_ad_director.parser import generate_angle_with_retry, parse_paraphrase_matches
from video_ad_director.prompt import build_paraphrase_messages
from video_ad_director.stock_client import StockVideoClient
from video_ad_director.video_client import VIDEO_SCENE_COST_USD, VideoClient
from video_ad_director.video_judge import VideoJudgeClient


def _aggregate_job_state(scenes: list[SceneJobStatus]) -> JobState:
    """Compute overall render job state from individual scene job statuses."""
    statuses = {scene.status for scene in scenes}
    if "FAILED" in statuses:
        return "FAILED"
    if "IN_PROGRESS" in statuses:
        return "IN_PROGRESS"
    if "IN_QUEUE" in statuses:
        return "IN_QUEUE"
    return "COMPLETED"


def _hook_test_decisions(lang: Language) -> list[SceneRoutingDecision]:
    """Build routing telemetry for Scene 1 AI generation and fixed Scenes 2-3."""
    s1_reason = (
        "Cena 1 regenerada via IA para teste de gancho."
        if lang == "pt"
        else "Scene 1 regenerated via AI for hook replacement test."
    )
    kept_reason = "Mantida do anúncio base." if lang == "pt" else "Retained from baseline ad."
    scene1 = SceneRoutingDecision(
        scene_number=1,
        source="openrouter_video",
        score=3,
        criteria_passed=3,
        reason=s1_reason,
        cost_usd=VIDEO_SCENE_COST_USD[1],
    )
    kept = [
        SceneRoutingDecision(
            scene_number=num,
            source="sample_pregenerated",
            score=3,
            criteria_passed=3,
            reason=kept_reason,
            cost_usd=0.0,
        )
        for num in (2, 3)
    ]
    return [scene1, *kept]


class VideoAdService:
    """Application service coordinating LLM storyboards, guardrails, media routing, and renders."""

    def __init__(
        self,
        *,
        model_client: ModelClient,
        video_client: VideoClient,
        stock_client: StockVideoClient,
        judge_client: VideoJudgeClient,
        job_token_secret: str,
        text_model: str = DEFAULT_TEXT_MODEL,
    ) -> None:
        """Initialize the service with injected model, media, judge, and token dependencies."""
        self._model_client = model_client
        self._video_client = video_client
        self._stock_client = stock_client
        self._judge_client = judge_client
        self._job_token_secret = job_token_secret
        self._text_model = text_model

    async def _generate_raw_variations(
        self, plan: StrategicPlanInput
    ) -> tuple[list[AngleVariation], list[AngleType]]:
        """Generate all 4 angles in parallel, isolating per-angle failures into fallbacks."""
        raw_results = await asyncio.gather(
            *(
                generate_angle_with_retry(self._model_client, plan, angle, model=self._text_model)
                for angle in ORDERED_ANGLES
            ),
            return_exceptions=True,
        )
        variations: list[AngleVariation] = []
        degraded_angles: list[AngleType] = []
        for angle, result in zip(ORDERED_ANGLES, raw_results, strict=True):
            if isinstance(result, (LlmClientError, LlmOutputError)):
                variations.append(build_fallback_variation(angle, plan))
                degraded_angles.append(angle)
                continue
            if isinstance(result, BaseException):
                raise result
            updated = (
                result.model_copy(update={"cta_text": plan.cta_override})
                if plan.cta_override
                else result
            )
            variations.append(updated)
        return variations, degraded_angles

    async def _check_paraphrases_for_variation(
        self,
        variation: AngleVariation,
        forbidden_claims: list[str],
        lang: Language,
    ) -> list[GuardrailFinding]:
        """Run optional LLM G1 paraphrase detection on one non-degraded variation."""
        messages = build_paraphrase_messages(variation, forbidden_claims, lang)
        try:
            raw_text = await self._model_client.complete(messages, model=self._text_model)
            matches = parse_paraphrase_matches(raw_text)
        except (LlmClientError, LlmOutputError):
            return []

        copy_fields = {
            f"scene_{scene.scene_number}.overlay_text": scene.overlay_text
            for scene in variation.scenes
        }
        copy_fields["cta_text"] = variation.cta_text

        findings: list[GuardrailFinding] = []
        for match in matches:
            source_text = copy_fields.get(match["field"])
            if source_text is None:
                continue
            finding = build_g1_paraphrase_finding(
                variation.angle_type,
                match["field"],
                source_text,
                match["quoted_span"],
                match["claim"],
                lang,
            )
            if finding is not None:
                findings.append(finding)
        return findings

    async def _collect_paraphrase_findings(
        self,
        variations: list[AngleVariation],
        plan: StrategicPlanInput,
    ) -> list[GuardrailFinding]:
        """Run parallel G1 paraphrase checks across non-degraded variations when claims exist."""
        claims = plan.regulatory_restrictions.forbidden_claims
        if not claims:
            return []
        non_degraded = [var for var in variations if not var.degraded]
        if not non_degraded:
            return []
        grouped = await asyncio.gather(
            *(self._check_paraphrases_for_variation(var, claims, plan.lang) for var in non_degraded)
        )
        return [finding for batch in grouped for finding in batch]

    async def generate_storyboard(self, plan: StrategicPlanInput) -> StoryboardResponse:
        """Generate 4 strategic angle variations with hybrid guardrails and WCAG CTA contrast."""
        raw_variations, degraded_angles = await self._generate_raw_variations(plan)
        guarded_variations, findings = apply_guardrails(raw_variations, plan)
        paraphrase_findings = await self._collect_paraphrase_findings(guarded_variations, plan)
        findings.extend(paraphrase_findings)

        flagged_angles = {finding.angle for finding in findings if finding.needs_human_review}
        final_variations = [
            var.model_copy(update={"needs_human_review": True})
            if var.angle_type in flagged_angles and not var.needs_human_review
            else var
            for var in guarded_variations
        ]
        needs_human_review = any(var.needs_human_review for var in final_variations) or any(
            finding.needs_human_review for finding in findings
        )
        primary_angle, selection_reason = select_primary_angle(plan)
        return StoryboardResponse(
            primary_angle=primary_angle,
            selection_reason=selection_reason,
            lang=plan.lang,
            degraded=bool(degraded_angles),
            degraded_angles=degraded_angles,
            needs_human_review=needs_human_review,
            variations=final_variations,
            findings=findings,
            cta_text_color=compute_wcag_text_color(plan.brand_color),
        )

    async def preview_route(self, request: RoutePreviewRequest) -> RoutePreviewResponse:
        """Preview stock clip selection and multimodal judge verdicts for Scenes 2 and 3."""
        return await route_preview_scenes(
            request.scenes, self._stock_client, self._judge_client, lang=request.lang
        )

    async def start_render(self, request: RenderRequest) -> RenderAcceptedResponse:
        """Route scenes under budget, submit AI scenes to queue, and return signed job token."""
        plans, judge_cost = await plan_render_routing(
            request.variation,
            request.max_video_budget_usd,
            self._stock_client,
            self._judge_client,
            lang=request.lang,
        )
        escalated = [plan for plan in plans if plan.needs_ai_escalation]
        queued_jobs = await asyncio.gather(
            *(
                self._video_client.submit_scene(plan.decision.scene_number, plan.prompt)
                for plan in escalated
            )
        )
        signed_jobs = [
            SignedSceneJob(job.scene_number, job.status_url, job.response_url)
            for job in queued_jobs
        ]
        job_token = create_job_token(signed_jobs, self._job_token_secret)
        video_cost = round(sum(plan.decision.cost_usd for plan in plans), 6)
        return RenderAcceptedResponse(
            job_token=job_token,
            decisions=[plan.decision for plan in plans],
            estimated_video_cost_usd=video_cost,
            estimated_judge_cost_usd=judge_cost,
        )

    async def start_hook_test(self, request: HookTestRequest) -> RenderAcceptedResponse:
        """Regenerate only Scene 1 hook while keeping Scenes 2 and 3 fixed."""
        queued = await self._video_client.submit_scene(1, request.scene1.video_prompt)
        signed_jobs = [SignedSceneJob(queued.scene_number, queued.status_url, queued.response_url)]
        job_token = create_job_token(signed_jobs, self._job_token_secret)
        return RenderAcceptedResponse(
            job_token=job_token,
            decisions=_hook_test_decisions(request.lang),
            estimated_video_cost_usd=VIDEO_SCENE_COST_USD[1],
            estimated_judge_cost_usd=0.0,
        )

    async def poll_render_job(self, job_token: str) -> JobStatusResponse:
        """Verify stateless render job token and poll all tracked scenes in parallel."""
        signed_jobs = verify_job_token(job_token, self._job_token_secret)
        raw_statuses = list(
            await asyncio.gather(*(self._video_client.poll_scene(job) for job in signed_jobs))
        )
        scene_statuses = [
            status.model_copy(
                update={
                    "media_url": (
                        f"/v1/video-ads/jobs/{job_token}/scenes/{status.scene_number}/media"
                    )
                }
            )
            if status.status == "COMPLETED"
            else status
            for status in raw_statuses
        ]
        return JobStatusResponse(status=_aggregate_job_state(scene_statuses), scenes=scene_statuses)

    async def fetch_render_scene_media(
        self, job_token: str, scene_number: int
    ) -> tuple[bytes, str]:
        """Verify job_token and download authenticated video bytes for the requested scene."""
        signed_jobs = verify_job_token(job_token, self._job_token_secret)
        target_job = next((job for job in signed_jobs if job.scene_number == scene_number), None)
        if target_job is None:
            raise JobTokenError(f"Scene not found in job token: {scene_number}")
        return await self._video_client.fetch_scene_media(target_job)
