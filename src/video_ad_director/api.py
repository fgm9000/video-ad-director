"""FastAPI entrypoint exposing storyboard, media-routing preview, and render endpoints."""

import json
import logging
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, Response

from video_ad_director import __version__
from video_ad_director.exceptions import (
    JobTokenError,
    JudgeClientError,
    StockMediaError,
    VideoAdError,
    VideoClientError,
)
from video_ad_director.limits import (
    LimitReason,
    RateLimiter,
    extract_client_ip,
    is_valid_demo_key,
)
from video_ad_director.llm import FakeModelClient, OpenRouterClient
from video_ad_director.models import (
    HookTestRequest,
    JobStatusResponse,
    Language,
    RenderAcceptedResponse,
    RenderRequest,
    RoutePreviewRequest,
    RoutePreviewResponse,
    StoryboardResponse,
    StrategicPlanInput,
)
from video_ad_director.service import VideoAdService
from video_ad_director.settings import Settings, get_settings
from video_ad_director.stock_client import FakeStockClient, PexelsStockClient
from video_ad_director.video_client import FakeVideoClient, OpenRouterVideoClient
from video_ad_director.video_judge import FakeJudgeClient, MultimodalJudgeClient

logger = logging.getLogger("video_ad_director.api")

_EPHEMERAL_HMAC_FALLBACK = "ephemeral-job-secret"

_AUTH_MISSING = {"en": "Missing X-Demo-Key header.", "pt": "Cabecalho X-Demo-Key ausente."}
_AUTH_INVALID = {"en": "Invalid X-Demo-Key header.", "pt": "Cabecalho X-Demo-Key invalido."}


def _log_event(event: str, **metrics: str | int | float | bool) -> None:
    """Emit a single-line JSON operational log without credentials, payloads, or client IPs."""
    logger.info(json.dumps({"event": event, **metrics}, ensure_ascii=False))


def _log_timed(event: str, started_at: float, **metrics: str | int | float | bool) -> None:
    """Emit a timed operational log event with latency_ms."""
    latency_ms = round((time.perf_counter() - started_at) * 1000.0, 2)
    _log_event(event, **metrics, latency_ms=latency_ms)


def _client_ip(request: Request) -> str:
    """Extract normalized client IP for rate limiting without logging it."""
    fallback_host = request.client.host if request.client is not None else None
    return extract_client_ip(request.headers.get("X-Forwarded-For"), fallback_host)


def _build_default_service(settings: Settings) -> VideoAdService:
    """Wire fake or live HTTP clients into VideoAdService based on runtime settings."""
    signing_value = settings.job_token_secret or _EPHEMERAL_HMAC_FALLBACK
    if settings.fake_model:
        return VideoAdService(
            model_client=FakeModelClient(),
            video_client=FakeVideoClient(),
            stock_client=FakeStockClient(),
            judge_client=FakeJudgeClient(),
            job_token_secret=signing_value,
            text_model=settings.llm_text_model,
        )
    openrouter_key = settings.openrouter_api_key
    return VideoAdService(
        model_client=OpenRouterClient(openrouter_key, model=settings.llm_text_model),
        video_client=OpenRouterVideoClient(openrouter_key, model=settings.video_model),
        stock_client=PexelsStockClient(settings.pexels_api_key),
        judge_client=MultimodalJudgeClient(openrouter_key, model=settings.llm_judge_model),
        job_token_secret=signing_value,
        text_model=settings.llm_text_model,
    )


def _require_presenter_key(request: Request, settings: Settings, lang: Language = "en") -> None:
    """Validate X-Demo-Key header for presenter-authenticated render endpoints."""
    provided = request.headers.get("X-Demo-Key")
    if provided is None or not provided.strip():
        raise HTTPException(status_code=401, detail=_AUTH_MISSING[lang])
    if not is_valid_demo_key(provided, settings.live_render_token):
        raise HTTPException(status_code=403, detail=_AUTH_INVALID[lang])


def _enforce_rate_limit(allowed: bool, reason: LimitReason | None, message: str | None) -> None:
    """Raise HTTP 429 when rate limit or daily quota has been exceeded."""
    if not allowed:
        raise HTTPException(status_code=429, detail=message or reason or "Rate limit exceeded")


