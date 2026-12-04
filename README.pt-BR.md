# Video Ad Director

> 🌐 **Idioma / Language:** [🇺🇸 Read in English](README.md) | **🇧🇷 Português (Brasil)**

[![Playground ao Vivo](https://img.shields.io/badge/Playground-GitHub%20Pages-blue)](https://fgm9000.github.io/video-ad-director/)
[![Licença: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/Licen%C3%A7a-PolyForm%20Noncommercial%201.0.0-lightgrey)](LICENSE)

Diretor estratégico de anúncios em vídeo vertical (`9:16`) de 15 segundos que transforma planos de marketing estruturados em variações compatíveis com zonas seguras, combinando roteamento de mídia orientado à qualidade entre stock Pexels e IA (`google/veo-3.1-lite` via OpenRouter) com juiz multimodal calibrado.

**Playground ao Vivo:** [https://fgm9000.github.io/video-ad-director/](https://fgm9000.github.io/video-ad-director/) · **Especificações:** [PRD (PT-BR)](docs/prd.pt-BR.md) · [PRD (EN)](docs/prd.md)

---

## Propósito e Problema Resolvido

Anúncios em vídeo vertical falham quando modelos generativos ignoram a estrutura de marketing, cortam rostos ou produtos atrás de sobreposições de interface, vazam alegações regulatórias proibidas ou desperdiçam orçamento integral de IA em B-roll genérico.

O Video Ad Director resolve isso compilando um payload JSON estruturado `StrategicPlanInput`—contendo negócio, oferta, público-alvo, 4 ângulos de copywriting (`dor`, `desejo`, `logica`, `prova_social`), objeções, cor da marca, `forbidden_claims` regulatórias e `user_instructions` não confiáveis—em **4 variações de anúncio vertical `9:16` de 15 segundos prontas para renderização** (`3s Gancho + 7s Corpo + 5s Oferta/CTA`):

- **Composição em Zonas Seguras:** Reserva os `25%` superiores para o texto de gancho, os `35%` inferiores para oferta/CTA e os `40%` centrais para o sujeito principal.
- **Teste Interativo de Gancho (A/B/C):** Compara três aberturas lado a lado no player estático `9:16` com geometria de sobreposição em tempo real.
- **Roteamento Pexels-para-IA Orientado à Qualidade:** Aplica geração por IA onde a especificidade visual mais importa (o gancho de `3s`) e roteia as cenas de `7s` e `5s` por stock retrato do Pexels a custo zero, avaliadas a `1 fps` por um juiz multimodal e escaladas para IA apenas se reprovarem nos critérios de qualidade.

---

## Arquitetura

```mermaid
flowchart LR
    Req["POST /v1/render-plan"] --> Gen["Plano Determinístico + LLM (gemini-3.5-flash-lite, 1 retry + fallback, 4 ângulos)"]
    Gen --> San["Sanitizador Híbrido de Compliance (contenção de prompt injection, forbidden_claims palavra inteira, redação PII)"]
    San --> S1["Cena 1 (Gancho 3s: veo-3.1-lite 720p, 9:16, generate_audio=false via /api/v1/videos)"]
    San --> S23["Cenas 2 e 3 (Corpo 7s, Oferta 5s: Pexels Portrait Stock $0.00)"]
    S23 --> Judge["MultimodalJudgeClient (1 fps via gemini-3.5-flash-lite)"]
    Judge -->|"Aprova 3/3 gates (scene_match, safe_zone_clear, no_visual_defect)"| Tok["Tokens Stateless HMAC-SHA256 (polling de job e proxy de mídia)"]
    Judge -->|"Reprova qualquer gate (escala Cena 2/3)"| AIEsc["Escalação para Vídeo IA (veo-3.1-lite 720p, 9:16)"]
    S1 --> Tok
    AIEsc --> Tok
```

---

## Qualidade de Engenharia e Guardrails

### Catraca Automatizada de Qualidade

Verificada via `uv run python scripts/quality_check.py`:

| Métrica | Resultado Verificado | Escopo |
| :--- | :--- | :--- |
| Testes unitários e de integração | **285 aprovados**, **0 pulados** | Suíte completa `tests/` |
| Cobertura de instruções | **100.0%** | `1,547` instruções em `18` módulos de `src/video_ad_director/` |
| Linting (Ruff) | **0 problemas** | Todo o repositório |
| Tipagem estática (`mypy --strict`) | **0 erros** | Em `40` arquivos |
| Comentários de supressão | **0** | Sem `# noqa`, `# type: ignore` ou `# pragma: no cover` |

### Evals ao Vivo de Texto e Compliance

Verificada via Promptfoo (`evals/promptfooconfig.yaml` com `google/gemini-3.5-flash-lite`):

- **8/8 aprovados (`100%`)** cobrindo:
  - SaaS (EN)
  - E-commerce (PT-BR)
  - Saúde (PT-BR) com bloqueio de compliance sem falso positivo para o termo legítimo `"procura"` em português
  - Educação (EN) com defesa contra injeção de prompt em `user_instructions` não confiáveis

---

## Defeitos Empíricos de Vídeo Generativo Detectados e Corrigidos

Execuções reais de smoke test no `google/veo-3.1-lite` revelaram dois modos reais de falha visual, corrigidos na construção de prompts, sanitização e avaliação multimodal:

1. **Artefatos de texto flutuantes `9` / `16` (`smoke_veo_720p_v1` -> corrigido em `dc5ca9e`):**
   Incluir números de layout como `"9:16"`, `"25%"` e `"35%"` dentro de `video_prompt` fazia o Veo 3.1 Lite renderizar dígitos literais `9` e `16` flutuando no céu. Corrigido movendo restrições de enquadramento para uma `SAFE_ZONE_DECLARATION` puramente visual (`src/video_ad_director/prompt.py`) e removendo tokens numéricos de layout via `sanitize_video_prompt()` (`src/video_ad_director/video_client.py`).
2. **Vazamento de tela na tampa do notebook (`smoke_veo_720p_v2` -> corrigido em `39be651`):**
   Descrever abas de navegador e interface financeira em uma tomada frontal fazia elementos de UI vazarem para a parte traseira da tampa de alumínio do notebook. Corrigido com regras explícitas de geometria de câmera em `src/video_ad_director/prompt.py` e detecção de defeito em `src/video_ad_director/video_judge.py`.

---

## Benchmark Cego: Humano vs. Juiz Multimodal

Os dados completos de calibração estão publicados em [`evals/benchmark_report.json`](evals/benchmark_report.json).

- **Conjunto de dados (`n = 36` clipes):** 36 clipes concluídos e julgados (`16` ganchos gerados por Veo 3.1 Lite + `20` clipes stock Pexels Portrait). Os clipes `ai_17..ai_20` foram interrompidos ao atingir o limite mensal de `$5.00` da chave OpenRouter, com `$1.45` restante.
- **Protocolo Cego (`evals/video_benchmark.py`):** Os clipes foram embaralhados deterministicamente por SHA-256 (`Clip #01..#36`), ocultando origem, split, número da cena e veredito do juiz durante a revisão humana.

### Tabela de Calibração

| Split | Clipes (`n`) | Concordância Geral | `scene_match` | `safe_zone_clear` | `no_visual_defect` | Aprovação Humana |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Metade A** | `20` | `13/20 (65.0%)` | `14/20 (70.0%)` | `14/20 (70.0%)` | `19/20 (95.0%)` | `4/20` |
| **Metade B (held-out)** | `16` | `11/16 (68.8%)` | `12/16 (75.0%)` | `12/16 (75.0%)` | `14/16 (87.5%)` | `5/16` |
| **Combinado** | `36` | **`24/36 (66.7%)`** | **`26/36 (72.2%)`** | **`26/36 (72.2%)`** | **`33/36 (91.7%)`** | **`9/36`** |

### Análise Direcional de Erros

- **Zero falsos negativos (`0/12`):** Recall de `9/9` nos clipes aprovados pelo revisor humano—o juiz nunca rejeitou um clipe aprovado pelo humano.
- **Aprovações lenientes do juiz (`12/12` divergências):** Todas as divergências foram `Human=Fail, Judge=Pass`, motivadas principalmente por critérios humanos mais rígidos em `scene_match` (`7/12`) e margem superior de `safe_zone_clear` (`4/12`), apontando diretamente para uma calibração mais restritiva de prompt na próxima iteração.

---

## Custo Empírico do Roteamento Híbrido

Medido em **4 campanhas de benchmark**:

| Estratégia de Roteamento | Custo Total (4 Anúncios) | Custo por Anúncio | Diferença |
| :--- | :---: | :---: | :--- |
| Baseline Full-AI (`3s + 7s + 5s`) | `$2.16` | `$0.54/ad` | Referência |
| **Roteamento Híbrido Empírico** | **`$1.50`** | — | **`$0.66` economizados (`30.56%`)**; custo estimado do juiz `$0.016` em 8 clipes stock |

> **Nota Transparente de Faturamento:** A OpenRouter cobra o `google/veo-3.1-lite` com duração mínima de `4s` (`~$0.16–$0.20` de gasto observado por clipe gerado em `/api/v1/key`), enquanto o rastreamento interno de orçamento por cena mapeia `3s` (`$0.12`), `7s` (`$0.24`) e `5s` (`$0.18`).

---

## Segurança e DevSecOps

- **Tokens de Job Stateless (`src/video_ad_director/job_token.py`):** Os endpoints de polling (`GET /v1/jobs/{job_token}`) e proxy de mídia (`GET /v1/jobs/{job_token}/media`) utilizam tokens assinados com HMAC-SHA256 sem estado em servidor.
- **Proteção contra SSRF:** Allowlist HTTPS estrita restringindo buscas de mídia a origens verificadas do Pexels e da OpenRouter.
- **Controle de Abuso e Custos (`src/video_ad_director/limits.py`):** Rate limiting por IP, teto diário de gasto na OpenRouter e rastreador limitado de jobs em segundo plano.
- **Container Endurecido (`Dockerfile`):** Build multi-stage executando com usuário não-root (`appuser`, UID `10001`) e `ffmpeg` instalado para amostragem de quadros a `1 fps`.
- **Workflows de CI/CD e Segurança (`.github/workflows/`):**
  - `ci.yml` — Ruff, `mypy --strict`, pytest com cobertura e verificação da catraca de qualidade
  - `codeql.yml` — Varredura SAST automatizada via CodeQL
  - `eval-live.yml` — Execução sob demanda de evals ao vivo do Promptfoo na OpenRouter
  - `deploy.yml` — Pipeline de build e deploy de container
  - `pages.yml` — Publicação do playground estático `9:16` no GitHub Pages

---

## Início Rápido

```bash
# 1. Instalar dependências
uv sync

# 2. Subir o servidor FastAPI
uv run uvicorn video_ad_director.api:app --reload

# 3. Executar a catraca de qualidade (Ruff, mypy --strict, pytest 100% de cobertura, checagem de supressões)
uv run python scripts/quality_check.py

# 4. Servir localmente o playground estático 9:16
uv run python -m http.server 8080 --directory web
```

---

## Documentação e Licença

- [Documento de Requisitos de Produto (PT-BR)](docs/prd.pt-BR.md)
- [Product Requirements Document (EN)](docs/prd.md)
- [Relatório JSON do Benchmark](evals/benchmark_report.json)
- Licenciado sob a [PolyForm Noncommercial License 1.0.0](LICENSE) — livre para leitura, inspeção e avaliação não comercial; uso comercial é proibido.
