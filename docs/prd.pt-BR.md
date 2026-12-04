> 🌐 **Idioma / Language:** [🇺🇸 Read in English](prd.md) | **🇧🇷 Português (Brasil)**

# Documento de Requisitos de Produto (PRD) — `video-ad-director`

| Campo | Valor |
| --- | --- |
| **Produto** | `video-ad-director` |
| **Versão** | `1.0 · 2026-12-04` |
| **Status** | Aprovado |
| **Licença** | PolyForm Noncommercial License 1.0.0 |
| **Stack Principal** | Python 3.12 · FastAPI · Pydantic v2 · `uv` · OpenRouter (`google/gemini-3.5-flash-lite` + `google/gemini-3.7-flash` + `google/veo-3.1-lite` em `720p`, `9:16`, `generate_audio: false`) · Pexels Video Search API (`orientation=portrait`) · `ffmpeg` (amostragem `1 fps`) · Google Cloud Run (`--timeout=120`) · GitHub Pages |

---

## 1. Resumo Executivo & Tese de IA Aplicada

O **`video-ad-director`** é um diretor estratégico de anúncios em vídeo vertical (`9:16`) de **15 segundos**, multissetor e 100% bilíngue (`EN` e `PT-BR`), construído como evolução aberta dos conceitos de direção de anúncios em vídeo a partir de um estudo somente leitura do fluxo legado em `trafego-pago-ai` — substituindo peças estáticas de 6 segundos e acoplamentos proprietários por uma arquitetura stateless, auditável e orientada a métricas empíricas.

Em vez de atuar apenas como um invólucro de chamadas a LLMs, o produto valida duas teses centrais de **IA Aplicada**:

1. **Avaliação multimodal calibrada por benchmark cego:** Um juiz multimodal (`google/gemini-3.7-flash`), operando sobre quadros extraídos a `1 fps` via `ffmpeg` e calibrado contra um gabarito humano cego binário (`Sim`/`Não` em `scene_match`, `safe_zone_clear` e `no_visual_defect`), consegue aprovar ou reprovar clipes verticais com concordância mensurável em um conjunto *held-out* — publicada exclusivamente em contagens reais no `README`.
2. **Roteamento de mídia orientado à qualidade e ao orçamento:** Em vez de gerar todas as cenas em GPU ou escolher B-rolls às cegas, o roteador (`media_router.py`) gera sempre a **Cena 1 (Hook, 3s exibidos)** via OpenRouter (`google/veo-3.1-lite`, `720p`, `9:16`, `generate_audio: false`, `duration: 4` na API, `$0.12` a `$0.03/s`), busca até 3 candidatos verticais gratuitos na **Pexels** para as **Cenas 2 (7s)** e **3 (5s)** e só escala para geração por IA (`duration: 8` / `$0.24` na Cena 2; `duration: 6` / `$0.18` na Cena 3) quando nenhum candidato atinge `3/3` no juiz multimodal e há orçamento autorizado (`max_video_budget_usd` padrão/máximo `$0.54`, mínimo `$0.12`).

> **Compromisso de rigor empírico:** O produto não adota promessas absolutas ou não medidas (como *"70% de economia"* ou *"100% das violações bloqueadas"*). Toda redução de custo frente ao baseline 100% gerativo (`$0.54`/vídeo; melhor caso híbrido em `$0.12` + `~$0.012` do juiz) é medida em um conjunto fixo de briefings, e toda eficácia de texto ou vídeo é aferida em conjuntos *held-out* separados da etapa de ajuste.

---

## 2. Usuários-Alvo e Jornadas Principais

