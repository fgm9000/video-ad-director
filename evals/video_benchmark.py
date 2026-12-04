"""Resumable CLI for 40-clip video benchmark generation, blind review, and scoring."""

import argparse
import asyncio
import base64
import hashlib
import html
import json
import shutil
import ssl
import sys
import tempfile
import time
from dataclasses import asdict
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, TypeAdapter

if str(REPO_ROOT := Path(__file__).resolve().parent.parent) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evals.video_benchmark_cases import BENCHMARK_SPECS, BenchmarkSpec, BenchmarkSplit
from video_ad_director import stock_client, video_client, video_judge
from video_ad_director.exceptions import JudgeClientError, StockMediaError, VideoClientError
from video_ad_director.job_token import SignedSceneJob
from video_ad_director.models import JudgeVerdict, SceneScript
from video_ad_director.settings import Settings

RunMode = Literal["dry-run", "live"]
ClientBundle = tuple[
    video_client.VideoClient, stock_client.StockVideoClient, video_judge.VideoJudgeClient | None
]
CRITERIA_KEYS: tuple[str, ...] = ("scene_match", "safe_zone_clear", "no_visual_defect")
BLIND_TEMPLATE = (
    "<!doctype html><html lang='en'><head><meta charset='utf-8'><title>Blind Review</title>"
    "<style>body{{font-family:sans-serif;max-width:1100px;margin:2rem auto;padding:0 1rem;"
    "background:#f8fafc;color:#0f172a}}.grid{{display:grid;grid-template-columns:repeat(auto-fill,"
    "minmax(300px,1fr));gap:1rem}}.card{{background:#fff;border:1px solid #cbd5e1;border-radius:"
    "8px;padding:1rem}}video{{width:100%;max-height:360px;background:#000}}.crit{{display:block;"
    "margin:.35rem 0}}button{{padding:.7rem 1.2rem;margin:1rem 0}}</style></head><body><h1>Blind "
    "Clip Review</h1><button id='dl' type='button'>Download human_labels.json</button><div "
    "class='grid'>{cards}</div><script>const K=['scene_match','safe_zone_clear',"
    "'no_visual_defect'];document.getElementById('dl').addEventListener('click',()=>{{const "
    "out={{}};for(const c of document.querySelectorAll('.card')){{const id=c.dataset.cid,r={{}};"
    "let ok=1;for(const k of K){{const el=c.querySelector(`input[name='${{id}}__${{k}}']:checked`);"
    "if(!el){{ok=0;break;}}r[k]=el.value==='true';}}if(ok)out[id]=r;}}const b=new Blob([JSON."
    "stringify(out,null,2)],{{type:'application/json'}});const a=document.createElement('a');a."
    "href=URL.createObjectURL(b);a.download='human_labels.json';a.click();}});</script></body></html>"
)


class ManifestEntry(BaseModel):
    """Persisted benchmark state for one generated or fetched video clip."""

    model_config = ConfigDict(extra="ignore")
    clip_id: str
    source: Literal["openrouter_video", "pexels_stock"]
    split: BenchmarkSplit
    industry: Literal["saas", "ecommerce", "healthcare", "education"]
    scene_number: Literal[1, 2, 3]
    duration_seconds: Literal[3, 7, 5]
    overlay_text: str
    video_prompt: str
    sample_slot: str | None = None
    status: Literal["completed", "failed"]
    clip_path: str
    remote_url: str | None = None
    attribution: str | None = None
    error: str | None = None
    judge_verdict: JudgeVerdict | None = None


MANIFEST_ADAPTER: TypeAdapter[dict[str, ManifestEntry]] = TypeAdapter(dict[str, ManifestEntry])
LABELS_ADAPTER: TypeAdapter[dict[str, dict[str, bool]]] = TypeAdapter(dict[str, dict[str, bool]])


def _has_saved_clip(clip_path: str) -> bool:
    """Return True when clip_path exists on disk with non-zero byte size."""
    return (p := Path(clip_path)).is_file() and p.stat().st_size > 0


