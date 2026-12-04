---

description: "Atomic task list for video-ad-director (001-video-ad-director)"
---

# Tasks: video-ad-director

**Input**: Design documents from `/specs/001-video-ad-director/`

**Prerequisites**: `plan.md` (required), `spec.md` (required for user stories)

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: User story mapping (`[US1]`..`[US5]`)
- All paths are relative to repository root `C:\Users\fabio\development\video-ad-director`.

---

## Phase 1: Setup, Tooling & Bilingual PRD

**Purpose**: Initialize Python 3.12 project scaffolding, PolyForm license, and bilingual PRD documents (`FR-023`, `FR-024`).

- [x] T001 Create project directory skeleton (`src/video_ad_director/`, `tests/fixtures/`, `evals/`, `scripts/`, `web/assets/samples/`, `docs/decisions/`, `.github/workflows/`)
- [x] T002 Create `pyproject.toml` (Python 3.12, FastAPI, Pydantic v2, pydantic-settings, httpx, uvicorn, ruff, mypy `--strict`, pytest, pytest-cov, pip-audit) and generate `uv.lock`
- [x] T003 [P] Create `.gitignore` and `LICENSE` (PolyForm Noncommercial License 1.0.0)
- [x] T004 [P] [US5] Write bilingual Product Requirements Documents in `docs/prd.md` and `docs/prd.pt-BR.md` with cross-links (`FR-023`, `FR-024`)

---

## Phase 2: Data Contracts (`models.py`) & Pure Domain Logic (`domain.py`)

**Purpose**: Implement strict Pydantic v2 contracts and zero-I/O business rules for guardrails G1, G2, G3 (`FR-001`, `FR-004`, `FR-005`, `FR-006`, `FR-007`, `FR-008`, `FR-013`).

- [x] T005 [US1] Implement `src/video_ad_director/models.py` with `StrategicPlanInput` (requiring `business_name`, `industry`, `entry_offer`, `target_audience`, `ad_copy_angles`, `objections`, `lang`; optional brand/compliance/override fields; Unicode NFC normalization), `SceneScript`, `AngleVariation`, `GuardrailFinding`, `SceneRoutingDecision`, `StoryboardResponse`, `RenderRequest`, `HookTestRequest`, and `JobStatusResponse` (`FR-001`, `FR-004`)
- [x] T006 [US1] Implement `src/video_ad_director/domain.py` (with extracted `constants.py` and `fallback.py` keeping all modules `<= 400` lines) with deterministic G1 whole-word/phrase compliance check (`\b...\b` after NFKD normalization) + `verify_quoted_span_present`, G2 deterministic Offer-to-CTA auto-correction + `guardrail_interventions` logging, G3 15s budget/safe-zone/forbidden-token/stock-query/distinctness warnings (`needs_human_review=true`), and post-injection invariant checks (`FR-005`, `FR-006`, `FR-007`, `FR-008`)
- [x] T007 [P] [US1] Create synthetic bilingual JSON fixtures in `tests/fixtures/` covering B2B SaaS, E-commerce D2C, Healthcare/Aesthetics, Education, and adversarial traps (`"procura"` vs. `"cura"`, WhatsApp CTA, Prompt Injection) (`FR-024`)
- [x] T008 [P] [US1] Write exhaustive unit tests in `tests/test_models.py` and `tests/test_domain.py` verifying 100% branch coverage of contracts and G1/G2/G3 rules (`FR-001`, `FR-005`, `FR-006`, `FR-007`)

**Checkpoint**: `models.py` and `domain.py` achieve 100% unit test pass and zero `mypy --strict` errors.

---

## Phase 3: AI Layer, Multimodal Judge, Media Router & Orchestration

**Purpose**: Build bilingual prompts, parallel 4-angle LLM generation with isolated per-angle fallback, OpenRouter Video client (`google/veo-3.1-lite`), Pexels portrait client, `1 fps` multimodal judge, budget-aware router, HMAC job tokens, and service orchestration (`FR-002`, `FR-003`, `FR-005`, `FR-008`, `FR-009`, `FR-010`, `FR-013`, `FR-014`, `FR-015`).

