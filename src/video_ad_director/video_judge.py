"""Multimodal video clip quality judge with 1 fps frame sampling."""

import asyncio
import base64
import shutil
import tempfile
from pathlib import Path
from typing import Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from video_ad_director.exceptions import JudgeClientError
from video_ad_director.models import JudgeVerdict, SceneScript

OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_JUDGE_MODEL = "google/gemini-3.7-flash"
JUDGE_FPS = 1
MAX_SAMPLED_FRAMES = 8
ESTIMATED_JUDGE_COST_PER_CLIP_USD = 0.002
DEFAULT_JUDGE_TIMEOUT_SECONDS = 30.0
CORRUPT_CLIP_REASON = "Unreadable or corrupt video clip during 1 fps sampling."

JUDGE_SYSTEM_PROMPT = (
    "You are a strict QA judge for 9:16 vertical video ad B-roll clips. "
    "Evaluate the sampled 1 fps frames against the scene description and return ONLY valid JSON "
    'with keys: "scene_match" (bool: visuals match the scene concept), '
    '"safe_zone_clear" (bool: center and lower-third safe zones are free of watermarks, '
    "embedded text, or heavy visual clutter), "
    '"no_visual_defect" (bool: frames are sharp and free of glitches, distortion, blackouts, '
    "or physical impossibilities like screen UI bleeding onto the back of a laptop lid), "
    '"tie_break_score" (int 0..3: overall aesthetic fit), and '
    '"reason" (concise single-sentence justification).'
)


class FrameExtractor(Protocol):
    """Protocol for extracting sampled JPEG frames as base64 strings."""

    async def extract_frames_b64(
        self, media_url: str, *, fps: int = JUDGE_FPS, max_frames: int = MAX_SAMPLED_FRAMES
    ) -> list[str]:
        """Sample up to max_frames frames at fps and return base64-encoded JPEGs."""
        ...


class VideoJudgeClient(Protocol):
    """Protocol for evaluating a candidate video clip against a SceneScript."""

    async def evaluate_clip(self, scene: SceneScript, media_url: str) -> JudgeVerdict:
        """Evaluate sampled frames of media_url against scene requirements."""
        ...


class _OpenRouterMessage(BaseModel):
    model_config = ConfigDict(extra="ignore")
    content: str | None = None


class _OpenRouterChoice(BaseModel):
    model_config = ConfigDict(extra="ignore")
    message: _OpenRouterMessage


class _OpenRouterResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    choices: list[_OpenRouterChoice] = Field(default_factory=list)


def _validate_media_url(media_url: str) -> str:
    """Ensure media_url is a clean http(s) URL without whitespace."""
    cleaned = media_url.strip()
    if not cleaned.startswith(("http://", "https://")) or any(ch.isspace() for ch in cleaned):
        raise JudgeClientError("Media URL must be a valid http(s) URL without whitespace.")
    return cleaned


def _strip_json_fences(raw_text: str) -> str:
    """Remove optional markdown code fences around a JSON object response."""
    stripped = raw_text.strip()
    if not stripped.startswith("```"):
        return stripped
    lines = stripped.splitlines()
    if len(lines) >= 2 and lines[-1].strip().startswith("```"):
        return "\n".join(lines[1:-1]).strip()
    return stripped


def _build_user_content(scene: SceneScript, frames_b64: list[str]) -> list[dict[str, object]]:
    """Build multimodal OpenRouter user message content with prompt and frames."""
    prompt_text = (
        f"Scene {scene.scene_number} ({scene.duration_seconds}s)\n"
        f"Visual prompt: {scene.video_prompt}\n"
        f"Planned overlay text (must remain readable over clip): {scene.overlay_text}\n"
        f"Evaluate the {len(frames_b64)} sampled frames and respond with JSON only."
    )
    items: list[dict[str, object]] = [{"type": "text", "text": prompt_text}]
    for frame in frames_b64:
        items.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{frame}"}})
    return items


