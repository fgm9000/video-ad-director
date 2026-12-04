"""Unit and integration tests for settings, rate limits, FastAPI routes, and log privacy."""

import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import pytest
from fastapi.testclient import TestClient

from video_ad_director import __version__
from video_ad_director.api import _build_default_service, create_app
from video_ad_director.exceptions import (
    JobTokenError,
    JudgeClientError,
    StockMediaError,
    VideoClientError,
)
from video_ad_director.limits import (
    LIMIT_MESSAGES,
    RateLimiter,
    extract_client_ip,
    is_valid_demo_key,
)
from video_ad_director.llm import DEFAULT_TEXT_MODEL, FakeModelClient, OpenRouterClient
from video_ad_director.models import (
    DEFAULT_MAX_VIDEO_BUDGET_USD,
    AngleVariation,
    HookTestRequest,
    Language,
    RenderRequest,
    RoutePreviewRequest,
    SceneScript,
    StrategicPlanInput,
)
from video_ad_director.prompt import SAFE_ZONE_DECLARATION
from video_ad_director.service import VideoAdService
from video_ad_director.settings import DEFAULT_ALLOWED_ORIGINS, Settings, get_settings
from video_ad_director.stock_client import FakeStockClient, PexelsStockClient
from video_ad_director.video_client import (
    DEFAULT_VIDEO_MODEL,
    FakeVideoClient,
    OpenRouterVideoClient,
)
from video_ad_director.video_judge import (
    DEFAULT_JUDGE_MODEL,
    FakeJudgeClient,
    MultimodalJudgeClient,
)

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
DEMO_KEY_HEADER = "X-Demo-Key"
TEST_DEMO_KEY = "presenter-demo-passcode"
TEST_HMAC_VALUE = "test-hmac-signing-value"


def _load_saas_plan() -> StrategicPlanInput:
    """Load the synthetic FlowLedger SaaS English strategic plan fixture."""
    raw = (FIXTURES_DIR / "saas_en.json").read_text(encoding="utf-8")
    return StrategicPlanInput.model_validate_json(raw)


def _make_scene(scene_number: Literal[1, 2, 3], overlay_text: str) -> SceneScript:
    """Build a valid SceneScript with required safe-zone declaration."""
    durations: dict[Literal[1, 2, 3], Literal[3, 7, 5]] = {1: 3, 2: 7, 3: 5}
    if scene_number == 1:
        return SceneScript(
            scene_number=1,
            duration_seconds=3,
            overlay_text=overlay_text,
            video_prompt=f"Handheld dolly shot of founder at desk. {SAFE_ZONE_DECLARATION}",
        )
    return SceneScript(
        scene_number=scene_number,
        duration_seconds=durations[scene_number],
        overlay_text=overlay_text,
        video_prompt=f"Tracking shot of team reviewing live dashboard. {SAFE_ZONE_DECLARATION}",
        stock_search_query="modern office dashboard",
        stock_fallback_query="bright startup workspace",
    )


def _make_variation() -> AngleVariation:
    """Build a valid 3-scene AngleVariation for render API integration tests."""
    return AngleVariation(
        angle_type="logica",
        scenes=[
            _make_scene(1, "Stop reconciling four spreadsheets"),
            _make_scene(2, "Automated runway tracking saves hours weekly."),
            _make_scene(3, "Claim your Free cash-flow audit today"),
        ],
        cta_text="Get Free Audit",
    )


def _build_test_settings(
    *,
    rate_limit_per_minute: int = 10,
    daily_text_cap: int = 200,
    daily_render_cap: int = 10,
    fake_model: bool = True,
    openrouter_api_key: str = "",
    pexels_api_key: str = "",
    live_render_token: str = TEST_DEMO_KEY,
    job_token_secret: str = TEST_HMAC_VALUE,
) -> Settings:
    """Construct isolated Settings without reading repository .env files."""
    return Settings.model_validate(
        {
            "openrouter_api_key": openrouter_api_key,
            "pexels_api_key": pexels_api_key,
            "live_render_token": live_render_token,
            "job_token_secret": job_token_secret,
            "rate_limit_per_minute": rate_limit_per_minute,
            "daily_text_cap": daily_text_cap,
            "daily_render_cap": daily_render_cap,
            "fake_model": fake_model,
        }
    )


