"""Strict Pydantic v2 data contracts for the 15-second video ad director."""

import re
import unicodedata
from collections.abc import Callable
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, ConfigDict, Field, field_validator, model_validator
from pydantic import BaseModel as PydanticBaseModel

Language = Literal["en", "pt"]
AngleType = Literal["dor", "desejo", "logica", "prova_social"]
RuleId = Literal["G1", "G2", "G3"]
FindingSeverity = Literal["warning", "auto_corrected"]
MediaSource = Literal["openrouter_video", "pexels_stock", "sample_pregenerated"]
JobState = Literal["IN_QUEUE", "IN_PROGRESS", "COMPLETED", "FAILED"]

ORDERED_ANGLES: tuple[AngleType, ...] = ("dor", "desejo", "logica", "prova_social")
SCENE_DURATIONS_SECONDS: dict[int, int] = {1: 3, 2: 7, 3: 5}
TOTAL_AD_DURATION_SECONDS = 15
DEFAULT_BRAND_COLOR = "#1A73E8"
DEFAULT_MAX_VIDEO_BUDGET_USD = 0.54
MIN_VIDEO_BUDGET_USD = 0.12
MAX_ALLOWED_VIDEO_BUDGET_USD = 0.54
HEX_COLOR_PATTERN = re.compile(r"^#[0-9A-Fa-f]{6}$")


def normalize_nfc(value: str) -> str:
    """Strip surrounding whitespace and normalize text to Unicode NFC."""
    return unicodedata.normalize("NFC", value.strip())


def _require_non_empty_nfc(value: str) -> str:
    """Normalize string to NFC and reject empty or whitespace-only values."""
    normalized = normalize_nfc(value)
    if not normalized:
        raise ValueError("Value must not be empty or whitespace-only")
    return normalized


def _normalize_optional_nfc(value: str | None) -> str | None:
    """Normalize an optional string to NFC while preserving None."""
    return None if value is None else normalize_nfc(value)


def _blank_to_none_nfc(value: str | None) -> str | None:
    """Normalize an optional string to NFC and convert blank strings to None."""
    return None if value is None else (normalize_nfc(value) or None)


NormalizedStr = Annotated[str, AfterValidator(normalize_nfc)]
NonEmptyStr = Annotated[str, AfterValidator(_require_non_empty_nfc)]
OptionalNfcStr = Annotated[str | None, AfterValidator(_normalize_optional_nfc)]
OptionalCleanStr = Annotated[str | None, AfterValidator(_blank_to_none_nfc)]


class _StrictInputModel(PydanticBaseModel):
    """Base model for external request payloads forbidding unknown fields."""

    model_config = ConfigDict(extra="forbid")


class AdCopyAngleSeed(_StrictInputModel):
    """Seed hook and rationale for one strategic creative angle."""

    angle_type: AngleType
    hook: NonEmptyStr = Field(min_length=1)
    rationale: NormalizedStr = ""


class RegulatoryRestrictions(_StrictInputModel):
    """Industry compliance constraints and forbidden claim phrases."""

    forbidden_claims: list[str] = Field(default_factory=list)
    notes: NormalizedStr = ""

    @field_validator("forbidden_claims")
    @classmethod
    def _clean_forbidden_claims(cls, value: list[str]) -> list[str]:
        """Strip and NFC-normalize claims while dropping blank entries."""
        return [cleaned for item in value if (cleaned := normalize_nfc(item))]