def _missing_live_vars(s: Settings, specs: list[BenchmarkSpec], run_judge: bool) -> list[str]:
    """Return names of missing environment variables required for a live run."""
    need_or = run_judge or any(x.source == "openrouter_video" for x in specs)
    missing = ["OPENROUTER_API_KEY"] if need_or and not s.openrouter_api_key.strip() else []
    if any(x.source == "pexels_stock" for x in specs) and not s.pexels_api_key.strip():
        missing.append("PEXELS_API_KEY")
    return missing


class _LocalFileFrameExtractor:
    """Extracts 1 fps JPEG frames from a local MP4 clip using ffmpeg."""

    def __init__(self, *, timeout_seconds: float = 30.0) -> None:
        self._timeout_seconds = timeout_seconds

    async def extract_frames_b64(
        self, media_url: str, *, fps: int = 1, max_frames: int = 8
    ) -> list[str]:
        """Run ffmpeg on a local MP4 file and return base64-encoded JPEG frames."""
        clip_path = Path(media_url)
        if fps < 1 or max_frames < 1 or not clip_path.is_file():
            raise JudgeClientError("Local clip missing or invalid sampling parameters.")
        ffmpeg_bin = shutil.which("ffmpeg") or "ffmpeg"
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_pattern = Path(tmp_dir) / "frame_%03d.jpg"
            await self._run_ffmpeg(ffmpeg_bin, clip_path, fps, max_frames, out_pattern)
            frames = sorted(Path(tmp_dir).glob("frame_*.jpg"))[:max_frames]
            if not frames:
                raise JudgeClientError("ffmpeg produced zero sampled frames.")
            return [base64.b64encode(p.read_bytes()).decode("ascii") for p in frames]

    async def _run_ffmpeg(
        self, ffmpeg_bin: str, clip_path: Path, fps: int, max_frames: int, out_pattern: Path
    ) -> None:
        """Spawn ffmpeg subprocess and raise JudgeClientError on failure or timeout."""
        cmd = [ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-i", str(clip_path)]
        cmd.extend(["-vf", f"fps={fps}", "-frames:v", str(max_frames), str(out_pattern)])
        pipe = asyncio.subprocess.PIPE
        try:
            proc = await asyncio.create_subprocess_exec(*cmd, stdout=pipe, stderr=pipe)
        except OSError as exc:
            raise JudgeClientError(f"Failed to start ffmpeg: {exc}") from exc
        try:
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=self._timeout_seconds)
        except TimeoutError as exc:
            proc.kill()
            await proc.communicate()
            raise JudgeClientError("ffmpeg frame extraction timed out.") from exc
        if proc.returncode != 0:
            detail = stderr.decode("utf-8", errors="replace").strip()
            raise JudgeClientError(f"ffmpeg exited with code {proc.returncode}: {detail}")


def _build_clients(
    mode: RunMode,
    s: Settings,
    run_judge: bool,
    http_client: httpx.AsyncClient | None = None,
) -> ClientBundle:
    """Instantiate dry-run fakes or live API clients according to mode."""
    if mode == "dry-run":
        fj = video_judge.FakeJudgeClient() if run_judge else None
        return video_client.FakeVideoClient(), stock_client.FakeStockClient(), fj
    k, m, ext = s.openrouter_api_key, s.llm_judge_model, _LocalFileFrameExtractor()
    lj = (
        video_judge.MultimodalJudgeClient(k, model=m, frame_extractor=ext, http_client=http_client)
        if run_judge
        else None
    )
    vc = video_client.OpenRouterVideoClient(k, model=s.video_model, http_client=http_client)
    return vc, stock_client.PexelsStockClient(s.pexels_api_key), lj


async def _maybe_judge(
    spec: BenchmarkSpec, judge: video_judge.VideoJudgeClient | None, clip_file: Path, mode: RunMode
) -> JudgeVerdict | None:
    """Run multimodal judge when enabled against dry-run URL or local MP4 path."""
    if judge is None:
        return None
    fake = f"https://example.invalid/clips/{spec.clip_id}.mp4"
    target = fake if mode == "dry-run" else str(clip_file)
    scene = SceneScript.model_validate({**asdict(spec), "stock_search_query": spec.stock_query})
    try:
        return await judge.evaluate_clip(scene, target)
    except JudgeClientError:
        return None