def _build_fake_app(
    *,
    rate_limit_per_minute: int = 10,
    daily_text_cap: int = 200,
    daily_render_cap: int = 10,
    settings: Settings | None = None,
) -> tuple[TestClient, VideoAdService]:
    """Create a TestClient and underlying fake-backed VideoAdService."""
    resolved_settings = settings or _build_test_settings(
        rate_limit_per_minute=rate_limit_per_minute,
        daily_text_cap=daily_text_cap,
        daily_render_cap=daily_render_cap,
    )
    service = _build_default_service(resolved_settings)
    app = create_app(settings=resolved_settings, service=service)
    return TestClient(app), service


def test_settings_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Verify Settings default values when no environment variables or .env file exist."""
    monkeypatch.chdir(tmp_path)
    env_keys = (
        "OPENROUTER_API_KEY",
        "PEXELS_API_KEY",
        "LIVE_RENDER_TOKEN",
        "JOB_TOKEN_SECRET",
        "LLM_TEXT_MODEL",
        "LLM_JUDGE_MODEL",
        "VIDEO_MODEL",
        "DEFAULT_MAX_VIDEO_BUDGET_USD",
        "ALLOWED_ORIGINS",
        "RATE_LIMIT_PER_MINUTE",
        "DAILY_TEXT_CAP",
        "DAILY_RENDER_CAP",
        "FAKE_MODEL",
    )
    for key in env_keys:
        monkeypatch.delenv(key, raising=False)

    settings = Settings()
    assert settings.openrouter_api_key == ""
    assert settings.pexels_api_key == ""
    assert settings.live_render_token == ""
    assert settings.job_token_secret == ""
    assert settings.llm_text_model == DEFAULT_TEXT_MODEL
    assert settings.llm_judge_model == DEFAULT_JUDGE_MODEL
    assert settings.video_model == DEFAULT_VIDEO_MODEL
    assert settings.default_max_video_budget_usd == DEFAULT_MAX_VIDEO_BUDGET_USD
    assert settings.allowed_origins == list(DEFAULT_ALLOWED_ORIGINS)
    assert settings.rate_limit_per_minute == 10
    assert settings.daily_text_cap == 200
    assert settings.daily_render_cap == 10
    assert settings.fake_model is False


def test_parse_allowed_origins_variants(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cover list, JSON array, malformed JSON, CSV fallback, blank, and non-str inputs."""
    assert Settings.parse_allowed_origins([" https://a.example ", "", "http://b.example"]) == [
        "https://a.example",
        "http://b.example",
    ]
    assert Settings.parse_allowed_origins('["https://app.example", " ", "http://127.0.0.1"]') == [
        "https://app.example",
        "http://127.0.0.1",
    ]
    assert Settings.parse_allowed_origins("[not-valid-json") == []
    assert Settings.parse_allowed_origins("https://one.example, , http://two.example") == [
        "https://one.example",
        "http://two.example",
    ]
    assert Settings.parse_allowed_origins("") == []
    assert Settings.parse_allowed_origins("   ") == []
    assert Settings.parse_allowed_origins(123) == []

    monkeypatch.setattr("video_ad_director.settings.json.loads", lambda _raw: "not-a-list")
    assert Settings.parse_allowed_origins('["https://ignored.example"]') == []