class StrategicPlanInput(_StrictInputModel):
    """Validated strategic mini-plan payload for 4-angle storyboard generation."""

    business_name: NonEmptyStr
    industry: NonEmptyStr
    entry_offer: NonEmptyStr
    target_audience: NonEmptyStr
    ad_copy_angles: list[AdCopyAngleSeed] = Field(min_length=1)
    objections: list[str] = Field(min_length=1)
    lang: Language
    brand_color: str = DEFAULT_BRAND_COLOR
    logo_url: str | None = None
    hook_to_launch_first: OptionalCleanStr = None
    regulatory_restrictions: RegulatoryRestrictions = Field(default_factory=RegulatoryRestrictions)
    user_instructions: OptionalCleanStr = None
    cta_override: OptionalCleanStr = None

    @field_validator("objections")
    @classmethod
    def _validate_objections(cls, value: list[str]) -> list[str]:
        """Strip and NFC-normalize objections while rejecting empty entries."""
        normalized = [normalize_nfc(item) for item in value]
        if not normalized or any(not item for item in normalized):
            raise ValueError("objections must be non-empty and contain no blank items")
        return normalized

    @field_validator("brand_color")
    @classmethod
    def _validate_brand_color(cls, value: str) -> str:
        """Validate 6-digit hex color format and normalize to uppercase."""
        cleaned = normalize_nfc(value)
        if not HEX_COLOR_PATTERN.match(cleaned):
            raise ValueError("brand_color must match #RRGGBB hex format")
        return cleaned.upper()

    @field_validator("logo_url")
    @classmethod
    def _validate_logo_url(cls, value: str | None) -> str | None:
        """Convert blank logo URLs to None and require http(s) scheme."""
        cleaned = _blank_to_none_nfc(value)
        if cleaned is None:
            return None
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError("logo_url must start with http:// or https://")
        return cleaned


class SceneScript(PydanticBaseModel):
    """Single timed segment within the 15-second 9:16 vertical storyboard."""

    scene_number: Literal[1, 2, 3]
    duration_seconds: Literal[3, 7, 5]
    overlay_text: NonEmptyStr
    video_prompt: NonEmptyStr
    stock_search_query: OptionalCleanStr = None
    stock_fallback_query: OptionalCleanStr = None

    @model_validator(mode="after")
    def _validate_scene_duration(self) -> Self:
        """Ensure duration matches the fixed 3s / 7s / 5s scene timeline."""
        expected = SCENE_DURATIONS_SECONDS[self.scene_number]
        if self.duration_seconds != expected:
            raise ValueError(f"Scene {self.scene_number} requires duration_seconds={expected}")
        return self


def _scene_order_validator(
    expected: list[int],
) -> Callable[[list[SceneScript]], list[SceneScript]]:
    """Build a validator enforcing exact ordered scene numbers."""

    def _validate(scenes: list[SceneScript]) -> list[SceneScript]:
        if [scene.scene_number for scene in scenes] != expected:
            raise ValueError(f"scenes must contain scene numbers {expected} in order")
        return scenes

    return _validate


def _require_scene_1(scene: SceneScript) -> SceneScript:
    """Require Scene 1 for hook replacement tests."""
    if scene.scene_number != 1:
        raise ValueError("scene1 must have scene_number=1")
    return scene


Scenes123 = Annotated[list[SceneScript], AfterValidator(_scene_order_validator([1, 2, 3]))]
Scenes23 = Annotated[list[SceneScript], AfterValidator(_scene_order_validator([2, 3]))]
Scene1Only = Annotated[SceneScript, AfterValidator(_require_scene_1)]


class GuardrailFinding(PydanticBaseModel):
    """Structured diagnostic record emitted by G1, G2, or G3 guardrails."""

    rule_id: RuleId
    severity: FindingSeverity
    angle: AngleType
    field: NormalizedStr
    message: NormalizedStr
    quoted_span: OptionalNfcStr = None
    original_value: OptionalNfcStr = None
    corrected_value: OptionalNfcStr = None
    needs_human_review: bool = True


class AngleVariation(PydanticBaseModel):
    """Three-scene 15s variation for a single strategic persuasion angle."""

    angle_type: AngleType
    scenes: Scenes123
    cta_text: NonEmptyStr
    degraded: bool = False
    needs_human_review: bool = False
    guardrail_interventions: list[NormalizedStr] = Field(default_factory=list)


