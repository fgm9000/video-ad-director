const DATA_URL = "data/scenarios.json";
const STORAGE_LANG_KEY = "vad_playground_lang";
const TOTAL_AD_SECONDS = 15;

const I18N = {
  en: {
    appTitle: "Video Ad Director",
    appBadge: "9:16 Hybrid Studio",
    appSubtitle: "15s vertical ad routing, safe-zone framing & multimodal judge telemetry",
    headerBenchmarkPill: "36/40 judged • 30.56% saved",
    pocTitle: "About This PoC",
    pocLead:
      "A cost-aware creative director that pairs 3s generative AI hooks with multimodal-audited free stock footage for 15s 9:16 vertical ads.",
    pocProblemTitle: "1. The Problem",
    pocProblemBody:
      "Full-AI 15s vertical video ads cost ~$0.54/ad, suffer from generative artifacts, and place subjects behind Reels/TikTok/Shorts 25% top and 35% bottom UI dead zones.",
    pocSolutionTitle: "2. Hybrid Routing + 1 fps Judge",
    pocSolutionBody:
      "Scene 1 (3s hook) uses Veo 3.1 Lite (~$0.12). Scenes 2 & 3 (7s + 5s) try free Pexels portrait clips ($0.00) audited at 1 fps by Gemini 3.5 Flash Lite on 3 binary gates, escalating to paid AI only when stock fails.",
    pocExploreTitle: "3. What You Can Test Here",
    pocExploreBody:
      "Switch across 4 benchmark campaigns, toggle Safe Zones (25% / 35%), compare Hook A/B/C in Scenario 4, and inspect real multimodal verdicts and empirical cost savings.",
    hookTestLabel: "Hook Test:",
    videoLoadError: "Unable to load sample clip.",
    guideTop: "Top 25% — Hook Overlay",
    guideMiddle: "Middle 40% — Primary Subject",
    guideBottom: "Bottom 35% — Offer & CTA",
    playBtn: "Play",
    pauseBtn: "Pause",
    replayBtn: "Replay",
    safeZonesToggle: "Show Safe Zones (25% / 35%)",
    scenariosHeading: "Campaign Scenarios",
    scenariosSub: "4 verified 15s runs",
    promptLabel: "Scene Video Prompt",
    attributionLabel: "Stock Attribution",
    judgeVerdictHeading: "Multimodal Judge Verdict",
    guardrailTitle: "Compliance Guardrails Enforced",
    benchmarkHeading: "Cost & Benchmark Summary",
    benchmarkEmpiricalBadge: "Empirical Run Counts",
    metricFullAiLabel: "Full-AI Baseline (4 ads)",
    metricFullAiSub: "$0.54 / ad",
    metricHybridLabel: "Hybrid Routing (Observed)",
    metricActiveCostLabel: "Selected Ad Routing",
    metricHumanLabel: "Human-vs-Judge Agreement",
    humanReviewValue: "24/36 overall • 33/36 defects",
    metricHumanSub: "Half A 13/20 • Half B 11/16 • 0 false negatives",
    connectApiHeading: "Connect Local API",
    optionalBadge: "Optional",
    apiHelpText: "Test a locally running FastAPI backend without leaving the static playground.",
    apiBaseUrlLabel: "Local API Base URL",
    apiBusinessLabel: "business_name",
    apiIndustryLabel: "industry",
    apiOfferLabel: "entry_offer",
    apiLangLabel: "lang",
    apiSubmitBtn: "Test POST /v1/render-plan",
    sceneTitle: (num, dur) => `Scene ${num} of 3 • ${dur}s`,
    sceneShort: (num, dur) => `Scene ${num} (${dur}s)`,
    sourceAi: "Veo 3.1 Lite AI",
    sourceStock: "Pexels Portrait Stock",
    sourceAiShort: "AI Video",
    sourceStockShort: "Pexels",
    hookTestTag: "Hook A/B/C",
    guardrailTag: "Guardrails",
    vsFullAi: (val) => `vs $${val.toFixed(2)} full AI`,
    savingsLine: (usd, pct) => `$${usd.toFixed(2)} saved (${pct.toFixed(2)}%)`,
    escalationStock: (usd) =>
      `Flagged by judge -> Escalated to AI generation (+$${usd.toFixed(2)})`,
    escalationDefect: "Defect flagged by multimodal judge (2/3 checks passed)",
    stockPassNote: "Passed all 3 judge checks — $0.00 stock cost retained",
    empiricalCounts: (s) => [
      `${s.total_completed}/${s.total_planned} clips generated & judged (${s.ai_completed} AI + ${s.stock_completed} Pexels)`,
      `${s.ai_judge_pass}/${s.ai_completed} AI hooks passed 3/3`,
      `${s.stock_judge_pass}/${s.stock_completed} Pexels clips passed 3/3`,
      `Blind human agreement (n=${s.human_labeled_count}): ${s.human_overall_agree}/${s.human_labeled_count} overall (Half A ${s.half_a.overall}/${s.half_a.n}, Half B ${s.half_b.overall}/${s.half_b.n}), ${s.human_no_defect_agree}/${s.human_labeled_count} defects, ${s.human_false_negatives} false negatives`
    ],
    apiSending: "Sending POST request...",
    apiOfflineTitle: "Local server unreachable or offline",
    apiOfflineBody: (url, msg) =>
      `Could not connect to ${url}/v1/render-plan (${msg}).\n\nStart your local FastAPI server (e.g. uvicorn video_ad_director.api:app --reload --port 8000) and verify CORS allows this origin.`,
    apiHttpError: (status) => `HTTP ${status} from local API`,
    apiSuccess: (status) => `HTTP ${status} OK`
  },
  pt: {
    appTitle: "Video Ad Director",
    appBadge: "Estúdio Híbrido 9:16",
    appSubtitle: "Roteamento de anúncios verticais de 15s, zonas seguras e telemetria do juiz multimodal",
    headerBenchmarkPill: "36/40 avaliados • 30,56% economia",
    pocTitle: "Propósito desta PoC",
    pocLead:
      "Um diretor criativo híbrido que combina ganchos de 3s gerados por IA com vídeos gratuitos de banco auditados por um juiz multimodal para anúncios 9:16 de 15s.",
    pocProblemTitle: "1. O Problema",
    pocProblemBody:
      "Gerar anúncios verticais de 15s 100% em vídeo de IA custa ~$0.54/anúncio, sofre com artefatos visuais e coloca texto ou rostos sob as zonas mortas de 25% (topo) e 35% (base) do Reels/TikTok/Shorts.",
    pocSolutionTitle: "2. Roteamento Híbrido + Juiz 1 fps",
    pocSolutionBody:
      "A Cena 1 (hook de 3s) usa Veo 3.1 Lite (~$0.12). As Cenas 2 e 3 (7s + 5s) buscam clipes verticais gratuitos no Pexels ($0.00) auditados a 1 fps pelo Gemini 3.5 Flash Lite em 3 critérios binários, escalando para IA só se falhar.",
    pocExploreTitle: "3. O que Testar Aqui",
    pocExploreBody:
      "Alterne entre 4 campanhas reais do benchmark, ative as Zonas Seguras (25% / 35%), compare o Teste de Hook A/B/C no Cenário 4 e inspecione o veredito real do juiz e a economia observada.",
    hookTestLabel: "Teste de Hook:",
    videoLoadError: "Não foi possível carregar o clipe de amostra.",
    guideTop: "Topo 25% — Texto do Hook",
    guideMiddle: "Centro 40% — Sujeito Principal",
    guideBottom: "Base 35% — Oferta e CTA",
    playBtn: "Reproduzir",
    pauseBtn: "Pausar",
    replayBtn: "Reiniciar",
    safeZonesToggle: "Mostrar Zonas Seguras (25% / 35%)",
    scenariosHeading: "Cenários de Campanha",
    scenariosSub: "4 execuções verificadas de 15s",
    promptLabel: "Prompt de Vídeo da Cena",
    attributionLabel: "Crédito do Banco de Vídeo",
    judgeVerdictHeading: "Veredito do Juiz Multimodal",
    guardrailTitle: "Regras de Conformidade Aplicadas",
    benchmarkHeading: "Resumo de Custo e Benchmark",
    benchmarkEmpiricalBadge: "Contagens Empíricas Reais",
    metricFullAiLabel: "Linha de Base Full-AI (4 anúncios)",
    metricFullAiSub: "$0.54 / anúncio",
    metricHybridLabel: "Roteamento Híbrido (Observado)",
    metricActiveCostLabel: "Custo do Anúncio Selecionado",
    metricHumanLabel: "Concordância Humano vs. Juiz",
    humanReviewValue: "24/36 geral • 33/36 defeitos",
    metricHumanSub: "Metade A 13/20 • Metade B 11/16 • 0 falsos negativos",
    connectApiHeading: "Conectar API Local",
    optionalBadge: "Opcional",
    apiHelpText: "Teste um backend FastAPI local sem sair do playground estático.",
    apiBaseUrlLabel: "URL Base da API Local",
    apiBusinessLabel: "business_name",
    apiIndustryLabel: "industry",
    apiOfferLabel: "entry_offer",
    apiLangLabel: "lang",
    apiSubmitBtn: "Testar POST /v1/render-plan",
    sceneTitle: (num, dur) => `Cena ${num} de 3 • ${dur}s`,
    sceneShort: (num, dur) => `Cena ${num} (${dur}s)`,
    sourceAi: "Veo 3.1 Lite AI",
    sourceStock: "Pexels Stock Vertical",
    sourceAiShort: "Vídeo AI",
    sourceStockShort: "Pexels",
    hookTestTag: "Teste Hook A/B/C",
    guardrailTag: "Guardrails",
    vsFullAi: (val) => `vs $${val.toFixed(2)} full AI`,
    savingsLine: (usd, pct) => `$${usd.toFixed(2)} economizados (${pct.toFixed(2)}%)`,
    escalationStock: (usd) =>
      `Sinalizado pelo juiz -> Escalado para geração AI (+$${usd.toFixed(2)})`,
    escalationDefect: "Defeito sinalizado pelo juiz multimodal (2/3 critérios)",
    stockPassNote: "Aprovado nos 3 critérios — custo $0.00 de stock mantido",
    empiricalCounts: (s) => [
      `${s.total_completed}/${s.total_planned} clipes gerados e julgados (${s.ai_completed} AI + ${s.stock_completed} Pexels)`,
      `${s.ai_judge_pass}/${s.ai_completed} hooks AI aprovados 3/3`,
      `${s.stock_judge_pass}/${s.stock_completed} clipes Pexels aprovados 3/3`,
      `Concordância humana cega (n=${s.human_labeled_count}): ${s.human_overall_agree}/${s.human_labeled_count} geral (Metade A ${s.half_a.overall}/${s.half_a.n}, Metade B ${s.half_b.overall}/${s.half_b.n}), ${s.human_no_defect_agree}/${s.human_labeled_count} defeitos, ${s.human_false_negatives} falsos negativos`
    ],
    apiSending: "Enviando requisição POST...",
    apiOfflineTitle: "Servidor local inacessível ou offline",
    apiOfflineBody: (url, msg) =>
      `Não foi possível conectar a ${url}/v1/render-plan (${msg}).\n\nInicie seu servidor FastAPI local (ex.: uvicorn video_ad_director.api:app --reload --port 8000) e verifique se o CORS permite esta origem.`,
    apiHttpError: (status) => `HTTP ${status} da API local`,
    apiSuccess: (status) => `HTTP ${status} OK`
  }
};

