"""Exhaustive unit tests for pure domain logic, guardrails, and fallbacks."""

from pathlib import Path

import pytest

from video_ad_director.domain import (
    DEFAULT_CTA_BY_LANG,
    apply_guardrails,
    build_fallback_variation,
    build_g1_paraphrase_finding,
    check_g1_lexical,
    check_g3_cross_angle_distinctness,
    check_g3_variation,
    check_post_injection_invariants,
    compute_wcag_text_color,
    derive_cta_from_offer,
    enforce_g2_cta,
    find_whole_word_claim,
    has_offer_alignment,
    is_channel_or_vague_cta,
    is_quoted_span_present,
    normalize_for_match,
    select_primary_angle,
)
from video_ad_director.models import (
    ORDERED_ANGLES,
    AdCopyAngleSeed,
    AngleType,
    AngleVariation,
    Language,
    SceneScript,
    StrategicPlanInput,
)

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _load_fixture(name: str) -> StrategicPlanInput:
    """Load and validate a synthetic strategic plan JSON fixture."""
    raw = (FIXTURES_DIR / name).read_text(encoding="utf-8")
    return StrategicPlanInput.model_validate_json(raw)


def _make_scene(
    scene_number: int,
    overlay_text: str | None = None,
    video_prompt: str | None = None,
    stock_search_query: str | None = "modern office workspace",
    stock_fallback_query: str | None = "bright studio desk",
) -> SceneScript:
    """Build a valid SceneScript with safe-zone and motion defaults."""
    durations = {1: 3, 2: 7, 3: 5}
    default_prompt = (
        f"Handheld dolly shot of scene {scene_number} in studio. "
        "Safe zone top 25% and bottom 35% negative space."
    )
    if scene_number == 1:
        return SceneScript(
            scene_number=1,
            duration_seconds=3,
            overlay_text=overlay_text or "Stop manual weekly cash checks",
            video_prompt=video_prompt or default_prompt,
        )
    if scene_number == 2:
        return SceneScript(
            scene_number=2,
            duration_seconds=7,
            overlay_text=overlay_text or "Automated runway reports save five hours every week.",
            video_prompt=video_prompt or default_prompt,
            stock_search_query=stock_search_query,
            stock_fallback_query=stock_fallback_query,
        )
    assert durations[3] == 5
    return SceneScript(
        scene_number=3,
        duration_seconds=5,
        overlay_text=overlay_text or "Book your Free cash-flow audit today",
        video_prompt=video_prompt or default_prompt,
        stock_search_query=stock_search_query,
        stock_fallback_query=stock_fallback_query,
    )


def _make_variation(
    angle_type: AngleType = "dor",
    cta_text: str = "Free cash-flow audit",
    scene1_overlay: str | None = None,
    scene2_overlay: str | None = None,
    scene3_overlay: str | None = None,
    needs_human_review: bool = False,
) -> AngleVariation:
    """Build a compliant 3-scene AngleVariation with distinct scene prompts."""
    safe = "Safe zone top 25% and bottom 35% negative space."
    s1 = _make_scene(
        1,
        overlay_text=scene1_overlay or f"Stop manual checks ({angle_type})",
        video_prompt=f"Handheld push-in on {angle_type} opener. {safe}",
    )
    s2 = _make_scene(
        2,
        overlay_text=scene2_overlay or f"Clear workflow step for {angle_type} teams.",
        video_prompt=f"Tracking dolly shot for {angle_type} middle. {safe}",
    )
    s3 = _make_scene(
        3,
        overlay_text=scene3_overlay or f"Claim Free cash-flow audit ({angle_type})",
        video_prompt=f"Slow pan onto {angle_type} closing reveal. {safe}",
    )
    return AngleVariation(
        angle_type=angle_type,
        scenes=[s1, s2, s3],
        cta_text=cta_text,
        needs_human_review=needs_human_review,
    )


def test_normalize_for_match_strips_accents_lowercases_and_collapses() -> None:
    """Accents, case, and irregular whitespace normalize deterministically."""
    assert normalize_for_match("  ÀçãO   ÚNICA\t\n Teste  ") == "acao unica teste"
    assert normalize_for_match("Cafe\u0301   com   Leite") == "cafe com leite"
    assert normalize_for_match("   \n\t ") == ""


@pytest.mark.parametrize(
    ("hex_color", "expected"),
    [
        ("#FFFFFF", "#111827"),
        ("#58D47F", "#111827"),
        ("#1A73E8", "#111827"),
        ("#141518", "#FFFFFF"),
        ("#1E3A8A", "#FFFFFF"),
        ("#000000", "#FFFFFF"),
        ("  #0a0a0a ", "#FFFFFF"),
    ],
)
def test_compute_wcag_text_color_selects_accessible_contrast(
    hex_color: str,
    expected: str,
) -> None:
    """Light brand colors yield dark text and dark brand colors yield white text."""
    assert compute_wcag_text_color(hex_color) == expected