class StoryboardResponse(PydanticBaseModel):
    """Complete 4-angle storyboard response with guardrail telemetry."""

    primary_angle: AngleType
    selection_reason: NormalizedStr
    lang: Language
    total_duration_seconds: int = TOTAL_AD_DURATION_SECONDS
    degraded: bool = False
    degraded_angles: list[AngleType] = Field(default_factory=list)
    needs_human_review: bool = False
    variations: list[AngleVariation]
    findings: list[GuardrailFinding] = Field(default_factory=list)
    cta_text_color: NormalizedStr

    @field_validator("variations")
    @classmethod
    def _validate_variations(cls, value: list[AngleVariation]) -> list[AngleVariation]:
        """Require exactly 4 variations with distinct angle_type values."""
        if len(value) != len(ORDERED_ANGLES):
            raise ValueError(f"variations must contain {len(ORDERED_ANGLES)} items")
        if len({variation.angle_type for variation in value}) != len(ORDERED_ANGLES):
            raise ValueError("variations must have distinct angle_type values")
        return value


class JudgeVerdict(PydanticBaseModel):
    """Calibrated binary rubric verdict from the multimodal video judge."""

    scene_match: bool
    safe_zone_clear: bool
    no_visual_defect: bool
    tie_break_score: int = Field(ge=0, le=3)
    reason: NormalizedStr

    @property
    def is_passed(self) -> bool:
        """Return True only when all three binary criteria pass."""
        return self.scene_match and self.safe_zone_clear and self.no_visual_defect

    @property
    def criteria_passed_count(self) -> int:
        """Return number of binary criteria passed (0 to 3)."""
        return int(self.scene_match) + int(self.safe_zone_clear) + int(self.no_visual_defect)


class SceneRoutingDecision(PydanticBaseModel):
    """Per-scene media source selection and cost telemetry."""

    scene_number: Literal[1, 2, 3]
    source: MediaSource
    media_url: OptionalNfcStr = None
    score: int = Field(ge=0, le=3)
    criteria_passed: int = Field(ge=0, le=3)
    reason: NormalizedStr
    low_adherence_warning: bool = False
    cost_usd: float = Field(ge=0.0)
    attribution: OptionalNfcStr = None


class RoutePreviewRequest(_StrictInputModel):
    """Request payload for zero-GPU Pexels + multimodal judge preview."""

    lang: Language = "en"
    scenes: Scenes23


class RoutePreviewResponse(PydanticBaseModel):
    """Response payload for Scenes 2 and 3 media routing preview."""

    decisions: list[SceneRoutingDecision]
    estimated_judge_cost_usd: float = Field(default=0.0, ge=0.0)


class RenderRequest(_StrictInputModel):
    """Presenter-authenticated request to render a 3-scene variation."""

    variation: AngleVariation
    lang: Language = "en"
    max_video_budget_usd: float = Field(
        default=DEFAULT_MAX_VIDEO_BUDGET_USD,
        ge=MIN_VIDEO_BUDGET_USD,
        le=MAX_ALLOWED_VIDEO_BUDGET_USD,
    )


class HookTestRequest(_StrictInputModel):
    """Presenter-authenticated request to regenerate only Scene 1 hook."""

    scene1: Scene1Only
    fixed_scenes: Scenes23
    lang: Language = "en"


class RenderAcceptedResponse(PydanticBaseModel):
    """Accepted async render response with stateless signed job token."""

    job_token: NonEmptyStr
    decisions: list[SceneRoutingDecision]
    estimated_video_cost_usd: float = Field(ge=0.0)
    estimated_judge_cost_usd: float = Field(default=0.0, ge=0.0)


class SceneJobStatus(PydanticBaseModel):
    """Execution status and resulting media URL for a single scene."""

    scene_number: Literal[1, 2, 3]
    status: JobState
    media_url: OptionalNfcStr = None
    error: OptionalNfcStr = None


class JobStatusResponse(PydanticBaseModel):
    """Aggregated status across all scenes tracked by a render job token."""

    status: JobState
    scenes: list[SceneJobStatus]