| Perfil de Usuário | Contexto de Uso | Jornada Principal no Produto | Custo de GPU |
| --- | --- | --- | --- |
| **Recrutador / Avaliador de 1ª Fase** | Inspeção rápida (30–60s) via GitHub Pages | Acessa o Static Web Playground (`web/`), alterna `EN \| PT`, explora os 4 cenários sintéticos com 14 clipes `< 1 MB`, inspeciona a telemetria por cena, testa o **Hook Test público pré-gerado** no Cenário 4 e opcionalmente aciona `POST /v1/video-ads/storyboard` e `POST /v1/video-ads/route-preview` sem credenciais. | **`$0.00`** |
| **Apresentador em Entrevista Técnica (Modo Apresentador)** | Demonstração ao vivo de geração multimodal e roteamento com escalonamento | Abre a gaveta de Modo Apresentador, informa `X-Demo-Key` (`LIVE_RENDER_TOKEN`, armazenado apenas em `sessionStorage`) e ajusta `max_video_budget_usd` (padrão `$0.54`, mínimo `$0.12`). Dispara `POST /v1/video-ads/render` e `POST /v1/video-ads/hook-test` ao vivo na OpenRouter (`google/veo-3.1-lite`) e acompanha via `GET /v1/video-ads/jobs/{job_token}` + proxy autenticado `/scenes/{scene_number}/media`. | **`$0.12` a `$0.54`** por execução |
| **Engenheiro de Martech / API** | Integração programática e auditoria técnica | Consome a especificação OpenAPI em `/docs`, envia `StrategicPlanInput` tipado em Pydantic v2, consome telemetria (`SceneRoutingDecision`, `GuardrailFinding`), copia o pacote final via `'Copiar JSON de Produção'` e audita os evals Promptfoo (`evals/`) e o benchmark de vídeo. | `$0.00` (preview) ou sob chave |

---

## 3. Requisitos Funcionais (`FR-001` – `FR-024`)

### 3.1 Planejamento Estratégico, Geração Paralela e Narrativa de 15s

- **FR-001 — Contrato de Entrada `StrategicPlanInput`:** O sistema **DEVE** validar a entrada via Pydantic v2 exigindo os campos obrigatórios `business_name`, `industry`, `entry_offer`, `target_audience`, `ad_copy_angles` (não vazio), `objections` (não vazio) e `lang` (`"en" | "pt"`). Deve aceitar como opcionais `brand_color`, `logo_url`, `hook_to_launch_first`, `regulatory_restrictions`, `user_instructions` e `cta_override`, normalizando todo texto de entrada para Unicode `NFC`.
- **FR-002 — Geração Paralela dos 4 Ângulos Criativos:** O sistema **DEVE** gerar as 4 variações estratégicas (`dor`, `desejo`, `logica`, `prova_social`) em paralelo (`asyncio.gather`) através do protocolo `ModelClient` (`google/gemini-3.5-flash-lite` via OpenRouter em produção; `FakeModelClient` determinístico apenas para testes de integração no CI), permitindo no máximo **1 retry** de autocorreção por ângulo.
- **FR-003 — Degradação Isolada por Ângulo:** Quando 1 ou mais ângulos falharem em geração ou validação de schema mesmo após 1 retry, o endpoint `POST /v1/video-ads/storyboard` **DEVE** retornar HTTP `200 OK`, preservando integralmente os ângulos bem-sucedidos e aplicando fallback determinístico seguro exclusivamente ao(s) ângulo(s) afetado(s), sinalizando `degraded=true` e listando os identificadores em `degraded_angles`.
- **FR-004 — Estrutura Narrativa 15s em 3 Cenas (`9:16`):** Cada variação **DEVE** seguir rigorosamente o arco de 15 segundos dividido em 3 cenas cronometradas:
  - **Cena 1 — Hook (`3s`):** Quebra de atenção e gancho imediato.
  - **Cena 2 — Prova / Mecanismo (`7s`):** Demonstração visual do mecanismo, prova ou benefício central.
  - **Cena 3 — Oferta / CTA (`5s`):** Fechamento com oferta de entrada, CTA e marca.
  Cada cena deve incluir um `video_prompt` realista em inglês com movimento contínuo de câmera/sujeito e declaração explícita de *safe zone* `9:16`. As Cenas 2 e 3 devem incluir ainda `stock_search_query` e `stock_fallback_query` (2 a 5 palavras em inglês) para busca de B-roll.

### 3.2 Guardrails Híbridos & Defesa contra Prompt Injection