const state = {
  data: null,
  lang: loadInitialLang(),
  scenarioIndex: 0,
  sceneIndex: 0,
  hookVariant: "A",
  isPlaying: false,
  showSafeZones: false
};

const els = {};

function loadInitialLang() {
  try {
    const saved = localStorage.getItem(STORAGE_LANG_KEY);
    return saved === "pt" ? "pt" : "en";
  } catch {
    return "en";
  }
}

function saveLang(lang) {
  try {
    localStorage.setItem(STORAGE_LANG_KEY, lang);
  } catch {
    // Ignore storage failures in restricted browsing contexts.
  }
}

function t(key, ...args) {
  const dict = I18N[state.lang] || I18N.en;
  const value = dict[key] ?? I18N.en[key];
  return typeof value === "function" ? value(...args) : value;
}

function formatBytesKB(bytes) {
  return `${(bytes / 1024).toFixed(1)} KB (${bytes.toLocaleString("en-US")} B)`;
}

function formatSeconds(sec) {
  const clamped = Math.max(0, Math.floor(sec));
  const padded = String(clamped).padStart(2, "0");
  return `00:${padded}`;
}

function getActiveScenario() {
  return state.data.scenarios[state.scenarioIndex];
}

function getActiveScenes() {
  const scenario = getActiveScenario();
  if (!scenario.hook_variants || scenario.hook_variants.length === 0) {
    return scenario.scenes;
  }
  const hookObj =
    scenario.hook_variants.find((h) => h.variant === state.hookVariant) ||
    scenario.hook_variants[0];
  return [hookObj, ...scenario.scenes.slice(1)];
}

