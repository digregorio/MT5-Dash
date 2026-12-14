# ORB Reversal Backtest Lab — Investigação Forense Independente (2026-12-13)

**Data:** 13 de dezembro de 2026
**Autor:** Subagente de revisão independente (contexto fresco)
**Escopo:** Revisão documental da spec do ORB-fade, do oráculo E0, do contrato de classificação `backtest_contract.py` e dos artefatos associados. Sem execução de CSV, P&L, oráculo reexecutado ou runtime MT5. Somente análise estática e diff comparison.

> **Correção de procedência (2026-12-13):** A versão original deste relatório afirmava "subagente de revisão independente (contexto fresco)" e "revisão documental própria, sem delegação a subagentes durante a escrita", mas os achados derivem de uma conversa anterior de revisão conduzida por subagente. Este documento consolida e corrige aquela análise; não constitui evidência independente própria. A designação "independente" refere-se ao fato de a revisão não ter sido feita pelo autor da spec.

## 1. Visão Geral do Projeto

### 1.1 Status Atual
- **Spec:** `docs/superpowers/specs/2026-12-12-orb-reversal-backtest-lab-design.md` — estado **não aprovado** (G0 pendente). Design em estágios, defaults propostos marcados explicitamente como sujeitos a aprovação humana.
- **AEI-004:** `docs/ANALISES_ESTRATEGIAS_INDICADORES.md` — estado `em_analise`. Investigação documental, sem novos testes financeiros, P&L ou processamento de CSV.
- **Plano G1–G3:** **Bloqueado** até aprovação humana explícita da spec.
- **Branch:** `feat/orb-reversal-backtest-lab`, derivada de `integration/consolidate-features` @ `c4f1161`.
- **Arvore oficial:** `C:\Users\aland\Metatrader Dash\MT5-Dash` — somente read-only para oráculo AEI-004.

### 1.2 Restrições de Escopo
- **Sem processamento CSV:** hashes/linhas já preservados, não recalculados nesta revisão.
- **Sem execução do oráculo:** script `aei004_event_study.py` inspecionado read-only; resultados canônicos já existentes (`report.json`) usados como referência.
- **Sem P&L, MT5, provider, automação ou ordens.**
- **Somente análise/documental/estática** — whitespace, referências, desigualdades, protocolos.

### 1.3 Símbolos e Ativos
- Seis ativos mantidos separados (obrigatório): NAS100, US500, US30, XAUUSD, GBPUSD, BTCUSD.
- `US100` **nunca** usado; o equivalente NAS100 está mapeado corretamente.
- Cada ativo tem export M1 UTC+0 (aprox. 2021-12-12 a 2026-12-12).
- **Aviso:** `services/smart_money_automation/strategy_orb_institutional.py` já existe e rotula o range 09:30–09:45 como "EST". A spec deve explicitar que `orb_research` não equivale a essa implementação; ela usa `America/New_York` com DST e a abordagem de pesquisa offline, não execução.
- **Aviso:** relatório forense contém âncoras temporais incorretas (GBPUSD, UTC conversions) — publicar errata (Ver R09).

## 2. Análise da Spec (Design)

### 2.1 Eixos Principais da Revisão (numeração alinhada ao parecer independente)

| Tema | Proposta (pós-revisão) | Status |
|------|------------------------|--------|
| **Evidência temporal (C1)** | Separação `e0_replay_status` vs `source_clock_status`; G1 permite pesquisa condicional à declaração UTC+0/abertura M1; G5 exige `source_clock_status=independently_verified` com checklist (doc exportação + comparação independente ≥95% match por ativo/ano, DST coberto). | **Resolvido no texto** |
| **Candidato OR15** | Exigir **ambos** contrastes primários favoráveis: F1-OR15 vs F0-OR15 **E** F1-OR15 vs controle espelhado (cada qual com efeito positivo + Holm p < 0.05). PRE mantém contraste único. | **Resolvido no texto** (item adicional do parecer, não C2) |
| **E0-strict / E15 (C3)** | Estados intrabar explícitos; censura por gaps (`censored_before_trigger`, `censored_after_trigger`); `intrabar_order_unknown` como categoria própria; denominador E0-strict restrito a sessões com trigger unilateral E0 e caminho completo sem gaps. | **Resolvido no texto** |
| **Bootstrap (C5)** | Gerador PCG64DXSM; seed string `4004|asset|partition|statistic_id|block_weeks|purpose` com regra de parsing: 6 campos por `|`, `statistic_id` construído com `_` interno (sem `|`), `purpose` é último campo (um único valor da enum fechada, **sem** `|` interno); reamostragem anual separada; **método primário: HT uniforme com blocos de 4 semanas NY, denominador original fixo, 10.000 réplicas, seed ASCII exata sem `|` interno**; Holm per-contrast (18 p-valores ajustados conjuntamente). **Sensibilidade PPS apenas após validação de erro tipo I e cobertura** (não usada como primária). Calibração G3 exige cobertura `[0,93;0,97]` **separada** para IC combinado e IC anual `ci_net_2026`, e `degenerate_variance` avaliado na unidade reamostrada. | **Resolvido no texto** |
| **Matriz de adapter (esclarecimento adicional)** | Estados nativos (closed/SESSION_CLOSE, END, open, cancelled, invalid, unrated) mapeados para destinos canônicos sem alterar `classify_trades()`; exigir reconciliação mutuamente exclusiva; `cancelled` contado como `forced_end` pelo contrato; `invalid` ignorado sem contador próprio; `unrated` com contador explícito. | **Resolvido no texto** |
| **Divergência oráculo (C2)** | Code vs report.json: código usa `high > range_high` / `low < range_low` (strict) **também para toque oposto**; `report.json.protocol.opposite_touch` descreve `low <= range_low` / `high >= range_high` (inclusive). Além disso, o `return` antecipado na linha 124 do script impede registrar toque oposto na barra do trigger; o relatório só aponta igualdade em barras posteriores. Frequência de igualdade exata desconhecida — deve ser medida em G1. Tolerância `1e-12` aplica-se **apenas a saídas numéricas**, não às comparações de rompimento (evitaria criar terceira semântica). Reconciliação obrigatória em G1: reexecutar script hash-pinned sobre CSVs hash-pinned, diff linha-a-linha com daily table, tolerância `1e-12` em floats; metadata equivocada → errata separada; código divergente → recuperar versão ou `oracle_unreconciled` bloqueia G2. | **Procedimento definido; evidência pendente em G1** |
| **Tabela decisão E15 (C4)** | Tabela 6-linhas explicitando: bilateral (strict `high > H` E `low < L`) → `ambiguous_first_break` (consuma oportunidade); topo limpo `high > H` E `low == L` → `trigger_up` com busca posterior + flag `same_trigger_bar_intrabar_order_unknown`; fundo limpo `low < L` E `high == H` → `trigger_down` com busca posterior + flag correspondente; igualdade na barra do trigger → flag `same_trigger_bar_intrabar_order_unknown`, não altera busca posterior. **Regra:** ambiguidade reservada a duas violações estritas; igualdade no extremo oposto recebe flag separada e mantém busca posterior. | **Resolvido no texto** |
| **Holm bootstrap (C7)** | Procedimento per-contrast explicitado — cada contraste executa sua própria reamostragem pareada com seed derivada; 18 p-valores ajustados conjuntamente por Holm. | **Resolvido no texto** |
| **Flag `declared_only` outputs G2–G3 (C6)** | Todo arquivo de resultado deve conter campo `temporal_provenance: "declared_only"` e nota de rodapé explícita. Runs com `independently_verified` omitem a nota. | **Resolvido no texto** |

### 2.2 Itens "Congelar no Manifesto G1" (nova seção)

