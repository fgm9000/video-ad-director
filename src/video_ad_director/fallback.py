"""Deterministic, guardrail-compliant fallback storyboard builders."""

import re
import unicodedata
from typing import Literal

from video_ad_director.constants import (
    CTA_MAX_CHARS,
    DEFAULT_CTA_BY_LANG,
    GENERIC_HOOK_OPENINGS,
    SCENE_MAX_CHARS,
    STOPWORDS_OFFER,
)
from video_ad_director.models import (
    AngleType,
    AngleVariation,
    Language,
    SceneScript,
    StrategicPlanInput,
)

_SAFE_ZONE = (
    "Vertical framing with clean empty negative space above the subject and in the "
    "lower foreground, no on-screen text, no numbers, no logos."
)
_FALLBACK_CUES: dict[AngleType, str] = {
    "dor": "candid frustration moment",
    "desejo": "warm aspirational lifestyle",
    "logica": "clean workflow demonstration",
    "prova_social": "happy customer testimonial",
}
_FALLBACK_STOCK: dict[AngleType, tuple[str, str, str, str]] = {
    "dor": ("stressed person indoor", "frustrated home", "calm solution", "smiling desk"),
    "desejo": ("happy lifestyle", "confident outdoors", "success at home", "smiling portrait"),
    "logica": ("hands typing laptop", "clean workspace", "checklist desk", "confident nod"),
    "prova_social": ("customer camera", "studio portrait", "happy client review", "thumbs up"),
}


def normalize_for_match(text: str) -> str:
    """Strip Unicode combining marks, lowercase text, and collapse whitespace."""
    nfkd = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in nfkd if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.lower().split())


def truncate_words(text: str, max_chars: int) -> str:
    """Truncate text at word boundaries to at most max_chars characters."""
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_chars:
        return cleaned
    kept: list[str] = []
    for word in cleaned.split():
        if len(" ".join([*kept, word])) > max_chars:
            break
        kept.append(word)
    return " ".join(kept) if kept else cleaned[:max_chars].rstrip()


def is_generic_hook(overlay_text: str) -> bool:
    """Check whether Scene 1 overlay text starts with a banned generic hook phrase."""
    norm = normalize_for_match(overlay_text)
    return any(re.match(rf"^{re.escape(op)}(?!\w)", norm) for op in GENERIC_HOOK_OPENINGS)


def derive_cta_from_offer(entry_offer: str, lang: Language) -> str:
    """Derive a clean <= 22-char CTA from entry_offer without mid-word truncation."""
    words = [clean for raw in entry_offer.split() if (clean := raw.strip(".,:;!?-/"))]
    kept: list[str] = []
    for word in words:
        if len(" ".join([*kept, word])) > CTA_MAX_CHARS:
            break
        kept.append(word)
    while len(kept) > 1 and normalize_for_match(kept[-1]) in STOPWORDS_OFFER:
        kept.pop()
    if not kept or (len(kept) == 1 and normalize_for_match(kept[0]) in STOPWORDS_OFFER):
        return DEFAULT_CTA_BY_LANG[lang]
    return " ".join(kept)


def _fallback_scene1_hook(angle_type: AngleType, plan: StrategicPlanInput) -> str:
    """Build a compliant, non-generic <=42 char Scene 1 overlay for an angle."""
    for seed in plan.ad_copy_angles:
        if seed.angle_type == angle_type and not is_generic_hook(seed.hook):
            return truncate_words(seed.hook, SCENE_MAX_CHARS[1])
    b, ind, obj = plan.business_name, plan.industry, plan.objections[0]
    by_lang: dict[AngleType, tuple[str, str]] = {
        "dor": (f"Pare de sofrer: {obj}", f"Tired of {obj}?"),
        "desejo": (f"Outro nível em {ind}", f"Better {ind} results"),
        "logica": (f"Por que {ind} funciona", f"Smart {ind} that works"),
        "prova_social": (f"{b} aprova", f"Clients trust {b}"),
    }
    pt_text, en_text = by_lang[angle_type]
    return truncate_words(pt_text if plan.lang == "pt" else en_text, SCENE_MAX_CHARS[1])


def _fallback_scene2_text(angle_type: AngleType, plan: StrategicPlanInput) -> str:
    """Build a grounded <=75 char Scene 2 overlay from rationale or objections."""
    for seed in plan.ad_copy_angles:
        if seed.angle_type == angle_type and seed.rationale:
            return truncate_words(seed.rationale, SCENE_MAX_CHARS[2])
    pt = f"Sem {plan.objections[0]}: solução prática em {plan.industry}."
    en = f"No more {plan.objections[0]}: practical {plan.industry} results."
    return truncate_words(pt if plan.lang == "pt" else en, SCENE_MAX_CHARS[2])


def _scene(
    num: Literal[1, 2, 3],
    dur: Literal[3, 7, 5],
    ov: str,
    vp: str,
    stock: tuple[str | None, str | None] = (None, None),
) -> SceneScript:
    """Construct a typed SceneScript with optional stock queries."""
    return SceneScript(
        scene_number=num,
        duration_seconds=dur,
        overlay_text=ov,
        video_prompt=vp,
        stock_search_query=stock[0],
        stock_fallback_query=stock[1],
    )


def build_fallback_variation(angle_type: AngleType, plan: StrategicPlanInput) -> AngleVariation:
    """Construct a deterministic, guardrail-compliant 3-scene fallback variation."""
    cue, ind = _FALLBACK_CUES[angle_type], plan.industry
    s2a, s2b, s3a, s3b = _FALLBACK_STOCK[angle_type]
    ov1, ov2 = _fallback_scene1_hook(angle_type, plan), _fallback_scene2_text(angle_type, plan)
    ov3 = truncate_words(plan.entry_offer, SCENE_MAX_CHARS[3])
    scenes = [
        _scene(1, 3, ov1, f"Close-up handheld push-in on {cue} in {ind}. {_SAFE_ZONE}"),
        _scene(
            2, 7, ov2, f"Medium tracking dolly shot for {cue} in {ind}. {_SAFE_ZONE}", (s2a, s2b)
        ),
        _scene(
            3, 5, ov3, f"Slow pan and tilt onto {ind} reveal for {cue}. {_SAFE_ZONE}", (s3a, s3b)
        ),
    ]
    return AngleVariation(
        angle_type=angle_type,
        scenes=scenes,
        degraded=True,
        needs_human_review=True,
        cta_text=derive_cta_from_offer(plan.entry_offer, plan.lang),
    )
