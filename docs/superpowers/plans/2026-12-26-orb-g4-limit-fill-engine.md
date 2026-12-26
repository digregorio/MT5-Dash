# Motor limite `limit_fill_v1` — regras G4, execução, ledger e reconciliação

- **Data:** 2026-12-26
- **Protocolo base:** `orb-g4-preparation-v1` aprovado em 2026-12-26 (`implementation_gate=limit_engine_authorized`)
- **Base de código:** `integration/consolidate-features` @ `35a776508f2c86ab5357091b7159fea19635879f`
- **Spec normativa:** `docs/superpowers/specs/2026-12-17-orb-g4-preparation-design.md` §§4–5 e §8 item 2
- **Spec herdada:** `docs/superpowers/specs/2026-12-12-orb-reversal-backtest-lab-design.md` §§6–7
- **Fixtures congeladas:** `tests/orb_research/fixtures/orb_g4_microedges_v1.json` (54 casos, 9 regras)
- **Registro:** AEI-004 em `docs/ANALISES_ESTRATEGIAS_INDICADORES.md`

**Goal:** Implementar, por TDD sobre as 54 fixtures congeladas, o motor limite `limit_fill_v1` — regras G4 P1/O1/A1/A2/D1/F1/C1/V1, política X1 com cenário primário e duas sensibilidades separadas, ledger determinístico e reconciliação de cenários — sem implementar S1/S2/I1/J1/T1.

**Architecture:** Dois módulos puros novos em `services/orb_research/`. `g4_microedges.py` concentra as regras estruturais/indicadores congelados e usa `Decimal` normalizado a partir da unidade nativa declarada, sem epsilon. `limit_fill.py` concentra a simulação da ordem limite e da posição, os três cenários X1, o record imutável, o ledger e a reconciliação. Nenhum CLI, runtime, dados reais ou integração com G1–G3 é alterado.

**Tech Stack:** Python 3.14 (`py -3.14`), biblioteca padrão (`dataclasses`, `decimal`, `collections.abc`, `types`), pytest ≥8.0, `OrbBar`/`ResearchError` existentes.

## Global Constraints

- Trabalhar na árvore oficial `C:\Users\aland\Metatrader Dash\MT5-Dash`, preservando alterações preexistentes.
- Não modificar bytes de `docs/superpowers/specs/2026-12-17-orb-g4-preparation-design.md`, `tests/orb_research/fixtures/orb_g4_microedges_v1.json`, `docs/forensics/evidence/orb-reversal-g1/final_manifest.json` nem o manifesto G4 aprovado. Hashes `text_lf` esperados: spec `276964d6fd10a1acb102210e5226043474ba1d67f5d3f68739602506d77e2bfa`; fixtures `e2f5dc980221ac1e29a2acf2aceee110cfd5f26686f643101595fe1483b68a17`; manifesto G1 `83cd0fb4bd827ad5f13fdf36bb29cda05974101970f0a43d2acd34547e750357`.
- Não implementar S1/S2/I1/J1/T1, não reutilizar contagem de I1, não implementar O1 (`blocked_missing_data`) e não alterar G1–G3.
- Sem MT5, providers de mercado, automação, paper trading, ordens, dados reais, runtime, custos, líquido, inferência ou G5.
- Seis ativos separados, sem pooling ou `US100`; `declared_only`, `calendar_unverified=true`, `documented_costs=[]`, `net=null`, `uncalibrated_bootstrap`, `inference_gate=blocked`, `promoted=[]` permanecem invariantes.
- Igualdades e fronteiras usam `Decimal` normalizado por `Decimal(str(valor))`; proibido epsilon ad hoc ou arredondamento para tick não verificado.
- Toda análise fica na AEI-004; não apagar adendos ou razões anteriores.
- Nenhum commit/push sem autorização explícita imediata do operador. A entrega desta rodada para na verificação e no pedido de autorização.

## Interfaces fechadas

### `services/orb_research/g4_microedges.py`

