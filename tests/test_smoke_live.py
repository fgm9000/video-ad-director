"""Offline unit and CLI tests for scripts/smoke_live.py."""

import json
from pathlib import Path
from typing import Literal

import pytest

from scripts import smoke_live
from video_ad_director.job_token import SignedSceneJob
from video_ad_director.llm import FakeModelClient, OpenRouterClient
from video_ad_director.models import SceneJobStatus
from video_ad_director.settings import Settings
from video_ad_director.stock_client import FakeStockClient, PexelsStockClient
from video_ad_director.video_client import (
    DEFAULT_VIDEO_MODEL,
    VIDEO_SCENE_COST_USD,
    OpenRouterVideoClient,
    QueuedVideoJob,
)
from video_ad_director.video_judge import FakeJudgeClient, MultimodalJudgeClient


class _SequenceVideoClient:
    """Local fake VideoClient returning a sequence of polling statuses."""

    def __init__(self, statuses: list[SceneJobStatus]) -> None:
        self._statuses = list(statuses)
        self.poll_calls = 0

    async def submit_scene(self, scene_number: Literal[1, 2, 3], prompt: str) -> QueuedVideoJob:
        _ = prompt
        base = f"https://openrouter.ai/api/v1/videos/seq-{scene_number}"
        return QueuedVideoJob(scene_number, f"seq-{scene_number}", base, f"{base}/content?index=0")

    async def poll_scene(self, job: SignedSceneJob) -> SceneJobStatus:
        _ = job
        idx = min(self.poll_calls, len(self._statuses) - 1)
        self.poll_calls += 1
        return self._statuses[idx]

    async def fetch_scene_media(self, job: SignedSceneJob) -> tuple[bytes, str]:
        return f"FAKE_SEQ_MP4_{job.scene_number}".encode("ascii"), "video/mp4"


def _as_dict(value: object) -> dict[str, object]:
    """Narrow a parsed JSON object value to dict[str, object]."""
    assert isinstance(value, dict)
    return {str(k): v for k, v in value.items()}


def test_dry_run_stdout_report(capsys: pytest.CaptureFixture[str]) -> None:
    """Dry-run mode returns 0 and prints a valid 4-stage JSON report."""
    exit_code = smoke_live.main(["--mode", "dry-run"])
    assert exit_code == 0

    captured = capsys.readouterr()
    assert captured.err == ""
    report = _as_dict(json.loads(captured.out))
    assert report["mode"] == "dry-run"

    stages = _as_dict(report["stages"])
    assert set(stages.keys()) == {
        "text_angle",
        "pexels_search",
        "video_judge",
        "video_generation",
    }

    text_angle = _as_dict(stages["text_angle"])
    assert text_angle["angle"] == "dor"
    assert isinstance(text_angle["overlay_text_scene_1"], str)
    assert text_angle["overlay_text_scene_1"] != ""

    pexels_search = _as_dict(stages["pexels_search"])
    assert pexels_search["candidates_count"] == 3
    assert isinstance(pexels_search["top_clip_id"], str)

    video_judge = _as_dict(stages["video_judge"])
    assert video_judge["passed"] is True
    assert video_judge["tie_break_score"] == 3

    video_generation = _as_dict(stages["video_generation"])
    assert video_generation["status"] == "COMPLETED"
    assert video_generation["polls"] == 1
    assert video_generation["estimated_cost_usd"] == VIDEO_SCENE_COST_USD[1]
    assert video_generation["model"] == DEFAULT_VIDEO_MODEL
    assert video_generation["media_bytes"] == len(b"FAKE_MP4_SCENE_1")
    assert video_generation["content_type"] == "video/mp4"
    assert video_generation["error"] is None