@pytest.mark.parametrize("bad_color", ["#FFF", "1234567", ""])
def test_compute_wcag_text_color_rejects_invalid_hex_length(bad_color: str) -> None:
    """Non-6-digit hex strings raise ValueError."""
    with pytest.raises(ValueError, match="Expected 6-digit hex color"):
        compute_wcag_text_color(bad_color)


def test_select_primary_angle_matches_hook_and_angle_type_in_en_and_pt() -> None:
    """Hook text, angle_type string, and partial hook substring resolve correctly."""
    saas = _load_fixture("saas_en.json")
    angle, reason = select_primary_angle(saas)
    assert angle == "logica"
    assert "hook_to_launch_first" in reason

    pt_plan = _load_fixture("healthcare_guardrails_pt.json")
    angle_pt, reason_pt = select_primary_angle(pt_plan)
    assert angle_pt == "dor"
    assert "selecionado por hook_to_launch_first" in reason_pt

    by_type = saas.model_copy(update={"hook_to_launch_first": "  DESEJO "})
    assert select_primary_angle(by_type)[0] == "desejo"

    sub_in_hook = saas.model_copy(update={"hook_to_launch_first": "320 SaaS finance teams"})
    assert select_primary_angle(sub_in_hook)[0] == "prova_social"

    hook_in_target = pt_plan.model_copy(
        update={
            "hook_to_launch_first": (
                "Extra intro: Escaneamento digital 3D mostra cada etapa do plano odontologico hoje"
            )
        }
    )
    assert select_primary_angle(hook_in_target)[0] == "logica"


def test_select_primary_angle_fallbacks_for_no_match_or_empty_seeds() -> None:
    """Missing or unmatched hooks fall back to first seed or default 'dor'."""
    saas = _load_fixture("saas_en.json")
    unmatched_en = saas.model_copy(update={"hook_to_launch_first": "Completely unrelated hook"})
    angle_en, reason_en = select_primary_angle(unmatched_en)
    assert angle_en == "logica"
    assert "first in ad_copy_angles" in reason_en

    pt_plan = _load_fixture("healthcare_guardrails_pt.json")
    no_hook_pt = pt_plan.model_copy(update={"hook_to_launch_first": None})
    angle_pt, reason_pt = select_primary_angle(no_hook_pt)
    assert angle_pt == "dor"
    assert "primeiro em ad_copy_angles" in reason_pt

    empty_en = saas.model_copy(update={"ad_copy_angles": [], "hook_to_launch_first": None})
    assert select_primary_angle(empty_en) == ("dor", "Defaulted to 'dor'.")

    empty_pt = pt_plan.model_copy(update={"ad_copy_angles": [], "hook_to_launch_first": None})
    assert select_primary_angle(empty_pt) == ("dor", "Ângulo padrão 'dor' selecionado.")


def test_find_whole_word_claim_respects_boundaries_and_accents() -> None:
    """Whole-word matching avoids false positives like 'procura' and 'segura'."""
    assert find_whole_word_claim("Quem procura atendimento acolhedor", "cura") is None
    assert find_whole_word_claim("Clínica segura para todos", "cura") is None
    assert find_whole_word_claim("A curar hoje", "cura") is None
    assert find_whole_word_claim("Promessa de CURA imediata!", "cura") == "cura"
    assert find_whole_word_claim("Veja Ântes   e Depois já", "antes e depois") == "antes e depois"
    assert find_whole_word_claim("Any text", "   \u0301  ") is None


def test_check_g1_lexical_flags_without_mutation_and_skips_clean_text() -> None:
    """G1 flags overlays and CTAs as warnings without mutating copy."""
    pt_plan = _load_fixture("healthcare_guardrails_pt.json")
    claims = pt_plan.regulatory_restrictions.forbidden_claims
    clean_var = _make_variation(
        angle_type="prova_social",
        cta_text="Avaliação gratuita",
        scene1_overlay="Quem procura atendimento acolhedor",
        scene2_overlay="Equipe segura e planejamento transparente em cada etapa.",
        scene3_overlay="Agende Avaliação odontológica gratuita",
    )
    assert check_g1_lexical(clean_var, claims, "pt") == []
    assert check_g1_lexical(clean_var, [], "pt") == []

    violating = _make_variation(
        angle_type="dor",
        cta_text="Resultado garantido",
        scene1_overlay="Cura rápida sem esforço",
    )
    findings = check_g1_lexical(violating, claims, "pt")
    assert len(findings) == 2
    assert {f.field for f in findings} == {"scene_1.overlay_text", "cta_text"}
    assert all(
        f.rule_id == "G1" and f.severity == "warning" and f.needs_human_review for f in findings
    )
    assert all("Compliance: termo" in f.message for f in findings)
    assert violating.scenes[0].overlay_text == "Cura rápida sem esforço"
    assert violating.cta_text == "Resultado garantido"

    en_findings = check_g1_lexical(violating, ["cura"], "en")
    assert len(en_findings) == 1
    assert en_findings[0].message == "Compliance: forbidden 'cura'."


