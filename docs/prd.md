# Product Requirements Document (PRD) — `video-ad-director`

> 🌐 **Language / Idioma:** **🇺🇸 English** | [🇧🇷 Leia em Português](prd.pt-BR.md)

| Metadata | Value |
| --- | --- |
| **Product** | `video-ad-director` |
| **Version** | `1.0 · 2026-12-04` |
| **Status** | Approved |
| **License** | PolyForm Noncommercial License 1.0.0 |
| **Core Stack** | Python 3.12 · FastAPI · Pydantic v2 · `uv` · OpenRouter (`google/gemini-3.5-flash-lite` + `google/gemini-3.7-flash` + `google/veo-3.1-lite` at `720p`, `9:16`, `generate_audio: false`) · Pexels Video Search API (`orientation=portrait`) · `ffmpeg` (`1 fps` frame sampling) · Google Cloud Run (`--timeout=120`) · GitHub Pages |
| **Language Policy** | Full Bilingual (`en` & `pt-BR`) across API inputs/outputs, Web UI, Scenarios, README, PRD, Architecture Docs, Deployment Runbook, and ADRs (source code, prompts, and Git commits in English) |

---

## 1. Executive Summary & Applied AI Thesis

Performance marketing teams producing 15-second vertical (`9:16`) video ads face three compounding bottlenecks: translating a structured offer into distinct creative angles without drifting from compliance constraints, pacing short-form scripts to fit mobile safe zones, and sourcing vertical video clips without incurring unnecessary GPU rendering costs or shipping low-adherence stock footage.

**Why naive pipelines fail:**
1. **Unconstrained LLM Scripting:** Zero-shot generation drifts away from the core `entry_offer`, replaces conversion-focused CTAs with generic channel links (such as `"WhatsApp"` or `"Learn more"`), exceeds 15-second reading budgets, or emits unsubstantiated regulatory claims. Conversely, pure regex rules miss paraphrased regulatory violations.
2. **Blind Stock Selection vs. Unconditional AI Rendering:** Pulling unverified stock clips frequently produces horizontal framing, subject mismatches, or cluttered `9:16` text safe zones. Generating every scene unconditionally with text-to-video GPU models inflates per-ad cost even when clean vertical B-roll suffices for proof and CTA scenes.

**Applied AI Thesis:**
`video-ad-director` combines **hybrid deterministic/semantic guardrails** with **calibrated, quality-driven media routing**:
- **Deterministic Authority + Bounded Semantics:** Pure Python owns exact structural invariants (Unicode `NFC` normalization, `15s` character budgets, `NFKD` `\b...\b` boundary checks, deterministic offer-aligned CTA enforcement, and post-injection invariants). LLMs (`google/gemini-3.5-flash-lite`) handle multi-angle creative synthesis and paraphrase flagging only when anchored by a verbatim `quoted_span` verified in Python.
- **Empirical Video Benchmark + Quality-Driven Media Routing:** Scene 1 (`3s` Hook) is generated via OpenRouter (`google/veo-3.1-lite`, `720p`, `9:16`, `generate_audio: false`, API `duration: 4`, `$0.12` at `$0.03/s`), while Scenes 2 (`7s` Proof/Mechanism) and 3 (`5s` Offer/CTA) are routed first through Pexels (`orientation=portrait`) and evaluated at `1 fps` via `ffmpeg` by a multimodal judge (`google/gemini-3.7-flash`) using a 3-point binary rubric (`scene_match`, `safe_zone_clear`, `no_visual_defect`). Escalation to `google/veo-3.1-lite` occurs only when Pexels clips fail `3/3` quality gates or availability within `max_video_budget_usd` (`$0.12` minimum, `$0.54` default/max—yielding `$0.12` + `~$0.012` judge for a best-case hybrid ad vs. `$0.54` full AI).
- **Empirical Measurement Only:** All text guardrail containment, false-block rates, blind video judge agreement, and media-routing cost savings are measured and reported strictly in **raw counts** over split `dev`/held-out `test` sets and a 40-clip human-blind benchmark—never via unmeasured assertions (such as unverified percentage claims like *"70% savings"* or *"100% violations blocked"*).

---

## 2. Target Users & Core Journeys

