"""Async fal.ai LTX-2.3 queue client and deterministic offline fake for video generation."""

from dataclasses import dataclass
from typing import Literal, Protocol

import httpx
from pydantic import BaseModel as PydanticBaseModel
from pydantic import ValidationError

from video_ad_director.exceptions import VideoClientError
from video_ad_director.job_token import SignedSceneJob
from video_ad_director.models import JobState, SceneJobStatus

FAL_QUEUE_BASE_URL = "https://queue.fal.run"
DEFAULT_FAL_VIDEO_MODEL = "fal-ai/ltx-2.3/text-to-video/fast"
FAL_SCENE_API_DURATION: dict[int, int] = {1: 6, 2: 8, 3: 6}
FAL_COST_PER_SECOND_USD = 0.04
FAL_SCENE_COST_USD: dict[int, float] = {1: 0.24, 2: 0.32, 3: 0.24}
DEFAULT_FAL_TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class QueuedVideoJob:
    """Queue submission metadata returned by the video generation backend."""

    scene_number: Literal[1, 2, 3]
    request_id: str
    status_url: str
    response_url: str


class VideoClient(Protocol):
    """Protocol for submitting and polling asynchronous scene video generation jobs."""

    async def submit_scene(self, scene_number: Literal[1, 2, 3], prompt: str) -> QueuedVideoJob:
        """Submit a single scene prompt and return its queue job handles."""
        ...

    async def poll_scene(self, job: SignedSceneJob) -> SceneJobStatus:
        """Poll a previously submitted scene job and return its current status."""
        ...


class _FalSubmitPayload(PydanticBaseModel):
    request_id: str
    status_url: str
    response_url: str


class _FalStatusPayload(PydanticBaseModel):
    status: str
    error: object | None = None


class _FalVideoField(PydanticBaseModel):
    url: str | None = None


class _FalResultPayload(PydanticBaseModel):
    video: _FalVideoField | None = None
    url: str | None = None
    error: object | None = None


def _format_error(raw_error: object) -> str:
    """Convert an upstream error payload field into a concise string."""
    return raw_error if isinstance(raw_error, str) else str(raw_error)


def _parse_payload[T: PydanticBaseModel](model_cls: type[T], content: bytes, label: str) -> T:
    """Validate response bytes against a Pydantic model or raise VideoClientError."""
    try:
        return model_cls.model_validate_json(content)
    except ValidationError as exc:
        raise VideoClientError(f"Invalid fal.ai {label} payload") from exc


