# Plano Drex System One — do veredito solto ao motor de decisão calibrado

> **Reconciliação (2026-12-10):** `partially_integrated`. A frase original “PROPOSTA (não implementado)” é histórica: D1–D4 possuem implementação correspondente; D5/D6, budgets e aceite devem ser revalidados no HEAD. Consulte [STATUS](../STATUS.md) e [DECISIONS](../DECISIONS.md) antes de reutilizar qualquer fase.

Referência: artigo "How to Use Jev to Build a 24/7 HFT Trading System" (Roan/@RohOnChain,
Set/2026) — arquitetura *state engine → bateria de julgamentos → policy engine → risk vetoes →
fallback ladder → calibração*. O Drex (Nace.AI, `drex-max-finance`) já integra o projeto via a
mesma família de API (`/systemone`, perguntas tipadas `choice`/`score` com probabilidades
calibradas), então o blueprint do artigo é aplicável quase 1:1 — com vantagens que o projeto
já tem e o artigo não.

Status: PROPOSTA (não implementado). Nenhuma fase abaixo altera comportamento de execução
sem passar pelo gate de calibração já existente em `services/ict/calibration.py`.

---

## 1. Onde o dash está hoje (o que o grafo e o código mostram)

### Integração Drex atual (`services/ai/drex_adapter.py`)

| Entrada | Consumidor | Perguntas | Saída |
| --- | --- | --- | --- |
| `review_idea(idea)` | corrida de braços (`services/ict/ai_reviewer.py`) | `verdict` (operar/aguardar/descartar) + `conviction` | veredito + convicção + latência |
| `query_asset(symbol, ctx)` | botão on-demand (`/api/ict/ai/drex-query`, `IctAlerts.jsx::DrexQuery`) | `verdict` (comprar/vender/aguardar) + `conviction` | veredito + probabilidades exibidas na UI |
| `scan_symbol(symbol, ctx)` | varredura (`/api/ict/ai/drex-scan`, `IctAlerts.jsx::DrexScan`) | 3 vereditos (M15/H1/H4) + `conviction` | grupos por viés H4, ordenados por probabilidade |

Contexto montado por `_drex_context()` (`api/main.py` L1524): bias H4, `setup_score`,
estrutura por TF (last_close, change_pct, range_position_pct), `active_zones`,
`nearest_zone_pct`, `sweeps_12h`, `mss_12h`, killzone. Estado enxuto e coerente com a teoria
ICT — mas **o resultado é consumido como rótulo, não como probabilidade**.

### O que o projeto JÁ tem (e o artigo não)

1. **Corrida de braços com governança** (`ai_reviewer.py`): mesmo payload para todos os braços,
   orçamento diário/horário, circuit breaker, cache por braço, score composto de liderança
   (`E[R] × penalidade de lixo`, `api/main.py` L1321+).
2. **Calibração real com validação walk-forward** (`services/ict/calibration.py`): regressão
   logística em numpy sobre prior de random walk (`1/(1+RR)`), features congeladas na detecção,
   gates `ship` (Brier skill) e `gate_ready` (rank por E[R]).
3. **Brier de convicção por braço** (`api/main.py` L1292): "alta" bate mais que "media"?
   Brier sobre vereditos `operar` com desfecho rotulado — mas usando convicção **implícita**
   (0.75/0.5/0.25), não a probabilidade real que o Drex já devolve.
4. **Track record** (`/api/ict/track-record`): live + replay, rotulando ideias (`alvo`/`stop`,
   `result_r`/`limit_r`) — o loop de dados que o artigo apenas *recomenda* criar.
5. **Automação proposal-only por padrão** (`smart_money_automation/executor.py` L84):
   `AUTO_EXECUTION_DISABLED` explícito, gate de confluência, `RiskCalculator`, TPs parciais.

### Gaps frente ao blueprint do artigo

| # | Princípio do artigo | Situação no dash | Severidade |
| --- | --- | --- | --- |
| G1 | Perguntas **atômicas**, compostas em código | Drex responde veredito final por TF; fatores (regime, qualidade do sweep, displacement, risco de notícia) implícitos no prompt | Alta |
| G2 | **Policy engine em código** (limiar por ação, pesos editáveis) | veredito vai direto para a UI/agrupamento; nenhuma composição H4→M15 em código | Alta |
| G3 | **Calibração das probabilidades reais** (Brier/ECE por pergunta) | probabilidades do Drex só são exibidas; Brier existente usa convicção implícita dos braços LLM | Alta |
| G4 | **Log de triplos** (estado, decisão, desfecho) para toda decisão | `review_idea` persiste; `query_asset`/`scan_symbol` são fire-and-forget (sem calibration data) | Alta |
| G5 | **Regra de prazo** (nunca agir sobre estado velho) | timeout de 60s; varredura 20–60s; sem `as_of` persistido nem regra de staleness | Média |
| G6 | **Escada de fallback** graduada | circuit breaker no reviewer; sem escada normal→reduzido→observar→só-determinístico→kill acoplada à automação | Média |
| G7 | Estado denso e numérico (<400 tokens) | estado bom mas esparso: sem ATR/vol realizada, sem distância em R aos pools, sem fase da killzone; `swept_pool` é texto livre | Média |
| G8 | Vetoes de risco independentes do modelo | `RiskCalculator` cobre sinais SMC; vereditos Drex não passam por camada de veto antes de virar proposta | Média |

---