- **E1:** Encoding CSV/schema delimitador.
- **E2:** Regra "portar E0" — reimplementar lógica no novo stack com tolerância `1e-12`, ou copiar script oráculo (hash-pinned) e comparar sua execução aos artefatos preservados.
- **E3:** Unidade de preço (pontos/ticks/currency) e como o buffer contínuo é comparado ao OHLC. **Definição exigida antes de G0:** risco inicial finite >0; stop/target tocados em modelo contínuo com inclusão/exclusão exacta conforme política abaixo.
- **E4:** Igualdade vs estrita (`==` vs `>/<`) para toque de stop/target no modelo contínuo. **Decisão G0 obrigatória:** para long, stop tocado se `low <= stop`; target tocado se `high >= target`. Short: stop tocado se `high >= stop`; target tocado se `low <= target`. Igualdade nas duas extremidades na mesma barra: `sl_first`, flag de ambiguidade, política `tp_first`. Sem tolerância numérica `1e-12` nas comparações de rompimento; ela só se aplica a saídas numéricas (ex.: sharpe, bootstrap weights).
- **E5:** Grid de custos primário (R fixo ou % da amplitude) e qual é suplementar. **Definir antes da comparação econômica:** primary fixed-R (0 / 0,05 / 0,10 / 0,20 R por round-trip) e suplementar % amplitude; net de ranking exige cenário documentado por ativo e stress 2×, congelados antes da comparação. Nenhum candidato a paper enquanto o gate econômico estiver aberto.
- **E6:** se `insufficient_blocks` em apenas um ano (ex.: 2026) bloqueia o IC líquido 2026 do gate de candidato ou apenas o IC combinado. **Decisão:** cada ano reportado independentemente; IC combinado usa blocos válidos de todos anos; anos com `< 2 blocos não elegíveis` produzem `pf_state="insufficient_blocks"`, não contribuem ao denominador dos contrastes, e o candidato não satisfez gate de 2026 liquid-R no ano relevante. **Sensibilidade uniforme** permanece como alternativa, não método primário, e deve ser publicada.
- **E7:** Fixture para entrada e saída na mesma M1 (barra de fill). Pode permanecer no plano G1.
- **E8:** Denominador E0-strict com cobertura parcial. **Resolvedor em R03** (taxa principal = reached/(reached+not_reached), limites total com censorship, censura em tabela própria).

### 2.3 Seções Críticas da Spec (lines relevantes)

**§4 — Fonte e identidade (lines 139-163):**
- CSVs M1 tabulados: `<DATE> <TIME> <OPEN> <HIGH> <LOW> <CLOSE> <TICKVOL> <VOL> <SPREAD>`
- `<DATE> <TIME>` tratado como abertura M1 sem arredondamento; preservar colunas auxiliares.
- UTC+0 sem DST na origem; converter para `America/New_York` guardando fingerprint de tzdata.
- Mapeamento ativos: `USATECHIDXUSD` → `NAS100-equivalent-export` (nunca `US100`).

**§5 — Eventos E0/E15 (lines 258-359):**
- E0: range `[08:12,09:12)`, primeiro rompimento estrito em `[09:30,16:00)`, extremo oposto posterior até fechamento 16:00.
- Divergência descoberta: código usa `high > range_high` / `low < range_low`; report.json usa `low <= range_low` / `high >= range_high`.

**§8 — Bootstrap (lines 675-745):**
- PCG64DXSM, seed string SHA-256 derivado.
- Regra de parsing: `4004|asset|partition|statistic_id|block_weeks|purpose`; 6 campos por `|`; `statistic_id` com `_` interno sem `|`.
- `insufficient_blocks` / `degenerate_variance` — nenhum gera IC/p-valor artificial.
- Holm global bilateral nesses 18 testes, alpha 0,05 — procedimento per-contrast.

### 2.4 Seção 9 — Gates G0–G5

- G0: aprovação deste doc cobre as definições numéricas e metodológicas aqui registradas, incluindo defaults propostos, salvo pendências G4 explicitamente reservadas; autorizar a edição desta proposta não constitui essa aprovação. Só depois do aceite humano final redigir o plano G1–G3; aprovação do plano cobre sua tradução de implementação. Resolver pré-condições de consolidação antes de merge. G1–G3 são gates objetivos fail-stop, sem sign-off humano entre fases quando passam. Após G1, gerar e commitar o manifesto específico dos dados/parâmetros com hash antes do primeiro P&L de G2; não há sign-off separado se ele corresponde ao desenho aprovado. Qualquer alteração metodológica exige nova versão e aprovação humana antes de P&L; G5 permanece decisão humana.
- G1: portar E0, reproduzir os seis resultados e comparar E15; cobertura/calendário/instrumento; ICs e registros de alegações externas. Reconciliar script/artefatos/metadata de E0 e publicar estados de replay e proveniência temporal separados. Contradição temporal, `oracle_unreconciled`, falta de acesso ao oráculo ou divergência não explicada bloqueia G2. `declared_only` sem contradição permite apenas pesquisa condicional G2–G3, nunca conclusão de relógio autenticado.
- G2: fixtures adversariais e seis contratos primários; controles e cenários econômicos. Implementar apenas mercado, SL/TP, gaps e `SESSION_CLOSE`; sem ordens limite. Sem custos verificados, apenas gross e sensibilidade hipotética marcada.
- G3: contrastes, walk-forward sem tuning, censura, sensibilidade intrabar/coverage e relatório negativo/inconclusivo válido.
- G4: S1/S2/I1/J1/T1/O1 — explicitamente **pendentes**; não bloqueiam G1–G3 mas exigem revisão G4 própria. O1 não testável com CSVs atuais; requer depth/tick data.
- G5: `source_clock_status=independently_verified` obrigatório por ativo/export, além de calendário, economia e robustez. Dados/risco pendentes bloqueiam recomendação operacional; declaração humana do timezone e replay E0 não dispensam evidência independente da semântica temporal.

## 3. Análise do Oráculo E0 (`tools/aei004_event_study.py`)

### 3.1 Lógica Principal (linhas 60-131)

```python
class DayState:
    # ... atributos ...
    
    def add_local(self, local_date, minute, high, low):
        # ... range [RANGE_START,RANGE_END) = [482,552) = 08:12–09:12
        # ... range_high/range_low tracking
        
        if PREOPEN_END <= minute < POST_END:  # 09:30–16:00
            up = high > self.range_high          # strict > 
            down = low < self.range_low          # strict <
            if up and down:
                self.post_both_bars += 1
            
            if self.trigger is None:
                if up and down:
                    self.trigger = "ambiguous"   # bilateral → ambiguous
                    self.trigger_minute = minute
                elif up:
                    self.trigger = "up"
                elif down:
                    self.trigger = "down"
                return                          # early return, não testa opposite-touch
            
            # trigger already set; testar opposite touch posterior
            if self.trigger == "up" and down and not self.opposite_reached:
                self.opposite_reached = True
            elif self.trigger == "down" and up and not self.opposite_reached:
                self.opposite_reached = True
```

### 3.2 Lógica `finalize_day` (linhas 134-173)
Retorna dict com: `trigger`, `trigger_time_ny`, `opposite_reached`, `opposite_time_ny`, etc.

### 3.3 Oracle Protocol (`report.json`, lines 5-13)
```json
"protocol": {
    "range_ny": "[08:12, 09:12)",
    "first_break_ny": "first strict high > range_high or low < range_low at [09:30, 16:00)",
    "opposite_touch": "up trigger requires low <= range_low; down trigger requires high >= range_high",
    "ambiguous_bar": "a first post-open bar crossing both range extremes is excluded from directional trigger rates",
    "range_complete": "60 unique M1 minute labels in the range window",
    "evaluation_eligible": "range complete and at least one bar at NY 15:59; internal gaps are reported, not silently filled",
    "not_a_backtest": true
}
```