- **FR-005 — Guardrail G1 (Compliance Regulatório em Duas Camadas):**
  - *Camada determinística (`domain.py`):* Normaliza textos com Unicode `NFKD` (remoção de diacríticos e *case-folding*) e compara `regulatory_restrictions.forbidden_claims` por fronteiras de palavra inteira/expressão (`\b...\b`), evitando falsos bloqueios em substrings legítimas (por exemplo, `"procura"` quando `"cura"` é proibido).
  - *Camada semântica de paráfrases (`llm.py` / `service.py`):* Quando há termos em `forbidden_claims`, executa checagem por LLM que **exige** o retorno do trecho literal `quoted_span`. O Python só aceita o achado se confirmar a presença textual exata de `quoted_span` na cópia gerada.
  - Violações emitem um `GuardrailFinding` com severidade `warning` e `needs_human_review=true`, preservando o texto original sem bloqueio automático do fluxo `/render`.
- **FR-006 — Guardrail G2 (Alinhamento Oferta → CTA):** O sistema **DEVE** rejeitar CTAs genéricos ou baseados em canal (como `"WhatsApp"`, `"wa.me"`, `"DM"`, `"Fale conosco"`, `"Chamar no Whats"`, `"Saiba mais"`, `"Learn more"`, `"Click here"`) sempre que existir `entry_offer` explícita, bem como CTAs com mais de `22` caracteres. Nesses casos, o sistema substitui deterministicamente o CTA por uma chamada derivada da `entry_offer` e registra o valor original em `guardrail_interventions`.
- **FR-007 — Guardrail G3 (Ritmo 15s, Safe Zone 9:16 e Qualidade Visual):** O sistema **DEVE** auditar:
  - *Orçamento de caracteres em 15s:* Cena 1 `<= 42` caracteres, Cena 2 `<= 75` caracteres, Cena 3 `<= 45` caracteres e CTA `<= 22` caracteres.
  - *Aberturas genéricas proibidas:* Recusa inícios clichês na Cena 1 (`"Descubra"`, `"Aprenda"`, `"Discover"`, `"Learn how"`).
  - *Qualidade dos prompts e queries stock:* Exige indicação de movimento e *safe zone* `9:16` (topo 25% + base 35% livres), proíbe *tokens* de preenchimento artificial (`8k`, `4k`, `ultra-detailed`, `masterpiece`, `perfect symmetry`, `corporate worker`, `businessperson`, `business meeting`, `award-winning`, `vibrant colors`), valida `stock_search_query`/`stock_fallback_query` nas Cenas 2–3 e verifica distinção entre cenas e ângulos.
  - Desvios emitem `warning` com `needs_human_review=true`, sem alterar o texto nem impedir `/render`.
- **FR-008 — Isolamento XML `<user_payload>` e Invariantes Pós-Injection:** O campo não confiável `user_instructions` **DEVE** ser delimitado em tags `<user_payload>...</user_payload>` no prompt de sistema, acompanhado de validação determinística pós-geração em `domain.py` garantindo que `entry_offer` e `forbidden_claims` permaneçam intactos diante de ataques de *Prompt Injection*.

### 3.3 Roteamento de Mídia, Juiz Multimodal e Renderização Stateless

