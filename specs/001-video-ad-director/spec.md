# Feature Specification: video-ad-director

**Feature Branch**: `001-video-ad-director`

**Created**: 2026-12-04

**Status**: Approved

**Input**: Strategic 15-second vertical (9:16) video ad director with multi-industry planning anchoring, quality-driven Pexels-to-AI media routing, calibrated multimodal video evaluation, hybrid deterministic/semantic guardrails, and a bilingual static web showcase.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Strategic 15s Storyboard Generation & Hybrid Guardrails (Priority: P1)

As a growth marketer or applied AI evaluator, I want to submit a structured strategic mini-plan for any industry (`en` or `pt`) to `POST /v1/video-ads/storyboard` so that I receive 4 distinct 15-second 9:16 creative variations (`dor`, `desejo`, `logica`, `prova_social`) anchored in my entry offer, with deterministic and semantic guardrails enforcing compliance, offer-to-CTA alignment, and 15-second pacing.

**Why this priority**: This is the core MVP value proposition. Without reliable, multi-industry storyboard generation and hybrid guardrails, downstream video routing and playback cannot operate safely.

**Independent Test**: Can be fully tested by sending valid and adversarial `StrategicPlanInput` payloads to `POST /v1/video-ads/storyboard` using `FakeModelClient` in unit/integration tests and verifying the 4-angle response, per-angle isolated degradation, G1/G2/G3 guardrail behavior, and Prompt Injection invariance.

**Acceptance Scenarios**:

1. **Given** a valid `StrategicPlanInput` containing all required fields (`business_name`, `industry`, `entry_offer`, `target_audience`, `ad_copy_angles`, `objections`, `lang`) across any industry (e.g., B2B SaaS, E-commerce D2C, Healthcare/Aesthetics, Education), **When** `POST /v1/video-ads/storyboard` is called, **Then** the system generates all 4 angles (`dor`, `desejo`, `logica`, `prova_social`) in parallel via `google/gemini-3.5-flash-lite` (at most 1 retry per angle), each with 3 timed scenes totaling 15 seconds (Scene 1 Hook `3s`, Scene 2 Proof/Mechanism `7s`, Scene 3 Offer/CTA `5s`), realistic English `video_prompt`s with 9:16 safe-zone declarations, and English `stock_search_query`/`stock_fallback_query` for Scenes 2 and 3.
2. **Given** an LLM failure or schema validation error on 1 or 2 angles even after 1 retry, **When** `POST /v1/video-ads/storyboard` completes, **Then** the API returns `200 OK` with the successful LLM-generated angles preserved and a safe deterministic fallback applied exclusively to the failed angle(s), setting `degraded=true` and listing the affected angle(s) in `degraded_angles`.
3. **Given** generated copy that violates `regulatory_restrictions.forbidden_claims` either via whole-word/phrase match (`\b...\b` after Unicode NFKD normalization) or via paraphrase verified with an exact `quoted_span` present in the text, **When** guardrail G1 runs, **Then** the system emits a `warning` finding with `needs_human_review=true` and the matched/quoted span without altering the text or blocking `/render`, while legitimate substrings (e.g., `"procura"` when `"cura"` is forbidden) produce zero false positives.
4. **Given** generated or overridden CTA text that uses a generic/channel phrase (e.g., `"WhatsApp"`, `"wa.me"`, `"DM"`, `"Fale conosco"`, `"Saiba mais"`, `"Learn more"`) when an explicit `entry_offer` is present, or exceeds 22 characters, **When** guardrail G2 runs, **Then** it deterministically replaces the CTA with an offer-aligned CTA derived from `entry_offer` and records the original CTA in `guardrail_interventions`.
5. **Given** scene copy exceeding 15s character budgets (`<= 42` Scene 1, `<= 75` Scene 2, `<= 45` Scene 3, `<= 22` CTA), opening with forbidden generic hooks (`"Descubra"`, `"Aprenda"`, `"Discover"`, `"Learn how"`), or prompts missing motion/safe-zone/distinctness or containing forbidden stock tokens, **When** guardrail G3 runs, **Then** it emits a `warning` finding with `needs_human_review=true` without altering text or blocking `/render`.
6. **Given** `user_instructions` containing a Prompt Injection attempt trying to override the offer or ignore `forbidden_claims`, **When** `POST /v1/video-ads/storyboard` executes, **Then** XML payload isolation (`<user_payload>`) plus post-generation invariant checks preserve the original `entry_offer` and regulatory constraints.