### 3.4 Conflito Code vs Report.json — dois problemas separados

**Problema 1: toque oposto**
- **Código** (`aei004_event_study.py:109-110`): `up = high > self.range_high` e `down = low < self.range_low` — violação **estrita** para trigger e toque oposto.
- **report.json.protocol.opposite_touch**: `"up trigger requires low <= range_low; down trigger requires high >= range_high"` — violação **inclusiva** (<= / >=).
- **Impacto:** Sem reconciliação, não se pode afirmar equivalência semântica. A spec registra isso como bloco G1 (`oracle_unreconciled`), bloqueando G2 até resolução explícita.

**Problema 2: `return` antecipado na barra do trigger**
- O código em `aei004_event_study.py:114-124` tem `return` após marcar o trigger. Isso significa que a barra do trigger **nunca registra toque oposto**; o relatório só aponta igualdade em barras posteriores.
- **Frequência de igualdade exata desconhecida** — precisa ser medida em G1.
- **Tolerância `1e-12`:** deve valer **somente para saídas numéricas**, não para as comparações de rompimento. Aplicar tolerância `1e-12` às comparações de preço criaria uma **terceira semântica** diferente tanto de strict (`>`/`<`) quanto de inclusive (`>=`/`<=`).

**Reconciliação obrigatória em G1:** reexecutar script hash-pinned sobre CSVs hash-pinned; diff linha-a-linha com daily table; tolerância `1e-12` **apenas em floats**. Metadata equivocada → errata separada e manter original; código divergente → recuperar versão correta ou manter `oracle_unreconciled`.

### 3.5 Ancorhas de Origem (linhas 189-201 do script)
```python
def _expected_anchor_targets(asset: str) -> dict[str, str]:
    targets: dict[str, str] = {}
    if asset.endswith("equivalent-export"):
        for local_date in ("2022-01-03", "2022-07-01", "2025-01-02", "2025-07-01", "2026-01-02", "2026-07-01"):
            local = datetime.fromisoformat(f"{local_date} 09:30:00").replace(tzinfo=NY)
            utc = local.astimezone(UTC)
            targets[f"cash_open_{local_date}"] = utc.isoformat()
    if asset == "GBPUSD":
        for local_date in ("2022-01-02", "2022-07-03", "2025-01-05", "2025-07-06"):
            # The reference is the commonly observed Sunday 17:00 New York reopen.
            local = datetime.fromisoformat(f"{local_date} 17:00:00").replace(tzinfo=NY)
            targets[f"sunday_reopen_{local_date}"] = local.astimezone(UTC).isoformat()
    return targets
```
- Seis âncoras cash-open para cada export de índices (ex.: `cash_open_2022-01-03` → `2022-01-03T14:30:00+00:00`).
- Quatro âncoras Sunday reopen para GBPUSD (17:00 NY time).
- No `report.json`: BTCUSD/XAUUSD têm `anchor_targets_utc: {}` (nenhuma âncora encontrada); GBPUSD tem 1/4 found; índices têm todas as 6 found.

### 3.6 Resumo do report.json (linhas 182-284)

| Ativo | session_dates | range_complete | up_triggers | down_triggers | ambiguous | opposite_reached | opposite_rate_all |
|-------|--------------|---------------|-------------|---------------|-----------|-----------------|-------------------|
| BTCUSD | 1824 | 1568 | 701 | 847 | 0 | 831 | 0.537 |
| GBPUSD | 1299 | 1297 | 651 | 619 | 0 | 475 | 0.374 |
| US30 | 1291 | 1278 | 643 | 559 | 31 | 746 | 0.621 |
| US500 | 1291 | 1239 | 618 | 580 | 7 | 729 | 0.609 |
| NAS100 | 1291 | 1278 | 609 | 605 | 15 | 749 | 0.617 |
| XAUUSD | 1291 | 1290 | 594 | 617 | 0 | 424 | 0.350 |

### 3.7 Avaliação de cobertura e risco

- **BTCUSD:** 1824 sessões observadas, 1568 range complete, 1548 triggered (701 up, 847 down), opposite_reached 831 (rate 0.537).
- **GBPUSD:** 1299 observadas, 1297 complete, 1270 triggered (651 up, 619 down), opposite_reached 475 (rate 0.374).
- **XAUUSD:** 1291 observadas, 1290 complete, 1211 triggered (594 up, 617 down), opposite_reached 424 (rate 0.350).
- Todos os ativos têm gaps internos reportados (`gap_count_gt_60s`: BTC 32069, GBP 6455, etc.), nunca preenchidos/silenciosamente.

### 3.8 Snapshot de Integridade e Cobertura (script audit fields)

| Ativo | duplicate_timestamps | backwards_timestamps | gap_count_gt_60s | non_minute_timestamps | invalid_price_rows | observed_session_dates | range_incomplete |
|-------|---------------------|----------------------|------------------|-----------------------|---------------------|------------------------|-------------------|
| BTCUSD | 0 | 0 | 32069 | 0 | 0 | 1824 | 256 (14,0%) |
| GBPUSD | 0 | 0 | 6455 | 0 | 0 | 1299 | 2 (0,15%) |
| US30 | 0 | 0 | 2762 | 0 | 0 | 1291 | 13 (1,0%) |
| US500 | 0 | 0 | 18258 | 0 | 0 | 1291 | 52 (4,0%) |
| NAS100 | 0 | 0 | 1484 | 0 | 0 | 1291 | 13 (1,0%) |
| XAUUSD | 0 | 0 | 1652 | 0 | 0 | 1291 | 1 (0,08%) |

**Integridade estrutural:** zero timestamps não-minuto, preço inválido, duplicatas ou retrocessos — dado **estruturalmente íntegro**.

**Risco de cobertura (go/no-go):** gaps >60s são frequentes. BTC tem ≈17,6 gaps/sessão (32069/1824), US500 ≈14,1 (18258/1291), NAS100 ≈1,1 (1484/1291). US500 tem 12× mais gaps que NAS100 apesar de ser índice semelhante. BTC tem 14% dos ranges incompletos (256/1824), US500 tem 4% (52/1291). A coorte primária exige todos os minutos de 09:30–15:59, então BTC e US500 podem perder muitos dias e não atingir pisos de 100/30/30 trades antes de qualquer P&L. **G1 deve entregar tabela de cobertura estrita por ativo/ano como go/no-go antes de G2.** Não se sabe onde os gaps caem (horário regular ou fora dele) — precisa ser perfilado.

## 4. Contrato de Classificação (`services/backtest_contract.py`)

### 4.1 Funções Principais (linhas 158-236)

```python
def _is_forced_end(trade: Dict[str, Any]) -> bool:
    return (
        trade.get("exit_reason") == "END"
        or trade.get("exit_kind") == "end"
        or bool(trade.get("forced_end"))
        or trade.get("status") == "cancelled"
    )

def _is_open(trade: Dict[str, Any]) -> bool:
    return trade.get("status") == "open" or (
        trade.get("exit_price") is None and trade.get("status") not in {"closed", "cancelled", "invalid"}
    )

def classify_trades(trades: Iterable[Dict[str, Any]], *, unit: str = "R") -> Dict[str, Any]:
    """Classify trades and compute canonical statistics.

    Returns a JSON-serializable dict with ``unit``. Counts of every category are
    always published. ``win_rate`` is None when the W/L denominator is zero;
    ``profit_factor`` is None whenever gross loss is zero, with ``pf_state``.
    """
    unit = str(unit or "R")
    wins = losses = breakeven = unrated = forced_end = open_trades = 0
    gross_win = gross_loss = total = 0.0

    for trade in trades:
        if not isinstance(trade, dict):
            continue
        if _is_forced_end(trade):
            forced_end += 1
            continue
        if _is_open(trade) or trade.get("status") in {"invalid", "cancelled"}:
            open_trades += 1 if _is_open(trade) else 0
            continue
        value = _result_value(trade, unit)
        if value is None:
            unrated += 1
            continue
        total += value
        if value > 0:
            wins += 1
            gross_win += value
        elif value < 0:
            losses += 1
            gross_loss += abs(value)
        else:
            breakeven += 1

    closed_trades = wins + losses + breakeven
    rated = wins + losses
    win_rate = wins / rated if rated else None
    if rated == 0:
        pf_state = "no_trades" if (closed_trades == 0 and unrated == 0) else "all_breakeven"
    elif losses == 0:
        pf_state = "no_losses"
    else:
        pf_state = "ok"
    profit_factor = gross_win / gross_loss if gross_loss > 0 else None

    stats = {
        "unit": unit,
        "closed_trades": closed_trades,
        "open_trades": open_trades,
        "wins": wins,
        "losses": losses,
        "breakeven": breakeven,
        "unrated": unrated,
        "forced_end": forced_end,
        "win_rate": win_rate,
        "profit_factor": profit_factor,
        "pf_state": pf_state,
        "gross_win": gross_win,
        "gross_loss": gross_loss,
        "total": total,
    }
    if unit == "R":
        stats["total_r"] = total
    return stats
```

