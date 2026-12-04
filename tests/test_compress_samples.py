"""Offline unit tests for scripts/compress_samples.py."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts import compress_samples


def _as_dict(value: object) -> dict[str, object]:
    """Narrow a parsed JSON object to dict[str, object]."""
    assert isinstance(value, dict)
    return {str(k): v for k, v in value.items()}


def _as_list(value: object) -> list[object]:
    """Narrow a parsed JSON array to list[object]."""
    assert isinstance(value, list)
    return list(value)


def _create_source_clip(path: Path, size: int = 128) -> Path:
    """Create a non-empty synthetic source file at the given path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"0" * size)
    return path


def _write_manifest(
    manifest_path: Path, clips: dict[str, dict[str, object]], *, is_wrapped: bool = True
) -> Path:
    """Write a synthetic benchmark manifest JSON file."""
    payload: object = {"clips": clips} if is_wrapped else clips
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    return manifest_path


def test_pass_1_succeeds_under_max_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Pass 1 succeeds when compressed output is <= --max-bytes with 720x1280 CRF 28."""
    src_clip = _create_source_clip(tmp_path / "raw" / "clip_a.mp4")
    manifest = _write_manifest(
        tmp_path / "manifest.json",
        {
            "clip_a": {
                "clip_id": "clip_a",
                "clip_path": str(src_clip),
                "sample_slot": "slot_01",
                "duration_seconds": 5,
            }
        },
    )
    out_dir = tmp_path / "out"
    recorded_cmds: list[list[str]] = []

    def fake_run(
        cmd: list[str], *, check: bool = False, capture_output: bool = False
    ) -> subprocess.CompletedProcess[bytes]:
        assert check is True
        assert capture_output is True
        recorded_cmds.append(list(cmd))
        Path(cmd[-1]).write_bytes(b"a" * 450_000)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/ffmpeg")
    monkeypatch.setattr(subprocess, "run", fake_run)

    exit_code = compress_samples.main(
        ["--manifest", str(manifest), "--output-dir", str(out_dir), "--max-bytes", "999999"]
    )
    assert exit_code == 0
    assert len(recorded_cmds) == 1

    cmd = recorded_cmds[0]
    assert cmd[0] == "/usr/bin/ffmpeg"
    assert "scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280" in cmd
    assert cmd[cmd.index("-crf") + 1] == "28"

    summary = _as_dict(json.loads(capsys.readouterr().out))
    assert summary["compressed_count"] == 1
    assert summary["skipped_count"] == 0
    items = _as_list(summary["items"])
    assert len(items) == 1
    item = _as_dict(items[0])
    assert item["sample_slot"] == "slot_01"
    assert item["output_path"] == str(out_dir / "slot_01.mp4")
    assert item["bytes"] == 450_000
    assert item["preset"] == "720x1280_crf28"


def test_fallback_to_pass_2_when_pass_1_exceeds_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Script falls back to 540x960 CRF 30 when Pass 1 produces >= 1_000_000 bytes."""
    src_clip = _create_source_clip(tmp_path / "raw" / "clip_b.mp4")
    manifest = _write_manifest(
        tmp_path / "manifest.json",
        {
            "clip_b": {
                "clip_id": "clip_b",
                "clip_path": str(src_clip),
                "sample_slot": "slot_02",
                "duration_seconds": 6,
            }
        },
    )
    out_dir = tmp_path / "out"
    recorded_cmds: list[list[str]] = []
    pass_sizes = [1_050_000, 780_000]

    def fake_run(
        cmd: list[str], *, check: bool = False, capture_output: bool = False
    ) -> subprocess.CompletedProcess[bytes]:
        assert check is True
        assert capture_output is True
        idx = len(recorded_cmds)
        recorded_cmds.append(list(cmd))
        Path(cmd[-1]).write_bytes(b"b" * pass_sizes[idx])
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/ffmpeg")
    monkeypatch.setattr(subprocess, "run", fake_run)

    exit_code = compress_samples.main(["--manifest", str(manifest), "--output-dir", str(out_dir)])
    assert exit_code == 0
    assert len(recorded_cmds) == 2

    cmd_1, cmd_2 = recorded_cmds
    assert "scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280" in cmd_1
    assert cmd_1[cmd_1.index("-crf") + 1] == "28"
    assert "scale=540:960:force_original_aspect_ratio=increase,crop=540:960" in cmd_2
    assert cmd_2[cmd_2.index("-crf") + 1] == "30"

    summary = _as_dict(json.loads(capsys.readouterr().out))
    item = _as_dict(_as_list(summary["items"])[0])
    assert item["bytes"] == 780_000
    assert item["preset"] == "540x960_crf30"