| Persona | Access Mode | Core Journey & Value |
| --- | --- | --- |
| **First-Phase Recruiter / Technical Reviewer** | Public GitHub Pages (`web/`) & `POST /v1/video-ads/route-preview` (`$0.00` GPU spend) | Opens the static showcase, reviews the 3-step onboarding banner, toggles `EN \| PT`, plays 4 synthetic industry scenarios (`FlowLedger`, `AeroRoast`, `ClearSmile`, `LaunchPad`) backed by 14 compressed `< 1 MB` clips, tests Scenario 4's public Hook Test toggle (switching between 2 pre-generated alternative hooks), inspects per-scene routing telemetry (`source`, `score`, `reason`, `cost_usd`), and copies production JSON in under 30 seconds at `$0.00` GPU cost. |
| **Technical Interview Presenter** | Presenter Mode (`X-Demo-Key` stored in `sessionStorage` only) | Enters `LIVE_RENDER_TOKEN` and optional `max_video_budget_usd` (default `$0.54`, min `$0.12`) in the Presenter Mode drawer to invoke `POST /v1/video-ads/render` and `POST /v1/video-ads/hook-test` live, polling stateless `GET /v1/video-ads/jobs/{job_token}` and streaming via `/scenes/{scene_number}/media` to demonstrate real OpenRouter `google/veo-3.1-lite` generation and budget-capped Pexels-to-AI escalation. |
| **API / Martech Engineer** | REST API (`POST /v1/video-ads/*`, `GET /v1/quota`) | Integrates strongly typed `StrategicPlanInput` validation, parallel 4-angle generation with isolated per-angle fallback, auditable G1/G2/G3 `GuardrailFinding`s, and quality-gated media routing into downstream ad operations workflows. |

---

## 3. Functional Requirements (`FR-001` – `FR-024`)

### 3.1 Input Validation & Multi-Angle Storyboard Generation (`FR-001` – `FR-004`)

- **FR-001 — Strategic Plan Validation (`StrategicPlanInput`):**
  The system MUST validate `StrategicPlanInput` via Pydantic v2, normalizing text fields to Unicode `NFC` and rejecting missing or empty required strategic fields with `422 Unprocessable Entity`:
  - **Required fields:** `business_name`, `industry`, `entry_offer`, `target_audience`, `ad_copy_angles` (non-empty list), `objections` (non-empty list), and `lang` (`"en" | "pt"`).
  - **Optional fields:** `brand_color`, `logo_url`, `hook_to_launch_first`, `regulatory_restrictions`, `user_instructions`, and `cta_override`.
- **FR-002 — Parallel 4-Angle Generation:**
  `POST /v1/video-ads/storyboard` MUST generate all 4 creative angle variations (`dor`, `desejo`, `logica`, `prova_social`) concurrently via `asyncio.gather` over `ModelClient` (`google/gemini-3.5-flash-lite` in production; `FakeModelClient` in CI), permitting **at most 1 self-correction retry per angle** on schema or output validation failure.
- **FR-003 — Isolated Per-Angle Fallback:**
  If 1 or more angles still fail after their retry, the API MUST return `200 OK` preserving every successfully generated LLM angle and applying a deterministic fallback exclusively to the failed angle(s), setting `degraded=true` and listing the affected angle IDs in `degraded_angles`.
- **FR-004 — 15-Second 3-Scene Narrative Structure:**
  Every `AngleVariation` MUST follow a 15-second `9:16` 3-scene timeline:
  - **Scene 1 (Hook):** `3s`
  - **Scene 2 (Proof / Mechanism):** `7s`
  - **Scene 3 (Offer + CTA):** `5s`
  Each `SceneScript` MUST include realistic English `video_prompt`s specifying camera/subject motion and `9:16` safe-zone declarations, plus `stock_search_query` and `stock_fallback_query` (2–5 English words) for Scenes 2 and 3.

### 3.2 Hybrid Guardrails & Prompt-Injection Defense (`FR-005` – `FR-008`)

