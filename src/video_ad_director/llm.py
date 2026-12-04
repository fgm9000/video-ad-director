"""LLM client protocol, OpenRouter async client, and deterministic fake client."""

import json
import re
from typing import Protocol

import httpx

from video_ad_director.constants import DEFAULT_CTA_BY_LANG
from video_ad_director.exceptions import LlmClientError
from video_ad_director.models import ORDERED_ANGLES, AngleType, Language
from video_ad_director.prompt import SAFE_ZONE_DECLARATION

OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_TEXT_MODEL = "google/gemini-3.5-flash-lite"
DEFAULT_LLM_TIMEOUT_SECONDS = 30.0

_ANGLE_PATTERN = re.compile(
    r'(?:"angle_type"\s*:\s*"|angle_type:\s*)(dor|desejo|logica|prova_social)'
)
_LANG_PATTERN = re.compile(r'(?:"lang"\s*:\s*"|lang:\s*)(en|pt)')

_FAKE_COPY: dict[Language, tuple[str, str]] = {
    "en": ("See how a guided workflow clears the bottleneck.", "Start your guided trial today."),
    "pt": ("Veja como um fluxo guiado resolve o gargalo.", "Comece sua avaliacao guiada hoje."),
}

_FAKE_HOOKS: dict[Language, dict[AngleType, str]] = {
    "en": {
        "dor": "Tired of slow daily workflows?",
        "desejo": "Picture effortless daily clarity.",
        "logica": "Cut wasted setup time by half.",
        "prova_social": "Trusted by 1,200 active teams.",
    },
    "pt": {
        "dor": "Cansado de perder tempo todo dia?",
        "desejo": "Imagine uma rotina leve e previsivel.",
        "logica": "Reduza o tempo operacional pela metade.",
        "prova_social": "Mais de 1.200 equipes ja aprovam.",
    },
}

_FAKE_SCENES: tuple[tuple[int, int, str, str | None, str | None], ...] = (
    (1, 3, "Handheld dolly shot pouring coffee.", None, None),
    (2, 7, "Tracking shot hands typing.", "hands typing desk", "office desk work"),
    (3, 5, "Warm push-in founder shot.", "founder with tablet", "checking phone outdoors"),
)


class ModelClient(Protocol):
    """Protocol for async text-generation clients returning raw JSON strings."""

    async def complete(self, messages: list[dict[str, str]], *, model: str | None = None) -> str:
        """Execute a chat completion call and return the raw assistant text."""
        ...


def _extract_choice_content(payload: object) -> str:
    """Validate OpenRouter JSON response structure and extract assistant content."""
    if not isinstance(payload, dict):
        raise LlmClientError("OpenRouter response JSON must be an object")
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise LlmClientError("OpenRouter response missing valid 'choices[0]' object")
    message = choices[0].get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise LlmClientError("OpenRouter response missing non-empty text content")
    return content


class OpenRouterClient:
    """Async OpenRouter chat-completions client enforcing JSON mode."""

    def __init__(
        self,
        api_key: str,
        *,
        model: str = DEFAULT_TEXT_MODEL,
        timeout_seconds: float = DEFAULT_LLM_TIMEOUT_SECONDS,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        """Configure API credentials, default model, timeout, and optional HTTP client."""
        self._api_key = api_key
        self._model = model
        self._timeout = timeout_seconds
        self._http_client = http_client

    async def _post_completion(
        self, client: httpx.AsyncClient, payload: dict[str, object], headers: dict[str, str]
    ) -> str:
        """Send HTTP POST to OpenRouter and parse the returned assistant message."""
        try:
            response = await client.post(OPENROUTER_CHAT_URL, json=payload, headers=headers)
            response.raise_for_status()
            data: object = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise LlmClientError(f"OpenRouter request failed: {exc}") from exc
        return _extract_choice_content(data)

    async def complete(self, messages: list[dict[str, str]], *, model: str | None = None) -> str:
        """Request a structured JSON completion from OpenRouter."""
        payload: dict[str, object] = {
            "model": model or self._model,
            "messages": messages,
            "response_format": {"type": "json_object"},
            "temperature": 0.3,
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        if self._http_client is not None:
            return await self._post_completion(self._http_client, payload, headers)
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            return await self._post_completion(client, payload, headers)


def _detect_angle(combined_text: str) -> AngleType:
    """Detect the requested AngleType from serialized prompt messages."""
    match = _ANGLE_PATTERN.search(combined_text)
    candidate = match.group(1) if match is not None else combined_text
    for angle in ORDERED_ANGLES:
        if angle == candidate or (match is None and angle in candidate):
            return angle
    return "dor"


def _detect_language(combined_text: str) -> Language:
    """Detect target copy language ('en' or 'pt') from prompt messages."""
    match = _LANG_PATTERN.search(combined_text)
    if match is not None:
        return "pt" if match.group(1) == "pt" else "en"
    if "Voce e um diretor" in combined_text or "Retorne APENAS" in combined_text:
        return "pt"
    return "en"


def _build_fake_angle_json(angle_type: AngleType, lang: Language) -> str:
    """Build deterministic valid AngleVariation JSON for tests and local runs."""
    proof, offer = _FAKE_COPY[lang]
    texts = {1: _FAKE_HOOKS[lang][angle_type], 2: proof, 3: offer}
    scenes: list[dict[str, object]] = []
    for num, dur, motion, query, fallback in _FAKE_SCENES:
        scene: dict[str, object] = {
            "scene_number": num,
            "duration_seconds": dur,
            "overlay_text": texts[num],
            "video_prompt": f"{motion} {SAFE_ZONE_DECLARATION}",
        }
        if query and fallback:
            scene.update({"stock_search_query": query, "stock_fallback_query": fallback})
        scenes.append(scene)
    payload = {"angle_type": angle_type, "scenes": scenes, "cta_text": DEFAULT_CTA_BY_LANG[lang]}
    return json.dumps(payload, ensure_ascii=False)


class FakeModelClient:
    """Deterministic in-memory model client for tests and offline verification."""

    def __init__(
        self,
        *,
        fail_angles: set[AngleType] | None = None,
        override_responses: dict[str, str] | None = None,
        paraphrase_matches: list[dict[str, str]] | None = None,
    ) -> None:
        """Initialize optional failure angles, raw overrides, and paraphrase matches."""
        self._fail_angles: set[AngleType] = set(fail_angles or ())
        self._override_responses: dict[str, str] = dict(override_responses or {})
        self._paraphrase_matches: list[dict[str, str]] = list(paraphrase_matches or [])

    async def complete(self, messages: list[dict[str, str]], *, model: str | None = None) -> str:
        """Return deterministic storyboard or paraphrase JSON based on prompt content."""
        del model
        combined = "\n".join(msg.get("content", "") for msg in messages)
        if '"matches"' in combined or "copy_fields" in combined:
            if "paraphrase" in self._override_responses:
                return self._override_responses["paraphrase"]
            return json.dumps({"matches": self._paraphrase_matches}, ensure_ascii=False)

        angle_type = _detect_angle(combined)
        if angle_type in self._fail_angles:
            raise LlmClientError(f"Simulated LLM failure for angle '{angle_type}'")
        override_key = f"{angle_type}:retry" if len(messages) > 2 else angle_type
        if override_key in self._override_responses:
            return self._override_responses[override_key]
        if angle_type in self._override_responses:
            return self._override_responses[angle_type]
        return _build_fake_angle_json(angle_type, _detect_language(combined))
