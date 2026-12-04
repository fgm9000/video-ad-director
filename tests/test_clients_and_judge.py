"""Unit tests for video, stock media, frame extraction, and multimodal judge clients."""

import asyncio
import base64
import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from video_ad_director.exceptions import JudgeClientError, StockMediaError, VideoClientError
from video_ad_director.job_token import SignedSceneJob
from video_ad_director.models import JudgeVerdict, SceneJobStatus, SceneScript
from video_ad_director.prompt import SAFE_ZONE_DECLARATION
from video_ad_director.stock_client import (
    FakeStockClient,
    PexelsStockClient,
    StockClipCandidate,
    _PexelsVideo,
    _PexelsVideoFile,
    _to_candidate,
)
from video_ad_director.video_client import (
    DEFAULT_VIDEO_MODEL,
    VIDEO_RESOLUTION,
    VIDEO_SCENE_API_DURATION,
    VIDEO_SCENE_COST_USD,
    FakeVideoClient,
    OpenRouterVideoClient,
    sanitize_video_prompt,
)
from video_ad_director.video_judge import (
    CORRUPT_CLIP_REASON,
    FakeJudgeClient,
    FfmpegFrameExtractor,
    MultimodalJudgeClient,
    _strip_json_fences,
)


def _make_scene() -> SceneScript:
    """Create a synthetic SceneScript for judge and media routing tests."""
    return SceneScript(
        scene_number=2,
        duration_seconds=7,
        overlay_text="Teams cut weekly prep by half.",
        video_prompt=f"Tracking shot of hands typing at desk. {SAFE_ZONE_DECLARATION}",
        stock_search_query="hands typing laptop",
        stock_fallback_query="modern office desk",
    )


def _make_signed_job() -> SignedSceneJob:
    """Create a synthetic SignedSceneJob pointing to OpenRouter video endpoints."""
    return SignedSceneJob(
        scene_number=1,
        status_url="https://openrouter.ai/api/v1/videos/vid-1",
        response_url="https://openrouter.ai/api/v1/videos/vid-1/content?index=0",
    )


def _make_transport_factory(
    handler: Callable[[httpx.Request], httpx.Response],
) -> Callable[..., httpx.AsyncClient]:
    """Create a replacement httpx.AsyncClient factory bound to a MockTransport."""
    real_async_client = httpx.AsyncClient
    transport = httpx.MockTransport(handler)

    def _factory(*, timeout: float = 30.0, follow_redirects: bool = True) -> httpx.AsyncClient:
        return real_async_client(
            transport=transport, timeout=timeout, follow_redirects=follow_redirects
        )

    return _factory