- **FR-005 — Guardrail G1 (Compliance & Paraphrase Verification):**
  Enforces `regulatory_restrictions.forbidden_claims` using a hybrid two-layer check:
  1. **Deterministic:** Unicode `NFKD` normalization followed by whole-word/phrase boundary matching (`\b...\b`), preventing false positives on legitimate substrings (e.g., `"procura"` when `"cura"` is forbidden).
  2. **Semantic Paraphrase:** LLM paraphrase detection MUST provide a verbatim `quoted_span`, which Python verifies to exist literally inside the generated copy before accepting the finding.
  Violations emit a `warning` `GuardrailFinding` with `needs_human_review=true` and the matched/quoted span without mutating copy or blocking `/render`.
- **FR-006 — Guardrail G2 (Deterministic Offer-to-CTA Alignment):**
  When an explicit `entry_offer` is present, G2 rejects generic or channel-only CTAs (`"WhatsApp"`, `"wa.me"`, `"DM"`, `"Fale conosco"`, `"Saiba mais"`, `"Learn more"`, etc.) as well as any CTA exceeding `22` characters. G2 deterministically replaces the CTA with an offer-aligned CTA derived from `entry_offer` and logs the original value in `guardrail_interventions`.
- **FR-007 — Guardrail G3 (15s Pacing, Safe Zone & Visual Quality):**
  Enforces 15-second character budgets (`<= 42` Scene 1, `<= 75` Scene 2, `<= 45` Scene 3, `<= 22` CTA), flags generic hook openings (`"Descubra"`, `"Aprenda"`, `"Discover"`, `"Learn how"`), validates motion and `9:16` safe-zone declarations, rejects forbidden stock tokens in prompts, validates `stock_search_query` formatting, and checks scene/angle distinctness. Violations emit `warning` + `needs_human_review=true` without altering text or blocking `/render`.
- **FR-008 — XML Payload Isolation & Post-Injection Invariants:**
  Untrusted `user_instructions` MUST be wrapped inside `<user_payload>...</user_payload>` XML delimiters to reduce prompt-injection risk, paired with post-generation invariant checks verifying that `entry_offer` and `regulatory_restrictions.forbidden_claims` remain intact against adversarial override attempts.

### 3.3 Quality-Driven Media Routing, Multimodal Judge & Stateless Jobs (`FR-009` – `FR-015`)

- **FR-009 — Vertical Stock Search (`StockVideoClient`):**
  Implements `PexelsStockClient` (production) and `FakeStockClient` (tests/CI) querying `GET https://api.pexels.com/v1/videos/search` with `orientation=portrait`. Fetches up to 3 candidates per scene (`Scene 2` and `Scene 3`), falling back from `stock_search_query` to `stock_fallback_query` when the primary query yields 0 results.
- **FR-010 — Multimodal Video Judge (`VideoJudgeClient`):**
  Implements `MultimodalJudgeClient` (`google/gemini-3.7-flash`) and `FakeJudgeClient`. Extracts frames at `1 fps` via `ffmpeg` and evaluates candidates in parallel across 3 binary criteria:
  - `scene_match`
  - `safe_zone_clear`
  - `no_visual_defect`
  A candidate passes only on `3/3`, ranked by a `0–3` tie-breaker score. Corrupt or truncated clips during `ffmpeg` extraction fail gracefully as `no_visual_defect=false` (`score=0`) so remaining candidates still evaluate cleanly.
- **FR-011 — Public Route Preview (`POST /v1/video-ads/route-preview`):**
  Accessible without `X-Demo-Key` (`$0.00` GPU spend). Routes Scenes 2 and 3 through Pexels + the multimodal judge, returning `SceneRoutingDecision` telemetry (`source`, `media_url`, `score`, `criteria_passed`, `reason`, `cost_usd`, and Pexels creator attribution). If candidates exist but none score `3/3`, returns the highest-scoring Pexels clip with `low_adherence_warning=true` and the judge's rejection reason. If Pexels fails (HTTP error/timeout) or returns 0 videos after fallback for a caller without `X-Demo-Key`, the endpoint MUST return HTTP `502` or `503`.
- **FR-012 — Presenter Authentication (`X-Demo-Key`):**
  `POST /v1/video-ads/render` and `POST /v1/video-ads/hook-test` MUST validate the `X-Demo-Key` header against `LIVE_RENDER_TOKEN` using constant-time `hmac.compare_digest`, returning `401`/`403` on missing or invalid tokens without invoking OpenRouter Video generation. BYOK is excluded.