```python
Number = int | float | Decimal | str

SESSION_START_MINUTE = 570          # 09:30 NY
ATR_PERIOD = 14
ATR_SEED_AVAILABLE_MINUTE = 584     # 09:44 NY
ATR_FIRST_MIDDLE_MINUTE = 585       # 09:45 NY
PIVOT_MIN_OFFSET = 30
PIVOT_MAX_OFFSET = 3
PIVOT_TOTAL_LOOKBACK = 32
OB_LOOKBACK = 10
LIMIT_VALIDITY_BARS = 5
LIMIT_CUTOFF_MINUTE = 630           # 10:30 NY, abertura < cutoff
DISPLACEMENT_BODY_MULTIPLIER = Decimal("1.5")
FVG_MIN_GAP_FRACTION = Decimal("0.10")

@dataclass(frozen=True)
class PivotResult:
    status: str
    selected_p: int | None = None
    level: Decimal | None = None
    reason: str | None = None

@dataclass(frozen=True)
class OrderBlockResult:
    status: str
    selected_i: int | None = None
    zone_low: Decimal | None = None
    zone_high: Decimal | None = None
    midpoint: Decimal | None = None
    skipped_doji: tuple[int, ...] = ()
    reason: str | None = None

@dataclass(frozen=True)
class AtrResult:
    status: str
    atr_minute: int | None = None
    atr: Decimal | None = None
    reason: str | None = None
    uses_middle_bar_in_atr: bool = False

@dataclass(frozen=True)
class RangeResult:
    status: str
    width: Decimal | None = None
    trade_allowed: bool = False
    initial_risk: Decimal | None = None
    reason: str | None = None

@dataclass(frozen=True)
class DisplacementResult:
    displacement: bool
    status: str = "evaluated"
    reason: str | None = None
    body: Decimal | None = None
    minimum_body: Decimal | None = None
    quartile_boundary: Decimal | None = None

@dataclass(frozen=True)
class FvgResult:
    fvg: bool
    status: str = "evaluated"
    gap: Decimal | None = None
    minimum_gap: Decimal | None = None
    zone_low: Decimal | None = None
    zone_high: Decimal | None = None
    ce: Decimal | None = None
    reason: str | None = None

@dataclass(frozen=True)
class FvgTiming:
    known_at_close: int
    first_activation_minute: int
    fill_on_completion_bar: bool = False

@dataclass(frozen=True)
class LimitTouchResult:
    status: str
    filled: bool
    fill_price: Decimal | None = None
    price_improvement: Decimal | None = None
    gap_through_level: bool = False
    geometry_valid: bool = False
    reason: str | None = None

@dataclass(frozen=True)
class LimitValidityResult:
    status: str
    eligible_minutes: tuple[int, ...] = ()
    fill_minute: int | None = None
    fill_ordinal: int | None = None
    eligible: bool = False
    postponed: bool = False
    reason: str | None = None
```

Funções públicas de `g4_microedges.py`:

- `pivot_required_interval(sweep_minute: int) -> tuple[int, int]`: retorna `(s-32, s-1)`.
- `select_opposite_pivot(*, sweep_minute: int, direction: str, bars_by_minute: Mapping[int, OrbBar]) -> PivotResult`:
  - exige todos os minutos `s-32..s-1`; qualquer ausência -> `invalid/pivot_coverage_gap` sem fallback;
  - varre `p` de `s-3` para baixo até `s-30` e escolhe o maior `p` estrito;
  - short: `low[p] < low[j]` para `j∈{p-2,p-1,p+1,p+2}`; long: `high[p] > high[j]`;
  - empate elimina o candidato; se nenhum válido e houve empate, `reason="tie"`;
  - status `selected` / `no_structure/pivot_unavailable` / `invalid/pivot_coverage_gap`.
- `ob_search_interval(sweep_minute: int, displacement_minute: int) -> tuple[int, int]`: `(max(s, d-10), d-1)`.
- `select_order_block(*, sweep_minute: int, displacement_minute: int, direction: str, bars_by_minute: Mapping[int, OrbBar]) -> OrderBlockResult`:
  - exige todos os índices do intervalo de busca; ausência -> `invalid/ob_coverage_gap` sem fallback;
  - varre de `d-1` para trás; short seleciona candle bullish (`close > open`), long seleciona bearish (`close < open`); doji (`close == open`) é pulado e registrado em `skipped_doji`; `d` nunca participa;
  - zona `[low, high]`, midpoint `(low+high)/2` em `Decimal`;
  - status `selected` / `no_structure/ob_unavailable` / `invalid/ob_coverage_gap`.