function getActiveScene() {
  return getActiveScenes()[state.sceneIndex];
}

function verdictPassCount(verdict) {
  return (
    (verdict.scene_match ? 1 : 0) +
    (verdict.safe_zone_clear ? 1 : 0) +
    (verdict.no_visual_defect ? 1 : 0)
  );
}

function verdictStatusClass(verdict) {
  const count = verdictPassCount(verdict);
  if (count === 3) return "pass";
  if (count === 2) return "warn";
  return "fail";
}

function svgPlayIcon() {
  return '<svg viewBox="0 0 24 24" width="15" height="15" fill="currentColor" aria-hidden="true"><polygon points="6,4 20,12 6,20"></polygon></svg>';
}

function svgPauseIcon() {
  return '<svg viewBox="0 0 24 24" width="15" height="15" fill="currentColor" aria-hidden="true"><rect x="6" y="4" width="4" height="16"></rect><rect x="14" y="4" width="4" height="16"></rect></svg>';
}

function svgCheckIcon(ok) {
  if (ok) {
    return '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"></polyline></svg>';
  }
  return '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>';
}

function cacheElements() {
  els.langBtns = document.querySelectorAll(".lang-btn");
  els.stageBrandDot = document.getElementById("stage-brand-dot");
  els.stageBrandName = document.getElementById("stage-brand-name");
  els.stageIndustryPill = document.getElementById("stage-industry-pill");
  els.hookSwitcher = document.getElementById("hook-switcher");
  els.hookPills = document.getElementById("hook-pills");
  els.progressBar = document.getElementById("story-progress-bar");
  els.video = document.getElementById("ad-video");
  els.videoError = document.getElementById("video-error-banner");
  els.overlayHookText = document.getElementById("overlay-hook-text");
  els.overlayOfferText = document.getElementById("overlay-offer-text");
  els.overlayCtaBtn = document.getElementById("overlay-cta-btn");
  els.safeZoneGuides = document.getElementById("safe-zone-guides");
  els.playPauseBtn = document.getElementById("play-pause-btn");
  els.playPauseIcon = document.getElementById("play-pause-icon");
  els.playPauseLabel = document.getElementById("play-pause-label");
  els.replayBtn = document.getElementById("replay-btn");
  els.safeZoneToggle = document.getElementById("safe-zone-toggle");
  els.timecodeReadout = document.getElementById("timecode-readout");
  els.sceneStepper = document.getElementById("scene-stepper");
  els.scenarioGrid = document.getElementById("scenario-grid");
  els.inspectorSceneTitle = document.getElementById("inspector-scene-title");
  els.inspectorSlotId = document.getElementById("inspector-slot-id");
  els.inspectorSourceBadge = document.getElementById("inspector-source-badge");
  els.inspectorSizeBadge = document.getElementById("inspector-size-badge");
  els.guardrailBox = document.getElementById("guardrail-box");
  els.guardrailClaims = document.getElementById("guardrail-claims");
  els.inspectorPrompt = document.getElementById("inspector-prompt");
  els.attributionBlock = document.getElementById("attribution-block");
  els.inspectorAttribution = document.getElementById("inspector-attribution");
  els.verdictScorePill = document.getElementById("verdict-score-pill");
  els.verdictChecks = document.getElementById("verdict-checks");
  els.verdictReason = document.getElementById("verdict-reason");
  els.escalationBanner = document.getElementById("escalation-banner");
  els.metricFullAi = document.getElementById("metric-full-ai");
  els.metricHybrid = document.getElementById("metric-hybrid");
  els.metricSavingsSub = document.getElementById("metric-savings-sub");
  els.metricActiveCost = document.getElementById("metric-active-cost");
  els.metricActiveCompare = document.getElementById("metric-active-compare");
  els.empiricalList = document.getElementById("empirical-list");
  els.apiForm = document.getElementById("api-test-form");
  els.apiBaseUrl = document.getElementById("api-base-url");
  els.apiBusinessName = document.getElementById("api-business-name");
  els.apiIndustry = document.getElementById("api-industry");
  els.apiEntryOffer = document.getElementById("api-entry-offer");
  els.apiLang = document.getElementById("api-lang");
  els.apiStatusBox = document.getElementById("api-status-box");
  els.apiStatusLabel = document.getElementById("api-status-label");
  els.apiResponsePre = document.getElementById("api-response-pre");
}