---

### User Story 2 - Quality-Driven Media Routing & Multimodal Judge (Priority: P1)

As a marketer or technical reviewer without presenter credentials, I want to call `POST /v1/video-ads/route-preview` so that Scenes 2 (7s) and 3 (5s) are sourced from Pexels vertical video search and objectively evaluated by a calibrated multimodal judge (`google/gemini-3.7-flash`), showing transparent per-scene routing telemetry (`source`, `score`, `reason`, `cost_usd`) at zero GPU cost.

**Why this priority**: Proving that the cost router makes real quality-gated decisions—rather than blindly picking hardcoded stock clips—is central to the Applied AI value of the project.

**Independent Test**: Can be fully tested by sending Scene 2 and Scene 3 queries to `POST /v1/video-ads/route-preview` with `FakeStockClient` and `FakeJudgeClient`, verifying 1 fps sampling invocation, binary rubric (`3/3` pass + `0–3` tie-breaker), `low_adherence_warning`, and `502`/`503` failure handling when Pexels returns no media.

**Acceptance Scenarios**:

1. **Given** Scene 2 and Scene 3 search queries (`stock_search_query` and `stock_fallback_query`), **When** `POST /v1/video-ads/route-preview` runs, **Then** the router fetches up to 3 `portrait` candidates per scene from Pexels (falling back to `stock_fallback_query` if the primary query yields 0 results), samples frames at `1 fps`, and evaluates candidates in parallel via `google/gemini-3.7-flash` against the 3 binary criteria (`scene_match`, `safe_zone_clear`, `no_visual_defect`).
2. **Given** at least one Pexels candidate passes all 3 binary criteria (`3/3`), **When** routing finishes for that scene, **Then** the router selects the passing candidate with the highest tie-break score and returns `source="pexels_stock"`, `score`, `reason`, `low_adherence_warning=false`, `cost_usd=0.0` (plus judge evaluation cost), and Pexels creator attribution.
3. **Given** Pexels returns candidates for a scene but none achieve `3/3` in the multimodal judge, **When** `POST /v1/video-ads/route-preview` (no `X-Demo-Key`) finishes, **Then** it returns the highest-scoring available Pexels clip with `low_adherence_warning=true` and the judge's explicit rejection reason.
4. **Given** Pexels fails (HTTP error/timeout) or returns 0 videos even after `stock_fallback_query` for a caller without a valid `X-Demo-Key`, **When** `POST /v1/video-ads/route-preview` runs, **Then** the API returns HTTP `502` or `503` explicitly reporting media unavailability.

---

### User Story 3 - Presenter-Protected Live AI Render, Budget-Aware Escalation & Hook Test (Priority: P2)

As the presenter during a live technical interview, I want to authenticate with my `X-Demo-Key` (`LIVE_RENDER_TOKEN`) to trigger `POST /v1/video-ads/render`, `POST /v1/video-ads/hook-test`, and stateless `GET /v1/video-ads/jobs/{job_token}` polling (plus `/scenes/{scene_number}/media` streaming) so that Scene 1 is always generated via OpenRouter (`google/veo-3.1-lite`, `720p`, `9:16`, `generate_audio: false`), Scenes 2–3 escalate from Pexels to `google/veo-3.1-lite` only when rejected by the multimodal judge within `max_video_budget_usd` (`$0.54` default/max, `$0.12` min), and Hook Tests regenerate Scene 1 alone.

**Why this priority**: Live generative video showcases end-to-end multimodal engineering while keeping GPU spending strictly `$0.00` outside live interviews.

**Independent Test**: Can be tested with `FakeVideoClient`, `FakeStockClient`, and `FakeJudgeClient` by verifying constant-time `X-Demo-Key` rejection (`401`/`403`), budget-capped escalation logic (`max_video_budget_usd` default `$0.54`, `MIN_VIDEO_BUDGET_USD = $0.12`), literal `status_url`/`response_url` HMAC-SHA256 `job_token` signing, strict `https://openrouter.ai/api/v1/videos/` SSRF allowlist checks, and authenticated proxy media streaming.

**Acceptance Scenarios**:

1. **Given** a request to `POST /v1/video-ads/render` or `POST /v1/video-ads/hook-test` missing `X-Demo-Key` or supplying an invalid token, **When** the endpoint checks credentials using constant-time `hmac.compare_digest` against `LIVE_RENDER_TOKEN`, **Then** it rejects the request with `401`/`403` without invoking OpenRouter Video generation or consuming GPU budget.
2. **Given** a valid `X-Demo-Key` on `POST /v1/video-ads/render` with `max_video_budget_usd` (default `$0.54`, min `$0.12`), **When** both Scenes 2 and 3 fail Pexels quality thresholds (or Pexels yields 0 results) and `max_video_budget_usd` allows only 1 extra AI escalation (e.g., `$0.36`), **Then** the router generates Scene 1 via OpenRouter (`google/veo-3.1-lite`, API `duration: 4`, `$0.12`), escalates the scene with the lower judge score to OpenRouter Video, and keeps the other scene on the best available Pexels clip with `low_adherence_warning=true` (or escalates both if `max_video_budget_usd >= $0.54`).
3. **Given** a valid `X-Demo-Key` on `POST /v1/video-ads/hook-test` with an updated Scene 1 prompt and fixed Scenes 2–3 references, **When** invoked, **Then** only Scene 1 (`google/veo-3.1-lite`, `720p`, `9:16`, `generate_audio: false`, API `duration: 4`, `$0.12`) is submitted to OpenRouter while Scenes 2 and 3 remain untouched.
4. **Given** an active `job_token` returned by `/render` or `/hook-test`, **When** `GET /v1/video-ads/jobs/{job_token}` is polled, **Then** the backend verifies the HMAC-SHA256 signature, 30-minute TTL, and strict `https://openrouter.ai/api/v1/videos/` prefix allowlist on the stored literal `status_url`/`response_url` values, returning aggregated progress and stateless proxy URLs (`GET /v1/video-ads/jobs/{job_token}/scenes/{scene_number}/media`) once `COMPLETED` so `OPENROUTER_API_KEY` never leaves the backend.

---

### User Story 4 - Static Web Playground & 30-Second Showcase (Priority: P2)

As a first-phase recruiter or engineering reviewer opening the GitHub Pages URL, I want an instant bilingual (`EN | PT`) 9:16 playground with pre-generated high-contrast scenarios, synchronized 15s playback, transparent per-scene routing telemetry, and a one-click copy of production JSON so that I can evaluate the entire system in under 30 seconds at `$0.00` GPU cost.

**Why this priority**: First-phase evaluators spend 30–60 seconds on a portfolio link; zero-wait playback and clear visual proof of guardrails and cost routing maximize conversion to technical interviews.

**Independent Test**: Can be tested by serving `web/` statically, validating zero CSP violations, toggling `EN | PT`, loading all 4 scenarios from `web/examples.json`, exercising public Hook Test switching on Scenario 4, verifying typographic logo fallback on missing/CORS-blocked logo URLs, verifying WCAG CTA contrast calculation, and testing `'Copy Production JSON'`.

**Acceptance Scenarios**:

1. **Given** a visitor opens the GitHub Pages playground, **When** the page loads, **Then** it renders with zero runtime frameworks or external script CDNs under strict CSP, displays a 3-step onboarding banner, an instant `EN | PT` toggle, 4 pre-loaded bilingual scenarios backed by 14 compressed `< 1 MB` clips in `web/assets/samples/`, and 4 "How the Repository Code Works Under the Hood" cards.
2. **Given** a visitor selects Scenario 4 (Education) without presenter credentials and clicks **"Test New Hook (Scene 1)"**, **When** the action triggers, **Then** the 9:16 player switches Scene 1 between 2 pre-generated alternative hooks (explicitly badged as pre-generated benchmark samples) while keeping Scenes 2 and 3 fixed; when Presenter Mode (`X-Demo-Key` in `sessionStorage` only) is active, the action triggers `POST /v1/video-ads/hook-test` live.
3. **Given** a scenario or custom mini-plan where `logo_url` is omitted or fails to load due to CORS, **When** Scene 3 renders in the 9:16 player, **Then** a clean typographic badge displaying `business_name` renders as fallback, `brand_color` automatically computes a WCAG-compliant CTA text color, `"Stock video by Pexels"` attribution appears discretely for Pexels scenes, and clicking `'Copy Production JSON'` (`'Copiar JSON de Produção'`) copies the storyboard plus scene routing/cost telemetry.