- `wilder_atr14_from_true_ranges(true_ranges: Sequence[Number]) -> Decimal`: exige ≥14 TRs finitos; seed = média aritmética dos 14 primeiros; restantes por `(13*ATR_anterior + TR)/14`.
- `compute_atr14_for_middle(bars_by_minute: Mapping[int, OrbBar], middle_minute: int) -> AtrResult`:
  - usa somente `ATR[middle_minute-1]`; nunca lê a barra `middle_minute`;
  - precedência de falhas: `invalid/atr_warmup` (`prior < 584`) -> `invalid/atr_coverage_gap` (qualquer minuto `570..prior` ausente) -> `invalid/nonfinite` -> `invalid/atr_nonpositive`;
  - `TR[t] = max(high-low, abs(high-close[t-1]), abs(low-close[t-1]))`, primeiro TR em 09:31;
  - sucesso: `status="available"`, `atr_minute=prior`, `atr=Decimal`, `uses_middle_bar_in_atr=False`.
- `validate_atr_value(atr: Number, *, warmup_complete: bool = True, contiguous: bool = True) -> AtrResult`: aplica a mesma precedência `warmup -> coverage -> nonfinite -> nonpositive` para valores já calculados/representações não finitas.
- `validate_or15_range(high: Number, low: Number) -> RangeResult`: `invalid/nonfinite`, `invalid/range_invalid` (`high < low`), `invalid/range_zero` (`high == low`, `trade_allowed=False`, `initial_risk=None`), ou `valid` com `width=high-low`.
- `evaluate_displacement(*, direction: str, open: Number, high: Number, low: Number, close: Number, atr: Number) -> DisplacementResult`:
  - não finito -> `status="invalid/nonfinite"`, `displacement=False`, `reason="nonfinite"`; ATR ≤0 -> `reason="atr_nonpositive"`;
  - `high == low` -> `displacement=False`, `reason="zero_bar_range"`, `quartile_boundary=None`; `high < low` -> `reason="range_invalid"`;
  - doji (`open == close`) -> `reason="doji"`, `body=0`; direção errada -> `reason="direction"`;
  - corpo `>= 1.5*ATR`; short `close <= low + 0.25*(high-low)`, long `close >= low + 0.75*(high-low)`, igualdades qualificam;
  - falhas de corpo/quartil retornam `body`, `minimum_body` e `quartile_boundary` calculados.
- `evaluate_fvg(*, direction: str, atr: Number, middle_displacement: bool, low_a: Number | None = None, high_c: Number | None = None, high_a: Number | None = None, low_c: Number | None = None) -> FvgResult`:
  - ATR inválido/não finito -> `fvg=False`; sem displacement -> `fvg=False`, `reason="middle_displacement_required"`;
  - short: `gap=low_a-high_c`, exige `gap>0` estrito; long: `gap=low_c-high_a`, exige `gap>0`; igualdade -> `gap=0`, `reason="strict_equality"`;
  - `minimum_gap=0.10*ATR`; `gap < minimum_gap` -> `reason="gap_below_minimum"`; igualdade qualifica;
  - sucesso: zona short `[high_c, low_a]`, long `[high_a, low_c]`; `ce=(zone_low+zone_high)/2` sem arredondamento.
- `fvg_timing(completion_minute: int) -> FvgTiming`: `known_at_close=c`, `first_activation_minute=c+1`, `fill_on_completion_bar=False`.
- `evaluate_limit_touch(*, direction: str, ce: Number, stop: Number, target: Number, bar_open: Number, bar_high: Number, bar_low: Number) -> LimitTouchResult`:
  - geometria short `stop > ce > target`, long `stop < ce < target`; inválida -> `status="invalid/limit_geometry"`, `filled=False`, `fill_price=None`;
  - toque short `bar_high >= ce`, long `bar_low <= ce`; igualdade preenche;
  - preenchido: `fill_price=ce`, `price_improvement=0`, `gap_through_level=(bar_open>ce se short / bar_open<ce se long)`;
  - sem toque: `status="no_fill"`, `filled=False`, `fill_price=None`.