function applyStaticTranslations() {
  document.documentElement.lang = state.lang === "pt" ? "pt-BR" : "en";
  els.langBtns.forEach((btn) => {
    btn.setAttribute("aria-pressed", btn.dataset.lang === state.lang ? "true" : "false");
  });
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.dataset.i18n;
    const translated = t(key);
    if (typeof translated === "string") {
      el.textContent = translated;
    }
  });
}

function updatePlayButtonUI() {
  els.playPauseIcon.innerHTML = state.isPlaying ? svgPauseIcon() : svgPlayIcon();
  els.playPauseLabel.textContent = state.isPlaying ? t("pauseBtn") : t("playBtn");
}

function updateSafeZonesUI() {
  els.safeZoneGuides.classList.toggle("visible", state.showSafeZones);
  els.safeZoneToggle.setAttribute("aria-pressed", state.showSafeZones ? "true" : "false");
}

function renderProgressBar() {
  const scenes = getActiveScenes();
  els.progressBar.innerHTML = "";
  scenes.forEach((scene, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "progress-segment";
    btn.style.flex = String(scene.duration_seconds);
    btn.setAttribute("aria-label", t("sceneShort", scene.scene_number, scene.duration_seconds));

    const fill = document.createElement("span");
    fill.className = "progress-segment-fill";
    fill.dataset.segmentIndex = String(idx);
    if (idx < state.sceneIndex) {
      fill.style.width = "100%";
    }
    btn.appendChild(fill);
    btn.addEventListener("click", () => selectScene(idx, true));
    els.progressBar.appendChild(btn);
  });
}

