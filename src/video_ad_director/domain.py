"""Pure domain logic, compliance guardrails, and angle selection."""

import re

from video_ad_director.constants import (
    CHANNEL_CTA_PATTERNS,
    CTA_MAX_CHARS,
    DEFAULT_CTA_BY_LANG,
    FORBIDDEN_VIDEO_TOKENS,
    MOTION_KEYWORDS,
    SAFE_ZONE_MARKERS,
    SCENE_MAX_CHARS,
    STOCK_QUERY_MAX_WORDS,
    STOCK_QUERY_MIN_WORDS,
    STOPWORDS_OFFER,
)
from video_ad_director.fallback import (
    build_fallback_variation,
    derive_cta_from_offer,
    is_generic_hook,
    normalize_for_match,
)
from video_ad_director.models import (
    AngleType,
    AngleVariation,
    GuardrailFinding,
    Language,
    RuleId,
    SceneScript,
    StrategicPlanInput,
)

__all__ = [
    "DEFAULT_CTA_BY_LANG",
    "apply_guardrails",
    "build_fallback_variation",
    "build_g1_paraphrase_finding",
    "check_g1_lexical",
    "check_g3_cross_angle_distinctness",
    "check_g3_variation",
    "check_post_injection_invariants",
    "compute_wcag_text_color",
    "derive_cta_from_offer",
    "enforce_g2_cta",
    "find_whole_word_claim",
    "has_offer_alignment",
    "is_channel_or_vague_cta",
    "is_quoted_span_present",
    "normalize_for_match",
    "select_primary_angle",
]


def _warn(
    rule: RuleId,
    angle: AngleType,
    field: str,
    lang: Language,
    pt: str,
    en: str,
    span: str | None = None,
) -> GuardrailFinding:
    """Build a localized warning GuardrailFinding requiring human review."""
    return GuardrailFinding(
        rule_id=rule,
        severity="warning",
        angle=angle,
        field=field,
        message=pt if lang == "pt" else en,
        quoted_span=span,
        needs_human_review=True,
    )