- `evaluate_limit_validity(*, completion_minute: int, first_touch_minute: int | None, present_minutes: Iterable[int] | None = None, contiguous: bool = True) -> LimitValidityResult`:
  - janela `c+1..c+5`; elegíveis efetivas somente `< 630`;
  - sem minuto elegível (ex.: `c=629`) -> `expired/cutoff`, `eligible=False`;
  - gap em qualquer minuto da janela `c+1..c+5` -> `invalid/limit_coverage_gap`, `fill_minute=None`, `postponed=False`;
  - toque em minuto elegível -> `filled`, `fill_minute`, `fill_ordinal=touch-c`, `eligible=True`;
  - toque dentro da janela mas bloqueado pelo cutoff -> `expired/cutoff`; toque após a quinta -> `expired/limit_validity`; sem toque -> `expired/cutoff` se a janela foi truncada pelo cutoff, senão `expired/limit_validity`.

### `services/orb_research/limit_fill.py`

```python
PRIMARY_SCENARIO = "limit_fill_v1"
SCENARIOS = ("limit_fill_v1", "fill_bar_tp_first", "fill_bar_target_first")
ENGINE_VERSION = "limit_fill_v1"
LAST_MINUTE = 959  # 15:59 NY

FLAG_KEYS = (
    "sl_first",
    "same_bar_sl_tp",
    "fill_bar_target_not_credited",
    "exit_on_fill_bar",
    "position_open_after_fill_bar",
)

@dataclass(frozen=True)
class LimitFillRecord:
    order_id: str
    scenario: str
    status: str
    filled: bool
    direction: str | None = None
    ce: Decimal | None = None
    stop: Decimal | None = None
    target: Decimal | None = None
    adverse_extreme: Decimal | None = None
    completion_minute: int | None = None
    fill_minute: int | None = None
    exit_minute: int | None = None
    fill_price: Decimal | None = None
    exit_price: Decimal | None = None
    exit_reason: str | None = None
    gross_r: Decimal | None = None
    flags: Mapping[str, bool] = field(default_factory=dict)
    mtm_points: tuple[Decimal, ...] = ()
    engine_version: str = ENGINE_VERSION
    primary_overwritten: bool = False

@dataclass(frozen=True)
class ScenarioCounts:
    scenario: str
    orders: int
    filled: int
    cancelled: int
    expired: int
    invalid: int
    open_or_censored: int
    flags: Mapping[str, int]
    status_counts: Mapping[str, int]

@dataclass(frozen=True)
class ScenarioReconciliation:
    counts: Mapping[str, ScenarioCounts]
    order_sets_match: bool
    primary_present_for_all_orders: bool
    primary_overwritten: bool
    totals_reconcile: bool
```

Funções/classes públicas de `limit_fill.py`:

- `simulate_limit_order(*, order_id: str, direction: str, ce: Number, stop: Number, target: Number, adverse_extreme: Number, completion_minute: int, bars_by_minute: Mapping[int, OrbBar], scenario: str = PRIMARY_SCENARIO, monitor_from_minute: int | None = None) -> LimitFillRecord`:
  - valida cenário/direção/números finitos/geometria; inválidos retornam record `invalid/...` sem fill;
  - `monitor_from_minute` default `completion_minute` (inclui a barra de conclusão); barras de `monitor_from_minute` até a barra anterior ao fill são pré-fill;
  - cobertura/validade via `evaluate_limit_validity`: gap -> `invalid/limit_coverage_gap`; cutoff sem elegível -> `expired/cutoff`;
  - pré-fill: toque do alvo cancela `cancelled/target_prefill`; violação estrita do extremo adverso bruto cancela `cancelled/adverse_extreme_prefill`; igualdade no extremo não cancela;
  - barra de fill: toque da limite short `high >= ce`, long `low <= ce`; precedência obrigatória em todos os cenários: `SL -> violação estrita do extremo adverso -> tratamento do alvo`;
  - SL na barra de fill: `status="filled"`, `exit_reason="sl"`, `gross_r=-1`, `exit_on_fill_bar=True`, `sl_first=same_bar_sl_tp=target_touched`;
  - violação adversa estrita sem SL: `cancelled/fill_bar_adverse_extreme_ambiguous`, `filled=False`, `gross_r=None`;
  - sem SL/adversa, alvo tocado na barra de fill:
    - primário: não credita TP; `fill_bar_target_not_credited=True`, `position_open_after_fill_bar=True`, registra MTM no close, continua para barras seguintes;
    - `fill_bar_tp_first`: sai por TP na barra de fill (`exit_reason="tp"`, `exit_on_fill_bar=True`);
    - `fill_bar_target_first`: cancela (`cancelled/target_before_fill`, `filled=False`);
  - sem alvo na barra de fill: preenche e continua;
  - barras seguintes: gaps na abertura (`gap_sl` na abertura adversa; `gap_tp` no alvo sem bônus), SL/TP inclusivos, `sl_first`/`same_bar_sl_tp` quando ambos, `session_close` no close de 15:59, `end` censurado se os dados terminarem antes;
  - `gross_r = sign*(exit_price-ce)/abs(ce-stop)`; `mtm_points` começa em `0R` e registra close/efetivo sem dupla contagem;
  - `primary_overwritten` sempre `False`; sensibilidades nunca alteram o record primário.