## 2. Princípio adotado (o mesmo split do artigo, adaptado ao projeto)

> Código calcula o estado. Drex interpreta o estado. Código decide a política.
> Execução obedece vetores determinísticos. Nada disso é delegado ao modelo.

No MT5-Dash o "bloco" do artigo é o **fechamento de barra M15** (e a killzone como janela de
operação) — a regra de prazo vira *bar deadline*: decisão consumida por automação precisa ser
mais nova que N barras M15, senão HOLD.

---

## 3. Fases propostas (estrutura nova, na natureza do projeto)

### D1 — Estado canônico versionado + log de triplos
- Novo `services/ai/drex_state.py`: snapshot canônico compartilhado por query/scan/review —
  numérico onde possível, `as_of` + timestamps das barras usadas, sem lookahead, versão do
  schema (`state_schema_version`).
- Tabela `drex_decisions` no SQLite (padrão `services/storage/sqlite_store.py`): toda chamada
  Drex persiste `(state, questions, answers, probabilities, latency_ms, request_id, as_of)`.
  Fecha o G4 e alimenta D4.

### D2 — Bateria atômica (uma chamada, várias perguntas)
- Substituir o veredito único por bateria atômica (o scan já prova que 4 perguntas/call
  funcionam; o custo marginal de pergunta é ~zero):
  - `regime` (choice: tendencia/ reversao/ caotico)
  - `sweep_quality` (score 0–3: varrida limpa vs varrida continua)
  - `displacement_strength` (noul 0–1)
  - `zone_quality` (score 0–3: zona ativa relevante vs zona distante/fraca)
  - `news_risk` (noul 0–1)
  - `session_quality` (score 0–3: killzone atual)
  - `dir_m15`, `dir_h1`, `dir_h4` (choice comprar/vender/aguardar)
  - `conviction` (score 0–2, mantém contrato atual)
- Prompts curtos e atômicos; composição passa a ser responsabilidade do código (G1).

### D3 — Policy engine em código (`services/ai/drex_policy.py`)
- Função pura `(probabilidades, estado) → ação`: `SETUP_A` (operar), `SETUP_B` (observar com
  alerta), `STAND_DOWN` — com limiares **por ação** em `config.py` (custo de errar diferente
  por ação, como manda o artigo).
- Regra estrutural no código, não no prompt: H4 rege direção; M15 é gatilho; H1 resolve
  conflito; discordância ⇒ no máximo `SETUP_B`.
- Substituir a ordenação do scan (hoje: probabilidade H4) pelo score da policy; mesma
  interface pública (`/api/ict/ai/drex-scan`), zero mudança na UI (G2).

### D4 — Calibração real do Drex (diferencial sobre o artigo)
- Job que cruza `drex_decisions` com desfechos das ideias (`alvo`/`stop`, `result_r`) e calcula
  **Brier/ECE por pergunta, por TF e por bucket de convicção** usando as probabilidades reais
  — não as implícitas 0.75/0.5/0.25.
- Tabela de confiabilidade no board da corrida (braço Drex vs braços LLM, mesma base).
- Se a curva dobrar: Platt scaling no policy layer (coeficientes em config, versionados).
- Só depois de `gate_ready`-equivalente é que `p` pode sugerir tamanho (Kelly fracionário
  teto ¼, como no artigo) — antes disso, policy só classifica (G3).

### D5 — Escada de fallback + vetoes + bar deadline
- Estados de degradação acoplados à automação: `normal` → `reduzido` (confiança baixa:
  proposal-only) → `observar` (Drex degradado/lento) → `so_deterministico` (Drex fora/
  circuito aberto: apenas regras ICT + calibration model) → `kill` (violação de limite).
- Vetoes determinísticos antes de qualquer promoção de proposta: `RiskCalculator`, janela de
  notícia, spread mínimo, `staleness > N barras M15 ⇒ HOLD` (G5, G6, G8).

### D6 — Observabilidade
- Painel: latência p50/p95 por braço, custo (tokens) por decisão, distribuição de staleness,
  curva de calibração por pergunta, contagem por estado da escada.

---

## 4. Por que isso fica melhor que o blueprint do artigo

1. O artigo propõe *começar* a logar triplos; aqui o loop de desfechos já existe
   (`ai_reviews_for_training`, track record) — Drex passa a se calibrar contra **R realizado**,
   não contra "acertou o preço".
2. O estado do artigo é order book genérico; o do projeto é **ICT-grounded** (pools, sweeps,
   MSS, killzone, zones com score) e os features determinísticos já alimentam um modelo
   calibrado — Drex vira *julgamento* sobre um estado que o código já entende.
3. A corrida de braços dá governança que o artigo não tem: Drex competindo com braços LLM na
   mesma escala, com Brier, E[R] e penalidade de lixo — a decisão de "quem manda" é medida,
   não declarada.
4. Bar deadline (M15) é mais honesto que block deadline de 300ms para este sistema: o
   horizonte do dash é swing/intraday ICT, não market making on-chain.

## 5. O que NÃO fazer

- Não pedir ao Drex para "operar" ou calcular tamanhos/níveis — níveis continuam saindo do
  motor ICT (`services/ict/engine.py`, `po3.py`) e do `RiskCalculator`.
- Não acoplar policy à execução automática antes de D4 validar calibração; executor continua
  proposal-only por padrão.
- Não duplicar o modelo de calibração: estender `services/ict/calibration.py`, não criar um
  concorrente interno.
