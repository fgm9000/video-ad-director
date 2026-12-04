"""Synthetic 40-clip benchmark dataset for hybrid video ad routing and judge calibration."""

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from video_ad_director.prompt import SAFE_ZONE_DECLARATION

VideoSource = Literal["openrouter_video", "pexels_stock"]
BenchmarkSplit = Literal["A", "B"]
BenchmarkIndustry = Literal["saas", "ecommerce", "healthcare", "education"]


@dataclass(frozen=True)
class BenchmarkSpec:
    """Single synthetic benchmark clip specification for video generation or stock search."""

    clip_id: str
    source: VideoSource
    split: BenchmarkSplit
    industry: BenchmarkIndustry
    scene_number: Literal[1, 2, 3]
    duration_seconds: Literal[3, 7, 5]
    overlay_text: str
    video_prompt: str
    stock_query: str | None = None
    stock_fallback_query: str | None = None
    sample_slot: str | None = None


_SAMPLE_SLOTS: dict[str, str] = {
    "ai_01": "scenario_1_hook",
    "ai_02": "scenario_2_hook",
    "ai_03": "scenario_3_hook",
    "ai_04": "scenario_4_hook_a",
    "ai_05": "scenario_4_hook_b",
    "ai_06": "scenario_4_hook_c",
    "stock_01": "scenario_1_s2",
    "stock_02": "scenario_1_s3",
    "stock_03": "scenario_2_s2",
    "stock_04": "scenario_2_s3",
    "stock_05": "scenario_3_s2",
    "stock_06": "scenario_3_s3",
    "stock_07": "scenario_4_s2",
    "stock_08": "scenario_4_s3",
}

_AI_ROWS: tuple[tuple[BenchmarkIndustry, str, str], ...] = (
    (
        "saas",
        "Still tracking renewals in messy notes?",
        "Slow dolly-in on a tired founder rubbing eyes behind a blank matte-metal laptop back.",
    ),
    (
        "ecommerce",
        "Dry skin back before noon again?",
        "Smooth push-in on a woman touching dry cheeks beside a frosted glass serum bottle.",
    ),
    (
        "healthcare",
        "Waiting weeks just to ask a doctor?",
        "Handheld tracking shot of a young father checking a clock with a mug at home.",
    ),
    (
        "education",
        "Freeze up when native speakers talk?",
        "Slow push-in on a student in headphones at a cafe table, pausing with a pen.",
    ),
    (
        "education",
        "Speak with calm clarity at work",
        "Gentle orbit around a designer gesturing calmly into a desk mic in a warm studio.",
    ),
    (
        "education",
        "Fifteen minutes a day builds fluency",
        "Smooth tilt up from an espresso cup and leather notebook to a smiling traveler.",
    ),
    (
        "saas",
        "Friday night wasted reconciling bills?",
        "Slow dolly-in on an accountant exhaling beside manila folders and a brass lamp.",
    ),
    (
        "ecommerce",
        "Shoes rubbing blisters by block two?",
        "Low-angle tracking shot of brisk footsteps pausing to adjust cushioned sneakers.",
    ),
    (
        "healthcare",
        "Waking up stiffer than last night?",
        "Gentle pan across a sunlit bedroom as a man sits up rolling his shoulders.",
    ),
    (
        "saas",
        "Lost another client follow-up thread?",
        "Slow push-in on a studio owner flipping notes behind a blank matte-metal laptop back.",
    ),
    (
        "ecommerce",
        "Coffee lukewarm before your first call?",
        "Macro dolly-in on fading steam rising from a mug beside keys on an oak bench.",
    ),
    (
        "healthcare",
        "Tired of guessing what triggers fatigue?",
        "Smooth push-in on a runner resting hands on knees beside a park bench at dawn.",
    ),
    (
        "education",
        "Memorized rules yet still hesitate?",
        "Handheld pan of a student closing a grammar book and looking out a library window.",
    ),
    (
        "saas",
        "Paying for tools nobody opens?",
        "Gentle dolly-in on a manager stacking unused keycards and binders onto a birch desk.",
    ),
    (
        "ecommerce",
        "Suitcase bursting before gate check?",
        "Smooth overhead tilt across folded linen shirts sliding into a compression cube.",
    ),
    (
        "healthcare",
        "Afternoon crash hitting at two sharp?",
        "Slow push-in on a baker pouring sparkling water over citrus slices on stone.",
    ),
    (
        "education",
        "Ready to lead meetings in English?",
        "Gentle tracking shot of an architect walking past windows while gesturing calmly.",
    ),
    (
        "ecommerce",
        "Tangling cords in every backpack pocket?",
        "Macro slow pan of braided cables snapping cleanly into a magnetic leather pouch.",
    ),
    (
        "healthcare",
        "Dry winter air stealing your sleep?",
        "Smooth dolly-in on cool mist rising quietly from a matte ceramic bedside diffuser.",
    ),
    (
        "saas",
        "Month-end close taking four days?",
        "Slow push-in on a finance lead closing a paper ledger with a nod in daylight.",
    ),
)