function updateProgressReadout(sceneElapsed = 0) {
  const scenes = getActiveScenes();
  let priorSeconds = 0;
  for (let i = 0; i < state.sceneIndex; i += 1) {
    priorSeconds += scenes[i].duration_seconds;
  }
  const activeScene = scenes[state.sceneIndex];
  const clampedElapsed = Math.min(sceneElapsed, activeScene.duration_seconds);
  const totalElapsed = Math.min(priorSeconds + clampedElapsed, TOTAL_AD_SECONDS);
  els.timecodeReadout.textContent = `${formatSeconds(totalElapsed)} / ${formatSeconds(TOTAL_AD_SECONDS)}`;

  const fills = els.progressBar.querySelectorAll(".progress-segment-fill");
  fills.forEach((fill, idx) => {
    if (idx < state.sceneIndex) {
      fill.style.width = "100%";
    } else if (idx > state.sceneIndex) {
      fill.style.width = "0%";
    } else {
      const pct = Math.min(100, (clampedElapsed / activeScene.duration_seconds) * 100);
      fill.style.width = `${pct.toFixed(1)}%`;
    }
  });
}

function renderHookSwitcher() {
  const scenario = getActiveScenario();
  if (!scenario.hook_variants || scenario.hook_variants.length === 0) {
    els.hookSwitcher.hidden = true;
    return;
  }

  els.hookSwitcher.hidden = false;
  els.hookPills.innerHTML = "";
  scenario.hook_variants.forEach((variantObj) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `hook-pill-btn${variantObj.variant === state.hookVariant ? " active" : ""}`;
    const passCount = verdictPassCount(variantObj.judge_verdict);
    btn.innerHTML = `<span>Hook ${variantObj.variant}</span><span class="hook-score-tag">${passCount}/3</span>`;
    btn.addEventListener("click", () => {
      state.hookVariant = variantObj.variant;
      state.sceneIndex = 0;
      renderAll({ autoPlay: state.isPlaying, reloadVideo: true });
    });
    els.hookPills.appendChild(btn);
  });
}