- [x] T009 [P] [US1] Implement `src/video_ad_director/exceptions.py` and `src/video_ad_director/prompt.py` with native `PROMPT_EN`, `PROMPT_PT`, paraphrase-check prompt (requiring verbatim `quoted_span`), and `<user_payload>...</user_payload>` isolation (`FR-004`, `FR-005`, `FR-008`)
- [x] T010 [P] [US1] Implement `src/video_ad_director/llm.py` with `ModelClient` Protocol, `OpenRouterClient` (`google/gemini-3.5-flash-lite`), and deterministic `FakeModelClient` (`FR-002`)
- [x] T011 [US1] Implement `src/video_ad_director/parser.py` with JSON extraction, Pydantic validation, and max 1 self-correction retry per angle (`FR-002`)
- [x] T012 [P] [US3] Implement `src/video_ad_director/video_client.py` with `VideoClient` Protocol, `OpenRouterVideoClient` (`google/veo-3.1-lite`, `720p`, `9:16`, `generate_audio: false` via `POST https://openrouter.ai/api/v1/videos` using literal `status_url`/`response_url`), and `FakeVideoClient` (`FR-013`, `FR-014`, `FR-015`)
- [x] T013 [P] [US2] Implement `src/video_ad_director/stock_client.py` with `StockVideoClient` Protocol, `PexelsStockClient` (`orientation=portrait`, top 3 candidates, primary->fallback query), and `FakeStockClient` (`FR-009`)
- [x] T014 [US2] Implement `src/video_ad_director/video_judge.py` with `VideoJudgeClient` Protocol, `1 fps` `ffmpeg` frame extractor (handling corrupt media safely), `MultimodalJudgeClient` (`google/gemini-3.7-flash` on 3 binary criteria `Yes`/`No` + tie-breaker `0-3`), and `FakeJudgeClient` (`FR-010`)
- [x] T015 [US2] [US3] Implement `src/video_ad_director/media_router.py` routing Scenes 2 & 3 through Pexels -> multimodal judge, handling `502`/`503` when Pexels fails/empty without `X-Demo-Key`, and escalating failed scenes to OpenRouter Video (`google/veo-3.1-lite`) within `max_video_budget_usd` (default/max `$0.54`, `MIN_VIDEO_BUDGET_USD = $0.12`; lowest-score escalation first when constrained) with per-scene telemetry (`source`, `score`, `reason`, `low_adherence_warning`, `cost_usd`, attribution) (`FR-011`, `FR-013`)
- [x] T016 [P] [US3] Implement `src/video_ad_director/job_token.py` with stateless HMAC-SHA256 signing/verification (30-min TTL) and strict `https://openrouter.ai/api/v1/videos/` prefix allowlist (`FR-015`)
- [x] T017 [US1] [US2] [US3] Implement `src/video_ad_director/service.py` orchestrating parallel 4-angle storyboard generation (`asyncio.gather`) with isolated per-angle fallback (`degraded=true`, `degraded_angles`), LLM G1 paraphrase verification (`verify_quoted_span_present`), `route_preview`, `start_render`, `start_hook_test`, and `poll_render_job` (`FR-002`, `FR-003`, `FR-005`, `FR-011`, `FR-013`, `FR-014`)
- [x] T018 [P] [US1] [US2] [US3] Write unit/integration tests in `tests/test_prompt_parser.py`, `tests/test_clients_and_judge.py`, `tests/test_media_router_and_job_token.py`, and `tests/test_service.py`

**Checkpoint**: Full service pipeline passes offline tests across all failure, degradation, budget-capping, and SSRF scenarios.

---

## Phase 4: FastAPI Endpoints, Presenter Auth & Partial Rate Limits

**Purpose**: Expose HTTP endpoints, constant-time `X-Demo-Key` verification, partial in-memory IP/daily rate limits, and PII-free structured logging (`FR-011`, `FR-012`, `FR-016`).

- [x] T019 [P] [US3] Implement `src/video_ad_director/settings.py` using `pydantic-settings` (`Annotated[list[str], NoDecode]` for CORS origins, `OPENROUTER_API_KEY`, `PEXELS_API_KEY`, `LIVE_RENDER_TOKEN`, `JOB_TOKEN_SECRET`, model IDs, default `$0.54` budget cap) (`FR-012`, `FR-016`)
- [x] T020 [P] [US3] Implement `src/video_ad_director/limits.py` with partial per-instance IP/daily rate limiter (last hop of `X-Forwarded-For`) and constant-time `hmac.compare_digest` verification helper for `X-Demo-Key` (`FR-012`, `FR-016`)
- [x] T021 [US1] [US2] [US3] Implement `src/video_ad_director/api.py` with `create_app(...)` factory exposing `GET /` (-> `/docs`), `GET /health`, `GET /healthz`, `GET /v1/quota`, `POST /v1/video-ads/storyboard`, `POST /v1/video-ads/route-preview`, `POST /v1/video-ads/render`, `POST /v1/video-ads/hook-test`, `GET /v1/video-ads/jobs/{job_token}`, `GET /v1/video-ads/jobs/{job_token}/scenes/{scene_number}/media` (authenticated proxy stream), CORS, and single-line JSON logging without PII or secrets (`FR-011`, `FR-012`, `FR-015`, `FR-016`)
- [x] T022 [P] [US1] [US2] [US3] Write API contract & auth tests in `tests/test_api_and_limits.py` covering `401`/`403` on bad/missing `X-Demo-Key`, `502`/`503` on Pexels outage without key, `422` on missing `ad_copy_angles`/`objections`, `X-Forwarded-For` last-hop parsing, and `job_token` polling

