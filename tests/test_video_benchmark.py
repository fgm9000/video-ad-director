"""Unit tests for the 40-clip video benchmark dataset, CLI, blind review HTML, and scorer."""

import hashlib
import json
import re
from pathlib import Path
from typing import Literal

import pytest

from evals import video_benchmark
from evals.video_benchmark_cases import BENCHMARK_SPECS, BenchmarkSpec
from video_ad_director.constants import (
    FORBIDDEN_VIDEO_TOKENS,
    SCENE_MAX_CHARS,
    STOCK_QUERY_MAX_WORDS,
    STOCK_QUERY_MIN_WORDS,
)
from video_ad_director.models import JudgeVerdict
from video_ad_director.prompt import SAFE_ZONE_DECLARATION
from video_ad_director.settings import Settings
from video_ad_director.video_client import FakeVideoClient, QueuedVideoJob

EXPECTED_SAMPLE_SLOTS: frozenset[str] = frozenset(
    {
        "scenario_1_hook",
        "scenario_2_hook",
        "scenario_3_hook",
        "scenario_4_hook_a",
        "scenario_4_hook_b",
        "scenario_4_hook_c",
        "scenario_1_s2",
        "scenario_1_s3",
        "scenario_2_s2",
        "scenario_2_s3",
        "scenario_3_s2",
        "scenario_3_s3",
        "scenario_4_s2",
        "scenario_4_s3",
    }
)
UI_JARGON_PATTERN = re.compile(
    r"\b(?:captions?|subtitles?|ui\s+overlays?|text\s+overlays?|safe\s+zones?|"
    r"dashboards?|spreadsheets?|tabs?)\b",
    re.IGNORECASE,
)
RATIO_PATTERN = re.compile(r"\b\d{1,2}\s*:\s*\d{1,2}\b")


def test_benchmark_specs_counts_splits_and_slots() -> None:
    """Verify 40 clips split evenly across sources and Half A/B with 14 sample slots."""
    assert len(BENCHMARK_SPECS) == 40
    assert len({spec.clip_id for spec in BENCHMARK_SPECS}) == 40
    ai_specs = [spec for spec in BENCHMARK_SPECS if spec.source == "openrouter_video"]
    stock_specs = [spec for spec in BENCHMARK_SPECS if spec.source == "pexels_stock"]
    assert [spec.clip_id for spec in ai_specs] == [f"ai_{i:02d}" for i in range(1, 21)]
    assert [spec.clip_id for spec in stock_specs] == [f"stock_{i:02d}" for i in range(1, 21)]
    split_a = [spec for spec in BENCHMARK_SPECS if spec.split == "A"]
    split_b = [spec for spec in BENCHMARK_SPECS if spec.split == "B"]
    assert len(split_a) == 20
    assert len(split_b) == 20
    assert sum(spec.source == "openrouter_video" for spec in split_a) == 10
    assert sum(spec.source == "pexels_stock" for spec in split_b) == 10
    tagged = [spec.sample_slot for spec in BENCHMARK_SPECS if spec.sample_slot is not None]
    assert len(tagged) == 14
    assert frozenset(tagged) == EXPECTED_SAMPLE_SLOTS


def _assert_spec_valid(spec: BenchmarkSpec) -> None:
    """Assert prompt hygiene, duration, and stock query invariants for one spec."""
    assert len(spec.overlay_text) <= SCENE_MAX_CHARS[spec.scene_number]
    assert SAFE_ZONE_DECLARATION in spec.video_prompt
    assert not RATIO_PATTERN.search(spec.video_prompt), spec.clip_id
    assert "%" not in spec.video_prompt, spec.clip_id
    assert not UI_JARGON_PATTERN.search(spec.video_prompt), spec.clip_id
    lowered = spec.video_prompt.lower()
    for token in FORBIDDEN_VIDEO_TOKENS:
        assert token not in lowered, f"{spec.clip_id} contains {token}"
    if spec.source == "openrouter_video":
        assert (spec.scene_number, spec.duration_seconds) == (1, 3)
        assert spec.stock_query is None and spec.stock_fallback_query is None
        return
    expected_duration = 7 if spec.scene_number == 2 else 5
    assert spec.scene_number in (2, 3) and spec.duration_seconds == expected_duration
    assert spec.stock_query is not None and spec.stock_fallback_query is not None
    assert STOCK_QUERY_MIN_WORDS <= len(spec.stock_query.split()) <= STOCK_QUERY_MAX_WORDS
    assert STOCK_QUERY_MIN_WORDS <= len(spec.stock_fallback_query.split()) <= STOCK_QUERY_MAX_WORDS