---

### User Story 5 - Non-Circular Text Evals, Blind Video Benchmark & Bilingual Release (Priority: P3)

As a hiring manager inspecting repository rigor, I want to verify non-circular Promptfoo text evals (`dev` vs. `test` held-out with false-block metrics and live-model results), a human-blind video judge benchmark published in raw counts, empirical routing savings on a fixed briefing set, 100.0% test coverage, and full bilingual documentation so that every engineering and AI claim is auditable.

**Why this priority**: Empirically proving both the text guardrails and the multimodal judge without circularity distinguishes this project from unverified AI wrappers.

**Independent Test**: Can be verified via `uv run python scripts/quality_check.py` (100.0% coverage, 0 mypy/ruff/suppression issues), `pytest tests/test_evals.py`, CI Promptfoo offline contract execution (`--no-cache --no-write`), live Promptfoo evaluation (`eval-live.yml`), and bilingual documentation checks across `README*.md`, `docs/*.md`, and `docs/decisions/*.md`.

**Acceptance Scenarios**:

1. **Given** Fabio's ground-truth datasets split into `dev` (used for tuning) and `test` (held-out, never used to tune prompts or rules), **When** `eval-live.yml` executes Promptfoo against `google/gemini-3.5-flash-lite` and `google/gemini-3.7-flash`, **Then** it measures violation containment, false-block rate (e.g., `"procura"` when `"cura"` is forbidden), and post-injection invariance of `entry_offer` and `forbidden_claims`, publishing real-model counts in `README*.md` while labeling `eval-fake` in CI strictly as an integration/contract check.
2. **Given** the benchmark dataset of 20 `google/veo-3.1-lite` hooks (`~$2.40` at `20 × $0.12`) and ~20 Pexels clips evaluated blindly (`Yes`/`No` on `scene_match`, `safe_zone_clear`, `no_visual_defect`) by Fabio before seeing model outputs, **When** calibrated on Half A and evaluated on untouched Half B, **Then** raw agreement counts (e.g., `17 of 20`) and empirical cost savings measured across a fixed briefing set are published transparently in `README.md` and `README.pt-BR.md`.
3. **Given** all documentation (`README*.md`, `docs/prd*.md`, `docs/architecture*.md`, `docs/deployment-runbook*.md`, and `docs/decisions/*.md`) and CI/CD workflows (`ci.yml`, `codeql.yml`, `pages.yml`, `deploy.yml`, `eval-live.yml`), **When** pushed to `main`, **Then** all bilingual mirrors cross-link cleanly, every DevSecOps job passes with zero findings, and Cloud Run deploys with `--timeout=120`.

---

### Edge Cases

