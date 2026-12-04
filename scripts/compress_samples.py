"""Compress benchmark sample clips into web-ready vertical MP4 files under 1 MB."""

import argparse
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MANIFEST_PATH = Path("benchmark_raw/manifest.json")
DEFAULT_OUTPUT_DIR = Path("web/assets/samples")
DEFAULT_MAX_BYTES = 999_999
DEFAULT_DURATION_SECONDS = 5
STRICT_MIN_CLIPS = 14
ENCODING_PRESETS: tuple[tuple[int, int, int], ...] = (
    (720, 1280, 28),
    (540, 960, 30),
    (540, 960, 34),
)


@dataclass(frozen=True)
class ClipEntry:
    """Validated manifest clip entry eligible for compression."""

    clip_id: str
    clip_path: Path
    sample_slot: str
    duration_seconds: int | float


@dataclass(frozen=True)
class CliOptions:
    """Parsed CLI options for sample compression."""

    manifest: Path
    output_dir: Path
    max_bytes: int
    is_dry_run: bool
    is_strict_all: bool


def _parse_args(argv: list[str] | None = None) -> CliOptions:
    """Parse CLI arguments into a typed CliOptions instance."""
    argp = argparse.ArgumentParser(
        description="Compress raw benchmark sample clips to < 1 MB vertical MP4 assets."
    )
    argp.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    argp.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    argp.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    argp.add_argument("--dry-run", action="store_true")
    argp.add_argument("--strict-all", action="store_true")
    ns = argp.parse_args(argv)
    manifest = ns.manifest if isinstance(ns.manifest, Path) else DEFAULT_MANIFEST_PATH
    output_dir = ns.output_dir if isinstance(ns.output_dir, Path) else DEFAULT_OUTPUT_DIR
    return CliOptions(
        manifest=manifest,
        output_dir=output_dir,
        max_bytes=int(ns.max_bytes),
        is_dry_run=bool(ns.dry_run),
        is_strict_all=bool(ns.strict_all),
    )


def _read_manifest(manifest_path: Path) -> dict[str, object] | None:
    """Load manifest JSON and return the raw clips mapping, or None on error."""
    if not manifest_path.is_file():
        print(f"Error: manifest file not found: {manifest_path}", file=sys.stderr)
        return None
    try:
        raw: object = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"Error: invalid JSON in manifest {manifest_path}: {exc}", file=sys.stderr)
        return None
    if not isinstance(raw, dict):
        print(f"Error: manifest must be a JSON object: {manifest_path}", file=sys.stderr)
        return None
    clips_candidate = raw.get("clips")
    source_map = clips_candidate if isinstance(clips_candidate, dict) else raw
    return {str(key): value for key, value in source_map.items()}


def _parse_clip_entry(key: str, raw_entry: object) -> ClipEntry | None:
    """Validate one manifest clip entry and verify its source file exists with size > 0."""
    if not isinstance(raw_entry, dict):
        return None
    sample_slot = raw_entry.get("sample_slot")
    if not isinstance(sample_slot, str) or not sample_slot.strip():
        return None
    raw_path = raw_entry.get("clip_path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        return None
    clip_path = Path(raw_path)
    if not clip_path.is_file() or clip_path.stat().st_size <= 0:
        return None
    raw_clip_id = raw_entry.get("clip_id")
    clip_id = raw_clip_id.strip() if isinstance(raw_clip_id, str) and raw_clip_id.strip() else key
    raw_duration = raw_entry.get("duration_seconds", DEFAULT_DURATION_SECONDS)
    is_valid_duration = isinstance(raw_duration, int | float) and not isinstance(raw_duration, bool)
    duration: int | float = raw_duration if is_valid_duration else DEFAULT_DURATION_SECONDS
    return ClipEntry(
        clip_id=clip_id,
        clip_path=clip_path,
        sample_slot=sample_slot.strip(),
        duration_seconds=duration,
    )


def _collect_clips(raw_clips: dict[str, object]) -> tuple[list[ClipEntry], int]:
    """Collect valid on-disk sample clips and count skipped manifest entries."""
    entries: list[ClipEntry] = []
    skipped_count = 0
    for key, raw_entry in raw_clips.items():
        entry = _parse_clip_entry(key, raw_entry)
        if entry is None:
            skipped_count += 1
            continue
        entries.append(entry)
    return entries, skipped_count


def _build_ffmpeg_cmd(
    ffmpeg_bin: str,
    src_path: Path,
    dst_path: Path,
    duration: int | float,
    width: int,
    height: int,
    crf: int,
) -> list[str]:
    """Build the ffmpeg command for a vertical 9:16 H.264 pass."""
    vf_filter = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
    head = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src_path)]
    tail = ["-t", str(duration), "-an", "-vf", vf_filter, "-c:v", "libx264", "-pix_fmt", "yuv420p"]
    return [*head, *tail, "-crf", str(crf), "-movflags", "+faststart", str(dst_path)]


