"""End-to-end smoke verification runner for dry-run and live upstream integrations."""

import argparse
import asyncio
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from video_ad_director import llm, parser, prompt, stock_client, video_client, video_judge
from video_ad_director.job_token import SignedSceneJob
from video_ad_director.models import (
    AdCopyAngleSeed,
    SceneJobStatus,
    SceneScript,
    StrategicPlanInput,
)
from video_ad_director.settings import Settings

SmokeMode = Literal["dry-run", "live"]
DEFAULT_POLL_TIMEOUT_SECONDS = 120.0
DEFAULT_POLL_INTERVAL_SECONDS = 3.0
DEFAULT_STOCK_FALLBACK_QUERY = "business office team"
FIXTURE_PATH = REPO_ROOT / "tests" / "fixtures" / "saas_en.json"
LIVE_REQUIRED_ENV_FIELDS: tuple[tuple[str, str], ...] = (
    ("OPENROUTER_API_KEY", "openrouter_api_key"),
    ("PEXELS_API_KEY", "pexels_api_key"),
)


@dataclass(frozen=True)
class SmokeClients:
    """Bundled upstream or fake clients used across all four smoke stages."""

    model_client: llm.ModelClient
    stock_client: stock_client.StockVideoClient
    judge_client: video_judge.VideoJudgeClient
    video_client: video_client.VideoClient


def _elapsed_ms(started: float) -> float:
    """Return elapsed milliseconds rounded to 2 decimal places."""
    return round((time.perf_counter() - started) * 1000, 2)


def _default_plan() -> StrategicPlanInput:
    """Load the English SaaS fixture or return an inline FlowLedger strategic plan."""
    if FIXTURE_PATH.exists():
        return StrategicPlanInput.model_validate_json(FIXTURE_PATH.read_text(encoding="utf-8"))
    seed = AdCopyAngleSeed(
        angle_type="dor",
        hook="Surprise burn spikes kill startup runway before board meetings",
        rationale="Highlights blind spots from delayed bank and billing syncs.",
    )
    return StrategicPlanInput(
        business_name="FlowLedger",
        industry="B2B SaaS / Fintech",
        entry_offer="Free cash-flow audit",
        target_audience="SaaS founders and finance leads at 10-to-100 person startups",
        ad_copy_angles=[seed],
        objections=["We already track cash flow in spreadsheets"],
        lang="en",
        brand_color="#1E3A8A",
        cta_override="Get Free Audit",
    )


def _find_missing_live_keys(settings: Settings) -> list[str]:
    """Return env var names whose configured Settings values are empty or blank."""
    return [
        env
        for env, attr in LIVE_REQUIRED_ENV_FIELDS
        if not str(getattr(settings, attr, "")).strip()
    ]


def _build_clients(mode: SmokeMode, settings: Settings) -> SmokeClients:
    """Instantiate deterministic fake clients for dry-run or live HTTP clients."""
    if mode == "dry-run":
        return SmokeClients(
            llm.FakeModelClient(),
            stock_client.FakeStockClient(),
            video_judge.FakeJudgeClient(),
            video_client.FakeVideoClient(),
        )
    return SmokeClients(
        llm.OpenRouterClient(settings.openrouter_api_key, model=settings.llm_text_model),
        stock_client.PexelsStockClient(settings.pexels_api_key),
        video_judge.MultimodalJudgeClient(
            settings.openrouter_api_key, model=settings.llm_judge_model
        ),
        video_client.OpenRouterVideoClient(settings.openrouter_api_key, model=settings.video_model),
    )


async def _run_stock_and_judge_stages(
    scene_2: SceneScript, clients: SmokeClients, settings: Settings
) -> tuple[dict[str, object], dict[str, object]]:
    """Search Pexels portrait clips for Scene 2 and evaluate the top clip at 1 fps."""
    stock_started = time.perf_counter()
    query = scene_2.stock_search_query or DEFAULT_STOCK_FALLBACK_QUERY
    candidates = await clients.stock_client.search_portrait(
        query, scene_2.stock_fallback_query, limit=3
    )
    if not candidates:
        raise RuntimeError("Stock search returned zero candidates.")
    top = candidates[0]
    stock_stage: dict[str, object] = {
        "latency_ms": _elapsed_ms(stock_started),
        "candidates_count": len(candidates),
        "top_clip_id": top.clip_id,
        "attribution": top.attribution,
    }
    judge_started = time.perf_counter()
    verdict = await clients.judge_client.evaluate_clip(scene_2, top.media_url)
    judge_stage: dict[str, object] = {
        "latency_ms": _elapsed_ms(judge_started),
        "passed": verdict.is_passed,
        "tie_break_score": verdict.tie_break_score,
        "reason": verdict.reason,
        "model": settings.llm_judge_model,
    }
    return stock_stage, judge_stage


