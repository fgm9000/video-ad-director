"""Domain-specific exception hierarchy for video ad direction and routing."""


class VideoAdError(Exception):
    """Base exception for all predictable video-ad-director domain errors."""


class LlmClientError(VideoAdError):
    """Raised when upstream text or multimodal LLM transport fails."""


class LlmOutputError(VideoAdError):
    """Raised when structured LLM output fails JSON or Pydantic validation."""


class VideoClientError(VideoAdError):
    """Raised when generative video queue submission or polling fails."""


class StockMediaError(VideoAdError):
    """Raised when stock video search fails or returns zero usable clips."""


class JudgeClientError(VideoAdError):
    """Raised when frame extraction or multimodal judge evaluation fails."""


class JobTokenError(VideoAdError):
    """Raised when a render job token is malformed, expired, or untrusted."""