def test_get_settings_lru_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Verify get_settings caches the Settings instance across repeated calls."""
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    first = get_settings()
    second = get_settings()
    assert first is second
    get_settings.cache_clear()


def test_extract_client_ip_variants() -> None:
    """Verify X-Forwarded-For right-most hop extraction and fallback handling."""
    assert extract_client_ip("203.0.113.10, 198.51.100.20", "127.0.0.1") == "198.51.100.20"
    assert extract_client_ip("203.0.113.10, ,   ", "127.0.0.1") == "203.0.113.10"
    assert extract_client_ip(" ,  ", " 10.0.0.5 ") == "10.0.0.5"
    assert extract_client_ip(None, "10.0.0.6") == "10.0.0.6"
    assert extract_client_ip(None, None) == "unknown"
    assert extract_client_ip("", "   ") == "unknown"


def test_is_valid_demo_key() -> None:
    """Verify constant-time demo key matching with whitespace trimming and blanks."""
    expected = "demo-presenter-pass"
    assert is_valid_demo_key(f"  {expected}  ", f" {expected} ") is True
    assert is_valid_demo_key(None, expected) is False
    assert is_valid_demo_key("   ", expected) is False
    assert is_valid_demo_key(expected, "   ") is False
    assert is_valid_demo_key("different-value", expected) is False


def test_rate_limiter_text_quotas_and_rollover() -> None:
    """Verify per-IP sliding window, daily text cap (EN/PT), and UTC rollover."""
    current = [datetime(2026, 12, 4, 23, 57, 0)]
    limiter = RateLimiter(
        rate_limit_per_minute=2,
        daily_text_cap=3,
        daily_render_cap=2,
        clock=lambda: current[0],
    )
    assert limiter.check_and_record_text("203.0.113.1", "en") == (True, None, None)
    assert limiter.check_and_record_text("203.0.113.1", "en") == (True, None, None)

    langs: tuple[Language, ...] = ("en", "pt")
    for lang in langs:
        assert limiter.check_and_record_text("203.0.113.1", lang) == (
            False,
            "ip_rate_limit",
            LIMIT_MESSAGES["ip_rate_limit"][lang],
        )

    current[0] = datetime(2026, 12, 4, 23, 58, 5, tzinfo=UTC)
    assert limiter.check_and_record_text("203.0.113.1", "en") == (True, None, None)

    for lang in langs:
        assert limiter.check_and_record_text("198.51.100.7", lang) == (
            False,
            "daily_text_cap",
            LIMIT_MESSAGES["daily_text_cap"][lang],
        )

    current[0] = datetime(2026, 12, 5, 0, 0, 1, tzinfo=UTC)
    assert limiter.check_and_record_text("203.0.113.1", "en") == (True, None, None)
    assert limiter.get_snapshot()["daily_text_used"] == 1


def test_rate_limiter_render_quotas_and_rollover() -> None:
    """Verify per-IP render window, daily render cap (EN/PT), and default clock snapshot."""
    current = [datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)]
    limiter = RateLimiter(
        rate_limit_per_minute=2,
        daily_text_cap=5,
        daily_render_cap=3,
        clock=lambda: current[0],
    )
    assert limiter.check_and_record_render("203.0.113.1", "en") == (True, None, None)
    assert limiter.check_and_record_render("203.0.113.1", "en") == (True, None, None)
    assert limiter.check_and_record_render("203.0.113.1", "pt") == (
        False,
        "ip_rate_limit",
        LIMIT_MESSAGES["ip_rate_limit"]["pt"],
    )

    assert limiter.check_and_record_render("198.51.100.2", "en") == (True, None, None)
    for lang in ("en", "pt"):
        typed_lang: Language = lang
        assert limiter.check_and_record_render("198.51.100.3", typed_lang) == (
            False,
            "daily_render_cap",
            LIMIT_MESSAGES["daily_render_cap"][typed_lang],
        )

    current[0] = current[0] + timedelta(hours=13)
    snapshot = limiter.get_snapshot()
    assert snapshot == {
        "rate_limit_per_minute": 2,
        "daily_text_used": 0,
        "daily_text_cap": 5,
        "daily_render_used": 0,
        "daily_render_cap": 3,
    }

    default_limiter = RateLimiter()
    assert default_limiter.get_snapshot()["daily_render_cap"] == 10


def test_build_default_service_fake_and_live() -> None:
    """Verify _build_default_service wires fake or live HTTP clients based on fake_model."""
    fake_service = _build_default_service(
        _build_test_settings(fake_model=True, job_token_secret="")
    )
    assert isinstance(fake_service._model_client, FakeModelClient)
    assert isinstance(fake_service._video_client, FakeVideoClient)
    assert isinstance(fake_service._stock_client, FakeStockClient)
    assert isinstance(fake_service._judge_client, FakeJudgeClient)

    live_settings = _build_test_settings(
        fake_model=False,
        openrouter_api_key="or-live-value",
        pexels_api_key="pexels-live-value",
    )
    live_service = _build_default_service(live_settings)
    assert isinstance(live_service._model_client, OpenRouterClient)
    assert isinstance(live_service._video_client, OpenRouterVideoClient)
    assert isinstance(live_service._stock_client, PexelsStockClient)
    assert isinstance(live_service._judge_client, MultimodalJudgeClient)


def test_ops_endpoints_redirect_health_and_quota() -> None:
    """Verify root redirect, health endpoints, and quota introspection payload."""
    client, _ = _build_fake_app()

    redirect_resp = client.get("/", follow_redirects=False)
    assert redirect_resp.status_code == 307
    assert redirect_resp.headers["location"] == "/docs"

    for path in ("/health", "/healthz"):
        health_resp = client.get(path)
        assert health_resp.status_code == 200
        assert health_resp.json() == {
            "status": "ok",
            "version": __version__,
            "text_model": DEFAULT_TEXT_MODEL,
            "judge_model": DEFAULT_JUDGE_MODEL,
            "video_model": DEFAULT_VIDEO_MODEL,
            "stock_provider": "pexels",
        }

    quota_resp = client.get("/v1/quota")
    assert quota_resp.status_code == 200
    body = quota_resp.json()
    assert body["presenter_auth_required"] is True
    assert body["in_memory_scope"] == "partial_per_instance"
    assert body["models"]["text"] == DEFAULT_TEXT_MODEL
    assert body["models"]["video"] == DEFAULT_VIDEO_MODEL
    assert body["limits"]["daily_render_cap"] == 10


def test_storyboard_endpoint_success_validation_and_rate_limit() -> None:
    """Verify POST /v1/video-ads/storyboard 200 happy path, 422 validation, and 429 limit."""
    plan = _load_saas_plan()
    client, _ = _build_fake_app(rate_limit_per_minute=1)

    ok_resp = client.post("/v1/video-ads/storyboard", json=plan.model_dump(mode="json"))
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert len(body["variations"]) == 4
    assert body["lang"] == "en"

    rate_resp = client.post("/v1/video-ads/storyboard", json=plan.model_dump(mode="json"))
    assert rate_resp.status_code == 429

    for missing_field in ("ad_copy_angles", "objections"):
        invalid_empty = plan.model_dump(mode="json")
        invalid_empty[missing_field] = []
        assert client.post("/v1/video-ads/storyboard", json=invalid_empty).status_code == 422

        invalid_missing = plan.model_dump(mode="json")
        invalid_missing.pop(missing_field)
        assert client.post("/v1/video-ads/storyboard", json=invalid_missing).status_code == 422


def test_route_preview_endpoint_success_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify POST /v1/video-ads/route-preview 200, 429, 502, and 503 responses."""
    preview_payload = RoutePreviewRequest(
        lang="en",
        scenes=[
            _make_scene(2, "Automated runway tracking saves hours weekly."),
            _make_scene(3, "Claim your Free cash-flow audit today"),
        ],
    ).model_dump(mode="json")

    client, service = _build_fake_app(rate_limit_per_minute=3)
    ok_resp = client.post("/v1/video-ads/route-preview", json=preview_payload)
    assert ok_resp.status_code == 200
    assert len(ok_resp.json()["decisions"]) == 2

    async def _raise_stock(_req: RoutePreviewRequest) -> object:
        raise StockMediaError("pexels unavailable")

    monkeypatch.setattr(service, "preview_route", _raise_stock)
    assert client.post("/v1/video-ads/route-preview", json=preview_payload).status_code == 503

    async def _raise_judge(_req: RoutePreviewRequest) -> object:
        raise JudgeClientError("judge unavailable")

    monkeypatch.setattr(service, "preview_route", _raise_judge)
    assert client.post("/v1/video-ads/route-preview", json=preview_payload).status_code == 502

    assert client.post("/v1/video-ads/route-preview", json=preview_payload).status_code == 429