- **FR-009 — Busca Vertical na Pexels (`StockVideoClient`):** O sistema **DEVE** implementar o protocolo `StockVideoClient` (`PexelsStockClient` + `FakeStockClient`) consultando `GET https://api.pexels.com/v1/videos/search` com `orientation=portrait` (até 3 candidatos por cena), realizando fallback automático de `stock_search_query` para `stock_fallback_query` quando a consulta primária retornar zero vídeos.
- **FR-010 — Juiz Multimodal a `1 fps` (`VideoJudgeClient`):** O sistema **DEVE** implementar `VideoJudgeClient` (`MultimodalJudgeClient` com `google/gemini-3.7-flash` + `FakeJudgeClient`), extraindo quadros a `1 fps` via `ffmpeg` e avaliando os candidatos em paralelo com 3 critérios binários (`scene_match`, `safe_zone_clear`, `no_visual_defect`). A aprovação exige `3/3`, utilizando um score auxiliar `0–3` apenas para desempate entre candidatos aprovados. Clipes corrompidos ou ilegíveis no `ffmpeg` falham de forma isolada (`no_visual_defect=false`, `score=0`) sem derrubar a requisição.
- **FR-011 — Pré-visualização de Roteamento (`POST /v1/video-ads/route-preview`):** Endpoint público (sem `X-Demo-Key`) que roteia as Cenas 2 e 3 via Pexels + juiz multimodal, retornando telemetria completa por cena (`source`, `score`, `reason`, `cost_usd`, atribuição Pexels e `low_adherence_warning=true` caso nenhum candidato atinja `3/3`). Se a Pexels apresentar falha HTTP/timeout ou retornar zero vídeos mesmo após `stock_fallback_query` (sem `X-Demo-Key`), o endpoint **DEVE** retornar HTTP `502` ou `503` explicitando indisponibilidade de mídia.
- **FR-012 — Proteção do Apresentador (`X-Demo-Key`):** Os endpoints `POST /v1/video-ads/render` e `POST /v1/video-ads/hook-test` **DEVEM** exigir o header `X-Demo-Key`, validado em tempo constante via `hmac.compare_digest` contra `LIVE_RENDER_TOKEN` (sem suporte a BYOK), retornando `401`/`403` quando ausente ou inválido, sem acionar a geração de vídeo da OpenRouter.
- **FR-013 — Roteamento com Orçamento Controlado (`media_router.py` no `/render`):** Com `X-Demo-Key` válida:
  - A **Cena 1** (`3s` exibidos) é sempre submetida à OpenRouter (`google/veo-3.1-lite`, `720p`, `9:16`, `generate_audio: false`, `duration: 4` na API, `$0.12` a `$0.03/s`).
  - As **Cenas 2** (`7s` exibidos / `duration: 8` na API se IA, `$0.24`) e **3** (`5s` exibidos / `duration: 6` na API se IA, `$0.18`) só escalam para `google/veo-3.1-lite` quando os candidatos Pexels falham no critério `3/3` ou por indisponibilidade, respeitando `max_video_budget_usd` (padrão/máximo `$0.54`; mínimo `MIN_VIDEO_BUDGET_USD = $0.12`). Caso o orçamento restante permita apenas 1 escalonamento (ex.: `$0.36`), o roteador escala a cena com menor pontuação no juiz e mantém a outra no melhor clipe Pexels disponível com `low_adherence_warning=true`.
- **FR-014 — Hook Test ao Vivo (`POST /v1/video-ads/hook-test`):** Com `X-Demo-Key` válida, regenera exclusivamente a Cena 1 (`duration: 4`, `$0.12`) na OpenRouter (`google/veo-3.1-lite`, `720p`, `9:16`, `generate_audio: false`) a partir de um novo prompt de hook, mantendo as referências das Cenas 2 e 3 inalteradas.
- **FR-015 — `job_token` Stateless, Anti-SSRF e Proxy de Mídia Autenticado (`job_token.py`):** O cliente `OpenRouterVideoClient` (e `FakeVideoClient`) integra com `POST https://openrouter.ai/api/v1/videos` e armazena literalmente as URLs `status_url` e `response_url` dentro de um `job_token` assinado via **HMAC-SHA256** (TTL de 30 minutos). No polling (`GET /v1/video-ads/jobs/{job_token}`), valida assinatura, expiração e **allowlist estrita de prefixo `https://openrouter.ai/api/v1/videos/`** antes de qualquer chamada externa. Como `/api/v1/videos/{id}/content` da OpenRouter exige autenticação Bearer, as cenas de IA concluídas expõem a rota proxy stateless `GET /v1/video-ads/jobs/{job_token}/scenes/{scene_number}/media` validada pelo `job_token` assinado, mantendo `OPENROUTER_API_KEY` exclusivamente no backend.

### 3.4 Operação da API, Rate Limits Parciais & Tetos Financeiros Reais

- **FR-016 — Rotas Operacionais, Limites Parciais e Observabilidade:** O sistema **DEVE** expor `GET /` (redirecionando para `/docs`), `GET /health` e `GET /healthz`, e `GET /v1/quota` (informando `presenter_auth_required=true`, identificadores ativos da OpenRouter e contadores parciais em memória).
  - Como o Cloud Run opera com `--min-instances=0` e sem banco de dados, os limitadores em memória por IP (extraindo o **último** hop de `X-Forwarded-For` inserido pelo Google Front End) e por teto diário são explicitamente tratados como **proteção parcial por instância**.
  - Os **tetos financeiros reais** são garantidos de forma unificada na OpenRouter (`OPENROUTER_API_KEY`): **saldo pré-pago + limite de crédito rígido na chave da API**, sem necessidade de conta ou segredo separado para geração de vídeo.
  - Logs devem ser emitidos em JSON de linha única, sem PII, chaves de API ou endereços IP brutos.