def _format_item(
    sample_slot: str, dst_path: Path, byte_size: int, width: int, height: int, crf: int
) -> dict[str, object]:
    """Format a compressed or dry-run item summary dictionary."""
    return {
        "sample_slot": sample_slot,
        "output_path": str(dst_path),
        "bytes": byte_size,
        "preset": f"{width}x{height}_crf{crf}",
    }


def _compress_clip(clip: ClipEntry, ffmpeg_bin: str, options: CliOptions) -> dict[str, object]:
    """Compress one clip through escalating presets until size <= max_bytes."""
    dst_path = options.output_dir / f"{clip.sample_slot}.mp4"
    if options.is_dry_run:
        width, height, crf = ENCODING_PRESETS[0]
        cmd = _build_ffmpeg_cmd(
            ffmpeg_bin, clip.clip_path, dst_path, clip.duration_seconds, width, height, crf
        )
        print(f"[dry-run] {' '.join(cmd)}", file=sys.stderr)
        return _format_item(clip.sample_slot, dst_path, 0, width, height, crf)

    actual_bytes = 0
    for width, height, crf in ENCODING_PRESETS:
        cmd = _build_ffmpeg_cmd(
            ffmpeg_bin, clip.clip_path, dst_path, clip.duration_seconds, width, height, crf
        )
        subprocess.run(cmd, check=True, capture_output=True)
        actual_bytes = dst_path.stat().st_size
        if actual_bytes <= options.max_bytes:
            return _format_item(clip.sample_slot, dst_path, actual_bytes, width, height, crf)
    raise RuntimeError(
        f"Clip '{clip.clip_id}' ({clip.sample_slot}) exceeded max_bytes "
        f"({actual_bytes} > {options.max_bytes}) after all {len(ENCODING_PRESETS)} passes."
    )


def compress_samples(options: CliOptions) -> int:
    """Run sample clip discovery, strict count validation, and compression."""
    raw_clips = _read_manifest(options.manifest)
    if raw_clips is None:
        return 1
    clips, skipped_count = _collect_clips(raw_clips)
    if options.is_strict_all and len(clips) < STRICT_MIN_CLIPS:
        print(
            f"Error: --strict-all requires at least {STRICT_MIN_CLIPS} sample clips "
            f"on disk, found {len(clips)}.",
            file=sys.stderr,
        )
        return 1

    ffmpeg_bin = shutil.which("ffmpeg") or "ffmpeg"
    options.output_dir.mkdir(parents=True, exist_ok=True)
    items = [_compress_clip(clip, ffmpeg_bin, options) for clip in clips]
    summary: dict[str, object] = {
        "compressed_count": 0 if options.is_dry_run else len(items),
        "skipped_count": skipped_count,
        "items": items,
    }
    print(json.dumps(summary, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for compressing sample clips."""
    return compress_samples(_parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