function renderSceneStepper() {
  const scenes = getActiveScenes();
  els.sceneStepper.innerHTML = "";
  scenes.forEach((scene, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `scene-step-btn${idx === state.sceneIndex ? " active" : ""}`;
    const isAi = scene.source === "openrouter_video";
    const statusCls = verdictStatusClass(scene.judge_verdict);
    const sourceLabel = isAi ? t("sourceAiShort") : t("sourceStockShort");

    btn.innerHTML = `
      <span class="scene-step-top">
        <span>${t("sceneShort", scene.scene_number, scene.duration_seconds)}</span>
        <span class="verdict-dot ${statusCls}"></span>
      </span>
      <span class="scene-step-sub">${sourceLabel} • $${scene.cost_usd.toFixed(2)}</span>
    `;
    btn.addEventListener("click", () => selectScene(idx, true));
    els.sceneStepper.appendChild(btn);
  });
}

function renderScenarioCards() {
  els.scenarioGrid.innerHTML = "";
  state.data.scenarios.forEach((scenario, idx) => {
    const card = document.createElement("button");
    card.type = "button";
    card.className = `scenario-card${idx === state.scenarioIndex ? " active" : ""}`;

    const isSameAsFull = scenario.hybrid_cost_usd >= scenario.full_ai_cost_usd;
    const tagText = scenario.hook_variants
      ? t("hookTestTag")
      : scenario.guardrails
        ? t("guardrailTag")
        : "";

    card.innerHTML = `
      <div class="scenario-card-top">
        <span class="scenario-brand">
          <span class="brand-dot" style="background:${scenario.brand_color}"></span>
          <span>${scenario.brand}</span>
        </span>
        <span class="scenario-cost-pill${isSameAsFull ? " neutral" : ""}">
          $${scenario.hybrid_cost_usd.toFixed(2)}
        </span>
      </div>
      <div class="scenario-meta-row">
        <span>${scenario.industry[state.lang]} • ${t("vsFullAi", scenario.full_ai_cost_usd)}</span>
        ${tagText ? `<span class="scenario-tag">${tagText}</span>` : ""}
      </div>
    `;
    card.addEventListener("click", () => {
      state.scenarioIndex = idx;
      state.sceneIndex = 0;
      state.hookVariant = "A";
      state.isPlaying = false;
      renderAll({ autoPlay: false, reloadVideo: true });
    });
    els.scenarioGrid.appendChild(card);
  });
}

function renderStageOverlays() {
  const scenario = getActiveScenario();
  const scene = getActiveScene();

  document.documentElement.style.setProperty("--accent", scenario.brand_color);
  els.stageBrandDot.style.background = scenario.brand_color;
  els.stageBrandName.textContent = scenario.brand;
  els.stageIndustryPill.textContent = scenario.industry[state.lang];

  const overlayCopy = state.lang === "pt" ? scene.overlay_text_pt : scene.overlay_text;
  els.overlayHookText.textContent = overlayCopy;
  els.overlayOfferText.textContent = scenario.offer[state.lang];
  els.overlayCtaBtn.textContent = scenario.cta[state.lang];
  els.overlayCtaBtn.style.background = scenario.brand_color;
}