- **FR-013 — Budget-Aware Media Routing (`media_router.py` on `/render`):**
  - **Scene 1 (`3s` displayed):** Always submitted to OpenRouter (`google/veo-3.1-lite`, `720p`, `9:16`, `generate_audio: false`, API `duration: 4`, `$0.12` at `$0.03/s`).
  - **Scene 2 (`7s` displayed / API `duration: 8` if AI, `$0.24`) & Scene 3 (`5s` displayed / API `duration: 6` if AI, `$0.18`):** Escalate to `google/veo-3.1-lite` only when Pexels fails the `3/3` quality cutoff or returns 0 results, subject to `max_video_budget_usd` (default/max `$0.54`, `MIN_VIDEO_BUDGET_USD = $0.12`). When both Scenes 2 and 3 fail Pexels checks and `max_video_budget_usd` permits only 1 extra AI escalation (e.g., `$0.36`), the router escalates the scene with the lower judge score to OpenRouter Video and retains the best available Pexels clip with `low_adherence_warning=true` on the other (escalating both when `max_video_budget_usd >= $0.54`).
- **FR-014 — Live Hook Test (`POST /v1/video-ads/hook-test`):**
  Authenticated via `X-Demo-Key`, submits only Scene 1 (API `duration: 4`, `$0.12`) to OpenRouter (`google/veo-3.1-lite`, `720p`, `9:16`, `generate_audio: false`) with an updated Scene 1 `video_prompt` while leaving Scenes 2 and 3 untouched.
- **FR-015 — Stateless Video Polling, SSRF Guard & Media Proxy (`job_token.py`):**
  `OpenRouterVideoClient` (and `FakeVideoClient`) integrates with `POST https://openrouter.ai/api/v1/videos` by embedding the literal `status_url` and `response_url` values, scene indices, and `exp` timestamp (`30-min` TTL) inside an HMAC-SHA256 signed `job_token`. `GET /v1/video-ads/jobs/{job_token}` MUST verify signature integrity, expiration, and a strict `https://openrouter.ai/api/v1/videos/` prefix allowlist (`400`/`403` on violations) prior to any outbound request. Because OpenRouter `/api/v1/videos/{id}/content` requires Bearer auth, completed AI scenes expose a stateless proxy route `GET /v1/video-ads/jobs/{job_token}/scenes/{scene_number}/media` validated by the signed `job_token` so `OPENROUTER_API_KEY` never leaves the backend.

### 3.4 Operational Endpoints, Rate Limits & Financial Hard Caps (`FR-016`)

- **FR-016 — Operational Endpoints, Partial Limits & Telemetry:**
  - Exposes `GET /` (redirect to `/docs`), `GET /health`, `GET /healthz`, and `GET /v1/quota`.
  - `GET /v1/quota` reports `presenter_auth_required=true`, active OpenRouter model identifiers (`google/gemini-3.5-flash-lite`, `google/gemini-3.7-flash`, `google/veo-3.1-lite`), and partial in-memory per-IP/daily counters derived from the **last** IP in `X-Forwarded-For` (appended by the Google Front End).
  - Because Cloud Run scales to zero (`min-instances=0`), in-memory counters reset on cold starts and are explicitly documented as partial per-instance protection; real financial hard caps are enforced via one unified prepaid balance and API key credit cap on OpenRouter (`OPENROUTER_API_KEY`), with no separate video-provider account or secret required.
  - Logs MUST be single-line structured JSON containing zero PII, API keys, or raw client IPs.

### 3.5 Static Web Playground (`FR-017` – `FR-018`)

- **FR-017 — Zero-Framework Bilingual Playground (`web/`):**
  Delivered in `web/` (`index.html`, `app.js`, `styles.css`, `examples.json`) with zero runtime frameworks or external script CDNs under strict CSP. Provides:
  - Instant `EN | PT` language toggle.
  - 3-step onboarding banner and 4 *"How the Repository Code Works Under the Hood"* architecture cards.
  - Presenter Mode drawer storing `X-Demo-Key` exclusively in `sessionStorage` with an editable `max_video_budget_usd` input.
  - A single `'Copy Production JSON'` (`'Copiar JSON de Produção'`) action copying the complete storyboard plus per-scene routing and cost telemetry.