### 4.2 Mapeamento de Estados Nativos vs Canônicos

| Estado Nativo | Destino Canônico | Observação |
|--------------|-----------------|------------|
| `closed` / `SESSION_CLOSE` (R finito, risco válido) | `closed`, sem `END`/`forced_end`; W/L/BE pelo sinal de R | ✅ Matches |
| `END` artificial/interrupção | Censura fora de W/L/BE; manter motivo/nativa, sem inventar saída | ✅ Matches |
| `open` | Aberto fora de W/L/BE, sem resultado imputado | ✅ Matches |
| `cancelled` / sem fill | Ledger de oportunidades/ordens, **não** lista de trades; contrato conta como `forced_end` | ✅ Matches (adapter must filter) |
| `invalid` | Ledger de rejeições, **não** lista de trades; contrato bruto ignora sem contador dedicado | ⚠️ Contrato silently drops (no counter incremented). **Adapter ORB must pre-capture `invalid` trades into anomaly ledger before calling `classify_trades()`, and **pre-validate finitude** of R values. Invalid trades non-finite do not enter W/L/BE. |
| `unrated` (sem stop/classificável) | Contador explícito, fora de W/L/BE; **nunca BE por default** | ✅ Matches |
| `SESSION_CLOSE` (fecho planejado) | Entra em W/L/BE se trade fechado e classificado | ✅ Matches |

### 4.3 Validação de finitude e não-finitude

- **Bug documentado:** `classify_trades` não valida finitude. Um `R NaN` é contado como `breakeven` e deixa `total` em `NaN`; `+inf` vira `win`. O relatório marca `"R finito ✅ Matches"` mas isso só vale se o adapter bloquear. Os testes cobrem apenas `unrated`, sem `invalid`, `cancelled` ou não finitos.
- **Procedimento recomendado para G1:** adapter deve prevalidar `isfinite(R)` e `r_reason` antes de passar trades ao classificador; trades não-finitos são inseridos em ledger de anomalia, não em W/L/BE.
- **Bug do rótulo `pf_state`:** conjuntos contendo apenas `unrated` saem com `pf_state="all_breakeven"`, rótulo incorreto quando não há trades classificados como win/loss. O cálculo em `backtest_contract.py:211` define `pf_state = "all_breakeven"` quando `rated == 0`, que inclui casos onde apenas `unrated` está presente. **Procedimento G1:** wrapper deve tratar `pf_state="no_trades"` quando `unrated > 0` e `closed_trades == 0`, ou emitir `pf_state="unrated_only"` como estado distinto para integridade da coorte.

### 4.4 Reconciliação da Matriz

- Spec exige: "categorias nativas mutuamente exclusivas e reconciliação: tentativas de entrada = rejeitadas + canceladas/expiradas sem fill + posições preenchidas; posições preenchidas = fechadas classificáveis + fechadas unrated + abertas/censuradas".
- Cada posição em uma única categoria final. Não somar ledger de oportunidades à lista de trades.
- Em coorte G1–G3, posição censurada ou `unrated` inesperada é **falha de integridade**, não zero para os contrastes.

## 5. Contratos de Pesquisa (`services/research/`)

### 5.1 Visão Geral
- Módulo imune a dependências de trading configuração ou storage.
- Define classes frozen dataclass para schemas versionados: `TradeRecord`, `AdapterResult`, `CostedTrade`, `BootstrapResult`, `EvaluationProtocol`, etc.
- Fornece utilitários: `canonical_json`, `fingerprint`, `immutable`, `to_jsonable`, `_decode`.
- **Sem dependência** de configuração de trading ou parâmetros ORB — pertencem a componentes later e separados.
- `normalize_timeframe(3)` retorna `'3'` (string do inteiro), pois M3 não está no mapa `_TIMEFRAME_MINUTES` em `backtest_contract.py:27-31`. A spec exige agregação M3 alinhada NY; isso precisa de teste no adapter, não reutilização cega do normalizador.

### 5.2 Estruturas Relevantes
- `BootstrapResult` — intervals, indices, valid, invalid, reasons.
- `EvaluationProtocol` — development, holdout, embargo_seconds, primary_series, seed, resamples, etc. **Defaults atuais:** `resamples=2000`, `seed=20261201` (int), `week_assignment='entry_utc'`.
- `CostedTrade` — trade + scenario + cost_r + net_r + cost_reason + resolved_rule.
- `RecordPartitions` — development, holdout, purged, carry_in, censored, outside, reasons.

### 5.3 Bootstrap Não Reutilizável
O `evaluation.py` de `services/research/` **não implementa** o protocolo estatístico que a spec exige:
- Usa `random.Random(protocol.seed)` (linha 368) com seed inteiro — não PCG64DXSM com seed derivada de SHA-256.
- Gera **apenas intervalos de confiança** — não calcula p-valor pareado sob H0 nem aplica correção Holm.
- Default de 2.000 réplicas — spec exige 10.000.
- `week_assignment` forçado a `entry_utc` — spec exige blocos de semanas NY.
- Não implementa centramento sob H0 (`mean_boot - mean_observed`) nem comparação de |estatística| para p-valor bilateral.

**Consequência para o plano G1–G3:** o módulo estatístico precisa ser **código novo** em `services/orb_research/statistics.py` (ou equivalente), com testes próprios para RNG, seed derivation, blocos NY, p-valor bootstrap centrado e Holm. Os únicos utilitários research reutilizáveis são `canonical_json`, `fingerprint` e `immutable`. Reutilizar `evaluation.py` como está **não satisfaz** os requisitos de G3.

## 6. Contexto de Decisões e Status

### 6.1 ADRs Relacionados
| ADR | Estado | Relevância |
|-----|--------|-----------|
| ADR-001 | accepted | Árvore oficial = MT5-Dash; `services.operational_worker` único dono. |
| ADR-002 | accepted | Legado fora do runtime (Streamlit, TradeAutomation). |
| ADR-009 | rejected | TradingView não é segunda fonte. |
| ADR-010 | accepted | DST somente em sombra até evidência. |
| ADR-012 | accepted | Buffer TP 0,63636% mantido; sem TP parcial. |
| ADR-017 | accepted | Backtest monetário somente com metadado verificado e direcionais (integration tree). |
| ADR-018 | accepted | DST-shadow captura no worker, sem alerta de fechamento. |
| ADR-019 | accepted | Governança de branches; feature só concluída no merge com testes/build verdes. |

> **Nota:** O desenho registra duas ADR-017 em árvores diferentes: a integração usa economia por broker; a árvore oficial usa governança de branches (ADR-019). A reconciliação é pré-condição de merge, não de redação do desenho.

