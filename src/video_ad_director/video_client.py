"""Async OpenRouter Veo 3.1 Lite video client and deterministic offline fake."""

import re
from dataclasses import dataclass
from typing import Literal, Protocol

import httpx
from pydantic import BaseModel as PydanticBaseModel
from pydantic import ValidationError

from video_ad_director.exceptions import VideoClientError
from video_ad_director.job_token import SignedSceneJob
from video_ad_director.models import JobState, SceneJobStatus

OPENROUTER_VIDEO_BASE_URL = "https://openrouter.ai"
OPENROUTER_VIDEO_ENDPOINT = f"{OPENROUTER_VIDEO_BASE_URL}/api/v1/videos"
DEFAULT_VIDEO_MODEL = "google/veo-3.1-lite"
VIDEO_RESOLUTION = "720p"
VIDEO_SCENE_API_DURATION: dict[int, int] = {1: 4, 2: 8, 3: 6}
VIDEO_COST_PER_SECOND_USD = 0.03
VIDEO_SCENE_COST_USD: dict[int, float] = {1: 0.12, 2: 0.24, 3: 0.18}
DEFAULT_VIDEO_TIMEOUT_SECONDS = 30.0

_QUEUE_STATUSES: frozenset[str] = frozenset(
    {"pending", "queued", "submitting", "queued_at_provider", "in_queue"}
)
_PROGRESS_STATUSES: frozenset[str] = frozenset(
    {"in_progress", "processing", "generating", "finalizing"}
)
_COMPLETED_STATUSES: frozenset[str] = frozenset({"completed", "succeeded"})
_FAILED_STATUSES: frozenset[str] = frozenset({"failed", "cancelled", "expired"})
_PROMPT_ARTIFACT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:aspect\s+ratio\s*)?\d{1,2}\s*:\s*\d{1,2}\b", re.IGNORECASE),
    re.compile(r"\b(?:in\s+the\s+)?(?:top|bottom|upper|lower)\s+\d{1,2}%", re.IGNORECASE),
    re.compile(r"\b\d{1,2}%"),
    re.compile(
        r"\b(?:for\s+)?(?:captions?|subtitles?|ui\s+overlays?|text\s+overlays?|safe\s+zones?)\b",
        re.IGNORECASE,
    ),
)
_DANGLING_CONNECTORS = re.compile(r"(?:\b(?:and|for|in\s+the)\b\s*)+(?=[.,;]|$)", re.IGNORECASE)
_SPACE_BEFORE_PUNCT = re.compile(r"\s+([.,;])")
_NO_TEXT_GUARD_CLAUSE = "No on-screen text, no numbers, no logos."


def sanitize_video_prompt(prompt: str) -> str:
    """Strip numeric layout/overlay tokens that Veo may render verbatim onto video frames."""
    cleaned = prompt
    for pattern in _PROMPT_ARTIFACT_PATTERNS:
        cleaned = pattern.sub(" ", cleaned)
    cleaned = _SPACE_BEFORE_PUNCT.sub(r"\1", " ".join(cleaned.split()))
    cleaned = _DANGLING_CONNECTORS.sub("", cleaned)
    cleaned = _SPACE_BEFORE_PUNCT.sub(r"\1", " ".join(cleaned.split())).strip(" ,;")
    if not cleaned:
        return _NO_TEXT_GUARD_CLAUSE
    if "no on-screen text" in cleaned.lower():
        return cleaned
    sep = " " if cleaned.endswith((".", "!", "?")) else ". "
    return f"{cleaned}{sep}{_NO_TEXT_GUARD_CLAUSE}"


@dataclass(frozen=True)
class QueuedVideoJob:
    """Queue submission metadata returned by the video generation backend."""

    scene_number: Literal[1, 2, 3]
    request_id: str
    status_url: str
    response_url: str