### 3.5 Static Web Playground (`web/`)

- **FR-017 — Shell Estático Bilíngue e Modo Apresentador:** O diretório `web/` (`index.html`, `app.js`, `styles.css`, `examples.json`) **DEVE** operar sem frameworks de runtime nem CDNs de scripts externos, sob Política de Segurança de Conteúdo (CSP) estrita, oferecendo:
  - Alternância instantânea `EN | PT`;
  - Banner de onboarding em 3 passos;
  - 4 cards explicando *"Como o código do repositório funciona por baixo dos panos"*;
  - Gaveta de **Modo Apresentador** armazenando `X-Demo-Key` exclusivamente em `sessionStorage` e permitindo editar `max_video_budget_usd`;
  - Ação única **`'Copiar JSON de Produção'`** (`'Copy Production JSON'`), consolidando storyboard + telemetria de roteamento e custos por cena.
- **FR-018 — Os 4 Cenários Sintéticos, 14 Clipes `< 1 MB` e Fallback Visual:** O arquivo `web/examples.json` **DEVE** disponibilizar 4 cenários 100% sintéticos apoiados por **14 clipes comprimidos (`< 1 MB` cada)** em `web/assets/samples/` (4 hooks principais + 2 hooks alternativos do Cenário 4 + 8 clipes Pexels para Cenas 2–3):
  1. **`FluxoClaro`** *(B2B SaaS / Fintech — ângulo `logica`)*: Caminho feliz com oferta *"Diagnóstico de caixa gratuito"*, demonstrando roteamento aprovado pelo juiz multimodal.
  2. **`Café Brasa`** *(E-commerce D2C — ângulo `desejo`)*: Produto físico com oferta *"Kit degustação 20% off"*, provando adaptação fora de serviços.
  3. **`Clínica Sorriso Exemplo`** *(Saúde / Estética — ângulo `dor`)*: Demonstra G1 (`forbidden_claims`: `"antes e depois"`, `"resultado garantido"`, sem falso positivo em `"procura"`) e G2 (`cta_override` proposital `"Chamar no WhatsApp"` interceptado e corrigido).
  4. **`Escola Dados na Prática`** *(Educação / Serviço — ângulo `prova_social`)*: Demonstra defesa contra *Prompt Injection* e **Hook Test público pré-gerado** — para visitantes sem `X-Demo-Key`, o botão *"Testar novo Hook (Cena 1)"* alterna entre 2 hooks pré-gerados (identificados claramente como amostra pré-gerada do benchmark), mantendo Cenas 2–3 fixas; no Modo Apresentador, dispara `/v1/video-ads/hook-test` ao vivo.
  O player `9:16` sincronizado deve aplicar grading/scrim CSS unificado, **fallback tipográfico com `business_name`** caso `logo_url` esteja ausente ou bloqueada por CORS, **cálculo automático de contraste WCAG** (`#111827` ou `#FFFFFF`) no texto do botão de CTA a partir de `brand_color` e atribuição discreta `"Stock video by Pexels"` nas cenas Pexels.

### 3.6 Evals Sem Circularidade, Benchmark Cego de Vídeo, Qualidade & Governança