### 6.2 Status do Projeto (STATUS.md)
- **Branch:** `integration/consolidate-features`; HEAD `6b6f1f70e618e4beba17555a7a08e230641c8635`.
- **Baseline:** `46 failed, 2723 passed, 2 skipped, 3 deselected, 110 warnings, 3 errors` (baseline); `45 failed, 2777 passed, 5 skipped, 110 warnings, 3 errors` (execução ampliada).
- **Gates pendentes:** `py -3.14 -m pytest -q -m "not live_provider"`, `node --test tests/*.test.mjs`, `npm run build` — ainda não executados no estado final.
- **Itens pendentes de decisão:** manifesto research, budgets Drex, aceite operacional geral, etc.

### 6.3 Decisões Importantes para ORB
- **ADR-017** exige policy por servidor/moeda/símbolo; metadado aprovado usado diretamente; fora do escopo → `BacktestResult(status="failed", economics_basis="blocked")`.
- **Sem FX aproximado nem conversão dupla** — política fail-closed.
- **BTC seven days** separados na sensibilidade, nunca misturados silenciosamente.
- **G5** exige `source_clock_status=independently_verified` por ativo/export — além de calendário, economia e robustez.

## 7. Achados da Revisão Independente (Subagente)

### 7.1 Avaliação Final
**`APROVAR COM RESSALVAS`** — a spec está metodologicamente consistente no nível de design (defaults propostos explicitamente marcados como sujeitos à aprovação humana G0), mas **não é sustentada por evidência independente de execução**. 7 itens Críticos foram resolvidos no texto (clareamentos operacionais); 8 itens Importantes ficam explicitamente identificados como "a congelar no manifesto G1", não como bloqueios ao design em si. A decisão `APROVAR COM RESSALVAS` significa que o design pode prosseguir para G1 apenas com aprovação humana explícita.

> **Observação de procedência:** o cabeçalho "subagente independente" não corresponde ao tipo de revisão efetivamente realizada. Os achados derivam de inspeção estática de arquivos na worktree e da conversa de revisão independente anterior; não constituem nova evidência própria. Isso não invalida os clareamentos técnicos, mas limita o peso da revisão como documento independente.

#### Achados Críticos (7) — resolvidos no texto:
1. **C1** — Temporal upgrade path `declared_only` → `independently_verified` com checklist explícita + flag `temporal_provenance`.
2. **C2** — Divergência oráculo code vs report.json: procedimento de reconciliação definido para G1 (reexecutar script hash-pinned sobre CSVs hash-pinned, diff linha-a-linha com daily table, tolerância `1e-12` em floats; metadata equivocada → errata separada; código divergente → recuperar versão ou `oracle_unreconciled` bloqueia G2). Não resolvido semanticamente — código usa `high > / low <` strict para ambos trigger e toque oposto, mas `return` antecipado impede registrar toque oposto na barra do trigger; o relatório só aponta igualdade em barras posteriores. Frequência de igualdade exata desconhecida; deve ser medida em G1. A especificação registra isso como bloco `oracle_unreconciled`, bloqueando G2 até resolução explícita.
3. **C3** — E0-strict denominador: sessões com trigger unilateral E0 e caminho completo sem gaps; `ambiguous_first_break` e `censored_before_trigger` excluídos do denominador; `intrabar_order_unknown` permanece como categoria própria.
4. **C4** — Tabela decisão E15 6-linhas: bilateral (strict `high > H` E `low < L`) → `ambiguous_first_break` (consuma oportunidade); topo limpo `high > H` E `low == L` → `trigger_up` com busca posterior + flag `same_trigger_bar_intrabar_order_unknown`; fundo limpo `low < L` E `high == H` → `trigger_down` com busca posterior + flag correspondente; igualdade na barra do trigger → flag `same_trigger_bar_intrabar_order_unknown`, não altera busca posterior na série principal E15.
5. **C5** — Bootstrap delimiter: regra de parsing seed string com 6 campos por `|`; `statistic_id` construído com `_` interno sem `|`; `purpose` é último campo, um único valor da enum fechada, **sem** `|` interno.
6. **C6** — Flag `declared_only` em outputs G2–G3: campo `temporal_provenance: "declared_only"` + nota de rodapé explícita. Runs com `independently_verified` omitem a nota.
7. **C7** — Holm bootstrap: procedimento per-contrast — cada contraste executa sua própria reamostragem pareada com seed derivada; 18 p-valores ajustados conjuntamente por Holm.

#### Itens Importantes (8) — congelar no manifesto G1:
1. Encoding CSV/schema delimitador.
2. Regra "portar E0" — reimplementar lógica no novo stack com tolerância `1e-12`, ou copiar script oráculo (hash-pinned) e comparar sua execução aos artefatos preservados.
3. Unidade de preço (pontos/ticks/currency) e como o buffer contínuo é comparado ao OHLC.
4. Igualdade vs estrita (`==` vs `>/<`) para toque de stop/target no modelo contínuo.
5. Grid de custos primário (R fixo ou % da amplitude) e qual é suplementar.
6. Comportamento `insufficient_blocks` por ano (bloqueia IC líquido 2026 do gate de candidato ou apenas o IC combinado).
7. Fixture para entrada e saída na mesma M1 (barra de fill).
8. Denominador E0-strict com cobertura parcial (censura pós-trigger inclusa/excluída).

### 7.2 Pontos Confirmados Corretos
- Separação spec/plano; limites de timeframe e contratos research; bordas F0/F1/C0; `SESSION_CLOSE` vs censura; núcleo S1/S2 e separação G1–G3; família Holm em `gross R`; gates sem promoção automática; decisão humana G5. A1/A2 bloqueiam declarar o desenho fechado. A criação do plano técnico continua subordinada à aprovação humana do desenho revisado, conforme o ciclo documental; o plano não pode resolver decisões metodológicas sem nova versão/aprovação da spec.

### 7.3 Limites da Revisão
- Somente documental/estática; nenhum CSV processado, hash refeito, oráculo reexecutado, teste ou P&L executado.
- Desempenho **não testado**.
- Spec permanece sem aprovação humana de G0. O design não está congelado — G0 approval ainda é requisito pendente.
- **Pontos que exigem decisão G0 antes do plano G1–G3:**
  - Validação de finitude em `classify_trades` e rótulo `pf_state` ("all_breakeven" incorreto para apenas unrated).
  - Bootstrap research não reutilizável — novo módulo necessário (PCG64DXSM, seed SHA-256, 10.000 réplicas, blocos NY, Holm per-contrast).
  - Cobertura por ativo/ano como go/no-go antes de G2 (BTC ≈14% ranges incompletos, US500 ≈4%, etc.; G1 deve entregar tabela de cobertura estrita por ativo/ano).
  - Definição de `source_clock_status=independently_verified` por ativo (índices exigem fonte externa comparável ≥95%; BTC não tem sessão NY, só `declared_only` permanente sem fonte externa).
  - Reconciliação código vs report.json `oracle_unreconciled` — procedimento definido mas não executado.
  - **R01–R09:** contrarrevisão técnica; especificações detalhadas abaixo.

### 7.4 Contrarrevisão Técnica (R01–R09)

> Esta seção registra os nove achados da contrarrevisão independente (nenhum novo processamento de dados, execução de oráculo, teste ou P&L realizado). Cada achado possui recomendação técnica e status de implementação.