- `run_limit_scenarios(**kwargs) -> tuple[LimitFillRecord, LimitFillRecord, LimitFillRecord]`: executa `SCENARIOS` na ordem, com o mesmo `order_id` e geometria, retornando primário primeiro.
- `LimitFillLedger`:
  - `add(record)`: rejeita duplicata `(order_id, scenario)` com `ResearchError("duplicate_limit_ledger_record")`;
  - `add_scenarios(records)`, `records` (tupla imutável), `for_order(order_id)`, `primary_records()`;
  - `reconcile() -> ScenarioReconciliation`.
- `reconcile_scenarios(records: Iterable[LimitFillRecord]) -> ScenarioReconciliation`:
  - conta por cenário `orders`, `filled`, `cancelled` (`status` inicia `cancelled/`), `expired` (`expired/`), `invalid` (`invalid/`), `open_or_censored` (`filled` com `exit_reason in (None, "end")`), flags verdadeiras e `status_counts`;
  - `order_sets_match`: todos os cenários têm o mesmo conjunto de `order_id` do primário;
  - `primary_present_for_all_orders`: todo `order_id` presente tem registro primário;
  - `primary_overwritten`: algum registro não primário tem `primary_overwritten=True`;
  - `totals_reconcile`: em cada cenário `orders == filled + cancelled + expired + invalid`.

## Review Focus

1. **Fronteiras exatas:** usar `Decimal(str(valor))`, sem `float` em comparações de igualdade; `0.10*ATR`, quartis, corpo e CE devem aceitar igualdade exata e rejeitar um centésimo além.
2. **Sem fallback após gap:** P1 (`s-32..s-1`), O1 (janela de busca), ATR (`570..m-1`) e V1 (`c+1..c+5`) retornam `invalid/...coverage_gap` mesmo existindo candidato/valor antigo.
3. **Precedência X1:** `SL -> extremo adverso estrito -> alvo` na barra de fill; igualdade no extremo bruto não cancela; sensibilidades não removem SL nem invalidação estrutural.
4. **TP não creditado:** alvo tocado apenas na barra de fill no primário mantém posição aberta, registra MTM no close, não vira BE/zero e pode sair depois por TP/SL/session_close.
5. **Ledger/reconciliação:** três cenários para a mesma ordem, primário íntegro, contagens reconciliadas e `primary_overwritten=False`.
6. **Escopo:** nenhum S1/S2/I1/J1/T1, nenhum O1, nenhum dado real/MT5/runtime/custo/inferência; spec/fixtures/manifesto/hashes preservados.

---

### Task 1: Regras G4 P1/O1/A1/A2/D1/F1/C1/V1

**Files:**
- Create: `services/orb_research/g4_microedges.py`
- Create: `tests/orb_research/test_orb_g4_microedges.py`

**Interfaces:**
- Consumes: `OrbBar`, `ResearchError`, fixture pack congelado e as interfaces acima.
- Produces: constantes, dataclasses e funções de `g4_microedges.py` listadas em “Interfaces fechadas”.