async def _run_video_stage(
    scene_1: SceneScript,
    clients: SmokeClients,
    settings: Settings,
    *,
    poll_timeout: float,
    poll_interval: float,
) -> dict[str, object]:
    """Submit Scene 1 to OpenRouter Video, poll until terminal, and download completed bytes."""
    submit_started = time.perf_counter()
    queued = await clients.video_client.submit_scene(1, scene_1.video_prompt)
    submit_latency_ms = _elapsed_ms(submit_started)
    signed_job = SignedSceneJob(1, queued.status_url, queued.response_url)
    poll_started = time.perf_counter()
    deadline = poll_started + max(0.0, poll_timeout)
    polls = 0
    while True:
        polls += 1
        status_result: SceneJobStatus = await clients.video_client.poll_scene(signed_job)
        remaining = deadline - time.perf_counter()
        if status_result.status in ("COMPLETED", "FAILED") or remaining <= 0:
            break
        await asyncio.sleep(min(max(0.0, poll_interval), remaining))
    media_bytes, content_type = (
        await clients.video_client.fetch_scene_media(signed_job)
        if status_result.status == "COMPLETED"
        else (b"", None)
    )
    return {
        "submit_latency_ms": submit_latency_ms,
        "poll_latency_ms": _elapsed_ms(poll_started),
        "polls": polls,
        "status": status_result.status,
        "media_url": status_result.media_url,
        "media_bytes": len(media_bytes),
        "content_type": content_type,
        "error": status_result.error,
        "estimated_cost_usd": video_client.VIDEO_SCENE_COST_USD[1],
        "model": settings.video_model,
    }


async def run_smoke(
    *,
    mode: SmokeMode,
    settings: Settings,
    clients: SmokeClients,
    plan: StrategicPlanInput | None = None,
    poll_timeout: float = DEFAULT_POLL_TIMEOUT_SECONDS,
    poll_interval: float = DEFAULT_POLL_INTERVAL_SECONDS,
) -> dict[str, object]:
    """Execute all four smoke stages and return a JSON-serializable summary report."""
    text_started = time.perf_counter()
    raw = await clients.model_client.complete(
        prompt.build_angle_messages(plan or _default_plan(), "dor"), model=settings.llm_text_model
    )
    variation = parser.parse_angle_variation(raw, "dor")
    text_stage: dict[str, object] = {
        "latency_ms": _elapsed_ms(text_started),
        "angle": "dor",
        "model": settings.llm_text_model,
        "overlay_text_scene_1": variation.scenes[0].overlay_text,
    }
    scene_1, scene_2 = variation.scenes[0], variation.scenes[1]
    stock_stage, judge_stage = await _run_stock_and_judge_stages(scene_2, clients, settings)
    video_stage = await _run_video_stage(
        scene_1, clients, settings, poll_timeout=poll_timeout, poll_interval=poll_interval
    )
    return {
        "mode": mode,
        "stages": {
            "text_angle": text_stage,
            "pexels_search": stock_stage,
            "video_judge": judge_stage,
            "video_generation": video_stage,
        },
    }


def _parse_args(argv: list[str] | None = None) -> tuple[SmokeMode, float, float, Path | None]:
    """Parse CLI options into (mode, poll_timeout, poll_interval, output)."""
    argp = argparse.ArgumentParser(description="Run dry-run or live upstream smoke checks.")
    argp.add_argument("--mode", choices=("dry-run", "live"), default="dry-run")
    argp.add_argument("--poll-timeout", type=float, default=DEFAULT_POLL_TIMEOUT_SECONDS)
    argp.add_argument("--poll-interval", type=float, default=DEFAULT_POLL_INTERVAL_SECONDS)
    argp.add_argument("--output", type=Path, default=None)
    ns = argp.parse_args(argv)
    mode: SmokeMode = "live" if ns.mode == "live" else "dry-run"
    out = ns.output if isinstance(ns.output, Path) else None
    return mode, float(ns.poll_timeout), float(ns.poll_interval), out


def main(argv: list[str] | None = None) -> int:
    """CLI entry point validating live credentials before executing smoke stages."""
    mode, poll_timeout, poll_interval, output = _parse_args(argv)
    settings = Settings()
    if mode == "live":
        missing = _find_missing_live_keys(settings)
        if missing:
            msg = ", ".join(missing)
            print(
                f"Error: missing required environment variable(s) for live mode: {msg}",
                file=sys.stderr,
            )
            return 1

    report = asyncio.run(
        run_smoke(
            mode=mode,
            settings=settings,
            clients=_build_clients(mode, settings),
            poll_timeout=poll_timeout,
            poll_interval=poll_interval,
        )
    )
    serialized = json.dumps(report, indent=2)
    print(serialized)
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(serialized + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
