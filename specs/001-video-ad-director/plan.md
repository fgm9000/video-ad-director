# Implementation Plan: video-ad-director

**Branch**: `001-video-ad-director` | **Date**: 2026-12-04 | **Spec**: [spec.md](file:///c:/Users/fabio/development/video-ad-director/specs/001-video-ad-director/spec.md)

**Input**: Feature specification from `/specs/001-video-ad-director/spec.md`

## Summary

Build `video-ad-director`, a bilingual (`EN` / `PT-BR`) Applied AI and Martech portfolio application that anchors 15-second 9:16 video ad direction in a structured strategic mini-plan, applies hybrid deterministic and semantic guardrails (G1 compliance with whole-word boundaries + verified `quoted_span` paraphrase detection, G2 offer-to-CTA auto-correction, G3 15s pacing and safe-zone warnings), routes Scenes 2 and 3 between free Pexels vertical B-roll and OpenRouter generative video (`google/veo-3.1-lite`, `720p`, `9:16`, `generate_audio: false`) using a human-calibrated multimodal judge (`1 fps` sampling), protects live GPU spend behind constant-time `X-Demo-Key` verification and unified OpenRouter prepaid/credit hard caps, and showcases 4 synthetic multi-industry scenarios in a strict-CSP GitHub Pages playground backed by 14 compressed `< 1 MB` sample clips.

## Technical Context

**Language/Version**: Python 3.12 (`uv` package manager with committed `uv.lock`)

**Primary Dependencies**: FastAPI, Pydantic v2, `pydantic-settings`, `httpx`, `uvicorn`, `ffmpeg` (runtime binary for `1 fps` frame sampling), Ruff, Mypy (`--strict`), Pytest + `pytest-cov`, Promptfoo (`0.109.0`), `@tailwindcss/cli` (precompiled static CSS for `web/`)

**Storage**: Stateless runtime (no database; HMAC-SHA256 signed `job_token` for async OpenRouter Video polling and authenticated `/scenes/{scene_number}/media` proxy streaming; static JSON + compressed MP4 samples in `web/assets/samples/`)

**Testing**: `pytest` + `pytest-cov` (`100.0%` line/statement coverage), Promptfoo (`dev` vs. held-out `test` suites + `tests/test_evals.py`), `ruff`, `mypy --strict`, `pip-audit`, Semgrep, Gitleaks, CodeQL

**Target Platform**: Linux container (`python:3.12-slim` + `ffmpeg`, non-root) on Google Cloud Run (`fgm9000-portfolio`, OIDC/WIF) + GitHub Pages (`web/`)

**Project Type**: Stateless REST API service + Static Web Playground (`src/`, `tests/`, `evals/`, `scripts/`, `web/`, `docs/`)

**Performance Goals**: Parallel 4-angle storyboard generation (`asyncio.gather`, max 1 retry/angle) and parallel top-3 Pexels `1 fps` candidate judging within Cloud Run `--timeout=120`; GitHub Pages initial load `< 2s` with `< 1 MB` pre-compressed clips

**Constraints**: Modules `<= 400` lines; functions `<= 40` lines (strict max `60`); `mypy --strict` with zero `Any` outside raw JSON parsing; zero suppressions (`# noqa`, `# type: ignore`, `# pragma: no cover`, `@ts-ignore`); `100.0%` test coverage; strict CSP in `web/`; read-only isolation from `trafego-pago-ai`; 100% synthetic data

**Scale/Scope**: Public portfolio API (`--min-instances=0 --max-instances=1 --memory=512Mi --cpu=1 --timeout=120`), 4 synthetic scenarios (14 sample clips), 40-clip blind video benchmark (`20 google/veo-3.1-lite + ~20 Pexels`)

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

- **Principle I (Quality Ratchet & 100.0% Coverage)**: Enforced via `scripts/quality_check.py` (`coverage_percent == 100.0`, `mypy_errors == 0`, `ruff_problems == 0`, `tests_skipped == 0`). **PASS**.
- **Principle II (Zero Suppressions & Exclusive Authorship)**: Zero suppression comments verified by regex scan; exclusive authorship `Fabio <9202305+fgm9000@users.noreply.github.com>` configured in Git; zero mentions of AI tools in repo files or commits. **PASS**.
- **Principle III (Clean Code & Separation of Concerns)**: Every module in `src/video_ad_director/` stays `<= 400` lines with protocol-based DIP (`ModelClient`, `VideoClient`, `StockVideoClient`, `VideoJudgeClient`) and `create_app(...)` factory injection. **PASS**.
- **Principle IV (Evals-Driven Development)**: `evals/` compares `baseline_raw_llm`, `guarded_pipeline`, and `degraded_fallback` across non-circular `dev` and held-out `test` sets with `eval-live.yml` and CI integration tests (`eval-fake`). **PASS**.
- **Principle V (Business Integrity, Factual Grounding & Human Review)**: G1/G3 flag `needs_human_review=true` with verified spans/justifications; G2 enforces offer-to-CTA alignment; video benchmark and routing savings are empirically measured rather than extrapolated. **PASS**.

## Project Structure

### Documentation (this feature)

```text
specs/001-video-ad-director/
├── spec.md              # Approved feature specification (US1-US5, FR-001..FR-024)
├── plan.md              # This implementation plan
└── tasks.md             # Phased atomic task breakdown with FR traceability
```

### Source Code (repository root)

```text
C:\Users\fabio\development\video-ad-director\
├── .github/
│   ├── dependabot.yml
│   └── workflows/
│       ├── ci.yml                # ratchet, pip-audit, semgrep, gitleaks, eval-fake
│       ├── codeql.yml
│       ├── deploy.yml            # Cloud Run keyless OIDC (--timeout=120)
│       ├── eval-live.yml         # Manual live Promptfoo run on OpenRouter
│       └── pages.yml             # GitHub Pages static web playground
├── docs/
│   ├── prd.md / prd.pt-BR.md
│   ├── architecture.md / architecture.pt-BR.md
│   ├── deployment-runbook.md / deployment-runbook.pt-BR.md
│   └── decisions/
│       ├── 001-stack-and-tooling.md / .pt-BR.md
│       ├── 002-core-architecture-and-guardrails.md / .pt-BR.md
│       ├── 003-cloud-run-wif-security.md / .pt-BR.md
│       ├── 004-llm-and-video-evaluation-strategy.md / .pt-BR.md
│       └── 005-static-web-playground.md / .pt-BR.md
├── evals/
│   ├── promptfooconfig.yaml
│   ├── provider.py
│   ├── cases.py                  # Fabio's dev vs. held-out test sets
│   └── video_benchmark.py        # 40-clip blind Yes/No calibration & validation script
├── scripts/
│   ├── quality_baseline.py
│   └── quality_check.py
├── src/
│   └── video_ad_director/
│       ├── __init__.py
│       ├── models.py
│       ├── domain.py
│       ├── prompt.py
│       ├── llm.py
│       ├── video_client.py
│       ├── stock_client.py
│       ├── video_judge.py
│       ├── media_router.py
│       ├── parser.py
│       ├── job_token.py
│       ├── service.py
│       ├── limits.py
│       ├── settings.py
│       └── api.py
├── tests/
│   ├── fixtures/
│   ├── test_models.py
│   ├── test_domain.py
│   ├── test_prompt_parser.py
│   ├── test_clients_and_judge.py
│   ├── test_media_router_and_job_token.py
│   ├── test_service.py
│   ├── test_api_and_limits.py
│   └── test_evals.py
├── web/
│   ├── index.html
│   ├── app.js
│   ├── styles.css
│   ├── examples.json
│   └── assets/
│       └── samples/              # 14 compressed (< 1 MB) MP4 clips
├── .dockerignore
├── .gitignore
├── Dockerfile
├── LICENSE                       # PolyForm Noncommercial License 1.0.0
├── pyproject.toml
├── quality-baseline.json
├── README.md
├── README.pt-BR.md
└── uv.lock
```

**Structure Decision**: Single-package Python 3.12 backend (`src/video_ad_director/`) combined with a zero-dependency static web showcase (`web/`) and Promptfoo/video benchmark suite (`evals/`). Splitting media clients, `1 fps` judge, quality-cost router, and stateless `job_token` into dedicated modules enforces strict SRP and keeps every file well under the 400-line ceiling.

## Complexity Tracking

| Deviation / Extension | Why Needed | Simpler Alternative Rejected Because |
| --- | --- | --- |
| 14 modules in `src/video_ad_director/` (extending minimal 8-module template with `video_client.py`, `stock_client.py`, `video_judge.py`, `media_router.py`, `job_token.py`) | Enforces SRP and keeps every file `<= 400` lines across LLM text, Pexels search, `1 fps` multimodal judge, budget-aware router, and HMAC job tokens | Packing video APIs, Pexels search, `ffmpeg` sampling, and routing into `llm.py`/`service.py` would violate SRP and exceed the 400-line file limit |
| Cloud Run `--timeout=120` (exception to standard `30s` portfolio default; recorded in ADR 003) | Parallel 4-angle storyboard calls (max 1 retry) plus `/render` Pexels top-3 `1 fps` multimodal evaluation before returning `job_token` can exceed 30s on cold starts | A 30s timeout risks aborting `/render` during multimodal candidate evaluation before OpenRouter Video job submission completes |