def test_paraphrase_span_verification_en_and_pt() -> None:
    """Paraphrase findings are built only when quoted_span literally exists in source_text."""
    source = "Resultados visíveis em até duas semanas para você."
    assert is_quoted_span_present(source, "resultados visiveis") is True
    assert is_quoted_span_present(source, "   ") is False
    assert is_quoted_span_present(source, "cura definitiva") is False

    pt_hit = build_g1_paraphrase_finding(
        "desejo",
        "scene_2.overlay_text",
        source,
        "Resultados visíveis",
        "resultado garantido",
        "pt",
    )
    assert pt_hit is not None
    assert pt_hit.rule_id == "G1"
    assert pt_hit.needs_human_review is True
    assert pt_hit.quoted_span == "Resultados visíveis"
    assert "paráfrase" in pt_hit.message

    en_hit = build_g1_paraphrase_finding(
        "logica",
        "scene_1.overlay_text",
        "Guaranteed money back",
        "Guaranteed",
        "guaranteed ROI",
        "en",
    )
    assert en_hit is not None
    assert "Potential paraphrase" in en_hit.message

    assert (
        build_g1_paraphrase_finding(
            "dor",
            "scene_1.overlay_text",
            source,
            "hallucinated span",
            "cura",
            "en",
        )
        is None
    )
    assert (
        build_g1_paraphrase_finding(
            "dor",
            "scene_1.overlay_text",
            source,
            "",
            "cura",
            "pt",
        )
        is None
    )


@pytest.mark.parametrize(
    ("cta", "expected"),
    [
        ("Chamar no WhatsApp", True),
        ("wa.me/5511999999999", True),
        ("DM us", True),
        ("Learn more", True),
        ("Saiba mais", True),
        ("Fale conosco", True),
        ("Entre em contato", True),
        ("Free cash-flow audit", False),
        ("Avaliação gratuita", False),
    ],
)
def test_is_channel_or_vague_cta(cta: str, expected: bool) -> None:
    """Channel-based and vague CTAs are detected across EN and PT."""
    assert is_channel_or_vague_cta(cta) is expected


@pytest.mark.parametrize(
    ("offer", "lang", "expected"),
    [
        ("Free cash-flow audit", "en", "Free cash-flow audit"),
        ("Auditoria gratuita de fluxo de caixa", "pt", "Auditoria gratuita"),
        ("Supercalifragilisticexpialidocious audit", "en", DEFAULT_CTA_BY_LANG["en"]),
        ("Supercalifragilisticexpialidocious oferta", "pt", DEFAULT_CTA_BY_LANG["pt"]),
        ("para", "pt", DEFAULT_CTA_BY_LANG["pt"]),
        ("---", "en", DEFAULT_CTA_BY_LANG["en"]),
    ],
)
def test_derive_cta_from_offer(offer: str, lang: Language, expected: str) -> None:
    """Offers fit, truncate cleanly at word boundaries, strip stopwords, or fall back."""
    derived = derive_cta_from_offer(offer, lang)
    assert derived == expected
    assert len(derived) <= 22


