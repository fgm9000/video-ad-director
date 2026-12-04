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
from video_ad_director.video_client import FakeVideoClient, FalVideoClient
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
    """Create a synthetic SignedSceneJob pointing to fal.run queue endpoints."""
    return SignedSceneJob(
        scene_number=1,
        status_url="https://queue.fal.run/fal-ai/ltx-2.3/requests/req-1/status",
        response_url="https://queue.fal.run/fal-ai/ltx-2.3/requests/req-1",
    )


def _make_transport_factory(
    handler: Callable[[httpx.Request], httpx.Response],
) -> Callable[..., httpx.AsyncClient]:
    """Create a replacement httpx.AsyncClient factory bound to a MockTransport."""
    real_async_client = httpx.AsyncClient
    transport = httpx.MockTransport(handler)

    def _factory(*, timeout: float = 30.0) -> httpx.AsyncClient:
        return real_async_client(transport=transport, timeout=timeout)

    return _factory


async def _poll_fal_with(
    job: SignedSceneJob,
    status_payload: dict[str, object],
    result_payload: dict[str, object] | None = None,
) -> SceneJobStatus:
    """Run FalVideoClient.poll_scene against a mocked status and result transport."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/status"):
            return httpx.Response(200, json=status_payload)
        return httpx.Response(200, json=result_payload or {})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as shared:
        client = FalVideoClient("fal-synthetic-token", http_client=shared)
        return await client.poll_scene(job)


async def test_fal_video_client_submit_scene_shared_and_standalone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FalVideoClient submits scene payload and parses queue handles in both client modes."""
    seen_bodies: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body: object = json.loads(request.content.decode("utf-8"))
        assert isinstance(body, dict)
        seen_bodies.append(body)
        return httpx.Response(
            200,
            json={
                "request_id": "req-123",
                "status_url": "https://queue.fal.run/fal-ai/ltx-2.3/requests/req-123/status",
                "response_url": "https://queue.fal.run/fal-ai/ltx-2.3/requests/req-123",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as shared:
        client = FalVideoClient("fal-synthetic-token", model="/fal-ai/custom/", http_client=shared)
        job = await client.submit_scene(1, "Handheld dolly shot")

    assert job.scene_number == 1
    assert job.request_id == "req-123"
    assert seen_bodies[0]["duration"] == 6

    monkeypatch.setattr(httpx, "AsyncClient", _make_transport_factory(handler))
    standalone = FalVideoClient("fal-synthetic-token")
    standalone_job = await standalone.submit_scene(2, "Tracking desk shot")
    assert standalone_job.scene_number == 2
    assert seen_bodies[1]["duration"] == 8


async def test_fal_video_client_submit_errors_raise() -> None:
    """submit_scene raises VideoClientError on HTTP, transport, JSON, and blank URL errors."""

    def status_err(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(503, text="Unavailable")

    def bad_json(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(200, content=b"not-json")

    def blank_urls(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(
            200,
            json={"request_id": " ", "status_url": "", "response_url": ""},
        )

    def transport_err(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("network down", request=request)

    for handler in (status_err, bad_json, blank_urls, transport_err):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as shared:
            client = FalVideoClient("fal-synthetic-token", http_client=shared)
            with pytest.raises(VideoClientError):
                await client.submit_scene(1, "Handheld dolly shot")


async def test_fal_video_client_poll_scene_states_and_errors() -> None:
    """poll_scene maps IN_QUEUE, IN_PROGRESS, FAILED, COMPLETED, and unexpected states."""
    job = _make_signed_job()

    in_queue = await _poll_fal_with(job, {"status": "IN_QUEUE"})
    assert in_queue.status == "IN_QUEUE"

    in_progress = await _poll_fal_with(job, {"status": "IN_PROGRESS"})
    assert in_progress.status == "IN_PROGRESS"

    failed_default = await _poll_fal_with(job, {"status": "FAILED"})
    assert failed_default.status == "FAILED"
    assert failed_default.error == "Video generation failed"

    failed_dict = await _poll_fal_with(job, {"status": "FAILED", "error": {"code": 500}})
    assert failed_dict.status == "FAILED"
    assert failed_dict.error is not None

    completed_status_err = await _poll_fal_with(job, {"status": "COMPLETED", "error": "stalled"})
    assert completed_status_err.status == "FAILED"
    assert completed_status_err.error == "stalled"

    completed_video = await _poll_fal_with(
        job,
        {"status": "COMPLETED"},
        {"video": {"url": "https://cdn.example.com/clip.mp4"}},
    )
    assert completed_video.status == "COMPLETED"
    assert completed_video.media_url == "https://cdn.example.com/clip.mp4"

    completed_fallback_url = await _poll_fal_with(
        job,
        {"status": "COMPLETED"},
        {"url": "https://cdn.example.com/fallback.mp4"},
    )
    assert completed_fallback_url.status == "COMPLETED"
    assert completed_fallback_url.media_url == "https://cdn.example.com/fallback.mp4"

    completed_result_err = await _poll_fal_with(
        job,
        {"status": "COMPLETED"},
        {"error": "render rejected"},
    )
    assert completed_result_err.status == "FAILED"
    assert completed_result_err.error == "render rejected"

    completed_missing_url = await _poll_fal_with(
        job,
        {"status": "COMPLETED"},
        {"video": {"url": "   "}},
    )
    assert completed_missing_url.status == "FAILED"
    assert completed_missing_url.error == "Missing video URL in completed fal.ai response"

    with pytest.raises(VideoClientError):
        await _poll_fal_with(job, {"status": "CANCELLED"})


async def test_fal_video_client_poll_http_error_raises() -> None:
    """poll_scene raises VideoClientError when status or result HTTP calls fail."""
    job = _make_signed_job()

    def result_http_err(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/status"):
            return httpx.Response(200, json={"status": "COMPLETED"})
        return httpx.Response(500, text="Server Error")

    async with httpx.AsyncClient(transport=httpx.MockTransport(result_http_err)) as shared:
        client = FalVideoClient("fal-synthetic-token", http_client=shared)
        with pytest.raises(VideoClientError):
            await client.poll_scene(job)


async def test_fake_video_client_submit_and_poll_modes() -> None:
    """FakeVideoClient supports COMPLETED, FAILED, IN_QUEUE, and IN_PROGRESS modes."""
    client = FakeVideoClient()
    queued = await client.submit_scene(2, "Tracking shot")
    assert queued.scene_number == 2
    job = SignedSceneJob(2, queued.status_url, queued.response_url)

    completed = await client.poll_scene(job)
    assert completed.status == "COMPLETED"
    assert completed.media_url is not None

    failed = await FakeVideoClient(force_status="FAILED").poll_scene(job)
    assert failed.status == "FAILED"
    assert failed.error is not None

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