_STOCK_ROWS: tuple[tuple[BenchmarkIndustry, str, str, str, str], ...] = (
    (
        "saas",
        "Automated weekly client billing without manual tracking",
        "Smooth tracking shot of two teammates reviewing printed timelines at a wooden desk.",
        "startup team modern desk",
        "creative office collaboration",
    ),
    (
        "saas",
        "Start your 14-day guided workspace trial",
        "Slow push-in on a smiling founder closing a notebook and sipping coffee by daylight.",
        "smiling founder coffee window",
        "relaxed remote worker coffee",
    ),
    (
        "ecommerce",
        "Botanical ceramide drops lock hydration in for twelve hours",
        "Macro gentle pan of clear serum droplets gliding onto a hand in morning light.",
        "skincare serum dropper hand",
        "woman applying face serum",
    ),
    (
        "ecommerce",
        "Claim your starter bottle with free shipping",
        "Smooth dolly-in on a smiling woman admiring hydrated skin in warm mirror light.",
        "glowing skin smiling woman",
        "morning skincare mirror routine",
    ),
    (
        "healthcare",
        "Same-day video consults with licensed family clinicians",
        "Gentle pan on a friendly clinician in a white coat listening in a bright room.",
        "friendly doctor clinic portrait",
        "physician listening modern office",
    ),
    (
        "healthcare",
        "Book your first family visit in minutes",
        "Smooth tracking shot of a parent and child laughing together in a sunlit kitchen.",
        "happy parent child kitchen",
        "healthy family morning kitchen",
    ),
    (
        "education",
        "Daily live speaking drills matched to your career pace",
        "Gentle handheld pan on a study group conversing around notebooks at a table.",
        "students talking coffee shop",
        "young adults language study",
    ),
    (
        "education",
        "Join your seven-day speaking cohort today",
        "Slow dolly-in on a smiling student in headphones nodding at a sunlit desk.",
        "student headphones smiling desk",
        "person studying laptop cafe",
    ),
    (
        "saas",
        "Every invoice approved before Friday afternoon",
        "Smooth pan across a tidy desk as a studio director checks off a paper list.",
        "minimalist desk writing checklist",
        "freelancer typing clean desk",
    ),
    (
        "ecommerce",
        "Try our breathable knit runners risk-free",
        "Tracking shot of a jogger striding effortlessly along a tree-lined park path.",
        "runner jogging park morning",
        "athletic shoes running path",
    ),
    (
        "healthcare",
        "Guided mobility sessions tailored for stiff mornings",
        "Slow dolly-in on an instructor demonstrating shoulder stretches on a cork mat.",
        "morning stretching yoga mat",
        "physical therapy gentle stretch",
    ),
    (
        "education",
        "Reserve your placement session this week",
        "Gentle push-in on a smiling mentor writing feedback notes in warm afternoon light.",
        "teacher smiling classroom notes",
        "tutor mentoring student desk",
    ),
    (
        "saas",
        "Clean handoffs keep design and finance aligned daily",
        "Smooth tracking shot of two designers comparing color swatches at a studio table.",
        "designers reviewing sketches table",
        "creative studio team work",
    ),
    (
        "ecommerce",
        "Upgrade your commute mug with bundle savings",
        "Slow pan as a traveler pours hot espresso into an insulated matte tumbler.",
        "pouring coffee travel mug",
        "barista pouring hot espresso",
    ),
    (
        "healthcare",
        "Personal lab summaries explained in plain language",
        "Gentle dolly-in on a nutritionist arranging fresh greens and citrus on wood.",
        "nutritionist fresh vegetables kitchen",
        "healthy meal prep bowl",
    ),
    (
        "education",
        "Unlock your first thirty pronunciation drills",
        "Smooth tilt on a confident speaker gesturing warmly during a rooftop talk.",
        "young woman speaking confidently",
        "speaker podcast microphone studio",
    ),
    (
        "ecommerce",
        "Pack five days of outfits into one carry-on",
        "Slow overhead pan of hands folding cotton shirts into a compact weekender bag.",
        "packing suitcase folded clothes",
        "traveler preparing carry on",
    ),
    (
        "saas",
        "Launch your client portal in ten minutes",
        "Gentle push-in on an operations lead closing a matte notebook at an oak table.",
        "smiling entrepreneur modern office",
        "confident founder sunlit desk",
    ),
    (
        "healthcare",
        "Quiet ultrasonic mist runs through eight hours",
        "Slow pan across a sunlit bedroom with sheer linen curtains swaying gently.",
        "serene bedroom morning curtains",
        "woman waking refreshed bed",
    ),
    (
        "education",
        "Claim your guided fluency starter pass",
        "Smooth tracking shot of a smiling graduate carrying books across a courtyard.",
        "smiling student campus books",
        "happy learner library window",
    ),
)