def _make_entry(
    spec: BenchmarkSpec, clip_file: Path, status: Literal["completed", "failed"], **extra: object
) -> ManifestEntry:
    """Build a ManifestEntry from spec fields and runtime outcome attributes."""
    raw = {**asdict(spec), "status": status, "clip_path": str(clip_file), **extra}
    return ManifestEntry.model_validate(raw)


async def _poll_until_terminal(
    client: video_client.VideoClient, job: SignedSceneJob, timeout: float, interval: float
) -> tuple[str | None, str | None]:
    """Poll an OpenRouter video job until COMPLETED, FAILED, or timeout."""
    deadline = time.monotonic() + max(0.1, timeout)
    while True:
        st = await client.poll_scene(job)
        if st.status == "COMPLETED":
            return st.media_url, None
        if st.status == "FAILED":
            return None, st.error or "Video generation failed"
        if time.monotonic() >= deadline:
            return None, f"Timed out after {timeout:.1f}s"
        await asyncio.sleep(max(0.0, interval))


async def _process_ai_clip(
    spec: BenchmarkSpec, clip_file: Path, clients: ClientBundle, args: argparse.Namespace
) -> ManifestEntry:
    """Generate and download one AI hook clip or record failure details."""
    vc, _, judge_client = clients
    try:
        q = await vc.submit_scene(1, spec.video_prompt)
        job = SignedSceneJob(1, q.status_url, q.response_url)
        url, err = await _poll_until_terminal(vc, job, args.poll_timeout, args.poll_interval)
        if err is not None:
            return _make_entry(spec, clip_file, "failed", error=err)
        media_bytes, _ = await vc.fetch_scene_media(job)
    except VideoClientError as exc:
        return _make_entry(spec, clip_file, "failed", error=str(exc))
    raw = f"FAKE_MP4_{spec.clip_id}".encode() if args.mode == "dry-run" else media_bytes
    clip_file.write_bytes(raw)
    verdict = await _maybe_judge(spec, judge_client, clip_file, args.mode)
    return _make_entry(spec, clip_file, "completed", remote_url=url, judge_verdict=verdict)


async def _process_stock_clip(
    spec: BenchmarkSpec, clip_file: Path, clients: ClientBundle, mode: RunMode
) -> ManifestEntry:
    """Search and download one Pexels portrait stock clip or record failure."""
    _, stock_client, judge_client = clients
    try:
        q, fb = spec.stock_query or "", spec.stock_fallback_query
        cand = (await stock_client.search_portrait(q, fb, limit=3))[0]
        if mode == "dry-run":
            raw = f"FAKE_MP4_{spec.clip_id}".encode()
        else:
            async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as hc:
                resp = await hc.get(cand.media_url)
                resp.raise_for_status()
                raw = resp.content
    except (StockMediaError, httpx.HTTPError) as exc:
        return _make_entry(spec, clip_file, "failed", error=str(exc))
    clip_file.write_bytes(raw)
    verdict = await _maybe_judge(spec, judge_client, clip_file, mode)
    kw: dict[str, object] = {"remote_url": cand.media_url, "attribution": cand.attribution}
    return _make_entry(spec, clip_file, "completed", **kw, judge_verdict=verdict)