def compute_wcag_text_color(hex_color: str) -> str:
    """Return accessible dark or light CTA text color based on WCAG luminance."""
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) != 6:
        raise ValueError(f"Expected 6-digit hex color, got {hex_color!r}")
    channels = [int(cleaned[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    luminance = (0.2126 * r) + (0.7152 * g) + (0.0722 * b)
    return "#111827" if luminance > 0.179 else "#FFFFFF"


def select_primary_angle(plan: StrategicPlanInput) -> tuple[AngleType, str]:
    """Choose primary launch angle from hook_to_launch_first or strategic seed order."""
    if plan.hook_to_launch_first:
        t = normalize_for_match(plan.hook_to_launch_first)
        exact = next(
            (
                s
                for s in plan.ad_copy_angles
                if t in {normalize_for_match(s.angle_type), normalize_for_match(s.hook)}
            ),
            None,
        )
        hit = exact or next(
            (s for s in plan.ad_copy_angles if t in (nh := normalize_for_match(s.hook)) or nh in t),
            None,
        )
        if hit is not None:
            pt = f"Ângulo '{hit.angle_type}' selecionado por hook_to_launch_first."
            en = f"Selected '{hit.angle_type}' via hook_to_launch_first."
            return hit.angle_type, pt if plan.lang == "pt" else en
    if plan.ad_copy_angles:
        first = plan.ad_copy_angles[0].angle_type
        pt = f"Ângulo '{first}' selecionado por ser o primeiro em ad_copy_angles."
        en = f"Selected '{first}' as first in ad_copy_angles."
        return first, pt if plan.lang == "pt" else en
    return "dor", "Ângulo padrão 'dor' selecionado." if plan.lang == "pt" else "Defaulted to 'dor'."


def find_whole_word_claim(text: str, claim: str) -> str | None:
    """Return normalized match when claim appears on whole-word boundaries in text."""
    norm_claim = normalize_for_match(claim)
    if not norm_claim:
        return None
    match = re.search(rf"(?<!\w){re.escape(norm_claim)}(?!\w)", normalize_for_match(text))
    return match.group(0) if match is not None else None


def check_g1_lexical(
    variation: AngleVariation,
    forbidden_claims: list[str],
    lang: Language,
) -> list[GuardrailFinding]:
    """Scan all scene overlays and CTA for forbidden lexical claims."""
    if not forbidden_claims:
        return []
    targets = [(f"scene_{s.scene_number}.overlay_text", s.overlay_text) for s in variation.scenes]
    targets.append(("cta_text", variation.cta_text))
    findings: list[GuardrailFinding] = []
    for field, value in targets:
        for claim in forbidden_claims:
            if (matched := find_whole_word_claim(value, claim)) is not None:
                pt, en = f"Compliance: termo '{matched}'.", f"Compliance: forbidden '{matched}'."
                findings.append(_warn("G1", variation.angle_type, field, lang, pt, en, matched))
    return findings


def is_quoted_span_present(source_text: str, quoted_span: str) -> bool:
    """Verify a quoted compliance span is non-empty and appears in source_text."""
    norm_span = normalize_for_match(quoted_span)
    return bool(norm_span) and norm_span in normalize_for_match(source_text)


def build_g1_paraphrase_finding(
    angle: AngleType,
    field: str,
    source_text: str,
    quoted_span: str,
    claim: str,
    lang: Language,
) -> GuardrailFinding | None:
    """Build a G1 warning only when the cited span is actually present in source_text."""
    if not is_quoted_span_present(source_text, quoted_span):
        return None
    pt, en = f"Possível paráfrase de '{claim}'.", f"Potential paraphrase of '{claim}'."
    return _warn("G1", angle, field, lang, pt, en, quoted_span)


def is_channel_or_vague_cta(cta_text: str) -> bool:
    """Return True if CTA directs to a generic channel or uses vague phrasing."""
    norm = normalize_for_match(cta_text)
    return any(pattern.search(norm) for pattern in CHANNEL_CTA_PATTERNS)


def enforce_g2_cta(
    variation: AngleVariation,
    entry_offer: str,
    lang: Language,
) -> tuple[AngleVariation, list[GuardrailFinding]]:
    """Auto-correct channel/vague or oversized CTAs deterministically from entry_offer."""
    if not is_channel_or_vague_cta(variation.cta_text) and len(variation.cta_text) <= CTA_MAX_CHARS:
        return variation, []
    corrected = derive_cta_from_offer(entry_offer, lang)
    pt = f"G2: CTA '{variation.cta_text}' substituído por '{corrected}'."
    en = f"G2: Replaced CTA '{variation.cta_text}' with '{corrected}'."
    note = pt if lang == "pt" else en
    updated = variation.model_copy(
        update={
            "cta_text": corrected,
            "guardrail_interventions": [*variation.guardrail_interventions, note],
        }
    )
    finding = GuardrailFinding(
        rule_id="G2",
        severity="auto_corrected",
        angle=variation.angle_type,
        field="cta_text",
        message=note,
        original_value=variation.cta_text,
        corrected_value=corrected,
        needs_human_review=False,
    )
    return updated, [finding]


def _scan_forbidden_tokens(
    angle: AngleType,
    field: str,
    text: str,
    lang: Language,
) -> list[GuardrailFinding]:
    """Flag any FORBIDDEN_VIDEO_TOKENS present on whole-word boundaries."""
    return [
        _warn("G3", angle, field, lang, f"Token proibido '{m}'.", f"Forbidden token '{m}'.", m)
        for token in FORBIDDEN_VIDEO_TOKENS
        if (m := find_whole_word_claim(text, token)) is not None
    ]


def _check_stock_query(
    angle: AngleType,
    num: int,
    qfield: str,
    query: str | None,
    lang: Language,
) -> list[GuardrailFinding]:
    """Validate presence, 2-5 English word count, and clean tokens on stock queries."""
    field = f"scene_{num}.{qfield}"
    if not query:
        return [_warn("G3", angle, field, lang, f"{qfield} ausente.", f"Missing {qfield}.")]
    words = query.strip().split()
    if not (STOCK_QUERY_MIN_WORDS <= len(words) <= STOCK_QUERY_MAX_WORDS) or not query.isascii():
        pt = f"{qfield} requer {STOCK_QUERY_MIN_WORDS}-{STOCK_QUERY_MAX_WORDS} palavras em inglês."
        en = f"{qfield} requires {STOCK_QUERY_MIN_WORDS}-{STOCK_QUERY_MAX_WORDS} English words."
        return [_warn("G3", angle, field, lang, pt, en, query)]
    return _scan_forbidden_tokens(angle, field, query, lang)


def _check_g3_scene(angle: AngleType, scene: SceneScript, lang: Language) -> list[GuardrailFinding]:
    """Run G3 budget, hook, prompt, and stock checks for a single scene."""
    findings: list[GuardrailFinding] = []
    num = scene.scene_number
    f_ov, f_vp = f"scene_{num}.overlay_text", f"scene_{num}.video_prompt"
    if len(scene.overlay_text) > (limit := SCENE_MAX_CHARS[num]):
        pt, en = f"Cena {num} > {limit} chars.", f"Scene {num} > {limit} chars."
        findings.append(_warn("G3", angle, f_ov, lang, pt, en, scene.overlay_text))
    if num == 1 and is_generic_hook(scene.overlay_text):
        findings.append(
            _warn("G3", angle, f_ov, lang, "Gancho genérico.", "Generic hook.", scene.overlay_text)
        )
    if not any(find_whole_word_claim(scene.video_prompt, kw) is not None for kw in MOTION_KEYWORDS):
        findings.append(_warn("G3", angle, f_vp, lang, "Sem movimento.", "Lacks motion keyword."))
    if not any(m in normalize_for_match(scene.video_prompt) for m in SAFE_ZONE_MARKERS):
        findings.append(_warn("G3", angle, f_vp, lang, "Sem safe zone.", "Lacks safe-zone marker."))
    findings.extend(_scan_forbidden_tokens(angle, f_vp, scene.video_prompt, lang))
    if num in (2, 3):
        s1, s2 = scene.stock_search_query, scene.stock_fallback_query
        findings.extend(_check_stock_query(angle, num, "stock_search_query", s1, lang))
        findings.extend(_check_stock_query(angle, num, "stock_fallback_query", s2, lang))
    return findings


def check_g3_variation(variation: AngleVariation, lang: Language) -> list[GuardrailFinding]:
    """Run all G3 structural, visual, safe-zone, and stock checks on one variation."""
    findings: list[GuardrailFinding] = []
    angle = variation.angle_type
    if len(variation.cta_text) > CTA_MAX_CHARS:
        pt, en = f"CTA > {CTA_MAX_CHARS} chars.", f"cta_text > {CTA_MAX_CHARS} chars."
        findings.append(_warn("G3", angle, "cta_text", lang, pt, en, variation.cta_text))
    seen: set[str] = set()
    for scene in variation.scenes:
        findings.extend(_check_g3_scene(angle, scene, lang))
        norm = normalize_for_match(scene.video_prompt)
        if norm in seen:
            vp_field = f"scene_{scene.scene_number}.video_prompt"
            pt, en = "video_prompt duplicado na variação.", "Duplicate video_prompt in variation."
            findings.append(_warn("G3", angle, vp_field, lang, pt, en))
        seen.add(norm)
    return findings


def check_g3_cross_angle_distinctness(
    variations: list[AngleVariation],
    lang: Language,
) -> list[GuardrailFinding]:
    """Flag duplicate Scene 1 hooks or duplicate video prompts across angles."""
    findings: list[GuardrailFinding] = []
    seen_hooks: dict[str, AngleType] = {}
    seen_prompts: dict[str, AngleType] = {}
    for var in variations:
        angle = var.angle_type
        hook_ov = var.scenes[0].overlay_text
        if (prev_hook := seen_hooks.get(hook_norm := normalize_for_match(hook_ov))) is not None:
            pt, en = f"Gancho duplicado com '{prev_hook}'.", f"Duplicate hook with '{prev_hook}'."
            findings.append(_warn("G3", angle, "scene_1.overlay_text", lang, pt, en, hook_ov))
        seen_hooks.setdefault(hook_norm, angle)
        for scene in var.scenes:
            norm = normalize_for_match(scene.video_prompt)
            prev = seen_prompts.get(norm)
            if prev is not None and prev != angle:
                vp_field = f"scene_{scene.scene_number}.video_prompt"
                pt, en = f"Prompt duplicado com '{prev}'.", f"Duplicate prompt with '{prev}'."
                findings.append(_warn("G3", angle, vp_field, lang, pt, en))
            seen_prompts.setdefault(norm, angle)
    return findings


def has_offer_alignment(variation: AngleVariation, entry_offer: str) -> bool:
    """Check that >=1 meaningful entry_offer token appears in Scene 3 + CTA."""
    offer_tokens = re.findall(r"[a-z0-9]+", normalize_for_match(entry_offer))
    meaningful = {tok for tok in offer_tokens if len(tok) >= 3 and tok not in STOPWORDS_OFFER}
    if not meaningful:
        return True
    combined = f"{variation.scenes[2].overlay_text} {variation.cta_text}"
    return bool(meaningful & set(re.findall(r"[a-z0-9]+", normalize_for_match(combined))))


def check_post_injection_invariants(
    variation: AngleVariation,
    plan: StrategicPlanInput,
) -> list[GuardrailFinding]:
    """Flag potential offer drift when Scene 3 and CTA lose entry_offer grounding."""
    if has_offer_alignment(variation, plan.entry_offer):
        return []
    pt = "Possível desvio da oferta: nenhum termo da oferta na cena 3 ou CTA."
    en = "Potential offer drift: no entry_offer keyword in scene 3 or CTA."
    return [_warn("G2", variation.angle_type, "scene_3.overlay_text", plan.lang, pt, en)]


def apply_guardrails(
    variations: list[AngleVariation],
    plan: StrategicPlanInput,
) -> tuple[list[AngleVariation], list[GuardrailFinding]]:
    """Run G2 auto-correction, G1 lexical, G3 checks, and post-injection invariants."""
    processed, findings = [], []
    claims = plan.regulatory_restrictions.forbidden_claims
    for var in variations:
        updated, g2 = enforce_g2_cta(var, plan.entry_offer, plan.lang)
        findings.extend(
            [
                *g2,
                *check_g1_lexical(updated, claims, plan.lang),
                *check_g3_variation(updated, plan.lang),
                *check_post_injection_invariants(updated, plan),
            ]
        )
        processed.append(updated)
    findings.extend(check_g3_cross_angle_distinctness(processed, plan.lang))
    flagged = {f.angle for f in findings if f.severity == "warning"}
    final = [
        v.model_copy(update={"needs_human_review": True})
        if v.angle_type in flagged and not v.needs_human_review
        else v
        for v in processed
    ]
    return final, findings