async def _poll_openrouter_with(
    job: SignedSceneJob,
    status_payload: dict[str, object],
) -> SceneJobStatus:
    """Run OpenRouterVideoClient.poll_scene against a mocked status transport."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("authorization") == "Bearer or-synthetic-token"
        return httpx.Response(200, json=status_payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as shared:
        client = OpenRouterVideoClient("or-synthetic-token", http_client=shared)
        return await client.poll_scene(job)


async def test_openrouter_video_client_submit_scene_shared_and_standalone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OpenRouterVideoClient submits Veo 3.1 Lite payloads and normalizes polling URLs."""
    assert DEFAULT_VIDEO_MODEL == "google/veo-3.1-lite"
    assert VIDEO_RESOLUTION == "720p"
    assert VIDEO_SCENE_API_DURATION == {1: 4, 2: 8, 3: 6}
    assert VIDEO_SCENE_COST_USD == {1: 0.12, 2: 0.24, 3: 0.18}

    seen_bodies: list[dict[str, object]] = []
    responses = [
        {"id": "vid-123", "polling_url": "/api/v1/videos/vid-123"},
        {"id": "vid-789", "polling_url": "https://openrouter.ai/api/v1/videos/vid-789/"},
        {"id": "vid-456"},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://openrouter.ai/api/v1/videos"
        assert request.headers.get("authorization") == "Bearer or-synthetic-token"
        body: object = json.loads(request.content.decode("utf-8"))
        assert isinstance(body, dict)
        seen_bodies.append(body)
        return httpx.Response(200, json=responses[len(seen_bodies) - 1])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as shared:
        client = OpenRouterVideoClient("or-synthetic-token", model="   ", http_client=shared)
        job1 = await client.submit_scene(1, "Handheld dolly shot")
        job3 = await client.submit_scene(3, "Warm push-in shot")

    assert job1.scene_number == 1
    assert job1.request_id == "vid-123"
    assert job1.status_url == "https://openrouter.ai/api/v1/videos/vid-123"
    assert job1.response_url == "https://openrouter.ai/api/v1/videos/vid-123/content?index=0"
    assert seen_bodies[0] == {
        "model": "google/veo-3.1-lite",
        "prompt": "Handheld dolly shot. No on-screen text, no numbers, no logos.",
        "duration": 4,
        "aspect_ratio": "9:16",
        "resolution": "720p",
        "generate_audio": False,
    }
    assert seen_bodies[1]["duration"] == 6

    monkeypatch.setattr(httpx, "AsyncClient", _make_transport_factory(handler))
    standalone = OpenRouterVideoClient("or-synthetic-token")
    job2 = await standalone.submit_scene(2, "Tracking desk shot")
    assert job2.scene_number == 2
    assert job2.status_url == "https://openrouter.ai/api/v1/videos/vid-456"
    assert job2.response_url == "https://openrouter.ai/api/v1/videos/vid-456/content?index=0"
    assert seen_bodies[2]["duration"] == 8
    assert job3.response_url == "https://openrouter.ai/api/v1/videos/vid-789/content?index=0"


def test_sanitize_video_prompt_removes_layout_numbers_and_preserves_motion() -> None:
    """sanitize_video_prompt strips ratio/percentage/UI tokens without duplicating guards."""
    legacy = (
        "Handheld dolly shot. Vertical 9:16 framing with negative space in the "
        "top 25% and bottom 35% safe zone for captions and UI overlays."
    )
    sanitized = sanitize_video_prompt(legacy)
    assert "9:16" not in sanitized
    assert "25%" not in sanitized
    assert "35%" not in sanitized
    assert "UI overlays" not in sanitized
    assert sanitized.startswith("Handheld dolly shot.")
    assert sanitized.endswith("No on-screen text, no numbers, no logos.")

    clean_once = f"Tracking shot of founder at desk. {SAFE_ZONE_DECLARATION}"
    assert sanitize_video_prompt(clean_once) == clean_once
    assert sanitize_video_prompt("9:16 safe zone") == "No on-screen text, no numbers, no logos."


async def test_openrouter_video_client_submit_errors_raise() -> None:
    """submit_scene raises VideoClientError on empty key, HTTP, transport, JSON, and blank id."""
    no_key = OpenRouterVideoClient("   ")
    with pytest.raises(VideoClientError, match="API key is required"):
        await no_key.submit_scene(1, "Handheld dolly shot")

    def status_err(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(503, text="Unavailable")

    def bad_json(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(200, content=b"not-json")

    def blank_id(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(200, json={"id": "   ", "polling_url": ""})

    def transport_err(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("network down", request=request)

    for handler in (status_err, bad_json, blank_id, transport_err):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as shared:
            client = OpenRouterVideoClient("or-synthetic-token", http_client=shared)
            with pytest.raises(VideoClientError):
                await client.submit_scene(1, "Handheld dolly shot")


async def test_openrouter_video_client_poll_scene_states_and_errors() -> None:
    """poll_scene maps queue, progress, failed, completed, and unexpected statuses."""
    job = _make_signed_job()

    for queue_status in ("pending", "queued", "submitting", "queued_at_provider", "in_queue"):
        assert (await _poll_openrouter_with(job, {"status": queue_status})).status == "IN_QUEUE"

    for prog_status in ("in_progress", "processing", "generating", "finalizing"):
        assert (await _poll_openrouter_with(job, {"status": prog_status})).status == "IN_PROGRESS"

    failed_default = await _poll_openrouter_with(job, {"status": "failed"})
    assert failed_default.status == "FAILED"
    assert failed_default.error == "Video failed"

    failed_dict = await _poll_openrouter_with(job, {"status": "cancelled", "error": {"code": 500}})
    assert failed_dict.status == "FAILED"
    assert failed_dict.error is not None

    failed_expired = await _poll_openrouter_with(job, {"status": "expired", "error": "job expired"})
    assert failed_expired.status == "FAILED"
    assert failed_expired.error == "job expired"

    completed_err = await _poll_openrouter_with(job, {"status": "completed", "error": "stalled"})
    assert completed_err.status == "FAILED"
    assert completed_err.error == "stalled"

    completed_rel = await _poll_openrouter_with(
        job, {"status": "completed", "unsigned_urls": ["/api/v1/videos/vid-1/content?index=0"]}
    )
    assert completed_rel.status == "COMPLETED"
    assert completed_rel.media_url == "https://openrouter.ai/api/v1/videos/vid-1/content?index=0"

    completed_abs = await _poll_openrouter_with(
        job, {"status": "succeeded", "unsigned_urls": ["   ", "https://cdn.example.com/clip.mp4"]}
    )
    assert completed_abs.status == "COMPLETED"
    assert completed_abs.media_url == "https://cdn.example.com/clip.mp4"

    completed_fallback = await _poll_openrouter_with(job, {"status": "completed"})
    assert completed_fallback.status == "COMPLETED"
    assert completed_fallback.media_url == job.response_url

    with pytest.raises(VideoClientError):
        await _poll_openrouter_with(job, {"status": "UNKNOWN_STATE"})


async def test_openrouter_video_client_poll_and_fetch_media() -> None:
    """poll_scene and fetch_scene_media validate HTTP status, headers, and non-empty bytes."""
    job = _make_signed_job()

    def poll_http_err(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(500, text="Server Error")

    async with httpx.AsyncClient(transport=httpx.MockTransport(poll_http_err)) as shared:
        client = OpenRouterVideoClient("or-synthetic-token", http_client=shared)
        with pytest.raises(VideoClientError):
            await client.poll_scene(job)

    def content_ok(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == job.response_url
        assert request.headers.get("authorization") == "Bearer or-synthetic-token"
        return httpx.Response(
            200,
            content=b"MP4BYTES",
            headers={"content-type": "video/mp4; charset=utf-8"},
        )

    def content_semicolon_ct(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(200, content=b"MP4RAW", headers={"content-type": ";"})

    def content_empty(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(200, content=b"", headers={"content-type": "video/mp4"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(content_ok)) as shared:
        media, ctype = await OpenRouterVideoClient(
            "or-synthetic-token", http_client=shared
        ).fetch_scene_media(job)
        assert media == b"MP4BYTES"
        assert ctype == "video/mp4"

    async with httpx.AsyncClient(transport=httpx.MockTransport(content_semicolon_ct)) as shared:
        media, ctype = await OpenRouterVideoClient(
            "or-synthetic-token", http_client=shared
        ).fetch_scene_media(job)
        assert media == b"MP4RAW"
        assert ctype == "video/mp4"

    async with httpx.AsyncClient(transport=httpx.MockTransport(content_empty)) as shared:
        with pytest.raises(VideoClientError, match="empty payload"):
            await OpenRouterVideoClient("or-synthetic-token", http_client=shared).fetch_scene_media(
                job
            )


async def test_fake_video_client_submit_poll_and_fetch_modes() -> None:
    """FakeVideoClient supports OpenRouter URLs, poll modes, and fetch_scene_media."""
    client = FakeVideoClient()
    queued = await client.submit_scene(2, "Tracking shot")
    assert queued.scene_number == 2
    assert queued.request_id == "fake-2"
    assert queued.status_url == "https://openrouter.ai/api/v1/videos/fake-2"
    assert queued.response_url == "https://openrouter.ai/api/v1/videos/fake-2/content"
    job = SignedSceneJob(2, queued.status_url, queued.response_url)

    completed = await client.poll_scene(job)
    assert completed.status == "COMPLETED"
    assert completed.media_url is not None
    media_bytes, content_type = await client.fetch_scene_media(job)
    assert media_bytes == b"FAKE_MP4_SCENE_2"
    assert content_type == "video/mp4"

    failed_client = FakeVideoClient(force_status="FAILED")
    failed = await failed_client.poll_scene(job)
    assert failed.status == "FAILED"
    assert failed.error is not None
    with pytest.raises(VideoClientError, match="Simulated media fetch failure"):
        await failed_client.fetch_scene_media(job)

    queued_status = await FakeVideoClient(force_status="IN_QUEUE").poll_scene(job)
    assert queued_status.status == "IN_QUEUE"


async def test_pexels_stock_client_portrait_selection_and_standalone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PexelsStockClient prefers portrait MP4 files and supports shared/standalone clients."""
    payload = {
        "videos": [
            {
                "id": 100,
                "duration": 5,
                "video_files": [
                    {"link": "https://cdn.example.com/a.webm", "file_type": "video/webm"}
                ],
            },
            {
                "id": 101,
                "duration": 7.4,
                "image": "https://cdn.example.com/101.jpg",
                "user": {"name": "Studio Creator"},
                "video_files": [
                    {
                        "link": "https://cdn.example.com/landscape.mp4",
                        "file_type": "video/mp4",
                        "width": 1920,
                        "height": 1080,
                    },
                    {
                        "link": "https://cdn.example.com/portrait.mp4",
                        "file_type": "video/mp4",
                        "width": 720,
                        "height": 1280,
                    },
                ],
            },
            {
                "id": 102,
                "duration": 6,
                "user": None,
                "video_files": [
                    {
                        "link": "https://cdn.example.com/102.mp4",
                        "file_type": "video/mp4",
                        "width": 1080,
                        "height": 1920,
                    }
                ],
            },
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["orientation"] == "portrait"
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as shared:
        client = PexelsStockClient("pexels-synthetic-token", http_client=shared)
        clips = await client.search_portrait("hands typing", limit=3)

    assert len(clips) == 2
    assert clips[0].clip_id == "101"
    assert clips[0].media_url == "https://cdn.example.com/portrait.mp4"
    assert clips[0].attribution == "Stock video by Studio Creator via Pexels"
    assert clips[1].attribution == "Stock video by Pexels Creator via Pexels"

    monkeypatch.setattr(httpx, "AsyncClient", _make_transport_factory(handler))
    standalone = PexelsStockClient("pexels-synthetic-token")
    standalone_clips = await standalone.search_portrait("hands typing", limit=1)
    assert len(standalone_clips) == 1


async def test_pexels_stock_client_fallback_and_errors() -> None:
    """PexelsStockClient falls back on empty primary results and skips blank queries."""
    queries_seen: list[str] = []

    def fallback_handler(request: httpx.Request) -> httpx.Response:
        query = request.url.params["query"]
        queries_seen.append(query)
        if query == "primary query":
            return httpx.Response(200, json={"videos": []})
        return httpx.Response(
            200,
            json={
                "videos": [
                    {
                        "id": 201,
                        "duration": 6,
                        "video_files": [
                            {
                                "link": "https://cdn.example.com/fallback.mp4",
                                "file_type": "video/mp4",
                                "width": 720,
                                "height": 1280,
                            }
                        ],
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(fallback_handler)) as shared:
        client = PexelsStockClient("pexels-synthetic-token", http_client=shared)
        clips = await client.search_portrait("primary query", "fallback query")
        assert clips[0].clip_id == "201"
        assert queries_seen == ["primary query", "fallback query"]

        skipped_blank = await client.search_portrait("   ", "fallback query")
        assert skipped_blank[0].clip_id == "201"


async def test_pexels_stock_client_error_conditions() -> None:
    """PexelsStockClient raises StockMediaError on bad config, HTTP, JSON, and empty results."""
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, json={"videos": []}))
    ) as empty_client:
        no_key = PexelsStockClient("   ", http_client=empty_client)
        with pytest.raises(StockMediaError):
            await no_key.search_portrait("office desk")

        client = PexelsStockClient("pexels-synthetic-token", http_client=empty_client)
        with pytest.raises(StockMediaError):
            await client.search_portrait("office desk", limit=0)
        with pytest.raises(StockMediaError):
            await client.search_portrait("primary", "fallback")

    def status_err(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(429, text="Rate limited")

    def bad_json(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(200, content=b"invalid")

    def transport_err(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("timeout", request=request)

    for handler in (status_err, bad_json, transport_err):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as shared:
            client = PexelsStockClient("pexels-synthetic-token", http_client=shared)
            with pytest.raises(StockMediaError):
                await client.search_portrait("office desk")


async def test_fake_stock_client_modes() -> None:
    """FakeStockClient handles normal output, custom candidates, should_fail, and empty_queries."""
    normal = FakeStockClient()
    clips = await normal.search_portrait("hands typing", limit=2)
    assert len(clips) == 2

    fallback_only = FakeStockClient(empty_queries=["primary query"])
    fb_clips = await fallback_only.search_portrait("primary query", "office desk", limit=1)
    assert "office-desk" in fb_clips[0].clip_id

    with pytest.raises(StockMediaError):
        await fallback_only.search_portrait("primary query")

    with pytest.raises(StockMediaError):
        await FakeStockClient(should_fail=True).search_portrait("office desk")

    custom = [
        StockClipCandidate(
            clip_id="c1",
            media_url="https://example.invalid/c1.mp4",
            preview_image_url=None,
            duration_seconds=8,
            attribution="Synthetic",
        )
    ]
    assert await FakeStockClient(candidates=custom).search_portrait("office") == custom

    with pytest.raises(StockMediaError):
        await FakeStockClient(candidates=[]).search_portrait("office")


class _FakeProcess:
    """Minimal async subprocess stub for testing FfmpegFrameExtractor."""

    def __init__(
        self,
        *,
        returncode: int = 0,
        stderr: bytes = b"",
        timeout_once: bool = False,
    ) -> None:
        self.returncode = returncode
        self._stderr = stderr
        self._timeout_once = timeout_once
        self.killed = False

    async def communicate(self) -> tuple[bytes, bytes]:
        if self._timeout_once:
            self._timeout_once = False
            raise TimeoutError("timed out")
        return (b"", self._stderr)

    def kill(self) -> None:
        self.killed = True


async def test_ffmpeg_frame_extractor_success_and_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FfmpegFrameExtractor rejects invalid URLs/params and encodes extracted JPEG frames."""
    extractor = FfmpegFrameExtractor(timeout_seconds=5.0)
    with pytest.raises(JudgeClientError):
        await extractor.extract_frames_b64("ftp://example.com/clip.mp4")
    with pytest.raises(JudgeClientError):
        await extractor.extract_frames_b64("https://example.com/clip.mp4", fps=0)

    async def fake_exec(*cmd: object, **kwargs: object) -> _FakeProcess:
        del kwargs
        out_pattern = Path(str(cmd[-1]))
        frame_path = out_pattern.parent / "frame_001.jpg"
        frame_path.write_bytes(b"synthetic-jpeg-bytes")
        return _FakeProcess(returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    frames = await extractor.extract_frames_b64("https://example.com/clip.mp4")
    assert frames == [base64.b64encode(b"synthetic-jpeg-bytes").decode("ascii")]


async def test_ffmpeg_frame_extractor_failure_modes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FfmpegFrameExtractor raises JudgeClientError on OSError, timeout, bad exit, and 0 frames."""
    extractor = FfmpegFrameExtractor(timeout_seconds=1.0)

    async def raise_os_error(*cmd: object, **kwargs: object) -> _FakeProcess:
        del cmd, kwargs
        raise OSError("ffmpeg missing")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", raise_os_error)
    with pytest.raises(JudgeClientError):
        await extractor.extract_frames_b64("https://example.com/clip.mp4")

    timeout_proc = _FakeProcess(timeout_once=True)

    async def return_timeout(*cmd: object, **kwargs: object) -> _FakeProcess:
        del cmd, kwargs
        return timeout_proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", return_timeout)
    with pytest.raises(JudgeClientError):
        await extractor.extract_frames_b64("https://example.com/clip.mp4")
    assert timeout_proc.killed is True

    async def return_nonzero(*cmd: object, **kwargs: object) -> _FakeProcess:
        del cmd, kwargs
        return _FakeProcess(returncode=1, stderr=b"corrupt stream")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", return_nonzero)
    with pytest.raises(JudgeClientError):
        await extractor.extract_frames_b64("https://example.com/clip.mp4")

    async def return_empty(*cmd: object, **kwargs: object) -> _FakeProcess:
        del cmd, kwargs
        return _FakeProcess(returncode=0)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", return_empty)
    with pytest.raises(JudgeClientError):
        await extractor.extract_frames_b64("https://example.com/clip.mp4")


class _StubExtractor:
    """Test FrameExtractor returning preset frames or raising JudgeClientError."""

    def __init__(self, frames: list[str] | None = None, *, should_raise: bool = False) -> None:
        self._frames = frames if frames is not None else ["AAAA"]
        self._should_raise = should_raise

    async def extract_frames_b64(
        self, media_url: str, *, fps: int = 1, max_frames: int = 8
    ) -> list[str]:
        del media_url, fps, max_frames
        if self._should_raise:
            raise JudgeClientError("corrupt video")
        return self._frames


async def test_multimodal_judge_client_corrupt_clip_and_valid_verdict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MultimodalJudgeClient degrades corrupt clips safely and parses valid verdicts."""
    scene = _make_scene()

    corrupt_judge = MultimodalJudgeClient(
        "or-synthetic-token",
        frame_extractor=_StubExtractor(should_raise=True),
    )
    corrupt_verdict = await corrupt_judge.evaluate_clip(scene, "https://example.com/bad.mp4")
    assert corrupt_verdict == JudgeVerdict(
        scene_match=False,
        safe_zone_clear=False,
        no_visual_defect=False,
        tie_break_score=0,
        reason=CORRUPT_CLIP_REASON,
    )

    verdict_json = json.dumps(
        {
            "scene_match": True,
            "safe_zone_clear": True,
            "no_visual_defect": True,
            "tie_break_score": 3,
            "reason": "Crisp vertical framing with clean safe zones.",
        }
    )

    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": f"```json\n{verdict_json}\n```"}}]},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as shared:
        judge = MultimodalJudgeClient(
            "or-synthetic-token",
            frame_extractor=_StubExtractor(["ZmFrZQ=="]),
            http_client=shared,
        )
        verdict = await judge.evaluate_clip(scene, "https://example.com/good.mp4")
        assert verdict.is_passed is True
        assert verdict.tie_break_score == 3

    monkeypatch.setattr(httpx, "AsyncClient", _make_transport_factory(handler))
    standalone = MultimodalJudgeClient(
        "or-synthetic-token",
        frame_extractor=_StubExtractor(["ZmFrZQ=="]),
    )
    standalone_verdict = await standalone.evaluate_clip(scene, "https://example.com/good.mp4")
    assert standalone_verdict.tie_break_score == 3


def test_to_candidate_defensive_empty_best_url(monkeypatch: pytest.MonkeyPatch) -> None:
    """_to_candidate returns None if the selected best stream link resolves empty."""
    video = _PexelsVideo(
        id=999,
        duration=6,
        video_files=[
            _PexelsVideoFile(
                link="https://cdn.example.com/valid.mp4",
                file_type="video/mp4",
                width=720,
                height=1280,
            )
        ],
    )
    monkeypatch.setattr(
        "video_ad_director.stock_client.max",
        lambda *_args, **_kwargs: _PexelsVideoFile(link="", file_type="video/mp4"),
        raising=False,
    )
    assert _to_candidate(video) is None


async def test_multimodal_judge_client_errors_and_fence_helper() -> None:
    """MultimodalJudgeClient raises JudgeClientError on missing key, HTTP, or JSON errors."""
    scene = _make_scene()
    assert _strip_json_fences('```json\n{"a": 1}') == '```json\n{"a": 1}'

    no_key_judge = MultimodalJudgeClient("   ", frame_extractor=_StubExtractor(["ZmFrZQ=="]))
    with pytest.raises(JudgeClientError):
        await no_key_judge.evaluate_clip(scene, "https://example.com/good.mp4")

    def http_err(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(500, text="Error")

    def empty_choices(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(200, json={"choices": []})

    def invalid_verdict(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"scene_match": true}'}}]},
        )

    for handler in (http_err, empty_choices, invalid_verdict):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as shared:
            judge = MultimodalJudgeClient(
                "or-synthetic-token",
                frame_extractor=_StubExtractor(["ZmFrZQ=="]),
                http_client=shared,
            )
            with pytest.raises(JudgeClientError):
                await judge.evaluate_clip(scene, "https://example.com/good.mp4")


async def test_fake_judge_client_default_and_mapped_verdicts() -> None:
    """FakeJudgeClient returns verdicts_by_url overrides or default pass/fail verdicts."""
    scene = _make_scene()
    custom = JudgeVerdict(
        scene_match=True,
        safe_zone_clear=False,
        no_visual_defect=True,
        tie_break_score=2,
        reason="Watermark near lower third.",
    )
    judge = FakeJudgeClient(
        verdicts_by_url={"https://example.com/custom.mp4": custom},
        default_passed=True,
    )
    assert await judge.evaluate_clip(scene, "https://example.com/custom.mp4") == custom
    assert (await judge.evaluate_clip(scene, "https://example.com/other.mp4")).is_passed is True

    failing = FakeJudgeClient(default_passed=False)
    verdict = await failing.evaluate_clip(scene, "https://example.com/other.mp4")
    assert verdict.is_passed is False
    assert verdict.tie_break_score == 1