class VideoClient(Protocol):
    """Protocol for submitting, polling, and fetching asynchronous scene video jobs."""

    async def submit_scene(self, scene_number: Literal[1, 2, 3], prompt: str) -> QueuedVideoJob:
        """Submit a single scene prompt and return its polling and content handles."""
        ...

    async def poll_scene(self, job: SignedSceneJob) -> SceneJobStatus:
        """Poll a previously submitted scene job and return its current status."""
        ...

    async def fetch_scene_media(self, job: SignedSceneJob) -> tuple[bytes, str]:
        """Download completed MP4 bytes and content type for a verified scene job."""
        ...


class _VideoSubmitPayload(PydanticBaseModel):
    id: str
    polling_url: str | None = None


class _VideoPollPayload(PydanticBaseModel):
    status: str
    unsigned_urls: list[str] | None = None
    error: object | None = None


def _format_error(raw_error: object) -> str:
    """Convert an upstream error payload field into a concise string."""
    return raw_error if isinstance(raw_error, str) else str(raw_error)


def _normalize_video_url(raw_url: str) -> str:
    """Convert relative OpenRouter /api/v1/videos paths to canonical HTTPS URLs."""
    cleaned = raw_url.strip()
    if cleaned.startswith("/"):
        return f"{OPENROUTER_VIDEO_BASE_URL}{cleaned}"
    return cleaned


def _normalize_video_status(raw_status: str) -> JobState:
    """Map OpenRouter video lifecycle strings onto canonical JobState values."""
    normalized = raw_status.strip().lower()
    if normalized in _QUEUE_STATUSES:
        return "IN_QUEUE"
    if normalized in _PROGRESS_STATUSES:
        return "IN_PROGRESS"
    if normalized in _COMPLETED_STATUSES:
        return "COMPLETED"
    if normalized in _FAILED_STATUSES:
        return "FAILED"
    raise VideoClientError(f"Unexpected OpenRouter video job status: {raw_status}")


def _parse_payload[T: PydanticBaseModel](model_cls: type[T], content: bytes, label: str) -> T:
    """Validate response bytes against a Pydantic model or raise VideoClientError."""
    try:
        return model_cls.model_validate_json(content)
    except ValidationError as exc:
        raise VideoClientError(f"Invalid OpenRouter video {label} payload") from exc