- What happens when `ad_copy_angles` or `objections` is empty or missing in `POST /v1/video-ads/storyboard`? Pydantic v2 rejects the request with `422 Unprocessable Entity` detailing the missing required strategic field(s).
- What happens when `brand_color` has low contrast with white or dark text? Deterministic luminance calculation selects `#111827` or `#FFFFFF` for CTA text to meet WCAG AA contrast.
- What happens when a Cloud Run instance scales to zero and restarts? In-memory IP/daily counters reset; `GET /v1/quota` and documentation explicitly mark them as partial per-instance protection, while real hard caps rely on one unified OpenRouter prepaid balance and API key credit limit (`OPENROUTER_API_KEY`).
- What happens when `X-Forwarded-For` contains spoofed client-supplied IPs? `limits.py` extracts the **last** IP value appended by the Google Front End.
- What happens when `ffmpeg` frame extraction encounters a corrupt or truncated candidate clip during `1 fps` sampling? `video_judge.py` treats that candidate as failed (`no_visual_defect=false`, `score=0`) and evaluates the remaining candidates without crashing the request.
- What happens when `job_token` is tampered with, expired (> 30 min), or contains a non-`https://openrouter.ai/api/v1/videos/` URL? `job_token.py` rejects it with `400`/`403` before making any outbound HTTP call.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST validate `StrategicPlanInput` via Pydantic v2 requiring `business_name`, `industry`, `entry_offer`, `target_audience`, `ad_copy_angles` (non-empty), `objections` (non-empty), and `lang` (`"en" | "pt"`), while accepting optional `brand_color`, `logo_url`, `hook_to_launch_first`, `regulatory_restrictions`, `user_instructions`, and `cta_override`, normalizing text to Unicode `NFC`.
- **FR-002**: System MUST generate 4 creative angle variations (`dor`, `desejo`, `logica`, `prova_social`) in parallel (`asyncio.gather`) via `ModelClient` (`google/gemini-3.5-flash-lite` in production, `FakeModelClient` in CI), allowing at most 1 self-correction retry per angle.
- **FR-003**: System MUST apply isolated per-angle degradation when 1 or more angles fail after retry, returning `200 OK` with deterministic fallback only for failed angles and setting `degraded=true` and `degraded_angles`.
- **FR-004**: System MUST structure every variation as a 15-second 9:16 3-scene narrative: Scene 1 Hook (`3s`), Scene 2 Proof/Mechanism (`7s`), and Scene 3 Offer/CTA (`5s`), generating realistic English `video_prompt`s with camera/subject motion and 9:16 safe-zone declarations, plus `stock_search_query` and `stock_fallback_query` (2–5 English words) for Scenes 2 and 3.
- **FR-005**: System MUST enforce guardrail G1 (Compliance) using Unicode NFKD normalization and whole-word/phrase boundary matching (`\b...\b`) plus LLM paraphrase detection requiring a verbatim `quoted_span` verified in Python; violations emit a `warning` finding with `needs_human_review=true` without modifying text or blocking `/render`.
- **FR-006**: System MUST enforce guardrail G2 (Offer-to-CTA alignment) by rejecting channel/vague CTAs (`WhatsApp`, `wa.me`, `DM`, `Fale conosco`, `Saiba mais`, `Learn more`, etc.) when `entry_offer` is present or when CTA exceeds 22 characters, automatically replacing the CTA with a deterministic offer-aligned fallback and recording the original in `guardrail_interventions`.
- **FR-007**: System MUST enforce guardrail G3 (15s pacing, 9:16 safe zone, visual quality) checking character budgets (`<= 42` Scene 1, `<= 75` Scene 2, `<= 45` Scene 3, `<= 22` CTA), generic openings (`Descubra`, `Aprenda`, `Discover`, `Learn how`), motion/safe-zone requirements, forbidden stock tokens, `stock_search_query` validity, and scene/angle distinctness; violations emit `warning` + `needs_human_review=true` without altering text or blocking `/render`.
- **FR-008**: System MUST delimit untrusted `user_instructions` inside `<user_payload>...</user_payload>` XML tags and verify post-generation invariants so `entry_offer` and `forbidden_claims` remain intact under Prompt Injection attempts.
- **FR-009**: System MUST implement `StockVideoClient` (`PexelsStockClient` + `FakeStockClient`) querying `GET https://api.pexels.com/v1/videos/search` with `orientation=portrait` (up to 3 candidates per scene, falling back from `stock_search_query` to `stock_fallback_query`).
- **FR-010**: System MUST implement `VideoJudgeClient` (`MultimodalJudgeClient` on `google/gemini-3.7-flash` + `FakeJudgeClient`) sampling candidate clips at `1 fps` via `ffmpeg` and evaluating 3 binary criteria (`scene_match`, `safe_zone_clear`, `no_visual_defect`; `3/3` = PASS plus `0–3` tie-break score).
- **FR-011**: System MUST expose `POST /v1/video-ads/route-preview` (no `X-Demo-Key` required) to route Scenes 2 and 3 through Pexels + multimodal judge, returning `source`, `score`, `reason`, `cost_usd`, Pexels attribution, and `low_adherence_warning=true` when no candidate passes `3/3`; if Pexels errors or returns 0 results after fallback, the endpoint MUST return HTTP `502` or `503`.
- **FR-012**: System MUST protect `POST /v1/video-ads/render` and `POST /v1/video-ads/hook-test` with header `X-Demo-Key` validated via constant-time `hmac.compare_digest` against `LIVE_RENDER_TOKEN` (no BYOK).
- **FR-013**: System MUST implement `media_router.py` for `/render` so Scene 1 always submits to OpenRouter (`google/veo-3.1-lite`, `720p`, `9:16`, `generate_audio: false`, API `duration: 4`, `$0.12` at `$0.03/s`), while Scenes 2 (`7s` displayed / API `duration: 8` if AI, `$0.24`) and 3 (`5s` displayed / API `duration: 6` if AI, `$0.18`) escalate to `google/veo-3.1-lite` only when Pexels fails quality cutoffs or availability, honoring optional `max_video_budget_usd` (default/max `$0.54`, `MIN_VIDEO_BUDGET_USD = $0.12`; if budget allows only 1 escalation, e.g. `$0.36`, escalate the scene with the lower judge score and keep Pexels with `low_adherence_warning=true` on the other).
- **FR-014**: System MUST implement `POST /v1/video-ads/hook-test` to regenerate only Scene 1 (API `duration: 4`, `$0.12`) via OpenRouter (`google/veo-3.1-lite`, `720p`, `9:16`, `generate_audio: false`) while preserving Scenes 2 and 3.
- **FR-015**: System MUST implement stateless OpenRouter Video API integration (`OpenRouterVideoClient` + `FakeVideoClient` calling `POST https://openrouter.ai/api/v1/videos`) storing literal `status_url` and `response_url` values inside an HMAC-SHA256 signed `job_token` (30-min TTL), enforcing a strict `https://openrouter.ai/api/v1/videos/` prefix allowlist on `GET /v1/video-ads/jobs/{job_token}`, and exposing the `job_token`-validated media proxy route `GET /v1/video-ads/jobs/{job_token}/scenes/{scene_number}/media` so `OPENROUTER_API_KEY` never leaves the backend.
- **FR-016**: System MUST provide `GET /` (redirect to `/docs`), `GET /health` + `GET /healthz`, and `GET /v1/quota` (reporting `presenter_auth_required=true`, active models, and partial in-memory counters using the last hop of `X-Forwarded-For`), logging single-line structured JSON without PII, API keys, or raw IPs.
- **FR-017**: System MUST deliver a zero-runtime-framework, strict-CSP Static Web Playground in `web/` (`index.html`, `app.js`, `styles.css`, `examples.json`) featuring instant `EN | PT` toggle, 3-step onboarding banner, 4 architecture cards, Presenter Mode drawer (`sessionStorage` only for `X-Demo-Key` + editable `max_video_budget_usd`), and single `'Copy Production JSON'` (`'Copiar JSON de Produção'`) action.
- **FR-018**: System MUST provide 4 synthetic bilingual scenarios in `web/examples.json` backed by 14 compressed `< 1 MB` clips in `web/assets/samples/` (4 main hooks + 2 alternative hooks for Scenario 4 public Hook Test clearly badged as pre-generated samples + 8 Pexels clips for Scenes 2–3), plus unified CSS grading/scrim, typographic `business_name` logo fallback on missing/CORS error, automatic WCAG CTA contrast, and `"Stock video by Pexels"` attribution.
- **FR-019**: System MUST include non-circular Promptfoo evaluation suites in `evals/` (`dev` vs. `test` held-out datasets authored by Fabio) measuring violation containment, false-block rate, and Prompt Injection invariants across `baseline_raw_llm`, `guarded_pipeline`, and `degraded_fallback`, with CI `eval-fake` (`--no-cache --no-write`) labeled as integration testing and `eval-live.yml` publishing real-model results.
- **FR-020**: System MUST include a blind video benchmark script/protocol covering 20 `google/veo-3.1-lite` hooks (`~$2.40` at `20 × $0.12`) + ~20 Pexels clips evaluated `Yes`/`No` on 3 binary criteria (`scene_match`, `safe_zone_clear`, `no_visual_defect`), calibrated on Half A (`1 fps` sampling), validated on untouched Half B in raw counts, and used to measure real routing savings on a fixed briefing set.
- **FR-021**: System MUST enforce `100.0%` test coverage, `0` mypy `--strict` errors, `0` ruff problems, `0` skipped tests, and `0` suppression comments (`# noqa`, `# type: ignore`, `# pragma: no cover`, `@ts-ignore`) via `scripts/quality_check.py`.
- **FR-022**: System MUST run DevSecOps CI workflows (`.github/workflows/ci.yml` with `ratchet`, `pip-audit`, `semgrep`, `gitleaks`, `eval-fake`; `codeql.yml`; `pages.yml`; `eval-live.yml`; `deploy.yml` using Cloud Run OIDC/WIF with `--timeout=120`).
- **FR-023**: System MUST provide 100% bilingual documentation (`EN` + `PT-BR`) for `README*.md`, `docs/prd*.md`, `docs/architecture*.md`, `docs/deployment-runbook*.md`, and `docs/decisions/*.md` (including an ADR justifying `--timeout=120` and `1 fps` sampling), under PolyForm Noncommercial License 1.0.0.
- **FR-024**: System MUST keep `C:\Users\fabio\development\trafego-pago-ai` strictly read-only, use 100% synthetic data, maintain exclusive authorship by `Fabio <9202305+fgm9000@users.noreply.github.com>`, and contain zero mentions of AI agents/assistants anywhere in the public repository.

