"""Structured JSON extraction, Pydantic parsing, and single-retry angle generation."""

import json
import re
from typing import Any

from pydantic import ValidationError

from video_ad_director.exceptions import LlmOutputError
from video_ad_director.llm import ModelClient
from video_ad_director.models import AngleType, AngleVariation, StrategicPlanInput
from video_ad_director.prompt import build_angle_messages, build_retry_messages

MAX_ANGLE_RETRY_ATTEMPTS = 1

_CODE_FENCE_START = re.compile(r"^```(?:json)?\s*", re.IGNORECASE)
_CODE_FENCE_END = re.compile(r"\s*```$")
_MATCH_KEYS: tuple[str, ...] = ("field", "claim", "quoted_span")


def _strip_markdown_fences(raw_text: str) -> str:
    """Strip optional outer markdown code fences from raw model output."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = _CODE_FENCE_START.sub("", cleaned, count=1)
        cleaned = _CODE_FENCE_END.sub("", cleaned, count=1)
    return cleaned.strip()


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Extract and parse the outer JSON object from raw LLM response text."""
    cleaned = _strip_markdown_fences(raw_text)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end <= start:
        raise LlmOutputError("No JSON object boundaries found in LLM output")

    candidate = cleaned[start : end + 1]
    try:
        parsed: object = json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise LlmOutputError(f"Invalid JSON in LLM output: {exc}") from exc

    if not isinstance(parsed, dict):
        raise LlmOutputError("LLM JSON root value must be an object")
    return parsed


def parse_angle_variation(raw_text: str, expected_angle: AngleType) -> AngleVariation:
    """Validate raw JSON text into an AngleVariation matching expected_angle."""
    payload = extract_json_object(raw_text)
    try:
        variation = AngleVariation.model_validate(payload)
    except ValidationError as exc:
        raise LlmOutputError(f"AngleVariation validation failed: {exc}") from exc

    if variation.angle_type != expected_angle:
        raise LlmOutputError(
            f"Expected angle_type '{expected_angle}', received '{variation.angle_type}'"
        )
    return variation


async def generate_angle_with_retry(
    model_client: ModelClient,
    plan: StrategicPlanInput,
    angle_type: AngleType,
    *,
    model: str | None = None,
) -> AngleVariation:
    """Generate and validate one AngleVariation, retrying once on LlmOutputError."""
    base_messages = build_angle_messages(plan, angle_type)
    raw_text = await model_client.complete(base_messages, model=model)
    try:
        return parse_angle_variation(raw_text, angle_type)
    except LlmOutputError as exc:
        last_error = exc
        last_output = raw_text

    for _ in range(MAX_ANGLE_RETRY_ATTEMPTS):
        retry_messages = build_retry_messages(
            base_messages,
            last_output,
            str(last_error),
            plan.lang,
        )
        retry_output = await model_client.complete(retry_messages, model=model)
        try:
            return parse_angle_variation(retry_output, angle_type)
        except LlmOutputError as exc:
            last_error = exc
            last_output = retry_output

    raise last_error


def _validate_match_entry(entry: object) -> dict[str, str]:
    """Validate one paraphrase match dict containing field, claim, and quoted_span."""
    if not isinstance(entry, dict):
        raise LlmOutputError("Each paraphrase match entry must be an object")
    validated: dict[str, str] = {}
    for key in _MATCH_KEYS:
        value = entry.get(key)
        if not isinstance(value, str) or not value.strip():
            raise LlmOutputError(f"Paraphrase match missing non-empty string '{key}'")
        validated[key] = value
    return validated


def parse_paraphrase_matches(raw_text: str) -> list[dict[str, str]]:
    """Extract and validate paraphrase match entries from raw LLM JSON output."""
    payload = extract_json_object(raw_text)
    matches_raw = payload.get("matches")
    if not isinstance(matches_raw, list):
        raise LlmOutputError("Paraphrase response must contain a 'matches' list")
    return [_validate_match_entry(entry) for entry in matches_raw]