def test_render_endpoint_auth_and_daily_cap() -> None:
    """Verify POST /v1/video-ads/render 401/403 (EN/PT), 202 accepted, and 429 daily cap."""
    client, _ = _build_fake_app(daily_render_cap=1)
    en_payload = RenderRequest(variation=_make_variation(), lang="en").model_dump(mode="json")
    pt_payload = RenderRequest(variation=_make_variation(), lang="pt").model_dump(mode="json")

    missing_en = client.post("/v1/video-ads/render", json=en_payload)
    assert missing_en.status_code == 401
    assert missing_en.json()["detail"] == "Missing X-Demo-Key header."

    missing_pt = client.post(
        "/v1/video-ads/render", json=pt_payload, headers={DEMO_KEY_HEADER: "   "}
    )
    assert missing_pt.status_code == 401
    assert missing_pt.json()["detail"] == "Cabecalho X-Demo-Key ausente."

    bad_en = client.post(
        "/v1/video-ads/render", json=en_payload, headers={DEMO_KEY_HEADER: "wrong"}
    )
    assert bad_en.status_code == 403
    assert bad_en.json()["detail"] == "Invalid X-Demo-Key header."

    bad_pt = client.post(
        "/v1/video-ads/render", json=pt_payload, headers={DEMO_KEY_HEADER: "wrong"}
    )
    assert bad_pt.status_code == 403
    assert bad_pt.json()["detail"] == "Cabecalho X-Demo-Key invalido."

    accepted = client.post(
        "/v1/video-ads/render",
        json=en_payload,
        headers={DEMO_KEY_HEADER: TEST_DEMO_KEY, "X-Forwarded-For": "203.0.113.10"},
    )
    assert accepted.status_code == 202
    assert accepted.json()["job_token"]

    capped = client.post(
        "/v1/video-ads/render",
        json=en_payload,
        headers={DEMO_KEY_HEADER: TEST_DEMO_KEY, "X-Forwarded-For": "198.51.100.20"},
    )
    assert capped.status_code == 429