def _ai(index: int, row: tuple[BenchmarkIndustry, str, str]) -> BenchmarkSpec:
    """Build a 3-second Scene 1 AI hook BenchmarkSpec with SAFE_ZONE_DECLARATION."""
    industry, overlay_text, visual_cue = row
    clip_id = f"ai_{index:02d}"
    return BenchmarkSpec(
        clip_id=clip_id,
        source="openrouter_video",
        split="A" if index <= 10 else "B",
        industry=industry,
        scene_number=1,
        duration_seconds=3,
        overlay_text=overlay_text,
        video_prompt=f"{visual_cue} {SAFE_ZONE_DECLARATION}",
        sample_slot=_SAMPLE_SLOTS.get(clip_id),
    )


def _stock(index: int, row: tuple[BenchmarkIndustry, str, str, str, str]) -> BenchmarkSpec:
    """Build a Pexels stock BenchmarkSpec (odd=Scene 2 7s, even=Scene 3 5s)."""
    industry, overlay_text, visual_cue, query, fallback = row
    clip_id = f"stock_{index:02d}"
    scene_number: Literal[2, 3] = 2 if index % 2 == 1 else 3
    return BenchmarkSpec(
        clip_id=clip_id,
        source="pexels_stock",
        split="A" if index <= 10 else "B",
        industry=industry,
        scene_number=scene_number,
        duration_seconds=7 if scene_number == 2 else 5,
        overlay_text=overlay_text,
        video_prompt=f"{visual_cue} {SAFE_ZONE_DECLARATION}",
        stock_query=query,
        stock_fallback_query=fallback,
        sample_slot=_SAMPLE_SLOTS.get(clip_id),
    )


BENCHMARK_SPECS: tuple[BenchmarkSpec, ...] = (
    *(_ai(i, row) for i, row in enumerate(_AI_ROWS, 1)),
    *(_stock(i, row) for i, row in enumerate(_STOCK_ROWS, 1)),
)