- [ ] **Step 1: Escrever testes falhando dirigidos pelas 43 fixtures não-X1**

  Em `tests/orb_research/test_orb_g4_microedges.py`, carregar o fixture pack somente para leitura e mapear cada caso por `rule`:
  - P1: sintetizar `OrbBar`s para `s-32..s-1` (e minutos vizinhos fora da faixa quando a fixture pedir) com `low`/`high` coerentes; chamar `select_opposite_pivot`; para `P1-MOST-RECENT` criar pivôs válidos em `14,28,37`; para `P1-GAP-NO-FALLBACK` omitir `missing_minute` e manter pivô antigo válido em `20`.
  - O1: sintetizar candles neutros (doji) para índices não listados da janela de busca; chamar `select_order_block`; para `O1-GAP-INVALID` omitir `missing_i`; para `O1-DOJI-SKIPPED` verificar `skipped_doji[0] == expected["doji_rejected_i"]`.
  - A1: `wilder_atr14_from_true_ranges` para o golden; `compute_atr14_for_middle` para `0944`, `0943` e `GAP`; verificar `uses_middle_bar_in_atr=False` e que alterar a barra `m` não muda o ATR.
  - A2: `validate_atr_value` para zero/NaN; `validate_or15_range` para range zero; `evaluate_displacement` para barra zero.
  - D1: `evaluate_displacement` em todos os casos; comparar `body`, `minimum_body`, `quartile_boundary` e `reason` com `Decimal`.
  - F1: `evaluate_fvg` em todos os casos; `fvg_timing` para `F1-KNOWN-ONLY-THIRD-CLOSE`.
  - C1: `evaluate_limit_touch` em todos os casos.
  - V1: `evaluate_limit_validity` em todos os casos, sintetizando `present_minutes` completo `c+1..c+5` menos `missing_minute` no caso de gap.
  - Acrescentar mutações/contraexemplos: igualdade decimal `105.3-105.0=0.3`, FVG estrito, ATR não positivo, gap sem fallback, cutoff 10:30, quinta/sexta barra.

  Run: `py -3.14 -m pytest tests/orb_research/test_orb_g4_microedges.py -q`
  Expected: FAIL por `ModuleNotFoundError: No module named 'services.orb_research.g4_microedges'`.

- [ ] **Step 2: Implementar `g4_microedges.py` mínimo até os testes passarem**

  Implementar normalização `Decimal`, validação de direção/finitude, dataclasses e funções conforme “Interfaces fechadas”. Não adicionar dependências, CLI, leitura de CSV, MT5 ou integração com S1/S2.

- [ ] **Step 3: Rodar os testes das microbordas**

  Run: `py -3.14 -m pytest tests/orb_research/test_orb_g4_microedges.py -q`
  Expected: PASS, cobrindo os 43 casos não-X1 e os contraexemplos.

- [ ] **Step 4: Não commitar ainda**

  Commits somente após autorização explícita do operador; registrar o resultado no ledger local de execução.

---

### Task 2: Motor X1 `limit_fill_v1` e sensibilidades

**Files:**
- Create: `services/orb_research/limit_fill.py`
- Create: `tests/orb_research/test_orb_limit_fill.py`

**Interfaces:**
- Consumes: `g4_microedges` (`evaluate_limit_validity`, `evaluate_limit_touch`, constantes) e `OrbBar`.
- Produces: `LimitFillRecord`, `simulate_limit_order`, `run_limit_scenarios` e constantes de cenário.