def test_raises_when_all_three_passes_exceed_max_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Raises RuntimeError naming the clip and byte size if all 3 passes exceed --max-bytes."""
    src_clip = _create_source_clip(tmp_path / "raw" / "clip_heavy.mp4")
    manifest = _write_manifest(
        tmp_path / "manifest.json",
        {
            "clip_heavy": {
                "clip_id": "clip_heavy",
                "clip_path": str(src_clip),
                "sample_slot": "slot_heavy",
                "duration_seconds": 5,
            }
        },
    )
    out_dir = tmp_path / "out"
    recorded_cmds: list[list[str]] = []

    def fake_run(
        cmd: list[str], *, check: bool = False, capture_output: bool = False
    ) -> subprocess.CompletedProcess[bytes]:
        _ = (check, capture_output)
        recorded_cmds.append(list(cmd))
        Path(cmd[-1]).write_bytes(b"h" * 1_200_000)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(shutil, "which", lambda _name: None)
    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match="clip_heavy") as exc_info:
        compress_samples.main(
            ["--manifest", str(manifest), "--output-dir", str(out_dir), "--max-bytes", "999999"]
        )

    assert "1200000" in str(exc_info.value)
    assert len(recorded_cmds) == 3
    assert recorded_cmds[0][0] == "ffmpeg"
    assert recorded_cmds[2][recorded_cmds[2].index("-crf") + 1] == "34"


def test_dry_run_skips_subprocess_and_returns_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """--dry-run logs planned commands to stderr and returns 0 without running ffmpeg."""
    src_clip = _create_source_clip(tmp_path / "raw" / "clip_dry.mp4")
    manifest = _write_manifest(
        tmp_path / "manifest.json",
        {
            "clip_dry": {
                "clip_id": "clip_dry",
                "clip_path": str(src_clip),
                "sample_slot": "slot_dry",
                "duration_seconds": 4.5,
            }
        },
    )
    out_dir = tmp_path / "out"

    def fail_if_called(
        cmd: list[str], *, check: bool = False, capture_output: bool = False
    ) -> subprocess.CompletedProcess[bytes]:
        _ = (cmd, check, capture_output)
        raise AssertionError("subprocess.run must not be called in --dry-run mode")

    monkeypatch.setattr(shutil, "which", lambda _name: "/opt/bin/ffmpeg")
    monkeypatch.setattr(subprocess, "run", fail_if_called)

    exit_code = compress_samples.main(
        ["--manifest", str(manifest), "--output-dir", str(out_dir), "--dry-run"]
    )
    assert exit_code == 0

    captured = capsys.readouterr()
    assert "[dry-run]" in captured.err
    assert "/opt/bin/ffmpeg" in captured.err

    summary = _as_dict(json.loads(captured.out))
    assert summary["compressed_count"] == 0
    assert summary["skipped_count"] == 0
    items = _as_list(summary["items"])
    assert len(items) == 1
    assert _as_dict(items[0])["sample_slot"] == "slot_dry"


def test_missing_manifest_and_strict_all_under_14_return_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Missing manifest and --strict-all with fewer than 14 valid clips exit with code 1."""
    missing_manifest = tmp_path / "does_not_exist.json"
    exit_missing = compress_samples.main(["--manifest", str(missing_manifest)])
    assert exit_missing == 1
    assert "not found" in capsys.readouterr().err

    clips: dict[str, dict[str, object]] = {}
    for idx in range(3):
        clip_file = _create_source_clip(tmp_path / "raw" / f"c{idx}.mp4")
        clips[f"c{idx}"] = {
            "clip_id": f"c{idx}",
            "clip_path": str(clip_file),
            "sample_slot": f"slot_{idx}",
            "duration_seconds": 5,
        }
    clips["empty_slot"] = {
        "clip_id": "empty_slot",
        "clip_path": str(_create_source_clip(tmp_path / "raw" / "ignored.mp4")),
        "sample_slot": "",
        "duration_seconds": 5,
    }
    clips["missing_file"] = {
        "clip_id": "missing_file",
        "clip_path": str(tmp_path / "raw" / "absent.mp4"),
        "sample_slot": "slot_absent",
        "duration_seconds": 5,
    }
    manifest = _write_manifest(tmp_path / "flat_manifest.json", clips, is_wrapped=False)

    exit_strict = compress_samples.main(
        ["--manifest", str(manifest), "--output-dir", str(tmp_path / "out"), "--strict-all"]
    )
    assert exit_strict == 1
    strict_err = capsys.readouterr().err
    assert "14" in strict_err
    assert "3" in strict_err
