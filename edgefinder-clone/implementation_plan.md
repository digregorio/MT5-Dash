# Auditoria Completa e Plano de Implementação — EdgeFinder Clone & Análise Put-Call Ratio (5-Day MA)

Este documento consolida a auditoria completa realizada no **EdgeFinder Clone** e na sua suíte de inteligência de mercado, com foco especial na verificação e evolução do **Put-Call Ratio (5-Day MA)** conforme documentado em [`docs/PUT_CALL_RATIO_PLAN.md`](file:///d:/Downloads/MetaTrader%20Dash/edgefinder-clone/docs/PUT_CALL_RATIO_PLAN.md).

---

## Sumário Executivo da Auditoria

| Área | Severidade | Diagnóstico e Achados |
|---|---|---|
| **Poluição do Repositório (Scratch/Debug)** | 🔴 Crítico | **150+ arquivos de debug/scratch** (`_g*.py`, `_cl*.txt`, `_probe*.txt`, `_pack*.json`, `_invest*`, etc.) e **22 diretórios `.chrome-*`** na raiz do `edgefinder-clone`. |
| **Integridade e Atomicidade de Dados** | 🔴 Crítico | `data/history.py` grava `pcr_history` e `daily_bars` via `path.write_text` direto sem escrita atômica (`.tmp` + `os.replace`), vulnerável a corrupção em caso de queda do processo. |
| **Testes Falhando em `scorecard_service.py`** | 🟠 Alto | 4 testes falhando em `tests/test_phase7_options_scorecard.py` devido a divergências de assinatura e regra de marcação macro FX (`_apply_macro_direction` e `_top_setup_macro_mark`). |
| **Frontend Monolítico (`src/main.jsx`)** | 🟠 Alto | Arquivo único de **1.441 linhas** misturando todas as 10 páginas, regras de negócio, layouts e componentes SVG sem decomposição nem code-splitting. |
| **Put-Call Ratio: Latência e Assimetria de Provedores** | 🟡 Médio | `YahooOptionsAdapter` faz até 12 requisições HTTP sequenciais síncronas para somar expirations; `TradierOptionsAdapter` consulta apenas a expiração mais próxima. O handshake de crumb do Yahoo não se renova se expirar. |
| **Put-Call Ratio: Cache de Leituras do Store** | 🟡 Médio | `load_pcr_series` relê e desseleciona o JSON do disco a cada requisição HTTP sem memoização em memória (ao contrário de `_daily_payload`). |
| **Put-Call Ratio: Interatividade e UX do Gráfico** | 🟡 Médio | O gráfico Looker-style do PCR tem visual fiel, mas não possui crosshair/tooltip interativo no hover para inspecionar data, PCR raw, 5d MA e volumes em cada ponto. |
| **Gestão de Logs do EdgeFinder** | 🟡 Médio | Logs acumulados sem rotação na raiz (`_api.log`, `edgefinder_api.log`, `edgefinder_web.log`, `api_restart.log`). |

---

## 1. Auditoria Específica: Implementação do Put-Call Ratio (5-Day MA)

Comparação entre os requisitos de [`docs/PUT_CALL_RATIO_PLAN.md`](file:///d:/Downloads/MetaTrader%20Dash/edgefinder-clone/docs/PUT_CALL_RATIO_PLAN.md) e a implementação atual em código:

### 1.1 O que foi implementado corretamente ✅
1. **Contratos Pydantic e Schemas (`api/schemas.py`):**
   - Modelos canônicos `PutCallRatioResponse`, `PutCallRatioPoint`, `SentimentThresholds` e envelopes de proveniência com status (`live`, `delayed`, `fixture`).
2. **Curva Calibrada Golden Fixture (`fixtures/contracts/v1/put_call_ratio.json` e `options_volume_reference.json`):**
   - Reproduz fielmente a curva de GOLD (Julho a Setembro de 2026) com limiares correspondentes ao screenshot do EdgeFinder (0.77/0.42 na calibração de 16/09 e 0.65/0.39 como fallback histórico).
3. **Cálculo da Média Móvel de 5 Dias (5-Day SMA):**
   - Regra estrita respeitada: uma janela parcial (< 5 sessões observadas) **não é interpolada** e permanece `pcr_5d_ma: None` com aviso `history_building.5d_ma_pending`.
4. **Respeito aos Princípios de Cobertura e Transparência (DATA_SPEC §4):**
   - Apenas símbolos com opções mapeadas (`XAUUSD -> GLD`, `USOIL -> USO`, `SPY`, `GLD`) são servidos. Símbolos sem opções retornam 404 honesto, nunca inventam dados.
5. **Adapters Tradier e Yahoo Finance:**
   - Suporte a Tradier com autenticação Bearer e sandbox explicitamente rotulado como `delayed`.
   - Suporte a Yahoo Finance keyless como fallback transparente.
6. **Suíte de Testes Phase 7b (`tests/test_phase7b_live_options.py`):**
   - 13 de 13 testes passaram com 100% de sucesso.

### 1.2 Gaps e Melhorias Necessárias no Put-Call Ratio 🔍

#### G1. Assimetria Metodológica entre Tradier e Yahoo
- **Problema:** No [`TradierOptionsAdapter`](file:///d:/Downloads/MetaTrader%20Dash/edgefinder-clone/providers/options_provider.py#L121), o método `daily_put_call_volume` busca apenas a expiração mais próxima (`nearest_expiration`). No [`YahooOptionsAdapter`](file:///d:/Downloads/MetaTrader%20Dash/edgefinder-clone/providers/options_provider.py#L312), ele itera sobre até 12 expirações (`max_expirations`).
- **Impacto:** O volume e o ratio divergem significativamente entre os dois provedores para o mesmo ativo.
- **Solução:** Parametrizar a agregação para suportar modo `near_expiry` (padrão Tradier) ou `all_active_expiries`, garantindo que ambos os adaptadores processem a mesma amplitude temporal de contratos.

#### G2. Gargalo de Latência no `YahooOptionsAdapter`
- **Problema:** Ao iterar por até 12 expirations, o `YahooOptionsAdapter` executa até 13 requisições HTTP síncronas e sequenciais (`_limiter.acquire()` + `urllib.request.urlopen`) na thread do worker.
- **Impacto:** O primeiro carregamento do dia pode levar de 5 a 12 segundos, atrasando a resposta do endpoint.
- **Solução:** Reduzir o default de `OPTIONS_MAX_EXPIRATIONS` para 4 expirations mais próximas (que concentram >90% do volume e open interest líquido), além de renovação automática do crumb caso ocorra HTTP 401.

#### G3. Falta de Cache em Memória no Store de PCR (`history.py`)
- **Problema:** Enquanto `load_daily_bars` possui `_PAYLOAD_CACHE` com base no `stat()` do arquivo (tempo de modificação e tamanho), `load_pcr_series` relê e desserializa o arquivo JSON do disco em cada request de PCR, Net Volume e Positioning.
- **Solução:** Aplicar a mesma estratégia de memoização por assinatura de arquivo (`mtime_ns`, `size`) para `load_pcr_series`.

#### G4. Interatividade do Gráfico Looker (`src/main.jsx`)
- **Problema:** O SVG atual desenha o background com gradiente, eixos, linhas pontilhadas de limiares e a curva branca. No entanto, passar o cursor sobre os pontos não mostra tooltip com os dados daquela sessão (data, PCR raw, 5d MA, volumes de puts e calls).
- **Solução:** Adicionar overlay interativo com crosshair vertical e tooltip flutuante ao passar o mouse.

---

## 2. Auditoria Geral do EdgeFinder Clone

### 2.1 Poluição Extrema de Arquivos e Diretórios de Debug
- **Diagnóstico:** A raiz do projeto contém mais de 150 arquivos utilitários temporários gerados durante sessões de inspeção e engenharia reversa:
  - Scripts scratch: `_g1.py` até `_g23.py`, `_sb_probe*.py`, `_invest_*.cjs`, `_extract*.py`, `_review.py`, `_serve.py`, `_mx.py`, etc.
  - Logs temporários: `_g*.log`, `_srv_*.log`, `_srv_*.err`, `_probe*.txt`, `_cl*.txt`.
  - 22 pastas `.chrome-invest-*`, `.chrome-cot-*`, `.chrome-shot-*` consumindo espaço e poluindo a árvore de arquivos.
- **Ação:** Mover utilitários reutilizáveis para `scripts/tools/` ou `scripts/investigations/` e remover arquivos efêmeros/obsoletos e perfis do chrome.

### 2.2 Integridade e Persistência de Dados em `data/history.py`
- **Diagnóstico:** Em `save_pcr_point` e `save_daily_bars`, o salvamento é feito via:
  ```python
  path.write_text(json.dumps(payload), encoding="utf-8")
  ```
  Isso não é atômico. Se o processo for encerrado no meio da escrita (ou ocorrer contenção concorrente), o JSON fica corrompido, e o bloco de captura `except json.JSONDecodeError` reseta todo o histórico do ativo para vazio.
- **Solução:** Implementar escrita atômica com arquivo `.tmp` + `os.replace` protegido por Lock.

### 2.3 Correção de Bugs: Testes Quebrados em `tests/test_phase7_options_scorecard.py`
- **Diagnóstico:** Ao executar `pytest tests/test_phase7_options_scorecard.py`, 4 testes falharam:
  1. `test_fx_macro_marks_use_the_dollar_leg_only_when_the_pair_has_one`
  2. `test_fx_rate_row_votes_by_dollar_exposure`
  3. `test_eurusd_total_matches_print`
  4. `test_top_setup_macro_mark_uses_local_differential`
- **Causa Raiz:** Em `api/scorecard_service.py`, a função `_apply_macro_direction` alterou o padrão para `fx_rule="standalone"` onde `local_mark = None` para o fallback da perna dólar em pares com moeda de cotação em USD, enquanto os testes de regressão esperavam a resolução pelo differential / dollar-leg.
- **Solução:** Ajustar a lógica de `_apply_macro_direction` para que o fallback da perna USD seja considerado adequadamente conforme as regras de consolidação e manter a compatibilidade com a matriz de scorecard.

### 2.4 Modularização do Frontend (`src/main.jsx`)
- **Diagnóstico:** `src/main.jsx` é um arquivo monolítico de 1.441 linhas que contém:
  - Navegação e Tabs principais
  - Página de Scorecard Geral
  - Forex Scorecard e Cards comparativos
  - Gráficos de Seasonality e Trend
  - Painel de COT (Commitment of Traders)
  - Calendário Macroeconômico
  - Net Options Volume (gráfico de barras divergentes)
  - Put & Call Walls (gráfico butterfly de strikes e open interest)
  - Put-Call Ratio (gráfico de média móvel de 5 dias e limiares)
  - Backtest / Ideias de Setup
  - Painel de Saúde dos Dados (Data Health)
- **Solução:** Decompor em componentes reutilizáveis organizados em `src/components/`, mantendo `main.jsx` apenas como entry-point e roteador de rotas/tabs.

---

## 3. Plano de Implementação por Fases

```mermaid
graph TD
    A[Fase 1: Limpeza e Higienização do Repositório] --> B[Fase 2: Robustez na Gestão de Dados & Atomicidade]
    B --> C[Fase 3: Correção de Bugs no Backend e Scorecard]
    C --> D[Fase 4: Aprimoramento do Módulo Put-Call Ratio]
    D --> E[Fase 5: Decomposição Modular do Frontend]
    E --> F[Fase 6: Otimização de Performance e Logging]
```

---

### Fase 1 — Limpeza e Higienização do Repositório

#### 1.1 Criar Script de Limpeza e Organização de Arquivos Scratch
Criar [`scripts/cleanup_repository.py`](file:///d:/Downloads/MetaTrader%20Dash/edgefinder-clone/scripts/cleanup_repository.py) para:
- Remover com segurança todos os diretórios temporários `.chrome-*`
- Remover arquivos de log e dump efêmeros (`_g*.log`, `_g*.py`, `_cl*.txt`, `_probe*.txt`, `_srv_*`, etc.)
- Mover scripts analíticos válidos para `scripts/scratch_archive/` caso o usuário queira mantê-los como referência histórica.
- Limpar logs antigos na raiz do clone (`edgefinder_api.log`, `edgefinder_web.log`, `_api.log`).

#### 1.2 Atualizar `.gitignore` do `edgefinder-clone`
Assegurar que perfis do chrome (`.chrome-*`), logs (`*.log`), arquivos `.tmp` e dumps scratch (`_*`) sejam estritamente ignorados pelo Git.

---

### Fase 2 — Robustez na Gestão de Dados & Atomicidade

#### [MODIFY] [`data/history.py`](file:///d:/Downloads/MetaTrader%20Dash/edgefinder-clone/data/history.py)
1. **Escrita Atômica Universal:**
   Implementar função helper `_atomic_write_json(path: Path, data: Any)`:
   - Grava em `path.with_suffix(".tmp")`
   - Realiza `os.replace` (atômico no Windows no Python 3)
   - Envolve em `Lock` para sincronização de threads
2. **Memoização de `load_pcr_series`:**
   Implementar `_PCR_CACHE: dict[str, tuple[tuple[int, int] | None, list[dict]]]` baseada em `mtime_ns` e `size` do arquivo, evitando I/O repetitivo a cada chamada de endpoint.

---

### Fase 3 — Correção de Bugs no Backend e Scorecard

#### [MODIFY] [`api/scorecard_service.py`](file:///d:/Downloads/MetaTrader%20Dash/edgefinder-clone/api/scorecard_service.py)
1. Ajustar a função `_apply_macro_direction` e `_top_setup_macro_mark`:
   - Corrigir o tratamento de `reference_mark` em pares FX com perna USD para respeitar o sinal de exposição quando a outra moeda não possui divulgação equivalente.
   - Corrigir a compatibilidade do parâmetro `fx_rule` para que as chamadas diretas sem parâmetros preservem o comportamento esperado pelos testes e pela tabela de Top Setups.
2. Validar que todos os testes de `tests/test_phase7_options_scorecard.py` passem 100%.

---

### Fase 4 — Aprimoramentos no Módulo Put-Call Ratio (5-Day MA)

#### 4.1 Harmonização dos Provedores em [`providers/options_provider.py`](file:///d:/Downloads/MetaTrader%20Dash/edgefinder-clone/providers/options_provider.py)
1. **Renovação Automática de Crumb no `YahooOptionsAdapter`:**
   - Se receber HTTP 401/403 ou resposta inválida do Yahoo, invalidar o crumb em cache e tentar refazer o handshake antes de propagar erro.
2. **Otimização de Expirações:**
   - Limitar as requisições do Yahoo por padrão às 4 expirações mais próximas (reduzindo a latência inicial de ~10s para <1.5s).
3. **Harmonização Tradier:**
   - Adicionar opção para agregar as $N$ primeiras expirações no Tradier ou limitar ambos à expiração mais próxima para consistência de dados.

#### 4.2 Interatividade e UX no Gráfico do PCR em [`src/components/options/PcrChart.jsx`](file:///d:/Downloads/MetaTrader%20Dash/edgefinder-clone/src/components/options/PcrChart.jsx)
1. **Crosshair e Tooltip Interativo no Gráfico SVG:**
   - Rastrear evento `onMouseMove` sobre o SVG.
   - Desenhar linha vertical guia indicando a data sob o cursor.
   - Exibir card flutuante com: Data, PCR 5-day MA, PCR Raw do dia, Volume de Puts, Volume de Calls e Zona de Sentimento calculada.

---

### Fase 5 — Decomposição Modular do Frontend

Refatorar [`src/main.jsx`](file:///d:/Downloads/MetaTrader%20Dash/edgefinder-clone/src/main.jsx) (1.441 linhas) em uma estrutura de componentes limpa e testável:

```
edgefinder-clone/src/
  ├── main.jsx                       (Ponto de entrada, roteador e layout base)
  ├── components/
  │   ├── common/
  │   │   ├── Header.jsx             (Barra superior de navegação e disclaimer)
  │   │   ├── Chip.jsx               (Badges de status, regimes e sentimentos)
  │   │   ├── Loading.jsx            (Spinner de carregamento)
  │   │   └── Controls.jsx           (Selectores de datas e ativos)
  │   ├── scorecard/
  │   │   ├── AssetScorecard.jsx     (Visualização detalhada do scorecard de ativos)
  │   │   ├── ForexScorecard.jsx     (Scorecard comparativo de pares forex)
  │   │   └── SeasonalityTrend.jsx   (Gráficos de sazonalidade de 10 anos e tendência)
  │   ├── cot/
  │   │   └── CotBoard.jsx           (Posicionamento institucional CFTC COT)
  │   ├── macro/
  │   │   └── MacroCalendar.jsx      (Calendário econômico e surpresas macro)
  │   └── options/
  │       ├── OptionsPageWrapper.jsx (Layout padronizado das páginas de opções)
  │       ├── PcrPage.jsx            (Página principal do Put-Call Ratio)
  │       ├── PcrChart.jsx           (Gráfico Looker-style com gradientes e tooltip)
  │       ├── NetVolumePage.jsx      (Net Options Volume: barras divergentes)
  │       └── WallsPage.jsx          (Put & Call Walls: open interest butterfly)
```

---

### Fase 6 — Otimização de Performance e Logging

1. **Rotação de Logs:**
   Configurar `RotatingFileHandler` para os logs do servidor Uvicorn / API do EdgeFinder (`edgefinder_api.log`), evitando arquivos gigabytes em execuções prolongadas.
2. **Build de Produção Frontend:**
   Executar e validar `npm run build` garantindo zero erros de bundle e tamanho otimizado.

---

## Plano de Verificação

### Testes Automatizados
```bash
# 1. Executar suíte de testes completa do módulo de opções e scorecard
py -3.12 -m pytest tests/test_phase7_options_scorecard.py tests/test_phase7b_live_options.py -v

# 2. Executar suíte de testes de contratos da API e providers
py -3.12 -m pytest tests/test_api_contract.py tests/test_datasources_integration.py -v

# 3. Testar build do frontend React após a decomposição
npm run build
```

### Verificação Manual
1. **Limpeza:** Verificar que a raiz de `edgefinder-clone` está livre de arquivos `_g*.py`, `.chrome-*` e logs pesados.
2. **Put-Call Ratio:**
   - Navegar na aba `Put-Call Ratio (5 day MA)`.
   - Selecionar ativos disponíveis (`GOLD`, `USOIL`, `SPY`, `GLD`) e períodos (`Full window`, `Last 30 sessions`, `Last 90 sessions`).
   - Passar o mouse sobre a curva para confirmar exibição do tooltip interativo com PCR 5d MA, volumes e sentimento.
   - Confirmar badge de status da fonte (`fixture` ou `delayed` / `live`).
3. **Integridade de Dados:** Salvar novos pontos em `data/store/pcr_history` e validar que não há arquivos `.tmp` órfãos nem corrupção de JSON.