- [ ] **Step 1: Escrever testes falhando dirigidos pelas 11 fixtures X1**

  Em `tests/orb_research/test_orb_limit_fill.py`, construir sessões sintéticas determinísticas (barras neutras até 15:59, com overrides na barra de fill e barras posteriores) para mapear cada fixture X1:
  - geometria short de referência: `ce=100`, `stop=102`, `target=98`; ajustar `adverse_extreme` por caso (`101` para violação estrita, `102` para permitir SL sem violação adversa);
  - `X1-TARGET-PREFILL-CANCELS`: barra `c+1` toca alvo sem tocar CE, barra `c+2` tocaria CE; esperar `cancelled/target_prefill`, `filled=False`, `gross_r=None`;
  - `X1-FILL-SL`, `X1-FILL-SL-TP`, `X1-FILL-ADVERSE-CANCELS`, `X1-FILL-ADVERSE-SL-WINS`, `X1-ADVERSE-EQUALITY-CONTINUES`: conferir status, `exit_reason`, `gross_r`, `sl_first`, `same_bar_sl_tp`, `position_open_after_fill_bar` e `fill_bar_target_not_credited`;
  - `X1-TARGET-ONLY-THEN-TP/SL/SESSION-CLOSE`: conferir `fill_bar_target_not_credited=True`, `position_open_after_fill_bar=True`, `exit_reason` posterior e `gross_r` numérico; no caso session_close conferir que `gross_r` é mark-to-close da barra 15:59;
  - sensibilidades: rodar `run_limit_scenarios` e conferir `fill_bar_tp_first` (TP na barra de fill) e `fill_bar_target_first` (`cancelled/target_before_fill`, sem fill), com `primary_overwritten=False` e primário inalterado.
  - Acrescentar regressões: gap na janela de validade -> `invalid/limit_coverage_gap` sem postergar; cutoff 10:30; alvo pré-fill; violação adversa pré-fill estrita vs igualdade; sensibilidade `tp_first` com SL tocado continua SL; sensibilidade `target_first` com violação adversa continua cancelada; gaps pós-fill `gap_sl`/`gap_tp`; geometria inválida.

  Run: `py -3.14 -m pytest tests/orb_research/test_orb_limit_fill.py -q`
  Expected: FAIL por `ModuleNotFoundError: No module named 'services.orb_research.limit_fill'`.

- [ ] **Step 2: Implementar `limit_fill.py` mínimo até os testes X1 passarem**

  Implementar `LimitFillRecord` imutável (flags como `MappingProxyType`, `mtm_points` tupla), validação de entrada, simulação da ordem/posição, precedência X1 e os três cenários. Não implementar S1/S2 nem integrar ao `execution.py`/CLI.

- [ ] **Step 3: Rodar os testes do motor X1**

  Run: `py -3.14 -m pytest tests/orb_research/test_orb_limit_fill.py -q`
  Expected: PASS, cobrindo os 11 casos X1 e as regressões.

- [ ] **Step 4: Não commitar ainda**

  Commits somente após autorização explícita do operador.

---

### Task 3: Ledger e reconciliação de cenários

**Files:**
- Modify: `services/orb_research/limit_fill.py`
- Modify: `tests/orb_research/test_orb_limit_fill.py`

**Interfaces:**
- Consumes: `LimitFillRecord`, `run_limit_scenarios`, `SCENARIOS`.
- Produces: `ScenarioCounts`, `ScenarioReconciliation`, `LimitFillLedger`, `reconcile_scenarios`.

- [ ] **Step 1: Escrever testes falhando de ledger/reconciliação**

  Testar:
  - `LimitFillLedger.add` aceita primário e sensibilidades para a mesma ordem e rejeita duplicata `(order_id, scenario)` com `ResearchError("duplicate_limit_ledger_record")`;
  - `run_limit_scenarios` de 5 ordens sintéticas (target-only com TP posterior, SL+TP na barra de fill, alvo pré-fill, violação adversa na barra de fill, gap de cobertura) e `ledger.reconcile()`:
    - contagens exatas por cenário de `orders`, `filled`, `cancelled`, `expired`, `invalid`, `open_or_censored`;
    - contagens de flags `sl_first`, `same_bar_sl_tp`, `fill_bar_target_not_credited`, `exit_on_fill_bar`, `position_open_after_fill_bar`;
    - `order_sets_match=True`, `primary_present_for_all_orders=True`, `primary_overwritten=False`, `totals_reconcile=True`;
  - record primário obtido isoladamente é igual ao primário obtido via `run_limit_scenarios`; sensibilidade não sobrescreve o primário.

  Run: `py -3.14 -m pytest tests/orb_research/test_orb_limit_fill.py -q`
  Expected: FAIL por `ImportError`/`AttributeError` de `LimitFillLedger`/`reconcile_scenarios`.