class FalVideoClient:
    """Asynchronous HTTP client for fal.ai LTX-2.3 queue submission and polling."""

    def __init__(
        self,
        api_key: str,
        *,
        model: str = DEFAULT_FAL_VIDEO_MODEL,
        timeout_seconds: float = DEFAULT_FAL_TIMEOUT_SECONDS,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        """Initialize the fal.ai queue client with optional shared AsyncClient."""
        self._api_key = api_key
        self._model = model.strip("/")
        self._timeout_seconds = timeout_seconds
        self._http_client = http_client

    async def _request(
        self,
        method: Literal["GET", "POST"],
        url: str,
        *,
        json_body: dict[str, object] | None = None,
    ) -> httpx.Response:
        """Execute an HTTP request against fal.ai and raise VideoClientError on failure."""
        headers = {"Authorization": f"Key {self._api_key}"}
        try:
            if self._http_client is not None:
                response = await self._http_client.request(
                    method, url, headers=headers, json=json_body, timeout=self._timeout_seconds
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                    response = await client.request(method, url, headers=headers, json=json_body)
        except httpx.HTTPError as exc:
            raise VideoClientError(f"fal.ai transport failure: {exc}") from exc

        if not response.is_success:
            raise VideoClientError(f"fal.ai request failed with HTTP {response.status_code}")
        return response

    async def submit_scene(self, scene_number: Literal[1, 2, 3], prompt: str) -> QueuedVideoJob:
        """Submit a 9:16 1080p scene generation job to fal.ai queue."""
        url = f"{FAL_QUEUE_BASE_URL}/{self._model}"
        body: dict[str, object] = {
            "prompt": prompt,
            "duration": FAL_SCENE_API_DURATION[scene_number],
            "aspect_ratio": "9:16",
            "resolution": "1080p",
            "fps": 25,
            "generate_audio": False,
        }
        response = await self._request("POST", url, json_body=body)
        parsed = _parse_payload(_FalSubmitPayload, response.content, "queue submit")
        if not (
            parsed.request_id.strip() and parsed.status_url.strip() and parsed.response_url.strip()
        ):
            raise VideoClientError("fal.ai queue submit response missing required queue URLs")
        return QueuedVideoJob(
            scene_number, parsed.request_id, parsed.status_url, parsed.response_url
        )

    async def _fetch_completed_result(self, job: SignedSceneJob) -> SceneJobStatus:
        """Fetch completed fal.ai video result URL and map missing/error states."""
        response = await self._request("GET", job.response_url)
        parsed = _parse_payload(_FalResultPayload, response.content, "result")
        if parsed.error:
            return SceneJobStatus(
                scene_number=job.scene_number, status="FAILED", error=_format_error(parsed.error)
            )
        media_url = (parsed.video.url if parsed.video is not None else None) or parsed.url
        if not media_url or not media_url.strip():
            return SceneJobStatus(
                scene_number=job.scene_number,
                status="FAILED",
                error="Missing video URL in completed fal.ai response",
            )
        return SceneJobStatus(
            scene_number=job.scene_number, status="COMPLETED", media_url=media_url
        )

    async def poll_scene(self, job: SignedSceneJob) -> SceneJobStatus:
        """Poll a queued fal.ai job and fetch the media URL once completed."""
        response = await self._request("GET", job.status_url)
        parsed = _parse_payload(_FalStatusPayload, response.content, "status")
        if parsed.status in ("IN_QUEUE", "IN_PROGRESS"):
            state: JobState = "IN_QUEUE" if parsed.status == "IN_QUEUE" else "IN_PROGRESS"
            return SceneJobStatus(scene_number=job.scene_number, status=state)
        if parsed.status == "FAILED":
            error_msg = _format_error(parsed.error) if parsed.error else "Video generation failed"
            return SceneJobStatus(scene_number=job.scene_number, status="FAILED", error=error_msg)
        if parsed.status == "COMPLETED":
            if parsed.error:
                return SceneJobStatus(
                    scene_number=job.scene_number,
                    status="FAILED",
                    error=_format_error(parsed.error),
                )
            return await self._fetch_completed_result(job)
        raise VideoClientError(f"Unexpected fal.ai job status: {parsed.status}")


class FakeVideoClient:
    """Deterministic offline video client for tests and smoke runs."""

    def __init__(self, *, force_status: JobState = "COMPLETED") -> None:
        """Configure deterministic polling status returned by poll_scene."""
        self._force_status: JobState = force_status

    async def submit_scene(self, scene_number: Literal[1, 2, 3], prompt: str) -> QueuedVideoJob:
        """Return deterministic fal.run queue handles for the given scene."""
        _ = prompt
        base_url = f"{FAL_QUEUE_BASE_URL}/fal-ai/ltx-2.3/requests/fake-{scene_number}"
        return QueuedVideoJob(scene_number, f"fake-{scene_number}", f"{base_url}/status", base_url)

    async def poll_scene(self, job: SignedSceneJob) -> SceneJobStatus:
        """Return deterministic job status according to force_status."""
        if self._force_status == "COMPLETED":
            return SceneJobStatus(
                scene_number=job.scene_number,
                status="COMPLETED",
                media_url=f"https://cdn.example.com/fake-scene-{job.scene_number}.mp4",
            )
        if self._force_status == "FAILED":
            return SceneJobStatus(
                scene_number=job.scene_number,
                status="FAILED",
                error=f"Simulated failure for scene {job.scene_number}",
            )
        return SceneJobStatus(scene_number=job.scene_number, status=self._force_status)