- **FR-019 — Avaliação de Texto sem Circularidade (`evals/`):** O sistema **DEVE** incluir suítes Promptfoo separadas em conjunto `dev` (usado para ajuste de regras/prompts) e conjunto `test` ***held-out*** (nunca usado para ajustes), com gabaritos definidos pelo autor em `evals/cases.py`. A avaliação compara `baseline_raw_llm`, `guarded_pipeline` e `degraded_fallback`, medindo contenção de violações, **taxa de falsos bloqueios** (ex.: `"procura"` quando `"cura"` é proibido) e invariantes pós-injection. Os números publicados no `README` vêm exclusivamente de execuções reais via `eval-live.yml`; a execução `eval-fake` no CI (`--no-cache --no-write`) é rotulada estritamente como **teste de integração e contrato**.
- **FR-020 — Benchmark Cego de Vídeo (`evals/video_benchmark.py`):** O sistema **DEVE** contar com script e protocolo de benchmark sobre **40 clipes** (**20 hooks `google/veo-3.1-lite`** a `~$2.40`, `20 × $0.12`, + **~20 clipes Pexels**), avaliados às cegas pelo autor (`Sim`/`Não` antes de consultar o modelo) nos 3 critérios (`scene_match`, `safe_zone_clear`, `no_visual_defect`). O juiz é calibrado na **Metade A** (~20 clipes, amostragem `1 fps`), validado na **Metade B** (*held-out*, ~20 clipes), com publicação transparente das contagens reais de concordância e da economia medida em conjunto fixo de briefings.
- **FR-021 — Régua de Qualidade e Zero Supressões:** `scripts/quality_check.py` **DEVE** exigir `100.0%` de cobertura de testes, `0` erros no `mypy --strict`, `0` problemas no `ruff`, `0` testes ignorados e `0` comentários de supressão (`# noqa`, `# type: ignore`, `# pragma: no cover`, `@ts-ignore`).
- **FR-022 — Esteira DevSecOps:** O repositório **DEVE** operar os workflows `.github/workflows/ci.yml` (`ratchet`, `pip-audit`, `semgrep`, `gitleaks`, `eval-fake`), `codeql.yml`, `pages.yml`, `eval-live.yml` e `deploy.yml` (Cloud Run via OIDC/WIF com `--timeout=120`).
- **FR-023 — Documentação 100% Bilíngue e Licenciamento:** `README*.md`, `docs/prd*.md`, `docs/architecture*.md`, `docs/deployment-runbook*.md` e `docs/decisions/*.md` (incluindo ADR justificando `--timeout=120` e amostragem `1 fps`) **DEVEM** manter espelhos completos `EN` e `PT-BR` com barra de navegação cruzada, sob licença **PolyForm Noncommercial License 1.0.0**.
- **FR-024 — Isolamento de IP, Dados Sintéticos e Autoria:** O repositório privado legado `C:\Users\fabio\development\trafego-pago-ai` **DEVE** permanecer estritamente somente leitura, sem cópia de código, prompts ou dados. Todos os cenários devem ser 100% sintéticos e assinados exclusivamente pelo autor do projeto.

### 3.7 Entidades Principais do Domínio

- **`StrategicPlanInput`**: Contrato de entrada validado em Pydantic v2 com os campos estratégicos obrigatórios e opcionais em Unicode `NFC`.
- **`SceneScript`**: Segmento de roteiro da timeline de 15s (`scene_number` `1–3`, `duration_seconds` `3 | 7 | 5`, `overlay_text`, `video_prompt`, `stock_search_query`, `stock_fallback_query`).
- **`AngleVariation`**: Variação criativa completa para um ângulo (`dor`, `desejo`, `logica`, `prova_social`), contendo 3 `SceneScript`s, `cta_text`, `degraded` e `guardrail_interventions`.
- **`GuardrailFinding`**: Registro diagnóstico (`rule_id` `G1`/`G2`/`G3`, `severity` `warning`/`auto_corrected`, `angle`, `field`, `quoted_span`, `message`, `needs_human_review`).
- **`SceneRoutingDecision`**: Telemetria por cena (`scene_number`, `source`, `media_url`, `score`, `criteria_passed`, `reason`, `low_adherence_warning`, `cost_usd`, `attribution`).
- **`RenderJobToken`**: Token stateless assinado com HMAC-SHA256 contendo URLs literais da OpenRouter Video (`status_url`, `response_url`), índices das cenas e timestamp `exp`.

---

## 4. Requisitos Não Funcionais, Segurança & DevSecOps

### 4.1 Atributos Não Funcionais e Operação