class OpenRouterVideoClient:
    """Async OpenRouter Video Generation client using google/veo-3.1-lite at 720p."""

    def __init__(
        self,
        api_key: str,
        *,
        model: str = DEFAULT_VIDEO_MODEL,
        timeout_seconds: float = DEFAULT_VIDEO_TIMEOUT_SECONDS,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        """Configure Bearer credentials, model identifier, timeout, and HTTP client."""
        self._api_key = api_key.strip()
        self._model = model.strip() or DEFAULT_VIDEO_MODEL
        self._timeout_seconds = timeout_seconds
        self._http_client = http_client

    async def _request(
        self,
        method: Literal["GET", "POST"],
        url: str,
        *,
        json_body: dict[str, object] | None = None,
    ) -> httpx.Response:
        """Execute an authenticated HTTP call against OpenRouter and validate status."""
        if not self._api_key:
            raise VideoClientError("OpenRouter API key is required for video generation.")
        headers = {"Authorization": f"Bearer {self._api_key}"}
        try:
            if self._http_client is not None:
                response = await self._http_client.request(
                    method,
                    url,
                    headers=headers,
                    json=json_body,
                    timeout=self._timeout_seconds,
                    follow_redirects=True,
                )
            else:
                async with httpx.AsyncClient(
                    timeout=self._timeout_seconds, follow_redirects=True
                ) as client:
                    response = await client.request(method, url, headers=headers, json=json_body)
        except httpx.HTTPError as exc:
            raise VideoClientError(f"OpenRouter video transport failure: {exc}") from exc

        if not response.is_success:
            raise VideoClientError(
                f"OpenRouter video request failed with HTTP {response.status_code}"
            )
        return response

    async def submit_scene(self, scene_number: Literal[1, 2, 3], prompt: str) -> QueuedVideoJob:
        """Submit a 9:16 720p silent video generation job to OpenRouter."""
        body: dict[str, object] = {
            "model": self._model,
            "prompt": sanitize_video_prompt(prompt),
            "duration": VIDEO_SCENE_API_DURATION[scene_number],
            "aspect_ratio": "9:16",
            "resolution": VIDEO_RESOLUTION,
            "generate_audio": False,
        }
        response = await self._request("POST", OPENROUTER_VIDEO_ENDPOINT, json_body=body)
        parsed = _parse_payload(_VideoSubmitPayload, response.content, "submit")
        job_id = parsed.id.strip()
        if not job_id:
            raise VideoClientError("OpenRouter video submit response missing job id")
        raw_poll = (parsed.polling_url or "").strip()
        status_url = (
            _normalize_video_url(raw_poll) if raw_poll else f"{OPENROUTER_VIDEO_ENDPOINT}/{job_id}"
        )
        response_url = f"{status_url.rstrip('/')}/content?index=0"
        return QueuedVideoJob(scene_number, job_id, status_url, response_url)

    async def poll_scene(self, job: SignedSceneJob) -> SceneJobStatus:
        """Poll an OpenRouter video job and map lifecycle status and content URL."""
        response = await self._request("GET", job.status_url)
        parsed = _parse_payload(_VideoPollPayload, response.content, "status")
        mapped = _normalize_video_status(parsed.status)
        if mapped in ("IN_QUEUE", "IN_PROGRESS"):
            return SceneJobStatus(scene_number=job.scene_number, status=mapped)
        if mapped == "FAILED":
            error_msg = _format_error(parsed.error) if parsed.error else f"Video {parsed.status}"
            return SceneJobStatus(scene_number=job.scene_number, status="FAILED", error=error_msg)
        if parsed.error:
            return SceneJobStatus(
                scene_number=job.scene_number, status="FAILED", error=_format_error(parsed.error)
            )
        first_unsigned = next(
            (_normalize_video_url(u) for u in (parsed.unsigned_urls or ()) if u.strip()),
            None,
        )
        media_url = first_unsigned or job.response_url
        return SceneJobStatus(
            scene_number=job.scene_number, status="COMPLETED", media_url=media_url
        )

    async def fetch_scene_media(self, job: SignedSceneJob) -> tuple[bytes, str]:
        """Download authenticated MP4 bytes for a completed OpenRouter video job."""
        response = await self._request("GET", job.response_url)
        if not response.content:
            raise VideoClientError("OpenRouter video content response returned empty payload")
        raw_ct = response.headers.get("content-type", "video/mp4")
        content_type = raw_ct.split(";", 1)[0].strip() or "video/mp4"
        return response.content, content_type


class FakeVideoClient:
    """Deterministic offline video client for tests and zero-cost dry runs."""

    def __init__(self, *, force_status: JobState = "COMPLETED") -> None:
        """Configure deterministic polling status returned by poll_scene."""
        self._force_status: JobState = force_status

    async def submit_scene(self, scene_number: Literal[1, 2, 3], prompt: str) -> QueuedVideoJob:
        """Return deterministic OpenRouter video handles for the given scene."""
        _ = prompt
        base_url = f"{OPENROUTER_VIDEO_ENDPOINT}/fake-{scene_number}"
        return QueuedVideoJob(scene_number, f"fake-{scene_number}", base_url, f"{base_url}/content")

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

    async def fetch_scene_media(self, job: SignedSceneJob) -> tuple[bytes, str]:
        """Return synthetic MP4 bytes or simulate a failed media fetch."""
        if self._force_status == "FAILED":
            raise VideoClientError(f"Simulated media fetch failure for scene {job.scene_number}")
        return f"FAKE_MP4_SCENE_{job.scene_number}".encode("ascii"), "video/mp4"