def test_benchmark_specs_prompts_and_stock_queries() -> None:
    """Verify safe-zone prompts, zero forbidden tokens/ratios/UI jargon, and stock queries."""
    for spec in BENCHMARK_SPECS:
        _assert_spec_valid(spec)


def _assert_blind_html_valid(html_text: str, clip_ids: list[str]) -> None:
    """Verify blind_review.html leaks no source/split metadata and orders via SHA-256."""
    assert "openrouter_video" not in html_text
    assert "pexels_stock" not in html_text
    assert "split" not in html_text.lower()
    assert "http://" not in html_text
    assert "https://" not in html_text
    card_ids = re.findall(r'data-cid="([^"]+)"', html_text)
    expected = sorted(clip_ids, key=lambda cid: hashlib.sha256(cid.encode("utf-8")).hexdigest())
    assert card_ids == expected


def _assert_dry_run_outputs(out_dir: Path) -> None:
    """Assert 5 MP4 files, completed manifest entries, and valid blind HTML exist."""
    clip_names = [path.name for path in sorted((out_dir / "clips").glob("*.mp4"))]
    assert clip_names == ["ai_01.mp4", "ai_02.mp4", "ai_03.mp4", "stock_01.mp4", "stock_02.mp4"]
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest) == 5
    assert all(e["status"] == "completed" and e["judge_verdict"] for e in manifest.values())
    _assert_blind_html_valid(
        (out_dir / "blind_review.html").read_text(encoding="utf-8"), list(manifest.keys())
    )


def test_generate_dry_run_and_resume_skips_saved_clips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify dry-run creates 5 clips, manifest, blind HTML, and resumes with zero calls."""
    out_dir = tmp_path / "bench"
    args = [
        "generate",
        "--mode",
        "dry-run",
        "--output-dir",
        str(out_dir),
        "--limit-ai",
        "3",
        "--limit-stock",
        "2",
        "--run-judge",
    ]
    assert video_benchmark.main(args) == 0
    _assert_dry_run_outputs(out_dir)
    calls: list[str] = []
    orig = FakeVideoClient.submit_scene

    async def spy(self: FakeVideoClient, scene_number: Literal[1, 2, 3], p: str) -> QueuedVideoJob:
        calls.append(p)
        return await orig(self, scene_number, p)

    monkeypatch.setattr(FakeVideoClient, "submit_scene", spy)
    assert video_benchmark.main(args) == 0
    assert calls == []


def test_generate_live_fails_without_required_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify live mode exits 1 and names missing env vars without network calls."""
    monkeypatch.setattr(
        video_benchmark,
        "Settings",
        lambda: Settings(openrouter_api_key="", pexels_api_key=""),
    )
    out_dir = tmp_path / "live_fail"
    assert video_benchmark.main(["generate", "--mode", "live", "--output-dir", str(out_dir)]) == 1
    stderr = capsys.readouterr().err
    assert "OPENROUTER_API_KEY" in stderr and "PEXELS_API_KEY" in stderr
    assert not (out_dir / "manifest.json").exists()