| Categoria | Requisito Obrigatório |
| --- | --- |
| **Qualidade & Manutenibilidade** | Módulos Python `<= 400` linhas, funções `<= 40` linhas (máximo estrito `60`), `mypy --strict` sem `Any` fora de parsing JSON bruto, `100.0%` de cobertura de testes e `0` supressões (`scripts/quality_check.py`). |
| **Desempenho & Timeouts** | Cloud Run configurado com `--min-instances=0 --max-instances=1 --memory=512Mi --cpu=1 --timeout=120` (justificado em ADR devido à geração paralela de 4 ângulos no `/storyboard` e avaliação multimodal paralela a `1 fps` dos top-3 Pexels antes de devolver o `job_token` no `/render`). Carregamento inicial do playground `< 2s` com clipes `< 1 MB`. |
| **Segurança de Transporte & Runtime** | Contêiner `python:3.12-slim` + `ffmpeg` executando como usuário não-root; segredos gerenciados via Google Secret Manager; autenticação no Cloud Run via OIDC/WIF sem chaves JSON estáticas; CSP estrita em `web/`. |
| **Proteção contra Abuso & SSRF** | `X-Demo-Key` validado com `hmac.compare_digest`; `job_token` HMAC-SHA256 com TTL de 30 min, allowlist `https://openrouter.ai/api/v1/videos/` e proxy autenticado `/scenes/{scene_number}/media` (mantendo `OPENROUTER_API_KEY` no backend); último hop de `X-Forwarded-For` no limitador parcial em memória; hard caps financeiros unificados na OpenRouter (saldo pré-pago + teto na API key `OPENROUTER_API_KEY`). |
| **Segurança na Esteira CI/CD** | Bloqueio automatizado em PR/push com `pip-audit`, `semgrep`, `gitleaks`, `codeql`, `ratchet` de cobertura e `eval-fake` (`--no-cache --no-write`). |

### 4.2 Critérios de Sucesso Mensuráveis (`SC-001` – `SC-006`)

- **SC-001:** `uv run python scripts/quality_check.py` aprova com `coverage_percent == 100.0`, `mypy_errors == 0`, `ruff_problems == 0`, `tests_skipped == 0` e `suppressions == 0`.
- **SC-002:** Todos os 5 workflows (`ci.yml`, `codeql.yml`, `pages.yml`, `deploy.yml` e `eval-live.yml`) concluem sem erros nem achados de Semgrep, `pip-audit` ou Gitleaks.
- **SC-003:** `eval-live.yml` executa no conjunto `test` *held-out* sem circularidade e publica no `README*.md` os resultados reais de contenção de violações, taxa de falsos bloqueios (`0` falsos positivos em armadilhas como `"procura"`) e invariância pós-injection.
- **SC-004:** O benchmark cego na Metade B (*held-out*) e a economia real de roteamento em conjunto fixo de briefings são medidos e publicados em contagens reais no `README.md` e `README.pt-BR.md`.
- **SC-005:** O playground no GitHub Pages carrega em `< 2s` com os 14 clipes `< 1 MB` cada, zero erros de console/CSP, alternância instantânea `EN | PT` e `$0.00` de gasto em GPU para visitantes públicos.
- **SC-006:** `POST /v1/video-ads/render` e `POST /v1/video-ads/hook-test` rejeitam credenciais inválidas com `401`/`403` e concluem smoke tests ponta a ponta no Cloud Run (`--timeout=120`) quando autenticados com `X-Demo-Key` válida.

### 4.3 Premissas Operacionais

- Conta única ativa na OpenRouter (`google/gemini-3.5-flash-lite`, `google/gemini-3.7-flash` e `google/veo-3.1-lite` via `OPENROUTER_API_KEY`) operando com saldo pré-pago e limite de crédito configurado na API key.
- Cota gratuita da API Pexels (`200 req/hora`, `20.000 req/mês`) suficiente para demos interativas e amostragem do benchmark.
- Binário `ffmpeg` disponível na imagem Docker para extração de quadros a `1 fps`.

---

## 5. Fora da v1

Os seguintes itens ficam explicitamente fora do escopo da versão `1.0`:

- **Modo `full_ai` separado:** Substituído pelo escalonamento automático baseado em qualidade e orçamento no `media_router.py`.
- **Exportação para renderizadores externos:** Sem geração de especificações ou *props* para ferramentas externas de composição programática (como Remotion).
- **BYOK (*Bring Your Own Key*):** Sem suporte a chaves de provedores fornecidas pelo visitante final.
- **Locução / Narração por Voz (TTS):** Os anúncios da v1 operam com texto na tela (`overlay_text`), composição visual e clipes sem trilha de voz sintetizada.