class FfmpegFrameExtractor:
    """Extracts 1 fps JPEG frames from an HTTP(S) video clip using ffmpeg."""

    def __init__(self, *, timeout_seconds: float = DEFAULT_JUDGE_TIMEOUT_SECONDS) -> None:
        self._timeout_seconds = timeout_seconds

    async def extract_frames_b64(
        self, media_url: str, *, fps: int = JUDGE_FPS, max_frames: int = MAX_SAMPLED_FRAMES
    ) -> list[str]:
        """Run ffmpeg in a temporary directory and return base64-encoded JPEG frames."""
        validated_url = _validate_media_url(media_url)
        if fps < 1 or max_frames < 1:
            raise JudgeClientError("fps and max_frames must both be at least 1.")
        ffmpeg_bin = shutil.which("ffmpeg") or "ffmpeg"
        with tempfile.TemporaryDirectory() as temp_dir:
            out_pattern = Path(temp_dir) / "frame_%03d.jpg"
            await self._run_ffmpeg(ffmpeg_bin, validated_url, fps, max_frames, out_pattern)
            frame_paths = sorted(Path(temp_dir).glob("frame_*.jpg"))[:max_frames]
            if not frame_paths:
                raise JudgeClientError("ffmpeg produced zero sampled frames.")
            return [base64.b64encode(path.read_bytes()).decode("ascii") for path in frame_paths]

    async def _run_ffmpeg(
        self, ffmpeg_bin: str, media_url: str, fps: int, max_frames: int, out_pattern: Path
    ) -> None:
        """Spawn ffmpeg subprocess and raise JudgeClientError on failure or timeout."""
        cmd = [ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-i", media_url]
        cmd.extend(["-vf", f"fps={fps}", "-frames:v", str(max_frames), str(out_pattern)])
        try:
            process = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
            )
        except OSError as exc:
            raise JudgeClientError(f"Failed to start ffmpeg: {exc}") from exc
        try:
            _, stderr_bytes = await asyncio.wait_for(
                process.communicate(), timeout=self._timeout_seconds
            )
        except TimeoutError as exc:
            process.kill()
            await process.communicate()
            raise JudgeClientError("ffmpeg frame extraction timed out.") from exc
        if process.returncode != 0:
            detail = stderr_bytes.decode("utf-8", errors="replace").strip()
            raise JudgeClientError(f"ffmpeg exited with code {process.returncode}: {detail}")


class MultimodalJudgeClient:
    """OpenRouter multimodal LLM judge evaluating sampled frames against a scene."""

    def __init__(
        self,
        api_key: str,
        *,
        model: str = DEFAULT_JUDGE_MODEL,
        frame_extractor: FrameExtractor | None = None,
        timeout_seconds: float = DEFAULT_JUDGE_TIMEOUT_SECONDS,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._model = model.strip() or DEFAULT_JUDGE_MODEL
        self._frame_extractor = frame_extractor or FfmpegFrameExtractor(
            timeout_seconds=timeout_seconds
        )
        self._timeout_seconds = timeout_seconds
        self._http_client = http_client

    async def evaluate_clip(self, scene: SceneScript, media_url: str) -> JudgeVerdict:
        """Sample clip frames and score adherence via OpenRouter multimodal JSON."""
        try:
            frames_b64 = await self._frame_extractor.extract_frames_b64(
                media_url, fps=JUDGE_FPS, max_frames=MAX_SAMPLED_FRAMES
            )
        except JudgeClientError:
            frames_b64 = []
        if not frames_b64:
            return JudgeVerdict(
                scene_match=False,
                safe_zone_clear=False,
                no_visual_defect=False,
                tie_break_score=0,
                reason=CORRUPT_CLIP_REASON,
            )
        if not self._api_key:
            raise JudgeClientError("OpenRouter API key is required for video evaluation.")
        payload: dict[str, object] = {
            "model": self._model,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
                {"role": "user", "content": _build_user_content(scene, frames_b64)},
            ],
        }
        if self._http_client is not None:
            return await self._post_and_parse(self._http_client, payload)
        async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
            return await self._post_and_parse(client, payload)

    async def _post_and_parse(
        self, client: httpx.AsyncClient, payload: dict[str, object]
    ) -> JudgeVerdict:
        """Execute POST to OpenRouter and parse the JSON content into JudgeVerdict."""
        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}
        try:
            response = await client.post(
                OPENROUTER_CHAT_URL, json=payload, headers=headers, timeout=self._timeout_seconds
            )
            response.raise_for_status()
            completion = _OpenRouterResponse.model_validate(response.json())
        except (httpx.HTTPError, ValueError, ValidationError) as exc:
            raise JudgeClientError(f"OpenRouter judge request failed: {exc}") from exc
        if not completion.choices or not completion.choices[0].message.content:
            raise JudgeClientError("OpenRouter judge returned an empty completion.")
        raw_json = _strip_json_fences(completion.choices[0].message.content)
        try:
            return JudgeVerdict.model_validate_json(raw_json)
        except ValidationError as exc:
            raise JudgeClientError(f"Judge verdict JSON failed validation: {exc}") from exc


class FakeJudgeClient:
    """Deterministic offline judge returning preconfigured or default verdicts."""

    def __init__(
        self,
        *,
        verdicts_by_url: dict[str, JudgeVerdict] | None = None,
        default_passed: bool = True,
    ) -> None:
        self._verdicts_by_url = dict(verdicts_by_url or {})
        self._default_passed = default_passed

    async def evaluate_clip(self, scene: SceneScript, media_url: str) -> JudgeVerdict:
        """Return mapped verdict for media_url or deterministic default verdict."""
        if media_url in self._verdicts_by_url:
            return self._verdicts_by_url[media_url]
        outcome = "pass" if self._default_passed else "fail"
        return JudgeVerdict(
            scene_match=self._default_passed,
            safe_zone_clear=True,
            no_visual_defect=True,
            tie_break_score=3 if self._default_passed else 1,
            reason=f"Synthetic judge {outcome} for scene {scene.scene_number}.",
        )
