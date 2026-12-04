"""Quality-driven media routing between AI hook generation and Pexels stock B-roll."""

import asyncio
from dataclasses import dataclass

from video_ad_director.exceptions import StockMediaError
from video_ad_director.models import (
    AngleVariation,
    JudgeVerdict,
    Language,
    RoutePreviewResponse,
    SceneRoutingDecision,
    SceneScript,
)
from video_ad_director.stock_client import (
    PEXELS_TOP_CANDIDATES,
    StockClipCandidate,
    StockVideoClient,
)
from video_ad_director.video_client import VIDEO_SCENE_COST_USD
from video_ad_director.video_judge import ESTIMATED_JUDGE_COST_PER_CLIP_USD, VideoJudgeClient

BUDGET_EPSILON = 1e-9


@dataclass(frozen=True)
class RoutedScenePlan:
    """Routing outcome pairing a telemetry decision with AI escalation metadata."""

    decision: SceneRoutingDecision
    needs_ai_escalation: bool
    prompt: str


def _scene1_ai_reason(lang: Language) -> str:
    """Return localized routing rationale for always-AI Scene 1."""
    if lang == "pt":
        return "Cena 1 (Gancho 3s) usa geração por IA para máximo impacto inicial."
    return "Scene 1 (3s Hook) always uses AI video generation for maximum opening impact."


def _escalation_reason(scene_number: int, lang: Language) -> str:
    """Return localized escalation rationale when stock fails quality criteria."""
    if lang == "pt":
        return f"Cena {scene_number} escalada para geração por IA após avaliação do stock."
    return f"Scene {scene_number} escalated to AI video generation after stock evaluation."


def _select_best_clip(
    candidates: list[StockClipCandidate], verdicts: tuple[JudgeVerdict, ...]
) -> tuple[StockClipCandidate, JudgeVerdict]:
    """Select the highest-ranked passing clip or highest-criteria partial match."""
    evaluated = list(zip(candidates, verdicts, strict=True))
    passing = [pair for pair in evaluated if pair[1].is_passed]
    if passing:
        return max(passing, key=lambda pair: (pair[1].tie_break_score, pair[0].duration_seconds))
    return max(evaluated, key=lambda pair: (pair[1].criteria_passed_count, pair[1].tie_break_score))


async def evaluate_stock_scene(
    scene: SceneScript,
    stock_client: StockVideoClient,
    judge_client: VideoJudgeClient,
    *,
    lang: Language = "en",
) -> tuple[SceneRoutingDecision, float]:
    """Search portrait stock clips for a scene and rank top candidates via multimodal judge."""
    del lang
    query = scene.stock_search_query or scene.video_prompt
    raw = await stock_client.search_portrait(
        query, scene.stock_fallback_query, limit=PEXELS_TOP_CANDIDATES
    )
    candidates = raw[:PEXELS_TOP_CANDIDATES]
    if not candidates:
        raise StockMediaError(f"No stock candidates returned for scene {scene.scene_number}.")

    verdicts = await asyncio.gather(
        *(judge_client.evaluate_clip(scene, candidate.media_url) for candidate in candidates)
    )
    judge_cost = round(len(candidates) * ESTIMATED_JUDGE_COST_PER_CLIP_USD, 6)
    best_clip, best_verdict = _select_best_clip(candidates, tuple(verdicts))
    decision = SceneRoutingDecision(
        scene_number=scene.scene_number,
        source="pexels_stock",
        media_url=best_clip.media_url,
        score=best_verdict.tie_break_score,
        criteria_passed=best_verdict.criteria_passed_count,
        reason=best_verdict.reason,
        low_adherence_warning=not best_verdict.is_passed,
        cost_usd=0.0,
        attribution=best_clip.attribution,
    )
    return decision, judge_cost


async def route_preview_scenes(
    scenes: list[SceneScript],
    stock_client: StockVideoClient,
    judge_client: VideoJudgeClient,
    *,
    lang: Language = "en",
) -> RoutePreviewResponse:
    """Evaluate stock routing in parallel for preview scenes (Scenes 2 and 3)."""
    results = await asyncio.gather(
        *(evaluate_stock_scene(scene, stock_client, judge_client, lang=lang) for scene in scenes)
    )
    decisions = [decision for decision, _ in results]
    total_judge_cost = round(sum(cost for _, cost in results), 6)
    return RoutePreviewResponse(decisions=decisions, estimated_judge_cost_usd=total_judge_cost)