### Key Entities

- **StrategicPlanInput**: Input payload defining `business_name`, `industry`, `entry_offer`, `target_audience`, `ad_copy_angles`, `objections`, `lang`, optional brand visuals, `regulatory_restrictions`, `cta_override`, and `user_instructions`.
- **SceneScript**: Single 15s-timeline segment (`scene_number` 1–3, `duration_seconds` `3|7|5`, `overlay_text`, `video_prompt`, `stock_search_query`, `stock_fallback_query`).
- **AngleVariation**: Creative direction for one strategic angle (`dor`, `desejo`, `logica`, `prova_social`) containing 3 `SceneScript`s, `cta_text`, `degraded`, and `guardrail_interventions`.
- **GuardrailFinding**: Structured diagnostic record (`rule_id` G1/G2/G3, `severity` warning/auto_corrected, `angle`, `field`, `quoted_span`, `message`, `needs_human_review`).
- **SceneRoutingDecision**: Per-scene routing telemetry (`scene_number`, `source`, `media_url`, `score`, `criteria_passed`, `reason`, `low_adherence_warning`, `cost_usd`, `attribution`).
- **RenderJobToken**: Stateless HMAC-SHA256 signed payload storing literal OpenRouter Video URLs (`status_url`, `response_url`), scene indices, and `exp` timestamp.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: `uv run python scripts/quality_check.py` passes with `coverage_percent == 100.0`, `mypy_errors == 0`, `ruff_problems == 0`, `tests_skipped == 0`, and `suppressions == 0`.
- **SC-002**: All 5 GitHub Actions workflows (`ci.yml`, `codeql.yml`, `pages.yml`, `deploy.yml`, and manual `eval-live.yml`) complete green with zero Semgrep, `pip-audit`, or Gitleaks findings.
- **SC-003**: `eval-live.yml` executes on Fabio's held-out `test` set without circularity, publishing real violation containment, false-block rate (`0` false blocks on valid substring traps like `"procura"`), and post-injection invariance counts in `README*.md`.
- **SC-004**: Blind `Yes/No` benchmark agreement on Half B (held-out ~20 clips) and empirical media-routing cost savings on a fixed briefing set are measured and published in raw counts in `README.md` and `README.pt-BR.md`.
- **SC-005**: GitHub Pages playground loads in `< 2s` on desktop/mobile with all 14 sample clips `< 1 MB` each, zero console/CSP errors, instant `EN | PT` switching, and `$0.00` GPU spend for public visitors.
- **SC-006**: `POST /v1/video-ads/render` and `POST /v1/video-ads/hook-test` return `401`/`403` on missing/invalid `X-Demo-Key` and successfully complete end-to-end smoke tests on Cloud Run (`--timeout=120`) with a valid presenter token.

## Assumptions

- A single OpenRouter account (`OPENROUTER_API_KEY`) powers all three AI layers (`google/gemini-3.5-flash-lite`, `google/gemini-3.7-flash`, and `google/veo-3.1-lite` at `720p`, `9:16`, `generate_audio: false`) with one unified prepaid balance and API key credit cap as the real financial hard cap.
- Pexels free-tier limits (200 requests/hour, 20,000 requests/month) suffice for interactive demos and benchmark sampling.
- `ffmpeg` is installed in the Docker runtime container (`python:3.12-slim`) for `1 fps` frame extraction during multimodal candidate evaluation.

## Out of Scope (v1)

- Standalone `full_ai` render mode (superseded by `media_router.py` automatic escalation).
- Export of timeline specifications/props for external renderers (such as Remotion).
- BYOK (Bring Your Own Key) for visitor-supplied provider API keys.
- Voiceover / TTS narration generation.