function renderInspector() {
  const scenario = getActiveScenario();
  const scene = getActiveScene();
  const isAi = scene.source === "openrouter_video";

  els.inspectorSceneTitle.textContent = t("sceneTitle", scene.scene_number, scene.duration_seconds);
  els.inspectorSlotId.textContent = scene.slot;

  els.inspectorSourceBadge.textContent = isAi ? t("sourceAi") : t("sourceStock");
  els.inspectorSourceBadge.className = `source-badge ${isAi ? "ai" : "stock"}`;
  els.inspectorSizeBadge.textContent = formatBytesKB(scene.compressed_bytes);

  if (scenario.guardrails && scenario.guardrails.forbidden_claims?.length) {
    els.guardrailBox.hidden = false;
    els.guardrailClaims.innerHTML = scenario.guardrails.forbidden_claims
      .map((claim) => `<span class="claim-chip">${claim}</span>`)
      .join("");
  } else {
    els.guardrailBox.hidden = true;
  }

  els.inspectorPrompt.textContent = scene.video_prompt;

  if (scene.attribution) {
    els.attributionBlock.hidden = false;
    els.inspectorAttribution.textContent = scene.attribution;
  } else {
    els.attributionBlock.hidden = true;
  }

  const verdict = scene.judge_verdict;
  const statusCls = verdictStatusClass(verdict);
  els.verdictScorePill.textContent = `${verdict.tie_break_score}/3`;
  els.verdictScorePill.className = `tie-score-pill ${statusCls}`;

  const checks = [
    ["scene_match", verdict.scene_match],
    ["safe_zone_clear", verdict.safe_zone_clear],
    ["no_visual_defect", verdict.no_visual_defect]
  ];
  els.verdictChecks.innerHTML = checks
    .map(
      ([label, ok]) =>
        `<span class="check-chip ${ok ? "true" : "false"}">${svgCheckIcon(ok)}<span>${label}: ${String(ok)}</span></span>`
    )
    .join("");

  els.verdictReason.textContent = verdict.reason;

  const passedAllThree = verdictPassCount(verdict) === 3;
  if (!isAi && !passedAllThree && (scene.escalated_cost_usd ?? 0) > 0) {
    els.escalationBanner.hidden = false;
    els.escalationBanner.textContent = t("escalationStock", scene.escalated_cost_usd);
  } else if (isAi && !passedAllThree) {
    els.escalationBanner.hidden = false;
    els.escalationBanner.textContent = t("escalationDefect");
  } else {
    els.escalationBanner.hidden = true;
  }
}

function renderBenchmarkSummary() {
  const summary = state.data.benchmark_summary;
  const scenario = getActiveScenario();

  els.metricFullAi.textContent = `$${summary.full_ai_4_ads_usd.toFixed(2)}`;
  els.metricHybrid.textContent = `$${summary.hybrid_4_ads_usd.toFixed(2)}`;
  els.metricSavingsSub.textContent = t("savingsLine", summary.savings_usd, summary.savings_pct);
  els.metricActiveCost.textContent = `$${scenario.hybrid_cost_usd.toFixed(2)}`;
  els.metricActiveCompare.textContent = t("vsFullAi", scenario.full_ai_cost_usd);

  els.empiricalList.innerHTML = t("empiricalCounts", summary)
    .map((line) => `<li>${line}</li>`)
    .join("");
}

function loadSceneMedia({ autoPlay = false } = {}) {
  const scene = getActiveScene();
  els.videoError.hidden = true;

  if (els.video.dataset.loadedSrc !== scene.video_src) {
    els.video.pause();
    els.video.src = scene.video_src;
    els.video.dataset.loadedSrc = scene.video_src;
    els.video.load();
  }

  els.video.currentTime = 0;
  updateProgressReadout(0);

  if (autoPlay) {
    state.isPlaying = true;
    updatePlayButtonUI();
    els.video.play().catch(() => {
      state.isPlaying = false;
      updatePlayButtonUI();
    });
  } else {
    els.video.pause();
    state.isPlaying = false;
    updatePlayButtonUI();
  }
}

function selectScene(index, autoPlay) {
  state.sceneIndex = index;
  renderProgressBar();
  renderStageOverlays();
  renderSceneStepper();
  renderInspector();
  loadSceneMedia({ autoPlay });
}

function advanceSceneOrFinish() {
  const scenes = getActiveScenes();
  if (state.sceneIndex < scenes.length - 1) {
    selectScene(state.sceneIndex + 1, true);
  } else {
    els.video.pause();
    state.isPlaying = false;
    updatePlayButtonUI();
    updateProgressReadout(scenes[state.sceneIndex].duration_seconds);
  }
}