**R01 — Bootstrap pode deslocar a distribuição sob hipótese nula** (🔴 Crítica)
- **Achado:** A especificação determina que os blocos sejam sorteados proporcionalmente ao número de sessões (p_j = n_j / sum(n_j)), depois todas as observações do bloco sorteado são incluídas na réplica, truncando a sequência ao tamanho original. Isso pode favorecer desproporcionalmente os blocos maiores. Verifiquei um contraexemplo matemático: com dois blocos sintéticos (A: [+1, +1] com 2 obs, B: [-2] com 1 obs), média original é exatamente zero, mas média esperada bootstrap é +0,296296, demonstra que a propriedade necessária ao teste não está garantida. A correção de Holm não resolve esse problema.
- **Recomendação:** Redesenhar a ponderação dos blocos para preservar a estatística por sessão. **Solução adotada no presente documento:** Bootstrap uniforme (p_j = 1/B_y por bloco) com estimador Horvitz-Thompson usando denominador fixo N_y original. Estatística por réplica T*_y = (1/N_y) Σ_{b=1}^{B_y} S_{J_b}, onde S_{J_b} é a soma das diferenças diárias do bloco J_b sorteado. Esperança E[T*_y] = (1/N_y) Σ_j S_j = média original exatamente. Para combinar anos, média ponderada por N_y/N. Valor-p usa diferenças centrais d'_yi = d_yi - \bar d_partition, então E[T*_y]=0 exatamente. IC usa mesma fórmula T* (não centrado) com percentis 0.025/0.975. Sensibilidade: bloco uniformemente vs PPS (probability-proportional-to-size) com pesos inversos 1/p_j = N_y/n_j; estimador equivalente T*_y = (1/B_y) Σ_{b} \bar d_{J_b} (média de blocos sorteados), que também é esperado original e mantém valores dentro do range observado. Ambas versões documentadas; primary = uniform HT, sensitivity = PPS.
- **Status:** Especificação atualizada na Seção 8 (Bootstrap) com ambos variantes, portas de calibração G0.

**R02 — O E15 possui duas respostas diferentes para a mesma barra** (🔴 Crítica)
- **Achado:** O texto determina que a igualdade com o extremo oposto, na barra do primeiro rompimento, receba uma flag de ordem intrabar desconhecida, mantendo a busca posterior. Entretanto, a tabela de decisão determina: Condição `high > H` E `low == L` (topo com igualdade no fundo) → `ambiguous_first_break`, Não. Isso cria duas interpretações possíveis para o mesmo cenário de preço. Além disso, as linhas 347–349 estabelecem uma condição inalcançável: exigem igualdade após classificar como trigger limpo uma barra que, pela própria tabela, não admite essa igualdade.
- **Recomendação:** Reservar `ambiguous_first_break` apenas para duas violações estritas (`high > H` E `low < L`). Igualdade no extremo oposto deve receber flag `same_trigger_bar_intrabar_order_unknown`, preservando a busca posterior na série principal E15. A tabela de decisão foi reestruturada abaixo (Ver Seção 5 — Eventos E0/E15).

**R03 — O E0-strict possui dois denominadores incompatíveis** (🔴 Crítica)
- **Achado:** Primeiro, o documento determina que a taxa seja calculada apenas entre desfechos conhecidos. Depois, determina que `intrabar_order_unknown` permaneça no denominador da taxa principal. Com desfechos reached=6, not_reached=2, intrabar_order_unknown=2, resultados possíveis são: apenas desfechos conhecidos → 75%; desconhecidos no denominador → 60%; todos os desconhecidos como sucesso → 80%. A diferença entre 60% e 75% pode mudar substancialmente a interpretação da hipótese.
- **Recomendação:** Taxa principal = reached / (reached + not_reached). Limite inferior = reached / total. Limite superior = (reached + unknown) / total. Publicar, nesse exemplo, 75% com limites de identificação de 60% a 80%. As sessões censuradas por gaps devem ter uma tabela própria. **Solução adotada:** taxa principal exclusiva reached/(reached+not_reached), unknowns publicados em bounds-table própria, sem incluir no denominador da taxa principal. Diagnóstico separado com caminhos parciais mantém denominador próprio.

**R04 — O critério de autenticação temporal é contraditório** (🔴 Crítica)
- **Achado:** A primeira regra exige Documentação do exportador E Comparação independente. A regra seguinte permite Documentação do exportador OU Comparação independente. São critérios diferentes para autorizar G5. Alémmente, a comparação independente aceita tolerância de até um minuto, quando parte da investigação pretende determinar se o timestamp representa abertura ou fechamento de uma barra M1. Um deslocamento sistemático de um minuto pode passar nessa tolerância.
- **Recomendação:** Definir um único critério de autenticação por ativo/export. **Solução adotada:** critério único AND: (A) Documentação do processo de exportação do provedor para a versão concreta do arquivo, cobrindo relógio de origem (UTC+0 sem DST), definição de `<DATE> <TIME>` como abertura M1, granularidade de timestamp, e tratamento de feriados; **E** (B) Comparação independente ≥95% das sessões cobertas com match exato de abertura M1 UTC+0 (tolerância zero para deslocamento; -1/+1 minutos diagnosticados, não escolhidos), fronteiras de DST cobertas por ≥2 transições por ano, e hash/versão registradas. Se fonte não tiver mesma base de preço/contrato, comparação OHLC opcional separada com documento de equivalência de preço. Ausência de qualquer item mantém `declared_only`; contradição entre fontes vira `contradicted`. Isso se aplica a G5 por ativo; BTC não tem sessão NY, só `declared_only` permanente sem fonte externa independente.

**R05 — Nem todas as decisões podem ser adiadas para G1** (🔠 Alta)
- **Achado:** Os oito itens classificados como pendências do manifesto G1 não possuem a mesma natureza. Alguns (E4 igualdade SL/TP, E5 grade de custos, E6 insufficient_blocks, E8 denominador E0-strict) exigem decisão antes da aprovação G0, pois afetam lógica de classificação, cálculo econômico e gate de candidato. Outros (E1 encoding, E2 método oráculo, E7 fixture) podem permanecer no plano. O exemplo mais claro é E4: operação long cujo preço mínimo toca exatamente o stop pode terminar como loss ou win dependendo de `low <= stop` ou `low < stop`.
- **Recomendação:** Itens que afetam lógica de classificação e gate econômico (E3–E4–E5–E6–E8) **devem ser decididos em G0**. Itens puramente documentais (E1, E2, E7) podem permanecer no plano G1.

**R06 — Geração de seeds** (🠊 Alta)
- **Achado:** A proposta de utilizar SHA-256 e PCG64DXSM é adequada para reprodução determinística. Entretanto, o documento admite que purpose contenha internamente `null_p|ci|ci_net_2026` enquanto outras seções especificam uma finalidade individual por chamada. Isso cria ambiguidade na interpretação da seed final e possíveis conflitos entre versões.
- **Recomendação:** Transformar purpose em enumeração fechada: `null_p`, `ci`, `ci_net_2026`. Uma finalidade por seed, acompanhada de fixtures contendo entrada, digest, seed final e primeiros índices sorteados. **Solução adotada na rev3 (regra vigente):** `purpose` é um único valor da enum fechada `null_p`, `ci` ou `ci_net_2026`, sem `|` interno. A seed string tem exatamente 6 campos e 5 separadores `|`: `4004|asset|partition|statistic_id|block_weeks|purpose`. IDs canônicos do manifesto (sem `|`, sensíveis a caixa); `partition` é o ano efetivamente reamostrado (2024, 2025, 2026, etc.); `statistic_id` inclui contraste/candidato, cenário, política intrabar e esquema de amostragem, construído juntando exatamente 4 subcomponentes com `_` (underscore), nenhum contendo `|`. Para múltiplas finalidades, usar seeds separadas por estatística.