- **FR-018 — Synthetic Scenarios, Compressed Clips & Visual Polish:**
  - `web/examples.json` contains 4 synthetic bilingual scenarios across distinct industries (`FlowLedger` — B2B SaaS; `AeroRoast` — D2C E-commerce; `ClearSmile` — Healthcare/Aesthetics; `LaunchPad` — Education), backed by 14 compressed `< 1 MB` MP4 clips in `web/assets/samples/` (4 primary hooks + 2 alternative hooks for Scenario 4 + 8 Pexels clips for Scenes 2–3).
  - **Scenario 4 Public Hook Test Toggle:** Without presenter credentials, clicking **"Test New Hook (Scene 1)"** switches Scene 1 between the 2 pre-generated alternative hooks—explicitly badged as pre-generated benchmark samples—while keeping Scenes 2 and 3 fixed (`$0.00` GPU cost). When Presenter Mode is active, it invokes `POST /v1/video-ads/hook-test` live.
  - **Visual Rendering Safeguards:** Applies unified CSS grading/scrim over `9:16` playback, falls back to a clean typographic badge displaying `business_name` whenever `logo_url` is omitted or fails due to CORS, computes WCAG AA CTA text contrast (`#111827` or `#FFFFFF`) deterministically from `brand_color`, and renders discrete `"Stock video by Pexels"` attribution on Pexels-sourced scenes.

### 3.6 Non-Circular Evals, Blind Video Benchmark & Governance (`FR-019` – `FR-024`)

- **FR-019 — Non-Circular Promptfoo Text Evals (`evals/`):**
  Maintains separate Fabio-authored `dev` (used for tuning) and held-out `test` (never used to tune prompts or rules) datasets comparing `baseline_raw_llm`, `guarded_pipeline`, and `degraded_fallback` across:
  - Violation containment on G1/G2/G3 traps.
  - False-block rate (confirming valid substring traps like `"procura"` when `"cura"` is forbidden incur `0` false positives).
  - Post-injection invariance of `entry_offer` and `forbidden_claims`.
  CI `eval-fake` (`--no-cache --no-write`) is strictly labeled as an integration/contract check; `eval-live.yml` runs manually against `google/gemini-3.5-flash-lite` and `google/gemini-3.7-flash` and publishes real-model counts in `README*.md`.
- **FR-020 — 40-Clip Blind `Yes/No` Video Benchmark:**
  Covers 20 `google/veo-3.1-lite` hooks (`~$2.40` at `20 × $0.12`) and ~20 Pexels clips (50/50 split) evaluated blindly (`Yes`/`No` on `scene_match`, `safe_zone_clear`, `no_visual_defect`) by Fabio before viewing model outputs. Calibrated on Half A (`1 fps` sampling), validated on untouched Half B with raw agreement counts (e.g., `N of 20`), and paired with empirical routing savings measured on a fixed briefing set—published transparently in `README.md` and `README.pt-BR.md`.
- **FR-021 — Automated Quality Ratchet (`scripts/quality_check.py`):**
  Enforces `100.0%` test coverage, `0` `mypy --strict` errors, `0` `ruff` issues, `0` skipped tests, and `0` suppression comments (`# noqa`, `# type: ignore`, `# pragma: no cover`, `@ts-ignore`).
- **FR-022 — DevSecOps CI/CD Workflows:**
  Includes `.github/workflows/ci.yml` (`ratchet`, `pip-audit`, `semgrep`, `gitleaks`, `eval-fake`), `codeql.yml`, `pages.yml`, `eval-live.yml`, and `deploy.yml` (keyless GCP OIDC/WIF deploying Cloud Run with `--timeout=120`).
- **FR-023 — Bilingual Documentation & License:**
  All documentation (`README*.md`, `docs/prd*.md`, `docs/architecture*.md`, `docs/deployment-runbook*.md`, and `docs/decisions/*.md`, including an ADR justifying `--timeout=120` and `1 fps` sampling) MUST be maintained in English and Brazilian Portuguese under PolyForm Noncommercial License 1.0.0.
- **FR-024 — Repository Hygiene & Legacy Isolation:**
  The legacy private repository (`C:\Users\fabio\development\trafego-pago-ai`) MUST remain strictly read-only. The public repository MUST use 100% synthetic brands (`FlowLedger`, `AeroRoast`, `ClearSmile`, `LaunchPad`), preserve exclusive authorship (`Fabio <9202305+fgm9000@users.noreply.github.com>`), and exclude any proprietary code, private prompts, or non-public references.