---

## Phase 5: Non-Circular Text Evaluation Suite (`evals/`)

**Purpose**: Build Promptfoo evaluation suites separating `dev` and Fabio's held-out `test` set, measuring violation containment, false-block rate, and Prompt Injection invariants (`FR-019`).

- [x] T023 [US5] Implement `evals/cases.py` with Fabio's expected-answer ground-truth split into `dev` and held-out `test` suites (happy paths, edge cases, `"procura"`/`"cura"` false-block traps, channel CTA traps, and Prompt Injection invariance cases) (`FR-019`, `FR-024`)
- [x] T024 [US5] Implement `evals/provider.py` and `evals/promptfooconfig.yaml` comparing `baseline_raw_llm`, `guarded_pipeline`, and `degraded_fallback` side-by-side, and add `"evals"` to `[tool.mypy] files` in `pyproject.toml` (`FR-019`)
- [x] T025 [P] [US5] Write `tests/test_evals.py` validating offline integration against `FakeModelClient` and create `.github/workflows/eval-live.yml` (`workflow_dispatch` executing real `google/gemini-3.5-flash-lite` / `google/gemini-3.7-flash` on held-out `test` cases) (`FR-019`, `FR-022`)

---

## Phase 6: Quality Ratchet (`100.0%` Coverage) & DevSecOps CI

**Purpose**: Enforce the Quality Ratchet and wire GitHub DevSecOps workflows (`FR-021`, `FR-022`).

- [x] T026 [P] [US5] Implement `scripts/quality_baseline.py` and `scripts/quality_check.py` (checking Ruff, `mypy --strict`, `pytest --cov=src` at `100.0%`, `0` skipped tests, and `0` suppression comments), add `"scripts"` to `[tool.mypy] files` in `pyproject.toml`, and generate `quality-baseline.json` (`FR-021`)
- [x] T027 [P] [US5] Create `.github/workflows/ci.yml` (`ratchet`, `pip-audit`, Semgrep `p/owasp-top-ten`+`p/python`+`p/fastapi`, Gitleaks `v8.24.3`, Promptfoo `eval-fake` labeled as integration check with `--no-cache --no-write`), `.github/workflows/codeql.yml`, and `.github/dependabot.yml` (`FR-022`)

**Checkpoint**: `uv run python scripts/quality_check.py` reports `100.0%` coverage, `0` mypy/ruff/suppression issues.

---

## Phase 7: Containerization, Cloud Run Deploy & Live Smoke Tests

**Purpose**: Package hardened non-root Docker image with `ffmpeg`, deploy keyless to Cloud Run (`--timeout=120`), enforce prepaid/credit caps, and run live API smoke tests (`FR-010`, `FR-012`, `FR-022`).

- [x] T028 [US3] Create multi-stage non-root `Dockerfile` (including `ffmpeg`, `LICENSE`, `README.md` for hatchling) and `.dockerignore` (`!README.md`) (`FR-010`, `FR-022`)
- [x] T029 [US3] Create `.github/workflows/deploy.yml` (GCP WIF/OIDC deploy to `fgm9000-portfolio` with `--min-instances=0 --max-instances=1 --concurrency=10 --memory=512Mi --cpu=1 --timeout=120`, unified Secret Manager bindings for `openrouter-api-key`, `pexels-api-key`, `video-ad-director-demo-key`, `video-ad-director-job-secret`, and `/health` smoke test) (`FR-022`)
- [x] T030 [US5] Configure unified OpenRouter prepaid balance and API key credit cap (`OPENROUTER_API_KEY`), then run 1 live smoke test on `google/veo-3.1-lite` (`720p`, `9:16`, `generate_audio: false`) and OpenRouter (`gemini-3.5-flash-lite` + `gemini-3.7-flash` at `1 fps`) recording latency and token usage (`FR-010`, `FR-013`)

---

## Phase 8: Blind Video Benchmark, Sample Compression & Static Web Playground (`web/`)