def test_dry_run_writes_output_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Dry-run mode with --output writes UTF-8 JSON report creating parent dirs."""
    out_file = tmp_path / "nested" / "smoke_report.json"
    exit_code = smoke_live.main(["--mode", "dry-run", "--output", str(out_file)])
    assert exit_code == 0
    assert out_file.exists()

    stdout_data = _as_dict(json.loads(capsys.readouterr().out))
    file_data = _as_dict(json.loads(out_file.read_text(encoding="utf-8")))
    assert file_data == stdout_data


def test_default_plan_fallback_when_fixture_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """_default_plan falls back cleanly to inline FlowLedger when fixture is absent."""
    missing_fixture = tmp_path / "missing_saas_en.json"
    monkeypatch.setattr(smoke_live, "FIXTURE_PATH", missing_fixture)

    plan = smoke_live._default_plan()
    assert plan.business_name == "FlowLedger"
    assert plan.lang == "en"
    assert plan.cta_override == "Get Free Audit"


async def test_run_smoke_multi_poll_transitions_to_completed() -> None:
    """Polling loop retries non-terminal statuses and stops once COMPLETED."""
    video_client = _SequenceVideoClient(
        [
            SceneJobStatus(scene_number=1, status="IN_QUEUE"),
            SceneJobStatus(scene_number=1, status="IN_PROGRESS"),
            SceneJobStatus(
                scene_number=1,
                status="COMPLETED",
                media_url="https://cdn.example.com/scene-1-done.mp4",
            ),
        ]
    )
    clients = smoke_live.SmokeClients(
        model_client=FakeModelClient(),
        stock_client=FakeStockClient(),
        judge_client=FakeJudgeClient(),
        video_client=video_client,
    )
    settings = Settings(openrouter_api_key="", pexels_api_key="")
    report = await smoke_live.run_smoke(
        mode="dry-run",
        settings=settings,
        clients=clients,
        poll_timeout=2.0,
        poll_interval=0.001,
    )
    video_gen = _as_dict(_as_dict(report["stages"])["video_generation"])
    assert video_gen["polls"] == 3
    assert video_gen["status"] == "COMPLETED"
    assert video_gen["media_url"] == "https://cdn.example.com/scene-1-done.mp4"
    assert video_gen["media_bytes"] == len(b"FAKE_SEQ_MP4_1")
    assert video_gen["content_type"] == "video/mp4"
    assert video_gen["estimated_cost_usd"] == VIDEO_SCENE_COST_USD[1]
    assert video_gen["model"] == DEFAULT_VIDEO_MODEL


async def test_run_smoke_poll_timeout_returns_last_non_terminal_status() -> None:
    """Polling loop exits cleanly once poll_timeout expires on IN_PROGRESS jobs."""
    video_client = _SequenceVideoClient([SceneJobStatus(scene_number=1, status="IN_PROGRESS")])
    clients = smoke_live.SmokeClients(
        model_client=FakeModelClient(),
        stock_client=FakeStockClient(),
        judge_client=FakeJudgeClient(),
        video_client=video_client,
    )
    settings = Settings(openrouter_api_key="", pexels_api_key="")
    report = await smoke_live.run_smoke(
        mode="dry-run",
        settings=settings,
        clients=clients,
        poll_timeout=0.02,
        poll_interval=0.005,
    )
    video_gen = _as_dict(_as_dict(report["stages"])["video_generation"])
    assert video_gen["status"] == "IN_PROGRESS"
    assert int(str(video_gen["polls"])) >= 2
    assert video_gen["media_bytes"] == 0
    assert video_gen["content_type"] is None


def test_live_mode_fails_fast_when_keys_missing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Live mode with empty keys exits 1 and prints missing env var names to stderr."""
    monkeypatch.setattr(
        smoke_live,
        "Settings",
        lambda: Settings(openrouter_api_key="", pexels_api_key=""),
    )
    exit_code = smoke_live.main(["--mode", "live"])
    assert exit_code == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "OPENROUTER_API_KEY" in captured.err
    assert "PEXELS_API_KEY" in captured.err
    assert "FAL_KEY" not in captured.err


def test_build_clients_live_instantiates_http_clients_without_network() -> None:
    """_build_clients constructs live client instances from non-empty Settings."""
    settings = Settings(
        openrouter_api_key="or-synthetic-key",
        pexels_api_key="px-synthetic-key",
    )
    assert smoke_live._find_missing_live_keys(settings) == []
    clients = smoke_live._build_clients("live", settings)
    assert isinstance(clients.model_client, OpenRouterClient)
    assert isinstance(clients.stock_client, PexelsStockClient)
    assert isinstance(clients.judge_client, MultimodalJudgeClient)
    assert isinstance(clients.video_client, OpenRouterVideoClient)
