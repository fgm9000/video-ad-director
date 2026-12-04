"""Pure domain constants and compliance pattern tables."""

import re

from video_ad_director.models import Language

SCENE_MAX_CHARS: dict[int, int] = {1: 42, 2: 75, 3: 45}
CTA_MAX_CHARS = 22
DEFAULT_CTA_BY_LANG: dict[Language, str] = {"en": "Claim your offer", "pt": "Garantir oferta"}
GENERIC_HOOK_OPENINGS: tuple[str, ...] = ("descubra", "aprenda", "discover", "learn how")
FORBIDDEN_VIDEO_TOKENS: tuple[str, ...] = (
    "ultra-detailed",
    "8k",
    "masterpiece",
    "4k",
    "perfect symmetry",
    "corporate worker",
    "business meeting",
    "businessperson",
    "award-winning",
    "vibrant colors",
)
MOTION_KEYWORDS: tuple[str, ...] = (
    "dolly",
    "pan",
    "tracking",
    "handheld",
    "push-in",
    "tilt",
    "zoom",
    "walking",
    "typing",
    "pouring",
    "gesturing",
    "moving",
    "sliding",
    "gliding",
    "orbit",
)
SAFE_ZONE_MARKERS: tuple[str, ...] = ("safe zone", "top 25%", "bottom 35%", "negative space")
CHANNEL_CTA_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p)
    for p in (
        r"whatsapp",
        r"wa\.me",
        r"\bdm\b",
        r"\bcall us\b",
        r"\bcontact us\b",
        r"\bclick here\b",
        r"\blearn more\b",
        r"\bfale conosco\b",
        r"\bfalar no\b",
        r"\bfale no\b",
        r"\bchamar no\b",
        r"\bsaiba mais\b",
        r"\bmandar mensagem\b",
        r"\bentre em contato\b",
    )
)
STOCK_QUERY_MIN_WORDS = 2
STOCK_QUERY_MAX_WORDS = 5
STOPWORDS_OFFER: frozenset[str] = frozenset(
    {
        "de",
        "da",
        "do",
        "das",
        "dos",
        "para",
        "por",
        "com",
        "sem",
        "em",
        "no",
        "na",
        "nos",
        "nas",
        "um",
        "uma",
        "ao",
        "os",
        "as",
        "e",
        "a",
        "o",
        "of",
        "for",
        "with",
        "the",
        "and",
        "to",
        "in",
        "on",
        "at",
        "an",
        "or",
        "by",
        "from",
        "your",
        "our",
    }
)