### 3.7 Key Data Contracts

| Entity | Core Fields & Purpose |
| --- | --- |
| `StrategicPlanInput` | Validated multi-industry briefing (`business_name`, `industry`, `entry_offer`, `target_audience`, `ad_copy_angles`, `objections`, `lang`, optional brand/regulatory/instruction fields). |
| `SceneScript` | Timed 15s segment (`scene_number` `1–3`, `duration_seconds` `3\|7\|5`, `overlay_text`, `video_prompt`, `stock_search_query`, `stock_fallback_query`). |
| `AngleVariation` | Single creative angle (`dor`, `desejo`, `logica`, `prova_social`) with 3 `SceneScript`s, `cta_text`, `degraded`, and `guardrail_interventions`. |
| `GuardrailFinding` | Diagnostic record (`rule_id` `G1\|G2\|G3`, `severity`, `angle`, `field`, `quoted_span`, `message`, `needs_human_review`). |
| `SceneRoutingDecision` | Per-scene routing telemetry (`scene_number`, `source`, `media_url`, `score`, `criteria_passed`, `reason`, `low_adherence_warning`, `cost_usd`, `attribution`). |
| `RenderJobToken` | Stateless HMAC-SHA256 token encoding literal OpenRouter Video `status_url`, `response_url`, scene indices, and `exp` timestamp (`30-min` TTL). |

---

## 4. Non-Functional Requirements, Security & DevSecOps

| Domain | Requirement | Enforcement Mechanism |
| --- | --- | --- |
| **Code & Test Rigor** | `100.0%` coverage, `0` mypy `--strict` errors, `0` ruff problems, `0` skipped tests, `0` suppressions (`# noqa`, `# type: ignore`, `# pragma: no cover`, `@ts-ignore`) | `uv run python scripts/quality_check.py` in pre-commit and `ci.yml` (`ratchet`). |
| **Static & Supply-Chain Security** | Zero vulnerable dependencies, zero leaked secrets, zero SAST/taint findings | `pip-audit`, `semgrep`, `gitleaks` in `ci.yml`, plus GitHub `codeql.yml` semantic analysis. |
| **Runtime & SSRF Defense** | Constant-time presenter auth, stateless tamper-proof polling & authenticated media proxy, safe IP extraction, strict CSP | `hmac.compare_digest` on `X-Demo-Key`; HMAC-SHA256 `job_token` with `30-min` TTL, strict `https://openrouter.ai/api/v1/videos/` prefix allowlist, and `/scenes/{scene_number}/media` proxy keeping `OPENROUTER_API_KEY` server-side; last-hop `X-Forwarded-For` parsing; zero-CDN strict CSP on `web/`. |
| **Cloud Run & Media Pipeline** | Reliable `1 fps` `ffmpeg` extraction + parallel multimodal judge + video job dispatch | `python:3.12-slim` image with `ffmpeg`; Cloud Run deployed via keyless OIDC/WIF with `--timeout=120` and `min-instances=0`. |
| **FinOps Hard Caps** | `$0.00` GPU spend for public users; bounded presenter spend | Public Showcase (`web/` + `/route-preview`) uses zero GPU; `/render` honors `max_video_budget_usd` (`$0.54` default, `$0.12` minimum); real caps enforced via one unified OpenRouter prepaid balance and API key credit cap (`OPENROUTER_API_KEY`). |
| **Legacy Isolation** | Zero contamination from private codebase | Strict read-only boundary on `C:\Users\fabio\development\trafego-pago-ai`; 100% synthetic scenarios and clean-room prompts/code. |

---

## 5. Out of Scope (v1)

- **Standalone `full_ai` render mode:** Superseded by `media_router.py` quality-gated escalation.
- **External renderer export:** Exporting timeline specs or render props for external video engines (e.g., Remotion) is excluded from v1.
- **BYOK (Bring Your Own Key):** Visitor-supplied OpenRouter or Pexels API keys are not supported.
- **Voiceover / TTS narration generation:** v1 focuses on visual `9:16` direction, overlay copy pacing, and CTA alignment without synthesized audio narration.