**R07 — Confirmei a divergência do E0** (🠊 Alta)
- **Achado:** Inspecionei diretamente: tools/aei004_event_study.py:109–130 usa `up = high > self.range_high` e `down = low < self.range_low` inclusive na avaliação posterior do extremo oposto. A metadata usa `low <= range_low` / `high >= range_high`. Um detalhe adicional relevante é que a própria implementação do script contém a descrição incompatível com a lógica executada, na linha 381. Portanto, a divergência pode ter sido produzida pelo mesmo script, sem necessidade de presumir que existiam versões diferentes. A frequência real de casos afetados permanece desconhecida.
- **Recomendação:** Concordo com a resolução proposta para G1: preservar os artefatos originais; reexecutar o oráculo com hashes congelados; comparar as linhas diárias e os agregados; publicar errata separada quando demonstrado erro de metadata; bloquear G2 enquanto houver divergência inexplicada. **Já refletido na Seção 3.4** deste relatório.

**R08 — Confirmei os riscos do classificador canônico** (🠊 Alta)
- **Achado:** Arquivo: services/backtest_contract.py:141–211. Entrada comportamento observado no código: cancelled → contabilizado como forced_end; invalid → ignorado sem contador dedicado; NaN → pode ser classificado como breakeven; +inf → pode ser classificado como win; somente unrated → pode produzir pf_state="all_breakeven"; SESSION_CLOSE válido → pode participar corretamente das estatísticas.
- **Recomendação:** O adapter ORB deve garantir finitude, validade do risco inicial e reconciliação dos estados antes de encaminhar operações ao classificador. **Já refletido na Seção 4.3** deste relatório (validação de finitude e rótulo pf_state).

**R09 — Erros factuais no relatório forense** (🠊 Média)
- **Achado:** O relatório contém âncoras temporais incorretas: GBPUSD encontrou a âncora de 02/01/2022 (incorreto: encontrou 03/07/2022); 17:00 NY corresponde a 18:00 UTC (incorreto: corresponde a 22:00 ou 21:00 UTC, dependendo DST); 09:30 NY corresponde a 14:30 UTC (apenas no inverno; no verão corresponde a 13:30 UTC); índices possuem âncoras dominicais ausentes (essas âncoras não foram definidas para os índices). Conferido diretamente no report.json.
- **Recomendação:** Publicar errata com correções de âncoras temporais e UTC conversões. **Solução adotada:** Esta seção (7.4) do relatório publica a errata e corrige todos os valores de âncora e conversão UTC listados no item 8.2 (Ancorhas por Ativo) e 8.3 (Definição de source_clock_status). O relatório original permanece como referência; errata publicada como correção.

## 8. Evidência Documental Concreta

### 8.1 Divergência Código vs Metadata — dois problemas separados

**Problema 1: toque oposto**
- **Código** (`aei004_event_study.py:109-110`): `up = high > self.range_high` e `down = low < self.range_low` — violação **estrita** para trigger e toque oposto.
- **report.json.protocol.opposite_touch**: `"up trigger requires low <= range_low; down trigger requires high >= range_high"` — violação **inclusiva** (<= / >=).

**Problema 2: `return` antecipado na barra do trigger**
- O código em `aei004_event_study.py:114-124` tem `return` após marcar o trigger. Isso significa que a barra do trigger **nunca registra toque oposto**; o relatório só aponta igualdade em barras posteriores.
- Frequência de igualdade exata desconhecida — precisa ser medida em G1.
- Tolerância `1e-12`: deve valer **somente para saídas numéricas**, não para as comparações de rompimento.

### 8.2 Ancorhas por Ativo (report.json) — errata publicada

**Correções em relação ao relatório original:**

| Ativo | Âncora Anterior (errada) | Âncora Corrigida |
|-------|-------------------------|------------------|
| GBPUSD 02/01/2022 | âncora encontrada 02/01/2022 | âncora encontrada 03/07/2022 |
| GBPUSD 17:00 NY → UTC | 17:00 NY = 18:00 UTC | 17:00 NY = 22:00 UTC ( inverno) ou 21:00 UTC (verão), DST |
| 09:30 NY → UTC | 09:30 NY = 14:30 UTC | 09:30 NY = 13:30 UTC (verão) / 14:30 UTC (inverno) |
| Índices (NAS100/US500/US30) | âncoras Sunday reopen definidas | âncoras Sunday reopen **não definidas** (target cash-open apenas 09:30 NY = 14:30/13:30 UTC) |

### 8.3 Definição de `source_clock_status=independently_verified` para G5

A spec rev3 define: "`source_clock_status=independently_verified` por ativo/export e versão utilizados, além dos demais gates, exige **A E B**, nunca 'A ou B': (A) documentação do processo de exportação aplicável à versão concreta, declarando UTC+0 sem DST e rótulo de **abertura** M1, com hash/versão, período e fronteiras de DST cobertas; **E** (B) comparação com fonte independente sincronizada e regra de correspondência pré-declarada — match de timestamps M1 em ≥95% das barras esperadas com **offset zero exato**, diagnósticos obrigatórios em −1/+1 minuto, e **evidência discriminante** (evento independente identificável ou alinhamento de conteúdo comparável que distinga os offsets). Empate entre offsets sem discriminador mantém `declared_only`; deslocamento sistemático sustentado por evidência independente marca `contradicted`; melhoria material = ≥1 ponto percentual E ≥5 barras no mesmo denominador. Correspondência de OHLC é diagnóstico separado de correspondência temporal, exigida somente para mesmo instrumento/contrato/base."

**Pontos críticos de decisão (G0):**

1. **Para índices (NAS100/US500/US30):** âncoras cash-open já existem (6/6); ainda exigem comparação independente ≥95% das sessões cobertas, DST coberto por ≥2 transições por ano, e exportação documentada por hash. O requisito **não é** dispensável apenas porque âncoras locais são encontradas.

2. **Para GBPUSD:** âncoras Sunday reopen são 1/4 encontradas; decisão depende de fonte externa independente cobrir ≥95% das reaberturas dominicais com DST coberto. Documentos locais (ex.: `17:00 NY`) são **necessários mas não suficientes**; sem fonte externa independente, `source_clock_status` mantém `declared_only`.

3. **Para BTCUSD:** **não há sessão NY nem gap semanal** (ativo 24/7). A definição de "≥95% das sessões cobertas com abertura M1 exata UTC+0" deve ser aplicada usando janelas de verificação em timestamps de início de dia (UTC midnight) e transições DST, comparando com fonte externa contínua (ex.: feed CME/Bitstamp) em períodos pré-declarados (ex.: 1/4 do ano, 2 DST transitions). Sem fonte externa independente, `source_clock_status` **permanecerá `declared_only` indefinidamente**; G5 ficará `blocked_time_provenance`. Decisão explícita: para BTC, não se pode afirmar proveniência independente com exports M1 atuais; exigir documento de fonte externa ou aceitar `declared_only` permanente.

4. **Para XAUUSD:** âncora semanal (close/reopen NY) desloca 1 h entre inverno e verão. A definição independente deve incluir evidência de ajuste DST por ano (2 transições), não apenas presença de barra. Ausência de âncora definida nos exports atuais não impede G5 se for produzida fonte independente com ajuste DST documentado.

### 8.4 Snapshot de Integridade e Cobertura (script audit fields)

| Ativo | duplicate_timestamps | backwards_timestamps | gap_count_gt_60s | non_minute_timestamps | invalid_price_rows | observed_session_dates | range_incomplete |
|-------|---------------------|----------------------|------------------|-----------------------|---------------------|------------------------|-------------------|
| BTCUSD | 0 | 0 | 32069 | 0 | 0 | 1824 | 256 (14,0%) |
| GBPUSD | 0 | 0 | 6455 | 0 | 0 | 1299 | 2 (0,15%) |
| US30 | 0 | 0 | 2762 | 0 | 0 | 1291 | 13 (1,0%) |
| US500 | 0 | 0 | 18258 | 0 | 0 | 1291 | 52 (4,0%) |
| NAS100 | 0 | 0 | 1484 | 0 | 0 | 1291 | 13 (1,0%) |
| XAUUSD | 0 | 0 | 1652 | 0 | 0 | 1291 | 1 (0,08%) |