def _write_blind_review_html(output_path: Path, manifest: dict[str, ManifestEntry]) -> None:
    """Write self-contained blind_review.html ordered deterministically by SHA-256."""
    vals = manifest.values()
    ready = [e for e in vals if e.status == "completed" and _has_saved_clip(e.clip_path)]
    ordered = sorted(ready, key=lambda e: hashlib.sha256(e.clip_id.encode("utf-8")).hexdigest())
    cards = "\n".join(
        f'<article class="card" data-cid="{(cid := html.escape(e.clip_id))}">'
        f"<h3>Clip #{idx:02d} &middot; {html.escape(e.industry)}</h3>"
        f'<video controls loop muted playsinline src="clips/{cid}.mp4"></video>'
        f"<p><strong>Overlay:</strong> {html.escape(e.overlay_text)}</p>"
        f"<p><strong>Prompt:</strong> {html.escape(e.video_prompt)}</p><div>"
        + "".join(
            f'<label class="crit">{k}: <input type="radio" name="{cid}__{k}" value="true">Yes '
            f'<input type="radio" name="{cid}__{k}" value="false">No</label>'
            for k in CRITERIA_KEYS
        )
        + "</div></article>"
        for idx, e in enumerate(ordered, start=1)
    )
    output_path.write_text(BLIND_TEMPLATE.format(cards=cards), encoding="utf-8")


async def _run_spec(
    spec: BenchmarkSpec,
    manifest: dict[str, ManifestEntry],
    clients: ClientBundle,
    args: argparse.Namespace,
    sem: asyncio.Semaphore,
    lock: asyncio.Lock,
) -> None:
    """Process one benchmark spec or backfill its judge verdict under semaphore/lock."""
    if (ex := manifest.get(spec.clip_id)) is not None and _has_saved_clip(ex.clip_path):
        if not (args.run_judge and ex.judge_verdict is None):
            return
        async with sem:
            verdict = await _maybe_judge(spec, clients[2], Path(ex.clip_path), args.mode)
        entry = ex.model_copy(update={"judge_verdict": verdict})
    else:
        clip_file = args.output_dir / "clips" / f"{spec.clip_id}.mp4"
        async with sem:
            entry = (
                await _process_ai_clip(spec, clip_file, clients, args)
                if spec.source == "openrouter_video"
                else await _process_stock_clip(spec, clip_file, clients, args.mode)
            )
    async with lock:
        manifest[spec.clip_id] = entry
        data = {k: v.model_dump(mode="json") for k, v in manifest.items()}
        rendered = json.dumps(data, indent=2, ensure_ascii=False)
        (args.output_dir / "manifest.json").write_text(rendered, encoding="utf-8")


async def run_generate(args: argparse.Namespace) -> int:
    """Run resumable clip generation, stock fetch, optional judge, and HTML export."""
    ai = [s for s in BENCHMARK_SPECS if s.source == "openrouter_video"][: max(0, args.limit_ai)]
    stock = [s for s in BENCHMARK_SPECS if s.source == "pexels_stock"][: max(0, args.limit_stock)]
    selected, settings = [*ai, *stock], Settings()
    if args.mode == "live" and (missing := _missing_live_vars(settings, selected, args.run_judge)):
        print(f"Missing required variable(s): {', '.join(missing)}", file=sys.stderr)
        return 1
    (args.output_dir / "clips").mkdir(parents=True, exist_ok=True)
    m_path = args.output_dir / "manifest.json"
    manifest = MANIFEST_ADAPTER.validate_json(m_path.read_text("utf-8")) if m_path.is_file() else {}
    sem, lock = asyncio.Semaphore(max(1, args.concurrency)), asyncio.Lock()
    if args.mode == "live":
        async with httpx.AsyncClient(verify=ssl.create_default_context(), timeout=60.0) as hc:
            clients = _build_clients(args.mode, settings, args.run_judge, http_client=hc)
            await asyncio.gather(
                *(_run_spec(s, manifest, clients, args, sem, lock) for s in selected)
            )
    else:
        clients = _build_clients(args.mode, settings, args.run_judge)
        await asyncio.gather(*(_run_spec(s, manifest, clients, args, sem, lock) for s in selected))
    _write_blind_review_html(args.output_dir / "blind_review.html", manifest)
    return 0


