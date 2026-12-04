# Video Ad Director

> 🌐 **Language / Idioma:** **🇺🇸 English** | [🇧🇷 Leia em Português](README.pt-BR.md)

[![Live Playground](https://img.shields.io/badge/Playground-GitHub%20Pages-blue)](https://fgm9000.github.io/video-ad-director/)
[![License: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/License-PolyForm%20Noncommercial%201.0.0-lightgrey)](LICENSE)

Strategic 15-second vertical (`9:16`) video ad director that turns structured marketing plans into compliant, safe-zone-aware ad variations with quality-driven Pexels-to-AI media routing (`google/veo-3.1-lite` via OpenRouter) and calibrated multimodal judging.

**Live Playground:** [https://fgm9000.github.io/video-ad-director/](https://fgm9000.github.io/video-ad-director/) · **Specs:** [PRD (EN)](docs/prd.md) · [PRD (PT-BR)](docs/prd.pt-BR.md)

---

## Purpose & Problem Solved

Short-form vertical video ads fail when generative models ignore marketing structure, clip faces/products behind UI overlays, leak regulated claims, or burn full-AI video budgets on generic B-roll.

Video Ad Director solves this by compiling a structured `StrategicPlanInput` JSON payload—containing the business, offer, target audience, 4 copywriting angles (`dor`, `desejo`, `logica`, `prova_social`), objections, brand color, regulatory `forbidden_claims`, and untrusted `user_instructions`—into **4 ready-to-render 15-second `9:16` vertical ad variations** (`3s Hook + 7s Body + 5s Offer/CTA`):

- **Safe-Zone Composition:** Reserves the top `25%` for the hook overlay, the bottom `35%` for the offer/CTA overlay, and the central `40%` for the subject.
- **Interactive Hook Test (A/B/C):** Compares three hook openings side by side in the static `9:16` player with real-time overlay geometry.
- **Quality-Driven Pexels-to-AI Routing:** Uses AI generation where visual specificity matters most (the `3s` Hook) and routes `7s` / `5s` body and offer scenes through zero-cost Pexels Portrait stock gated by a `1 fps` multimodal judge, escalating to AI only when stock fails quality gates.

---

## Architecture

```mermaid
flowchart LR
    Req["POST /v1/render-plan"] --> Gen["Deterministic + LLM Plan (gemini-3.5-flash-lite, 1 retry + fallback, 4 angles)"]
    Gen --> San["Hybrid Compliance Sanitizer (prompt-injection containment, whole-word forbidden_claims, PII redaction)"]
    San --> S1["Scene 1 (3s Hook: veo-3.1-lite 720p, 9:16, generate_audio=false via /api/v1/videos)"]
    San --> S23["Scenes 2 and 3 (7s Body, 5s Offer: Pexels Portrait Stock $0.00)"]
    S23 --> Judge["MultimodalJudgeClient (1 fps via gemini-3.5-flash-lite)"]
    Judge -->|"Pass 3/3 gates (scene_match, safe_zone_clear, no_visual_defect)"| Tok["Stateless HMAC-SHA256 Tokens (job polling and media proxy)"]
    Judge -->|"Fail any gate (escalate Scene 2/3)"| AIEsc["AI Video Escalation (veo-3.1-lite 720p, 9:16)"]
    S1 --> Tok
    AIEsc --> Tok
```

---

## Engineering Quality & Guardrails

### Automated Quality Ratchet

Verified via `uv run python scripts/quality_check.py`:

| Metric | Verified Result | Scope |
| :--- | :--- | :--- |
| Unit & integration tests | **285 passed**, **0 skipped** | Full `tests/` suite |
| Statement coverage | **100.0%** | `1,547` statements across `18` modules in `src/video_ad_director/` |
| Linting (Ruff) | **0 issues** | Repository-wide |
| Static typing (`mypy --strict`) | **0 errors** | Across `40` files |
| Suppression comments | **0** | No `# noqa`, `# type: ignore`, or `# pragma: no cover` |

### Live Text & Compliance Evals

Verified via Promptfoo (`evals/promptfooconfig.yaml` against `google/gemini-3.5-flash-lite`):

- **8/8 passing (`100%`)** across:
  - SaaS (EN)
  - E-commerce (PT-BR)
  - Healthcare (PT-BR) compliance enforcement without false positives on legitimate Portuguese `"procura"`
  - Education (EN) prompt-injection defense on untrusted `user_instructions`

---

## Empirical Generative-Video Defect Fixes

Live smoke runs against `google/veo-3.1-lite` uncovered two real rendering failure modes that were fixed in prompt construction, sanitization, and multimodal judging:

1. **Floating `9` / `16` text artifacts (`smoke_veo_720p_v1` -> fixed in `dc5ca9e`):**
   Including layout numbers such as `"9:16"`, `"25%"`, and `"35%"` inside `video_prompt` caused Veo 3.1 Lite to render literal floating `9` and `16` digits in the sky. Fixed by moving framing constraints into a purely visual `SAFE_ZONE_DECLARATION` (`src/video_ad_director/prompt.py`) and stripping numeric layout tokens via `sanitize_video_prompt()` (`src/video_ad_director/video_client.py`).
2. **Laptop-lid screen bleeding (`smoke_veo_720p_v2` -> fixed in `39be651`):**
   Describing browser tabs and financial UI in a front-facing shot caused interface elements to bleed onto the back of the aluminum laptop lid. Fixed via explicit camera-geometry rules in `src/video_ad_director/prompt.py` and defect detection in `src/video_ad_director/video_judge.py`.

---

## Blind Human vs. Multimodal Judge Benchmark

Full calibration data is published in [`evals/benchmark_report.json`](evals/benchmark_report.json).

- **Dataset (`n = 36` clips):** 36 completed and judged clips (`16` Veo 3.1 Lite AI hooks + `20` Pexels Portrait stock clips). Runs `ai_17..ai_20` stopped at OpenRouter's `$5.00` monthly key cap with `$1.45` remaining.
- **Blind Review Protocol (`evals/video_benchmark.py`):** Clips were deterministically shuffled by SHA-256 (`Clip #01..#36`), hiding source, split, scene number, and judge verdict from the human reviewer.

### Calibration Results

| Split | Clips (`n`) | Overall Agreement | `scene_match` | `safe_zone_clear` | `no_visual_defect` | Human Pass Rate |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Half A** | `20` | `13/20 (65.0%)` | `14/20 (70.0%)` | `14/20 (70.0%)` | `19/20 (95.0%)` | `4/20` |
| **Half B (held-out)** | `16` | `11/16 (68.8%)` | `12/16 (75.0%)` | `12/16 (75.0%)` | `14/16 (87.5%)` | `5/16` |
| **Combined** | `36` | **`24/36 (66.7%)`** | **`26/36 (72.2%)`** | **`26/36 (72.2%)`** | **`33/36 (91.7%)`** | **`9/36`** |

### Directional Error Analysis

- **Zero false negatives (`0/12`):** `9/9` recall on human-approved clips—the judge never rejected a clip that the human reviewer approved.
- **Lenient judge passes (`12/12` disagreements):** Every disagreement was `Human=Fail, Judge=Pass`, driven primarily by stricter human standards on `scene_match` (`7/12`) and top `safe_zone_clear` headroom (`4/12`), pointing directly to tighter prompt calibration for the next iteration.

---

## Empirical Hybrid Routing Cost

Measured across **4 benchmark campaigns**:

| Routing Strategy | Total Cost (4 Ads) | Cost per Ad | Delta |
| :--- | :---: | :---: | :--- |
| Full-AI Baseline (`3s + 7s + 5s`) | `$2.16` | `$0.54/ad` | Baseline |
| **Empirical Hybrid Routing** | **`$1.50`** | — | **`$0.66` saved (`30.56%`)**; estimated judge cost `$0.016` across 8 stock clips |

> **Transparent Billing Note:** OpenRouter bills `google/veo-3.1-lite` at a `4s` minimum duration (`~$0.16–$0.20` observed spend per generated clip in `/api/v1/key`), while internal per-scene budget tracking maps `3s` (`$0.12`), `7s` (`$0.24`), and `5s` (`$0.18`).

---

## Security & DevSecOps

- **Stateless Job Tokens (`src/video_ad_director/job_token.py`):** Polling (`GET /v1/jobs/{job_token}`) and media proxy endpoints (`GET /v1/jobs/{job_token}/media`) use HMAC-SHA256 signed tokens with no server-side session state.
- **SSRF Protection:** Strict HTTPS allowlist restricting media fetches to verified Pexels and OpenRouter origins.
- **Abuse & Cost Controls (`src/video_ad_director/limits.py`):** Per-IP rate limiting, daily OpenRouter spend cap, and a bounded background job tracker.
- **Hardened Container (`Dockerfile`):** Multi-stage build running as a non-root user (`appuser`, UID `10001`) with `ffmpeg` installed for `1 fps` frame sampling.
- **CI/CD & Security Workflows (`.github/workflows/`):**
  - `ci.yml` — Ruff, `mypy --strict`, pytest with coverage, and quality ratchet checks
  - `codeql.yml` — Automated CodeQL SAST scanning
  - `eval-live.yml` — On-demand live Promptfoo evaluation against OpenRouter
  - `deploy.yml` — Container build and deployment pipeline
  - `pages.yml` — Static `9:16` playground deployment to GitHub Pages

---

## Quickstart

```bash
# 1. Install dependencies
uv sync

# 2. Run the FastAPI server
uv run uvicorn video_ad_director.api:app --reload

# 3. Run the quality ratchet (Ruff, mypy --strict, pytest 100% coverage, suppressions check)
uv run python scripts/quality_check.py

# 4. Serve the static 9:16 playground locally
uv run python -m http.server 8080 --directory web
```

---

## Documentation & License

- [Product Requirements Document (EN)](docs/prd.md)
- [Documento de Requisitos de Produto (PT-BR)](docs/prd.pt-BR.md)
- [Benchmark Report JSON](evals/benchmark_report.json)
- Licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE) — free to read, inspect, and evaluate for non-commercial purposes; commercial use is prohibited.