- [ ] **Step 2: Implementar ledger e reconciliação**

  Implementar `LimitFillLedger`, `ScenarioCounts`, `ScenarioReconciliation` e `reconcile_scenarios` conforme “Interfaces fechadas”. Usar apenas memória; não persistir JSON nem criar artefato Git-ignored.

- [ ] **Step 3: Rodar os testes do motor e ledger**

  Run: `py -3.14 -m pytest tests/orb_research/test_orb_limit_fill.py -q`
  Expected: PASS.

- [ ] **Step 4: Não commitar ainda**

  Commits somente após autorização explícita do operador.

---

### Task 4: Registro AEI-004/STATUS e verificação final

**Files:**
- Modify: `docs/ANALISES_ESTRATEGIAS_INDICADORES.md` (índice e adendo AEI-004 antes de `<a id="aei-005"></a>`)
- Modify: `docs/STATUS.md` (linha ORB/G4)

**Interfaces:**
- Consumes: resultados reais dos testes e arquivos implementados.
- Produces: registro datado da implementação offline do motor `limit_fill_v1`, decisão e limites; nenhum estado de variante implementada, desempenho ou aceite.

- [ ] **Step 1: Rodar a verificação completa antes da documentação**

  ```powershell
  py -3.14 -m pytest tests/orb_research/test_orb_g4_preparation.py -q
  py -3.14 -m pytest tests/orb_research/test_orb_g4_microedges.py tests/orb_research/test_orb_limit_fill.py -q
  py -3.14 -m pytest tests/orb_research tests/test_backtest_contract.py -q
  git diff --check
  ```

  Conferir também os três hashes `text_lf` congelados (spec, fixtures, manifesto G1) e registrar contagem/duração reais.

- [ ] **Step 2: Atualizar AEI-004 e STATUS**

  - Atualizar a linha do índice AEI-004 (data 2026-12-26) mantendo o histórico: motor `limit_fill_v1` implementado offline por TDD sobre as 54 fixtures, ledger/reconciliação de cenários, testes e limites; variantes S1/S2/I1/J1/T1 seguem bloqueadas, O1 `blocked_missing_data`.
  - Adicionar adendo datado de 2026-12-26 antes de `<a id="aei-005"></a>` com: objeto/versão; hipótese de valor incremental (eliminar escolhas silenciosas e ter execução limite reproduzível antes de S1/S2); comparação com F0/F1/C0 existentes; alternativas mais simples; fontes; universo (nenhum dado real, somente fixtures sintéticas); regras implementadas; arquivos; comandos e resultados reais; limitações (sem S1/S2, sem desempenho, sem custos/líquido/inferência/G5, sem MT5/runtime); decisão fundamentada; critérios de reabertura.
  - Explicitar que o manifesto G4 aprovado e a spec/fixtures congelados não foram alterados nesta etapa; o gate de aprovação permanece evidência histórica e a implementação fica registrada em AEI/STATUS. Não declarar `limit_engine_implemented=true` no manifesto sem revisão/integração própria.
  - Atualizar STATUS: linha de preparação G4 passa a registrar o motor `limit_fill_v1` implementado offline e testado, mantendo `variant_status` bloqueado, O1 `blocked_missing_data`, `real_data_used=false`, `runtime_authorized=false`, sem desempenho/custos/inferência/G5/aceite.

- [ ] **Step 3: Rodar a verificação final**

  ```powershell
  py -3.14 -m pytest tests/orb_research/test_orb_g4_preparation.py -q
  py -3.14 -m pytest tests/orb_research/test_orb_g4_microedges.py tests/orb_research/test_orb_limit_fill.py -q
  py -3.14 -m pytest tests/orb_research tests/test_backtest_contract.py -q
  git diff --check
  git status --short --branch
  ```

  Expected: todos os testes PASS; `git diff --check` exit 0; somente arquivos desta implementação/registro modificados/criados; nenhum push.

- [ ] **Step 4: Pedir autorização explícita para commit/push**

  Apresentar arquivos, testes e limites. Se e somente se o operador autorizar explicitamente, commitar os arquivos da implementação e do registro (sem incluir artefatos ignorados) e fazer push apenas da branch atual, sem force-push. Sem autorização, encerrar com a árvore modificada e relatar o estado.