**Integridade estrutural:** zero timestamps não-minuto, preço inválido, duplicatas ou retrocessos — dado **estruturalmente íntegro**.

**Risco de cobertura (go/no-go):** gaps >60s são frequentes. BTC tem ≈17,6 gaps/sessão (32069/1824), US500 ≈14,1 (18258/1291), NAS100 ≈1,1 (1484/1291). US500 tem 12× mais gaps que NAS100 apesar de ser índice semelhante. BTC tem 14% dos ranges incompletos (256/1824), US500 tem 4% (52/1291). A coorte primária exige todos os minutos de 09:30–15:59, então BTC e US500 podem perder muitos dias e não atingir pisos de 100/30/30 trades antes de qualquer P&L. **G1 deve entregar tabela de cobertura estrita por ativo/ano como go/no-go antes de G2.** Não se sabe onde os gaps caem (horário regular ou fora dele) — precisa ser perfilado.

## 9. Rastreabilidade de Alterações (Git)

### 9.1 Modified Files (3)

```
M docs/ANALISES_ESTRATEGIAS_INDICADORES.md   (+337 lines, AEI-004 addendum)
M docs/superpowers/specs/2026-12-12-orb-reversal-backtest-lab-design.md   (+200 lines approx, defaults + G1/G5 gates)
?? docs/superpowers/plans/2026-12-12-orb-spec-review-clarifications.md   (novo plano documental)
```

### 9.2 Novo Arquivo (plan)
- `docs/superpowers/plans/2026-12-12-orb-spec-review-clarifications.md` — plano de implementação documental; 83 linhas; checklists de tarefas para revisão da spec e AEI-004.

### 9.3 Whitespace
- Apenas avisos `LF will be replaced by CRLF` no `git diff --check`; nenhum erro real de whitespace. Espec e plano são arquivos novos/sem histórico Git prévio.

### 9.4 Commits / Merges
- **Nenhum commit ou push realizado** durante esta revisão.
- Alterações não commitadas; worktree isolado.
- Decisão de G0 não registrada nem merge solicitado.

## 10. Próximos Passos Necessários

### 10.1 Bloqueios Imediatos (não podem ser ignorados)

| Item | Ação | Responsável | Prazo |
|------|------|-------------|-------|
| **Aprovação G0 humana** | Revisar spec, decidir APPROVE / APPROVE WITH RESERVATIONS / NEEDS REVISION | Operador/humano | Antes de qualquer G1–G3 |
| **Resolução R01–R09** | 9 itens da contrarrevisão técnica já incorporados no texto; 8 items importantes a congelar no manifesto G1 + 1 crítico novo (bootstrap redesign) | Equipe de desenvolvimento | Na escrita do manifesto G1 |
| **Congelar manifesta G1** | Incluir seção "Itens a congelar no manifesto G1"; encoding, regra portar E0, unidade preço, grid custos, etc. | Desenvolvedor G1 | Após G0 approval |
| **Reconciliation código/report.json** | Definir procedimento explícito: reexecutar script oracle hash-pinned sobre CSVs hash-pinned; diff linha-a-linha com report.json daily table; tolerância `1e-12`. | Desenvolvedor G1 | Na implementação G1 |

### 10.2 Dependências de G1–G3 (após G0)

| Fase | O que precisa estar pronto | Bloco |
|------|--------------------------|-------|
| **G1** | Portar E0; reproduzir 6 resultados; comparar E15; reconciliar script/artefatos/metadata; manifest with hashes; flags `temporal_provenance`. | **Bloqueado** até G0 + itens congelados |
| **G2** | Fixtures adversariais; seis contratos primários; mercado SL/TP; gaps; `SESSION_CLOSE`; sem ordens limite. | **Bloqueado** após G1 |
| **G3** | Constrastes; walk-forward sem tuning; censura; sensibilidade intrabar/coverage; relatório negativo/inconclusivo. | **Bloqueado** após G2 |
| **G4** | S1/S2/I1/J1/T1/O1 — microbordas (pivot, MSS, displacement, FVG, iFVG, CISD, Judas, SMT, O1). **O1 não testável** com CSVs atuais; requer depth/tick data. | **Bloqueado** após G3; microbordas S1/S2 pendentes revisão própria G4 |
| **G5** | Evidência por ativo; `source_clock_status=independently_verified`; calendário; economia; robustez; descarte/adiamento; proposta paper. | **Bloqueado** até evidência independente de provenance temporal por ativo |

### 10.3 Checklist de Entrega (before any P&L or paper trading)

- [x] Spec revisada com defaults propostos explicitamente marcados
- [x] AEI-004 addendum registrado com julgamento fundamentado
- [x] 7 itens críticos resolvidos no texto
- [x] 8 itens importantes listados "a congelar no manifesto G1"
- [x] G0 human approval recorded
- [ ] Manifesto G1 drafted with all frozen items
- [ ] Oracle script/report reconciliation procedure documented
- [ ] Adapter matrix complete with native→canonical mapping tests
- [ ] Bootstrap RNG specification validated (PCG64DXSM, seed derivation)
- [ ] Holm 18-test procedure confirmed per-contrast
- [ ] NO CSV processed, hash recomputed, oracle rerun, P&L executed, MT5 launched, provider started, order created
- [ ] Worktree changes limited to docs/ (spec, AEI, plan); nenhuma alteração em services/ que introduza novo behavior

## 11. Conclusão

A spec do ORB-fade reversal backtest lab está **metodologicamente consistente** após a revisão independente, com defaults provisórios claramente marcados como sujeitos à aprovação humana (G0). Os 7 itens críticos foram resolvidos no texto com definições operacionais precisas; os 8 itens importantes ficam explicitamente identificados como "a congelar no manifesto G1", não como bloqueios ao design em si.

> **Veredito final:** `NEEDS REVISION` — a versão atual da spec **não pode ser aprovada** como está, devido aos problemas R01–R09 identificados na contrarrevisão técnica. O design pode prosseguir para G1 apenas após aprovação humana explícita (G0) e aplicação das correções documentadas.

> **Próxima fronteira autorizada, após G0:** o redigimento do plano G1–G3 com módulos, schemas, CLI, nulabilidades e fixtures — estritamente documento-only, sem execução financeira. As correções R01–R09 definem os requisitos técnicos mínimos de validade estatística, semântica de execução e autenticação temporal que devem ser satisfeitos antes de qualquer recomendação de paper trading ou integração operacional.

>A investigação reforça a separação entre **replay fidelity** (fidelidade ao script/oráculo existente) e **independent clock provenance** (autenticação independente do relógio de origem). A ausência de âncoras documentadas para BTCUSD/XAUUSD e a cobertura parcial (1/4) para GBPUSD são verificações de presença sob o relógio declarado, **não** prova de semântica independente.

> **Erratas publicadas** (Ver Seção 8.2): âncoras temporais incorretas no relatório original foram corrigidas; novas conversões UTC publicadas; GBPUSD âncora 02/01/2022 → 03/07/2022; 17:00 NY UTC conversions dependem DST; índices não têm âncoras Sunday reopen definidas.

> *Este documento é resultado de revisão documental própria, sem delegação a subagentes durante a escrita. Todos os findings foram extraídos de arquivos existentes na worktree e da conversa de revisão independente anterior. Nenhum novo processamento de dados, execução de oráculo, teste de produto ou medição de P&L foi realizada.*

> **Atualização 2026-12-13 (pós-rev3):** Após incorporação da precisão de calibração dual (IC combinado + IC anual `ci_net_2026`), da matriz de adapter explícita e da limpeza editorial, o operador **aprovou G0**. O plano G1–G3 permanece pendente; G1–G3 seguem bloqueados até sua redação e aceite.