def test_render_endpoint_upstream_error_mapping(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify POST /v1/video-ads/render maps Stock/Video/Judge/Token errors cleanly."""
    client, service = _build_fake_app()
    payload = RenderRequest(variation=_make_variation(), lang="en").model_dump(mode="json")
    headers = {DEMO_KEY_HEADER: TEST_DEMO_KEY}

    error_cases: list[tuple[Exception, int]] = [
        (StockMediaError("stock failure"), 503),
        (VideoClientError("video failure"), 502),
        (JudgeClientError("judge failure"), 502),
        (JobTokenError("token signing failure"), 500),
    ]
    for exc, expected_status in error_cases:

        async def _fail(_req: RenderRequest, current_exc: Exception = exc) -> object:
            raise current_exc

        monkeypatch.setattr(service, "start_render", _fail)
        resp = client.post("/v1/video-ads/render", json=payload, headers=headers)
        assert resp.status_code == expected_status


def test_hook_test_endpoint_auth_caps_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify POST /v1/video-ads/hook-test 401, 403, 202, 429, 502, and 500 paths."""
    payload = HookTestRequest(
        scene1=_make_scene(1, "New hook variation"),
        fixed_scenes=[
            _make_scene(2, "Automated runway tracking saves hours weekly."),
            _make_scene(3, "Claim your Free cash-flow audit today"),
        ],
        lang="en",
    ).model_dump(mode="json")

    client, _ = _build_fake_app(daily_render_cap=1)
    assert client.post("/v1/video-ads/hook-test", json=payload).status_code == 401
    assert (
        client.post(
            "/v1/video-ads/hook-test", json=payload, headers={DEMO_KEY_HEADER: "bad"}
        ).status_code
        == 403
    )

    accepted = client.post(
        "/v1/video-ads/hook-test",
        json=payload,
        headers={DEMO_KEY_HEADER: TEST_DEMO_KEY, "X-Forwarded-For": "203.0.113.30"},
    )
    assert accepted.status_code == 202
    assert len(accepted.json()["decisions"]) == 3

    capped = client.post(
        "/v1/video-ads/hook-test",
        json=payload,
        headers={DEMO_KEY_HEADER: TEST_DEMO_KEY, "X-Forwarded-For": "198.51.100.31"},
    )
    assert capped.status_code == 429

    err_client, err_service = _build_fake_app()
    for exc, expected_status in (
        (VideoClientError("video upstream down"), 502),
        (JobTokenError("bad"), 500),
    ):

        async def _fail(_req: HookTestRequest, current_exc: Exception = exc) -> object:
            raise current_exc

        monkeypatch.setattr(err_service, "start_hook_test", _fail)
        resp = err_client.post(
            "/v1/video-ads/hook-test", json=payload, headers={DEMO_KEY_HEADER: TEST_DEMO_KEY}
        )
        assert resp.status_code == expected_status


def test_poll_render_job_endpoint_success_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify GET /v1/video-ads/jobs/{job_token} 200, 400, 403, and 502 responses."""
    client, service = _build_fake_app()
    render_payload = RenderRequest(variation=_make_variation(), lang="en").model_dump(mode="json")
    accepted = client.post(
        "/v1/video-ads/render",
        json=render_payload,
        headers={DEMO_KEY_HEADER: TEST_DEMO_KEY},
    )
    job_token = accepted.json()["job_token"]

    poll_resp = client.get(f"/v1/video-ads/jobs/{job_token}")
    assert poll_resp.status_code == 200
    assert poll_resp.json()["status"] == "COMPLETED"
    assert len(poll_resp.json()["scenes"]) == 1
    assert (
        poll_resp.json()["scenes"][0]["media_url"]
        == f"/v1/video-ads/jobs/{job_token}/scenes/1/media"
    )

    assert client.get("/v1/video-ads/jobs/malformed-token").status_code == 400

    async def _raise_untrusted(_token: str) -> object:
        raise JobTokenError("Untrusted job status URL.")

    monkeypatch.setattr(service, "poll_render_job", _raise_untrusted)
    assert client.get("/v1/video-ads/jobs/some-token").status_code == 403

    async def _raise_video_err(_token: str) -> object:
        raise VideoClientError("upstream timeout")

    monkeypatch.setattr(service, "poll_render_job", _raise_video_err)
    assert client.get("/v1/video-ads/jobs/some-token").status_code == 502


def test_stream_render_scene_media_endpoint_success_and_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify GET /v1/video-ads/jobs/{job_token}/scenes/{scene}/media 200, 404, 400, and 502."""
    client, service = _build_fake_app()
    render_payload = RenderRequest(variation=_make_variation(), lang="en").model_dump(mode="json")
    accepted = client.post(
        "/v1/video-ads/render",
        json=render_payload,
        headers={DEMO_KEY_HEADER: TEST_DEMO_KEY},
    )
    job_token = accepted.json()["job_token"]

    media_resp = client.get(f"/v1/video-ads/jobs/{job_token}/scenes/1/media")
    assert media_resp.status_code == 200
    assert media_resp.content == b"FAKE_MP4_SCENE_1"
    assert media_resp.headers["content-type"].startswith("video/mp4")
    assert media_resp.headers["cache-control"] == "private, max-age=300"

    missing_scene_resp = client.get(f"/v1/video-ads/jobs/{job_token}/scenes/2/media")
    assert missing_scene_resp.status_code == 404

    invalid_token_resp = client.get("/v1/video-ads/jobs/malformed-token/scenes/1/media")
    assert invalid_token_resp.status_code == 400

    async def _raise_video_err(_token: str, _scene: int) -> tuple[bytes, str]:
        raise VideoClientError("upstream media download failed")

    monkeypatch.setattr(service, "fetch_render_scene_media", _raise_video_err)
    assert client.get(f"/v1/video-ads/jobs/{job_token}/scenes/1/media").status_code == 502


def test_api_logs_single_line_json_without_secrets_or_ips(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Ensure API operational logs are single-line JSON with zero secrets or client IPs."""
    sentinel_values = (
        "or-sentinel-credential",
        "pexels-sentinel-credential",
        "demo-sentinel-credential",
        "hmac-sentinel-credential",
        "203.0.113.99",
        "198.51.100.42",
    )
    settings = _build_test_settings(
        fake_model=True,
        openrouter_api_key=sentinel_values[0],
        pexels_api_key=sentinel_values[1],
        live_render_token=sentinel_values[2],
        job_token_secret=sentinel_values[3],
    )
    client, _ = _build_fake_app(settings=settings)
    headers = {
        DEMO_KEY_HEADER: sentinel_values[2],
        "X-Forwarded-For": f"{sentinel_values[4]}, {sentinel_values[5]}",
    }

    caplog.set_level(logging.INFO, logger="video_ad_director.api")
    plan_payload = _load_saas_plan().model_dump(mode="json")
    preview_payload = RoutePreviewRequest(
        lang="en",
        scenes=[_make_scene(2, "Scene two"), _make_scene(3, "Scene three")],
    ).model_dump(mode="json")
    render_payload = RenderRequest(variation=_make_variation(), lang="en").model_dump(mode="json")
    hook_payload = HookTestRequest(
        scene1=_make_scene(1, "Scene one"),
        fixed_scenes=[_make_scene(2, "Scene two"), _make_scene(3, "Scene three")],
        lang="en",
    ).model_dump(mode="json")

    assert (
        client.post("/v1/video-ads/storyboard", json=plan_payload, headers=headers).status_code
        == 200
    )
    assert (
        client.post(
            "/v1/video-ads/route-preview", json=preview_payload, headers=headers
        ).status_code
        == 200
    )
    render_resp = client.post("/v1/video-ads/render", json=render_payload, headers=headers)
    assert render_resp.status_code == 202
    assert (
        client.post("/v1/video-ads/hook-test", json=hook_payload, headers=headers).status_code
        == 202
    )
    job_token = render_resp.json()["job_token"]
    assert client.get(f"/v1/video-ads/jobs/{job_token}", headers=headers).status_code == 200
    assert (
        client.get(f"/v1/video-ads/jobs/{job_token}/scenes/1/media", headers=headers).status_code
        == 200
    )

    api_records = [r for r in caplog.records if r.name == "video_ad_director.api"]
    assert len(api_records) == 6

    combined_logs = "\n".join(record.message for record in api_records)
    for record in api_records:
        assert "\n" not in record.message
        parsed = json.loads(record.message)
        assert isinstance(parsed["event"], str)
        assert isinstance(parsed["latency_ms"], float)

    for forbidden in sentinel_values:
        assert forbidden not in combined_logs