def _score_split(
    split_name: BenchmarkSplit,
    manifest: dict[str, ManifestEntry],
    labels: dict[str, dict[str, bool]],
) -> dict[str, int]:
    """Compute raw human-vs-judge agreement counts for one benchmark split."""
    base_keys = ("labeled_count", "judge_evaluated_count", "human_pass_count", "overall_pass_agree")
    out = dict.fromkeys((*base_keys, *(f"{c}_agree" for c in CRITERIA_KEYS)), 0)
    for cid, label in labels.items():
        if (entry := manifest.get(cid)) is None or entry.split != split_name:
            continue
        human_ok = label["scene_match"] and label["safe_zone_clear"] and label["no_visual_defect"]
        out["labeled_count"] += 1
        out["human_pass_count"] += int(human_ok)
        if (v := entry.judge_verdict) is None:
            continue
        out["judge_evaluated_count"] += 1
        vals = (v.scene_match, v.safe_zone_clear, v.no_visual_defect)
        for k, val in zip(CRITERIA_KEYS, vals, strict=True):
            out[f"{k}_agree"] += int(label[k] == val)
        out["overall_pass_agree"] += int(human_ok == v.is_passed)
    return out


def _compute_routing_cost(manifest: dict[str, ManifestEntry]) -> dict[str, float]:
    """Compute hybrid vs full-AI routing cost across scenario_1..scenario_4 Scenes 2 & 3."""
    by_slot = {entry.sample_slot: entry for entry in manifest.values() if entry.sample_slot}
    costs = video_client.VIDEO_SCENE_COST_USD
    full_ai, hybrid = round(4 * sum(costs.values()), 2), 4 * costs[1]
    for idx in (1, 2, 3, 4):
        for scene_num in (2, 3):
            entry = by_slot.get(f"scenario_{idx}_s{scene_num}")
            if not (entry and entry.judge_verdict and entry.judge_verdict.is_passed):
                hybrid += costs[scene_num]
    hyb, est_j = round(hybrid, 4), round(8 * video_judge.ESTIMATED_JUDGE_COST_PER_CLIP_USD, 4)
    sav = round(full_ai - hyb, 4)
    pct = round((sav / full_ai) * 100.0, 2) if full_ai > 0 else 0.0
    keys = ("full_ai_total_usd", "hybrid_total_usd", "savings_usd", "savings_pct")
    out = dict(zip(keys, (full_ai, hyb, sav, pct), strict=True))
    return {**out, "estimated_judge_cost_usd": est_j}


def run_score(args: argparse.Namespace) -> int:
    """Compute Half A/B raw counts and empirical hybrid routing savings from JSON files."""
    m_path: Path = args.manifest
    manifest = MANIFEST_ADAPTER.validate_json(m_path.read_text("utf-8")) if m_path.is_file() else {}
    labels = LABELS_ADAPTER.validate_json(args.labels.read_text(encoding="utf-8"))
    splits = {"A": _score_split("A", manifest, labels), "B": _score_split("B", manifest, labels)}
    payload = {"splits": splits, "routing_cost": _compute_routing_cost(manifest)}
    rendered = json.dumps(payload, indent=2)
    print(rendered)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Parse CLI arguments and dispatch generate or score."""
    parser = argparse.ArgumentParser(description="Video benchmark generator and scorer.")
    sub = parser.add_subparsers(dest="command", required=True)
    gen = sub.add_parser("generate", help="Generate/fetch clips and blind review HTML.")
    gen.add_argument("--mode", choices=("dry-run", "live"), default="dry-run")
    gen.add_argument("--output-dir", type=Path, default=Path("benchmark_raw"))
    gen.add_argument("--limit-ai", type=int, default=20)
    gen.add_argument("--limit-stock", type=int, default=20)
    gen.add_argument("--run-judge", action="store_true")
    gen.add_argument("--concurrency", type=int, default=4)
    gen.add_argument("--poll-timeout", type=float, default=180.0)
    gen.add_argument("--poll-interval", type=float, default=5.0)
    sc = sub.add_parser("score", help="Score human labels against judge verdicts.")
    sc.add_argument("--manifest", type=Path, default=Path("benchmark_raw/manifest.json"))
    sc.add_argument("--labels", type=Path, default=Path("benchmark_raw/human_labels.json"))
    sc.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    return asyncio.run(run_generate(args)) if args.command == "generate" else run_score(args)


if __name__ == "__main__":
    raise SystemExit(main())