async def _evaluate_stock_plan(
    scene: SceneScript,
    stock_client: StockVideoClient,
    judge_client: VideoJudgeClient,
    lang: Language,
) -> tuple[RoutedScenePlan, float]:
    """Evaluate a stock scene and convert StockMediaError into a failed placeholder."""
    try:
        decision, judge_cost = await evaluate_stock_scene(
            scene, stock_client, judge_client, lang=lang
        )
        return RoutedScenePlan(
            decision=decision, needs_ai_escalation=False, prompt=scene.video_prompt
        ), judge_cost
    except StockMediaError as exc:
        placeholder = SceneRoutingDecision(
            scene_number=scene.scene_number,
            source="pexels_stock",
            media_url=None,
            score=0,
            criteria_passed=0,
            reason=str(exc) or "Stock media search failed.",
            low_adherence_warning=True,
            cost_usd=0.0,
        )
        return RoutedScenePlan(
            decision=placeholder, needs_ai_escalation=False, prompt=scene.video_prompt
        ), 0.0


def _apply_budget_escalations(
    plans_by_scene: dict[int, RoutedScenePlan],
    remaining_budget: float,
    lang: Language,
) -> None:
    """Escalate worst-scoring failed stock scenes to AI generation within remaining budget."""
    failed = [
        plan
        for scene_num, plan in plans_by_scene.items()
        if scene_num != 1 and (plan.decision.criteria_passed < 3 or plan.decision.media_url is None)
    ]
    failed.sort(
        key=lambda p: (p.decision.criteria_passed, p.decision.score, p.decision.scene_number)
    )
    for plan in failed:
        scene_num = plan.decision.scene_number
        ai_cost = VIDEO_SCENE_COST_USD[scene_num]
        if remaining_budget + BUDGET_EPSILON >= ai_cost:
            update = {
                "source": "openrouter_video",
                "media_url": None,
                "low_adherence_warning": False,
                "cost_usd": ai_cost,
                "attribution": None,
                "reason": _escalation_reason(scene_num, lang),
            }
            plans_by_scene[scene_num] = RoutedScenePlan(
                decision=plan.decision.model_copy(update=update),
                needs_ai_escalation=True,
                prompt=plan.prompt,
            )
            remaining_budget = round(remaining_budget - ai_cost, 6)
            continue
        if plan.decision.media_url is None:
            raise StockMediaError(
                f"Scene {scene_num} has no stock clip and insufficient budget for AI escalation."
            )


async def plan_render_routing(
    variation: AngleVariation,
    max_video_budget_usd: float,
    stock_client: StockVideoClient,
    judge_client: VideoJudgeClient,
    *,
    lang: Language = "en",
) -> tuple[list[RoutedScenePlan], float]:
    """Plan per-scene AI vs stock routing across Scenes 1-3 under a strict video budget."""
    scene1 = variation.scenes[0]
    scene1_decision = SceneRoutingDecision(
        scene_number=1,
        source="openrouter_video",
        media_url=None,
        score=3,
        criteria_passed=3,
        reason=_scene1_ai_reason(lang),
        low_adherence_warning=False,
        cost_usd=VIDEO_SCENE_COST_USD[1],
    )
    plans_by_scene: dict[int, RoutedScenePlan] = {
        1: RoutedScenePlan(
            decision=scene1_decision, needs_ai_escalation=True, prompt=scene1.video_prompt
        )
    }
    remaining_budget = round(max_video_budget_usd - VIDEO_SCENE_COST_USD[1], 6)

    stock_results = await asyncio.gather(
        *(
            _evaluate_stock_plan(scene, stock_client, judge_client, lang)
            for scene in variation.scenes[1:]
        )
    )
    total_judge_cost = round(sum(cost for _, cost in stock_results), 6)
    for plan, _ in stock_results:
        plans_by_scene[plan.decision.scene_number] = plan

    _apply_budget_escalations(plans_by_scene, remaining_budget, lang)
    ordered = [plans_by_scene[num] for num in sorted(plans_by_scene)]
    return ordered, total_judge_cost