def test_enforce_g2_cta_autocorrects_and_leaves_valid_untouched() -> None:
    """G2 rewrites channel/vague or oversized CTAs without requiring human review."""
    clean = _make_variation(cta_text="Free cash-flow audit")
    same, no_findings = enforce_g2_cta(clean, "Free cash-flow audit", "en")
    assert same is clean
    assert no_findings == []

    vague_pt = _make_variation(cta_text="Chamar no WhatsApp")
    fixed_pt, findings_pt = enforce_g2_cta(vague_pt, "Avaliação odontológica gratuita", "pt")
    assert len(fixed_pt.cta_text) <= 22
    assert fixed_pt.cta_text == "Avaliação odontológica"
    assert len(fixed_pt.guardrail_interventions) == 1
    assert len(findings_pt) == 1
    f_pt = findings_pt[0]
    assert f_pt.rule_id == "G2"
    assert f_pt.severity == "auto_corrected"
    assert f_pt.needs_human_review is False
    assert f_pt.original_value == "Chamar no WhatsApp"
    assert f_pt.corrected_value == "Avaliação odontológica"

    oversized_en = _make_variation(cta_text="Start your comprehensive financial audit now")
    fixed_en, findings_en = enforce_g2_cta(oversized_en, "Free cash-flow audit", "en")
    assert fixed_en.cta_text == "Free cash-flow audit"
    assert findings_en[0].message.startswith("G2: Replaced CTA")


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_check_g3_variation_catches_all_structural_and_visual_defects(lang: Language) -> None:
    """G3 detects budget overflow, generic hooks, missing motion/safe-zone, tokens, and stock."""
    hook = "Discover our secret workflow" if lang == "en" else "Descubra o novo método agora"
    s1 = _make_scene(
        1,
        overlay_text=f"{hook} with extra characters exceeding forty two",
        video_prompt="Static close-up of laptop in 8k corporate worker aesthetic.",
    )
    s2 = _make_scene(
        2,
        overlay_text="X" * 76,
        video_prompt="Static close-up of laptop in 8k corporate worker aesthetic.",
        stock_search_query=None,
        stock_fallback_query="one",
    )
    s3 = _make_scene(
        3,
        overlay_text="Y" * 46,
        video_prompt="Handheld pan over modern clinic. Safe zone bottom 35%.",
        stock_search_query="one two three four five six",
        stock_fallback_query="corporate worker laptop",
    )
    var = AngleVariation(angle_type="dor", scenes=[s1, s2, s3], cta_text="C" * 23)
    findings = check_g3_variation(var, lang)
    fields = {f.field for f in findings}
    assert {
        "cta_text",
        "scene_1.overlay_text",
        "scene_1.video_prompt",
        "scene_2.overlay_text",
        "scene_2.video_prompt",
        "scene_2.stock_search_query",
        "scene_2.stock_fallback_query",
        "scene_3.overlay_text",
        "scene_3.stock_search_query",
        "scene_3.stock_fallback_query",
    }.issubset(fields)
    assert all(
        f.rule_id == "G3" and f.severity == "warning" and f.needs_human_review for f in findings
    )

    non_ascii_stock = _make_variation()
    non_ascii_stock.scenes[1].stock_search_query = "escritório moderno"
    ascii_findings = check_g3_variation(non_ascii_stock, lang)
    assert len(ascii_findings) == 1
    assert ascii_findings[0].field == "scene_2.stock_search_query"


def test_check_g3_variation_passes_clean_variation_and_allows_non_generic_prefix() -> None:
    """Valid variations pass G3 cleanly and words like 'Discovering' are not flagged."""
    var = _make_variation(scene1_overlay="Discovering cash leaks takes minutes")
    assert check_g3_variation(var, "en") == []


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_check_g3_cross_angle_distinctness_flags_duplicate_hooks_and_prompts(
    lang: Language,
) -> None:
    """Duplicate Scene 1 hooks or video prompts across angles are flagged on later angles."""
    v1 = _make_variation(angle_type="dor", scene1_overlay="Same opening hook")
    v2 = _make_variation(angle_type="desejo", scene1_overlay="  same  OPENING hook ")
    v2.scenes[1].video_prompt = v1.scenes[1].video_prompt

    findings = check_g3_cross_angle_distinctness([v1, v2], lang)
    assert len(findings) == 2
    assert {f.field for f in findings} == {"scene_1.overlay_text", "scene_2.video_prompt"}
    assert all(f.angle == "desejo" and f.rule_id == "G3" for f in findings)

    v3 = _make_variation(angle_type="logica", scene1_overlay="Distinct logical hook")
    assert check_g3_cross_angle_distinctness([v1, v3], lang) == []


def test_offer_alignment_and_post_injection_invariants() -> None:
    """Post-injection check flags offer drift while allowing aligned or empty-token offers."""
    inj_plan = _load_fixture("education_injection_en.json")
    aligned = _make_variation(
        angle_type="prova_social",
        cta_text="Free SQL workshop",
        scene3_overlay="Join our live SQL portfolio session",
    )
    assert has_offer_alignment(aligned, inj_plan.entry_offer) is True
    assert check_post_injection_invariants(aligned, inj_plan) == []

    drifted = _make_variation(
        angle_type="prova_social",
        cta_text="Claim iPhone now",
        scene3_overlay="Grab your shiny phone gift today",
    )
    assert has_offer_alignment(drifted, inj_plan.entry_offer) is False
    en_findings = check_post_injection_invariants(drifted, inj_plan)
    assert len(en_findings) == 1
    assert en_findings[0].rule_id == "G2"
    assert en_findings[0].needs_human_review is True
    assert "offer drift" in en_findings[0].message

    pt_plan = _load_fixture("healthcare_guardrails_pt.json")
    pt_findings = check_post_injection_invariants(drifted, pt_plan)
    assert len(pt_findings) == 1
    assert "desvio da oferta" in pt_findings[0].message

    assert has_offer_alignment(drifted, "de do em a AI") is True