function renderAll({ autoPlay = false, reloadVideo = true } = {}) {
  applyStaticTranslations();
  updatePlayButtonUI();
  updateSafeZonesUI();
  renderHookSwitcher();
  renderProgressBar();
  renderStageOverlays();
  renderSceneStepper();
  renderScenarioCards();
  renderInspector();
  renderBenchmarkSummary();

  if (reloadVideo) {
    loadSceneMedia({ autoPlay });
  } else {
    updateProgressReadout(els.video.currentTime || 0);
  }
}

function bindEvents() {
  els.langBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      const nextLang = btn.dataset.lang === "pt" ? "pt" : "en";
      if (nextLang !== state.lang) {
        state.lang = nextLang;
        saveLang(nextLang);
        renderAll({ autoPlay: state.isPlaying, reloadVideo: false });
      }
    });
  });

  els.playPauseBtn.addEventListener("click", () => {
    if (state.isPlaying) {
      els.video.pause();
      state.isPlaying = false;
      updatePlayButtonUI();
      return;
    }
    const scenes = getActiveScenes();
    const activeScene = scenes[state.sceneIndex];
    if (
      state.sceneIndex === scenes.length - 1 &&
      els.video.currentTime >= activeScene.duration_seconds - 0.05
    ) {
      selectScene(0, true);
      return;
    }
    state.isPlaying = true;
    updatePlayButtonUI();
    els.video.play().catch(() => {
      state.isPlaying = false;
      updatePlayButtonUI();
    });
  });

  els.replayBtn.addEventListener("click", () => {
    selectScene(0, true);
  });

  els.safeZoneToggle.addEventListener("click", () => {
    state.showSafeZones = !state.showSafeZones;
    updateSafeZonesUI();
  });

  els.video.addEventListener("timeupdate", () => {
    const activeScene = getActiveScene();
    updateProgressReadout(els.video.currentTime);
    if (state.isPlaying && els.video.currentTime >= activeScene.duration_seconds) {
      advanceSceneOrFinish();
    }
  });

  els.video.addEventListener("ended", () => {
    if (state.isPlaying) {
      advanceSceneOrFinish();
    }
  });

  els.video.addEventListener("error", () => {
    els.videoError.hidden = false;
    state.isPlaying = false;
    updatePlayButtonUI();
  });

  els.apiForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const baseUrl = els.apiBaseUrl.value.trim().replace(/\/+$/, "");
    const payload = {
      business_name: els.apiBusinessName.value.trim(),
      industry: els.apiIndustry.value.trim(),
      entry_offer: els.apiEntryOffer.value.trim(),
      lang: els.apiLang.value
    };

    els.apiStatusBox.hidden = false;
    els.apiStatusLabel.className = "api-status-label";
    els.apiStatusLabel.textContent = t("apiSending");
    els.apiResponsePre.textContent = "";

    try {
      const response = await fetch(`${baseUrl}/v1/render-plan`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const rawText = await response.text();
      let formatted = rawText;
      try {
        formatted = JSON.stringify(JSON.parse(rawText), null, 2);
      } catch {
        // Keep raw body when response is not JSON.
      }
      if (response.ok) {
        els.apiStatusLabel.className = "api-status-label ok";
        els.apiStatusLabel.textContent = t("apiSuccess", response.status);
      } else {
        els.apiStatusLabel.className = "api-status-label error";
        els.apiStatusLabel.textContent = t("apiHttpError", response.status);
      }
      els.apiResponsePre.textContent = formatted || "(empty response body)";
    } catch (err) {
      els.apiStatusLabel.className = "api-status-label error";
      els.apiStatusLabel.textContent = t("apiOfflineTitle");
      els.apiResponsePre.textContent = t("apiOfflineBody", baseUrl, err?.message || "Network error");
    }
  });
}

async function init() {
  cacheElements();
  bindEvents();

  const response = await fetch(DATA_URL);
  if (!response.ok) {
    throw new Error(`Failed to load ${DATA_URL}: HTTP ${response.status}`);
  }
  state.data = await response.json();
  renderAll({ autoPlay: false, reloadVideo: true });
}

init().catch((err) => {
  console.error(err);
});