def _synthetic_entry(spec: BenchmarkSpec, *, is_passed: bool) -> dict[str, object]:
    """Build one synthetic manifest dict entry with a JudgeVerdict."""
    verdict = JudgeVerdict(
        scene_match=is_passed,
        safe_zone_clear=True,
        no_visual_defect=True,
        tie_break_score=3 if is_passed else 1,
        reason="Synthetic score check.",
    )
    return {
        "clip_id": spec.clip_id,
        "source": spec.source,
        "split": spec.split,
        "industry": spec.industry,
        "scene_number": spec.scene_number,
        "duration_seconds": spec.duration_seconds,
        "overlay_text": spec.overlay_text,
        "video_prompt": spec.video_prompt,
        "stock_query": spec.stock_query,
        "stock_fallback_query": spec.stock_fallback_query,
        "sample_slot": spec.sample_slot,
        "status": "completed",
        "clip_path": f"clips/{spec.clip_id}.mp4",
        "judge_verdict": verdict.model_dump(mode="json"),
    }


def _write_score_fixtures(tmp_path: Path) -> tuple[Path, Path]:
    """Create synthetic manifest.json and human_labels.json for score testing."""
    by_id = {spec.clip_id: spec for spec in BENCHMARK_SPECS}
    failing = {"stock_03", "stock_08"}
    ids = [f"stock_{i:02d}" for i in range(1, 9)] + ["ai_11", "stock_11"]
    manifest = {cid: _synthetic_entry(by_id[cid], is_passed=cid not in failing) for cid in ids}
    labels = {
        "stock_01": {"scene_match": True, "safe_zone_clear": True, "no_visual_defect": True},
        "stock_02": {"scene_match": True, "safe_zone_clear": True, "no_visual_defect": True},
        "stock_03": {"scene_match": False, "safe_zone_clear": True, "no_visual_defect": True},
        "stock_04": {"scene_match": False, "safe_zone_clear": True, "no_visual_defect": True},
        "ai_11": {"scene_match": True, "safe_zone_clear": True, "no_visual_defect": True},
        "stock_11": {"scene_match": False, "safe_zone_clear": False, "no_visual_defect": True},
    }
    manifest_path, labels_path = tmp_path / "manifest.json", tmp_path / "human_labels.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    labels_path.write_text(json.dumps(labels), encoding="utf-8")
    return manifest_path, labels_path


EXPECTED_SPLIT_A: dict[str, int] = {
    "labeled_count": 4,
    "judge_evaluated_count": 4,
    "human_pass_count": 2,
    "scene_match_agree": 3,
    "safe_zone_clear_agree": 4,
    "no_visual_defect_agree": 4,
    "overall_pass_agree": 3,
}
EXPECTED_SPLIT_B: dict[str, int] = {
    "labeled_count": 2,
    "judge_evaluated_count": 2,
    "human_pass_count": 1,
    "scene_match_agree": 1,
    "safe_zone_clear_agree": 1,
    "no_visual_defect_agree": 2,
    "overall_pass_agree": 1,
}


def test_score_half_a_b_counts_and_routing_savings(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify Half A/B agreement counts and empirical scenario routing savings."""
    manifest_path, labels_path = _write_score_fixtures(tmp_path)
    output_path = tmp_path / "score.json"
    cli_args = [
        "score",
        "--manifest",
        str(manifest_path),
        "--labels",
        str(labels_path),
        "--output",
        str(output_path),
    ]
    assert video_benchmark.main(cli_args) == 0
    file_summary = json.loads(output_path.read_text(encoding="utf-8"))
    assert json.loads(capsys.readouterr().out) == file_summary
    assert file_summary["splits"]["A"] == EXPECTED_SPLIT_A
    assert file_summary["splits"]["B"] == EXPECTED_SPLIT_B
    routing = file_summary["routing_cost"]
    assert routing["full_ai_total_usd"] == 2.16
    assert routing["hybrid_total_usd"] == pytest.approx(0.90)
    assert routing["savings_usd"] == pytest.approx(1.26)
    assert routing["savings_pct"] == pytest.approx(58.33)