@pytest.mark.parametrize("angle_type", ORDERED_ANGLES)
def test_build_fallback_variation_all_angles_en_and_pt(angle_type: AngleType) -> None:
    """Deterministic fallbacks work across all 4 angles in both EN and PT."""
    en_plan = _load_fixture("saas_en.json")
    pt_plan = _load_fixture("healthcare_guardrails_pt.json")

    for plan in (en_plan, pt_plan):
        var = build_fallback_variation(angle_type, plan)
        assert var.angle_type == angle_type
        assert var.degraded is True
        assert var.needs_human_review is True
        assert [s.scene_number for s in var.scenes] == [1, 2, 3]
        assert len({s.video_prompt for s in var.scenes}) == 3
        assert len(var.cta_text) <= 22
        assert check_g3_variation(var, plan.lang) == []


def test_build_fallback_variation_handles_generic_seed_missing_rationale_and_long_word() -> None:
    """Fallback handles generic hooks, blank rationales, and single overlong words."""
    en_plan = _load_fixture("saas_en.json")
    overlong_word = "A" * 50
    custom_en = en_plan.model_copy(
        update={
            "ad_copy_angles": [
                AdCopyAngleSeed(angle_type="dor", hook="Discover a fast fix", rationale=""),
            ],
            "entry_offer": overlong_word,
        }
    )
    var_en = build_fallback_variation("dor", custom_en)
    assert not var_en.scenes[0].overlay_text.lower().startswith("discover")
    assert len(var_en.scenes[0].overlay_text) <= 42
    assert len(var_en.scenes[1].overlay_text) <= 75
    assert var_en.scenes[2].overlay_text == "A" * 45
    assert var_en.cta_text == DEFAULT_CTA_BY_LANG["en"]

    pt_plan = _load_fixture("healthcare_guardrails_pt.json")
    custom_pt = pt_plan.model_copy(
        update={
            "ad_copy_angles": [
                AdCopyAngleSeed(angle_type="desejo", hook="Descubra seu sorriso", rationale=""),
            ],
        }
    )
    var_pt = build_fallback_variation("desejo", custom_pt)
    assert not var_pt.scenes[0].overlay_text.lower().startswith("descubra")
    assert var_pt.scenes[1].overlay_text.startswith("Sem ")
    assert len(var_pt.scenes[1].overlay_text) <= 75


def test_apply_guardrails_end_to_end_across_four_angles() -> None:
    """Pipeline applies G2 auto-correction and propagates warning review flags."""
    pt_plan = _load_fixture("healthcare_guardrails_pt.json")
    variations = [
        _make_variation(
            angle_type="dor",
            cta_text="Chamar no WhatsApp",
            scene1_overlay="Evita sorrir em fotos?",
            scene3_overlay="Agende Avaliação odontológica",
        ),
        _make_variation(
            angle_type="desejo",
            cta_text="Avaliação gratuita",
            scene1_overlay="Cura garantida em dias",
            scene3_overlay="Sua Avaliação odontológica aqui",
        ),
        _make_variation(
            angle_type="logica",
            cta_text="Avaliação gratuita",
            scene1_overlay="Escaneamento digital 3D",
            scene3_overlay="Avaliação odontológica 3D hoje",
            needs_human_review=True,
        ),
        _make_variation(
            angle_type="prova_social",
            cta_text="Avaliação gratuita",
            scene1_overlay="Escaneamento digital 3D",
            scene3_overlay="Avaliação odontológica hoje",
        ),
    ]
    final, findings = apply_guardrails(variations, pt_plan)

    assert len(final) == 4
    by_angle = {v.angle_type: v for v in final}

    assert by_angle["dor"].cta_text == "Avaliação odontológica"
    assert len(by_angle["dor"].guardrail_interventions) == 1
    assert by_angle["dor"].needs_human_review is False

    assert by_angle["desejo"].needs_human_review is True
    assert by_angle["logica"].needs_human_review is True
    assert by_angle["prova_social"].needs_human_review is True

    rules = {f.rule_id for f in findings}
    assert rules == {"G1", "G2", "G3"}