**Purpose**: Run the 40-clip blind human benchmark, calibrate/validate the multimodal judge, measure empirical routing savings, compress 14 `< 1 MB` clips, and build the bilingual strict-CSP GitHub Pages playground (`FR-017`, `FR-018`, `FR-020`, `FR-022`).

- [ ] T031 [US5] Implement `evals/video_benchmark.py` and generate the 40-clip benchmark batch (20 `google/veo-3.1-lite` hooks `~$2.40` at `20 × $0.12` + ~20 Pexels portrait clips `$0.00`), collect Fabio's blind `Yes`/`No` labels (`scene_match`, `safe_zone_clear`, `no_visual_defect`), calibrate `video_judge.py` on Half A, validate on untouched Half B in raw counts, and measure routing savings on a fixed briefing set (`FR-020`)
- [ ] T032 [US4] Select 4 main hooks + 2 alternative Scenario 4 hooks from the 20 benchmark hooks plus 8 Pexels clips for Scenes 2–3, transcode all 14 clips via `ffmpeg` (`-an`, H.264, `540x960` or `720x1280`, `-crf 28`, `-movflags +faststart`) to `< 1 MB` each in `web/assets/samples/` (`FR-018`)
- [ ] T033 [US4] Author `web/examples.json` (4 synthetic bilingual scenarios) and build `web/index.html`, `web/styles.css` (precompiled `@tailwindcss/cli`), and `web/app.js` (strict CSP, `EN | PT` toggle, 3-step banner, 4 architecture cards, 9:16 15s player with unified grading/scrim, typographic logo fallback, WCAG CTA contrast, Pexels attribution, Scenario 4 public pre-generated Hook Test toggle, Presenter Mode drawer with `sessionStorage` `X-Demo-Key` + `max_video_budget_usd`, per-scene telemetry, and `'Copy Production JSON'` button) (`FR-017`, `FR-018`)
- [ ] T034 [P] [US4] Create `.github/workflows/pages.yml` publishing `web/` to GitHub Pages (`FR-022`)

---

## Phase 9: Full Bilingual Documentation, ADRs & Final Validation

**Purpose**: Deliver 100% bilingual executive/technical docs with real empirical benchmark/eval numbers and verify all CI/CD pipelines green (`FR-022`, `FR-023`, `FR-024`).

- [ ] T035 [P] [US5] Write bilingual `README.md` and `README.pt-BR.md` publishing real `eval-live` results (violation containment, false blocks, post-injection invariants), blind Half B benchmark agreement in raw counts, and empirical routing savings on the fixed briefing set (`FR-019`, `FR-020`, `FR-023`)
- [ ] T036 [P] [US5] Write bilingual `docs/architecture.md` + `docs/architecture.pt-BR.md` and `docs/deployment-runbook.md` + `docs/deployment-runbook.pt-BR.md` (`FR-023`)
- [ ] T037 [P] [US5] Write 5 bilingual ADRs in `docs/decisions/001..005` (`001-stack-and-tooling`, `002-core-architecture-and-guardrails`, `003-cloud-run-wif-security` justifying `--timeout=120` and prepaid hard caps, `004-llm-and-video-evaluation-strategy` documenting `1 fps` sampling and non-circular evals, `005-static-web-playground`) (`FR-023`)
- [ ] T038 [US5] Run final `uv run python scripts/quality_check.py`, validate all 5 GitHub Actions workflows green, and confirm zero AI mentions or private repo leaks (`FR-021`, `FR-022`, `FR-024`)

---

## FR-to-Task Traceability Matrix

| Requirement | Mapped Tasks |
| --- | --- |
| `FR-001` | T005, T008 |
| `FR-002` | T010, T011, T017 |
| `FR-003` | T017, T018 |
| `FR-004` | T005, T009 |
| `FR-005` | T006, T008, T009, T017 |
| `FR-006` | T006, T008 |
| `FR-007` | T006, T008 |
| `FR-008` | T006, T009 |
| `FR-009` | T013, T018 |
| `FR-010` | T014, T018, T028, T030 |
| `FR-011` | T015, T017, T021 |
| `FR-012` | T019, T020, T021, T022, T030 |
| `FR-013` | T005, T012, T015, T017, T030 |
| `FR-014` | T012, T017 |
| `FR-015` | T012, T016, T018 |
| `FR-016` | T019, T020, T021, T022 |
| `FR-017` | T033 |
| `FR-018` | T032, T033 |
| `FR-019` | T023, T024, T025, T035 |
| `FR-020` | T031, T035 |
| `FR-021` | T026, T038 |
| `FR-022` | T025, T027, T028, T029, T034, T038 |
| `FR-023` | T004, T035, T036, T037 |
| `FR-024` | T004, T007, T023, T038 |