def _map_service_error(exc: VideoAdError) -> HTTPException:
    """Map predictable upstream or token exceptions to HTTP status codes."""
    if isinstance(exc, StockMediaError):
        return HTTPException(status_code=503, detail=str(exc))
    if isinstance(exc, (VideoClientError, JudgeClientError)):
        return HTTPException(status_code=502, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


def _authorize_render(
    request: Request, settings: Settings, limiter: RateLimiter, lang: Language
) -> None:
    """Enforce presenter authentication and render rate/daily quotas."""
    _require_presenter_key(request, settings, lang=lang)
    _enforce_rate_limit(*limiter.check_and_record_render(_client_ip(request), lang))


def _register_ops_routes(app: FastAPI, settings: Settings, limiter: RateLimiter) -> None:
    """Register root redirect, health checks, and public quota inspection endpoints."""

    @app.get("/", include_in_schema=False)
    async def redirect_to_docs() -> RedirectResponse:
        return RedirectResponse(url="/docs")

    @app.get("/health")
    @app.get("/healthz")
    async def health_check() -> dict[str, str]:
        return {
            "status": "ok",
            "version": __version__,
            "text_model": settings.llm_text_model,
            "judge_model": settings.llm_judge_model,
            "video_model": settings.video_model,
            "stock_provider": "pexels",
        }

    @app.get("/v1/quota")
    async def quota_status() -> dict[str, object]:
        return {
            "presenter_auth_required": True,
            "in_memory_scope": "partial_per_instance",
            "models": {
                "text": settings.llm_text_model,
                "judge": settings.llm_judge_model,
                "video": settings.video_model,
            },
            "limits": limiter.get_snapshot(),
        }


def _register_text_routes(app: FastAPI, service: VideoAdService, limiter: RateLimiter) -> None:
    """Register storyboard generation and zero-GPU route preview endpoints."""

    @app.post("/v1/video-ads/storyboard", response_model=StoryboardResponse)
    async def generate_storyboard(
        request: Request, payload: StrategicPlanInput
    ) -> StoryboardResponse:
        _enforce_rate_limit(*limiter.check_and_record_text(_client_ip(request), payload.lang))
        started = time.perf_counter()
        result = await service.generate_storyboard(payload)
        _log_timed(
            "storyboard",
            started,
            lang=result.lang,
            degraded=result.degraded,
            needs_human_review=result.needs_human_review,
            findings_count=len(result.findings),
        )
        return result

    @app.post("/v1/video-ads/route-preview", response_model=RoutePreviewResponse)
    async def preview_route(request: Request, payload: RoutePreviewRequest) -> RoutePreviewResponse:
        _enforce_rate_limit(*limiter.check_and_record_text(_client_ip(request), payload.lang))
        started = time.perf_counter()
        try:
            result = await service.preview_route(payload)
        except (StockMediaError, JudgeClientError) as exc:
            raise _map_service_error(exc) from exc
        _log_timed(
            "route_preview",
            started,
            lang=payload.lang,
            decisions_count=len(result.decisions),
            estimated_judge_cost_usd=result.estimated_judge_cost_usd,
        )
        return result


def _register_render_routes(
    app: FastAPI, settings: Settings, service: VideoAdService, limiter: RateLimiter
) -> None:
    """Register presenter-authenticated full render and Scene 1 hook-test endpoints."""

    @app.post("/v1/video-ads/render", status_code=202, response_model=RenderAcceptedResponse)
    async def start_render(request: Request, payload: RenderRequest) -> RenderAcceptedResponse:
        _authorize_render(request, settings, limiter, payload.lang)
        started = time.perf_counter()
        try:
            result = await service.start_render(payload)
        except (StockMediaError, VideoClientError, JudgeClientError, JobTokenError) as exc:
            raise _map_service_error(exc) from exc
        _log_timed(
            "render_accepted",
            started,
            lang=payload.lang,
            estimated_video_cost_usd=result.estimated_video_cost_usd,
            estimated_judge_cost_usd=result.estimated_judge_cost_usd,
        )
        return result

    @app.post("/v1/video-ads/hook-test", status_code=202, response_model=RenderAcceptedResponse)
    async def start_hook_test(request: Request, payload: HookTestRequest) -> RenderAcceptedResponse:
        _authorize_render(request, settings, limiter, payload.lang)
        started = time.perf_counter()
        try:
            result = await service.start_hook_test(payload)
        except (VideoClientError, JobTokenError) as exc:
            raise _map_service_error(exc) from exc
        _log_timed(
            "hook_test_accepted",
            started,
            lang=payload.lang,
            estimated_video_cost_usd=result.estimated_video_cost_usd,
        )
        return result


def _register_job_routes(app: FastAPI, service: VideoAdService) -> None:
    """Register stateless render job polling and authenticated media proxy endpoints."""

    @app.get("/v1/video-ads/jobs/{job_token}", response_model=JobStatusResponse)
    async def poll_render_job(job_token: str) -> JobStatusResponse:
        started = time.perf_counter()
        try:
            result = await service.poll_render_job(job_token)
        except JobTokenError as exc:
            status_code = 403 if "Untrusted" in str(exc) else 400
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc
        except VideoClientError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        _log_timed("job_poll", started, status=result.status, scenes_count=len(result.scenes))
        return result

    @app.get("/v1/video-ads/jobs/{job_token}/scenes/{scene_number}/media")
    async def stream_render_scene_media(job_token: str, scene_number: int) -> Response:
        started = time.perf_counter()
        try:
            media_bytes, content_type = await service.fetch_render_scene_media(
                job_token, scene_number
            )
        except JobTokenError as exc:
            detail = str(exc)
            status_code = 404 if "Scene not found" in detail else 400
            raise HTTPException(status_code=status_code, detail=detail) from exc
        except VideoClientError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        _log_timed("job_media_proxy", started, scene_number=scene_number, bytes=len(media_bytes))
        return Response(
            content=media_bytes,
            media_type=content_type,
            headers={"Cache-Control": "private, max-age=300"},
        )


def create_app(
    *,
    settings: Settings | None = None,
    service: VideoAdService | None = None,
    rate_limiter: RateLimiter | None = None,
) -> FastAPI:
    """Create and configure the Video Ad Director FastAPI application."""
    resolved_settings = settings or get_settings()
    resolved_service = service or _build_default_service(resolved_settings)
    resolved_limiter = rate_limiter or RateLimiter(
        resolved_settings.rate_limit_per_minute,
        resolved_settings.daily_text_cap,
        resolved_settings.daily_render_cap,
    )
    fastapi_app = FastAPI(title="Video Ad Director API", version=__version__)
    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.allowed_origins,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-Demo-Key"],
    )
    _register_ops_routes(fastapi_app, resolved_settings, resolved_limiter)
    _register_text_routes(fastapi_app, resolved_service, resolved_limiter)
    _register_render_routes(fastapi_app, resolved_settings, resolved_service, resolved_limiter)
    _register_job_routes(fastapi_app, resolved_service)
    return fastapi_app


app = create_app()
