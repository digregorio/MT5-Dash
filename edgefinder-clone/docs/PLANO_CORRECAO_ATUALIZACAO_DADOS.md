# Plano Definitivo de Correção — EdgeFinder sem Atualização de Dados Macro

> **Data:** 2026-10-18 · **Autor:** Auditoria forense do pipeline `investing.com → store → Scorecard`
> **Status:** Investigação concluída, pronto para implementação

---

## Sumário Executivo

**Sintoma reportado:** `Services PMIS`, `Retail Sales MoM`, `PPI YoY`, `PCE YoY`, `Unemployment Rate` (e outros) exibem dados congelados/desatualizados, gerando análises e scores totalmente descontextualizados.

**Conclusão da auditoria:** não é falha do provedor (`investing.com` continua respondendo — `CPI YoY`, `NFP` e `Weekly Claims` foram atualizados em `2026-10-18T02:32`). É **starvation por design** no scheduler do `refresh_worker`: 9 dos 14 indicadores US estão há **16 dias sem refresh**, porque o modo `maintenance` só busca 4 chaves e o modo `pursuit` — único que buscaria as demais — depende de um `store` já fresco para saber quando agir. Quando o refresh perde a janela de ±6h de um release, o indicador entra em **deadlock**: nunca mais é buscado.

**Correções anteriores** focaram em _qual_ evento buscar (correção de `event_id` do PPI, gate de identidade por nome/variante, multi-região) mas **não corrigiram _quando_ buscar**. Por isso o problema sobreviveu a todas as tentativas.

Este plano resolve a causa raiz de forma definitiva, com correção imediata (horas), correção estrutural (dias) e blindagem observável (permanente).

---

## 1. Evidências Coletadas (2026-10-18 02:50 UTC)

### 1.1 `data/store/releases/*.json` — carimbo `updated_at`

| Indicador | `updated_at` | Idade | Último `actual` publicado | Próximo agendado | `count` |
|---|---|---|---|---|---|
| **CPI YoY** | 2026-10-18T02:32 | **0.0d** | 2026-10-14 (3.7) | — (sem linha futura) | 680 |
| **Interest Rates (Fed)** | 2026-10-18T02:32 | **0.0d** | 2026-09-16 | 2027-12-08 | 310 |
| **Non-Farm Payroll** | 2026-10-18T02:32 | **0.0d** | 2026-10-02 | 2026-11-06 | 683 |
| **Weekly Jobless Claims** | 2026-10-18T02:32 | **0.0d** | 2026-10-15 | 2026-10-22 | 1005 |
| **Services PMIS** | **2026-10-01T23:36** | **16.1d** | 2026-09-03 | 2026-10-05 `forecast=None` | 351 |
| **Retail Sales MoM** | **2026-10-01T23:36** | **16.1d** | 2026-09-16 | 2026-10-15 `forecast=None` | 415 |
| **PPI YoY** | **2026-10-01T23:36** | **16.1d** | 2026-09-10 | 2026-10-15 `forecast=None` | 190 |
| **PCE YoY** | **2026-10-01T23:37** | **16.1d** | 2026-09-30 | — (sem linha futura) | 680 |
| **Unemployment Rate %** | **2026-10-01T23:36** | **16.1d** | 2026-09-04 | 2026-10-02 `forecast=4.1` | 680 |
| **Manufacturing PMIS** | **2026-10-01T23:36** | **16.1d** | 2026-10-01 | — | 681 |
| **GDP Growth QoQ** | **2026-10-01T23:36** | **16.1d** | 2026-09-30 | — | 221 |
| **Consumer Confidence** | **2026-10-01T23:36** | **16.1d** | 2026-09-29 | — | 680 |
| **JOLTS** | **2026-10-01T23:36** | **16.1d** | 2026-09-29 | — | 310 |
| **ADP** | **2026-10-01T23:36** | **16.1d** | 2026-09-30 | — | 303 |

> **Padrão:** exatamente os 4 `PROBE_KEYS` estão frescos; os outros 9 estão congelados em `2026-10-01`. Último sweep completo foi há 16 dias.

### 1.2 `data/store/refresh_worker_status.json`

```json
{
  "name": "releases", "enabled": true, "interval_seconds": 7200,
  "runs": 16,
  "last_run_at": "2026-10-18T02:32:11+00:00",
  "last_result": {"ok": 4, "failed": 0, "requested": 4, "mode": "maintenance"}
}
```

- Há 16 execuções consecutivas em `mode: maintenance` com `requested: 4`.
- `data/store/ingest_log.jsonl` confirma 77 entradas `persist_releases_job`, todas com 4 requisitadas nos últimos ciclos.

### 1.3 Inspeção do store em memória (`select_releases(published=False)`)

```
CPI YoY               NO SCHEDULED ROWS
PPI YoY               next=2026-10-15T12:30  forecast=None  (JÁ PASSOU há 2.5 dias)
Retail Sales          next=2026-10-15T12:30  forecast=None  (JÁ PASSOU)
Services PMIS         next=2026-10-05T14:00  forecast=None  (JÁ PASSOU há 13 dias)
Unemployment          next=2026-10-02T12:30  forecast=4.1   (JÁ PASSOU há 16 dias)
PCE YoY               NO SCHEDULED ROWS
```

- Linhas agendadas já vencidas permanecem com `actual=None, forecast=None` — nunca recebem o `actual` porque ninguém as re-busca após a janela.

### 1.4 Reprodução exata da lógica `refresh_worker._releases_in_pursuit_window()`

```
known=True, active=[]
→ WOULD REFRESH ONLY: PROBE-4
```

Nenhuma chave dentro de `±6h` em `2026-10-18T02:50Z` → fallback para `PROBE_KEYS`. Comportamento determinístico e repetível.

---

## 2. Arquitetura do Pipeline (como está hoje)

```
[investing.com /pd-instruments/v1/calendars/economic/events/<id>/occurrences]
        │  HTTPS + browser UA, paced 2s, 3 tries, backoff 5s (providers/investing_calendar.py)
        ▼
  fetch_occurrences(event_specs)  →  _merge_raw()  →  parse_occurrences()  →  _merge_releases()
        │                                                    │
        │                                           data/store/releases/<KEY>.json
        │                                           data/cache/investing_raw/<ID>.json
        ▼
  jobs/refresh_worker.py :: _releases()  (a cada 2h)
        │  decide: pursuit (full sweep se algum release em ±6h)  OU  maintenance (só 4 probes)
        ▼
  api/scorecard_service.py :: _live_reference_macro_rows()
        │  _consensus_block() → investing_releases.consensus_for_label() → _macro_row()
        ▼
  Scorecard / Top Setups / Heatmaps (frontend)
```

**Pontos de observação existentes:**
- `GET /api/data-health` expõe `identity_report()` (nome do evento vs. spec) — detecta mapeamento errado, mas **não detecta staleness**.
- `GET /health` expõe `refresh_worker_status.json` — mostra `last_error`/`last_result`, mas **sem idade por indicador**.
- `ingest_log.jsonl` — registra `ok/failed` por sweep, mas **sem granularidade por chave estagnada**.

---

## 3. Causas Raiz (por que não atualiza e por que tentativas anteriores não resolveram)

### CR-1 — Starvation por design: `maintenance` nunca toca 9 dos 14 indicadores

**Onde:** `jobs/refresh_worker.py:278-333`

```python
_RELEASES_PROBE_KEYS = ("CPI YoY", "Non-Farm Payroll", "Interest Rates (Fed Funds)", "Weekly Jobless Claims")
_RELEASES_PURSUIT_WINDOW_HOURS = 6.0

def _releases():
    active = _releases_in_pursuit_window()   # só chaves com release em ±6h
    if active:
        summary = investing_calendar.update_releases(keys=active)   # pursuit
    else:
        summary = investing_calendar.update_releases(keys=list(_RELEASES_PROBE_KEYS))  # maintenance
```

- Em `maintenance`, **só 4 chaves** são buscadas. As outras 9 (`Services PMIS`, `Retail`, `PPI`, `PCE`, `Unemployment`, `Manufacturing PMIS`, `GDP`, `Consumer Conf.`, `JOLTS`, `ADP`) ficam literalmente sem nunca serem consultadas até que entrem em `pursuit`.
- **Por que tentativas anteriores não pegaram:** toda energia foi para corrigir _qual_ `event_id` buscar (ex.: PPI 238→734, PCE 905 core) e adicionar gate de identidade. Isso corrigiu _conteúdo errado_ mas deixou intacta a lógica de _quando buscar_.

### CR-2 — Janela de pursuit estreita demais e sem retry pós-evento

**Onde:** `jobs/refresh_worker.py:281-309`

- `abs((when - now)) <= 6h` — um release agendado para `2026-10-15T12:30Z` só é "ativo" entre `06:30` e `18:30` daquele dia. Se o worker estiver em backoff por rate-limit, reiniciando, ou se o `actual` ainda não estiver publicado naquele momento, a janela expira e o release nunca mais é perseguido.
- Linhas agendadas já vencidas (`2026-10-05`, `2026-10-02`) ficam fora da janela para sempre, mesmo com `actual=None`.
- `PCE YoY` e outros sem linha futura agendada **nunca entram em pursuit**, ficando órfãos até o próximo sweep completo — que não existe.

### CR-3 — Deadlock: `store` desatualizado impede sua própria atualização

O scheduler decide o que buscar **lendo o próprio store** (`select_releases(published=False)`). Se o store está desatualizado (16 dias), ele não contém a próxima data agendada correta (ou contém uma já vencida com `forecast=None`), então o scheduler conclui que "nada está próximo" e não busca — perpetuando a desatualização. É um ciclo fechado.

### CR-4 — `forecast=None` em linhas agendadas vencidas nunca se recupera

Quando o `store` capturou `2026-10-15 Retail Sales` com `forecast=None` (porque a captura ocorreu antes do consenso ser publicado), e depois o consenso apareceu no investing.com, o `store` nunca re-busca aquela ocorrência porque ela já saiu da janela de pursuit. O `Scorecard` então exibe `forecast=None` e `surprise=None` indefinidamente.

### CR-5 — Ausência de sweep completo periódico (round-robin / staleness guard)

Não há job que garanta "todo indicador é re-buscado pelo menos 1× por dia/semana" independentemente de pursuit. O único sweep completo ocorre no boot inicial ou quando `known is False` (store vazio) — nunca mais.

### CR-6 — Observabilidade não alerta staleness por indicador

- `data-health` reporta identidade (`ok/reason`) mas não idade (`age_days`) nem `staleness` por chave.
- Nenhum alerta quando um indicador ultrapassa `2× cadência` sem atualização.
- `ingest_log` com `ok:4` parece "saudável" mesmo com 9 chaves congeladas.

### CR-7 — Fatores agravantes (não são causa primária, mas amplificam)

- **Cadência real vs. esperada:** indicadores mensais publicam a cada ~28–32 dias; `RELEASES_REFRESH_HOURS=6` (capado em 2h) gera ~12 sweeps/dia mas todos em 4 chaves — 132 requests/dia desperdiçados em chaves já frescas.
- **Sem backoff por chave:** uma falha 429/403 numa chave específica não gera retry dedicado; o sweep seguinte tenta as mesmas 4 probes novamente.
- **`verify_event_name` correto** — não é causa, mas mascarou o problema: como o gate sempre retorna `ok=True` para as 5 chaves citadas, não havia sinal de erro.

---

## 4. Por Que Tentativas Anteriores Falharam (linha do tempo)

| Tentativa | O que fez | Por que não resolveu |
|---|---|---|
| Correção `PPI 238 → 734` | Trocou `event_id` de PPI MoM para YoY | Corrigiu valor errado, mas não a frequência de busca |
| Gate `verify_event_name` + `variant`/`subject` | Rejeita captura com nome incompatível antes de salvar | Evita corrupção, mas não evita starvation |
| Expansão regional (`AU/CN/EU/JP/UK` etc.) | Adicionou ~60 chaves regionais ao store | Aumentou superfície sem corrigir scheduler — agravou contenção |
| `PERSIST_REFRESH_HOURS` / `RELEASES_REFRESH_HOURS` tuning | Ajustou intervalos | Cap de 2h em `refresh_worker` ignorou o tuning para releases |
| `ingest_log` + `refresh_worker_status.json` | Deu visibilidade de `ok/failed` | Sem granularidade por chave — `ok:4` parecia sucesso |
| `store_identity` / `identity_report` | Expôs mapeamento errado em `/api/data-health` | Não expôs idade/staleness — staleness ficou invisível |

**Lição:** todas as correções foram no eixo **"o que buscar"**; nenhuma tocou no eixo **"quando re-buscar"**. O plano abaixo corrige ambos.

---

## 5. Impacto nos Exemplos Citados (detalhamento)

### Services PMIS (ISM Non-Manufacturing, id 176)
- **Store:** `2026-10-01 23:36`, 351 linhas. Último publicado `2026-09-03 (55.4)`, próximo agendado `2026-10-05 (forecast=None)` — já vencido há 13 dias, `actual` nunca chegou. Scorecard exibe leitura de 45 dias atrás; `surprise` e `forecast` vazios → `sentiment` cai para `change_vs_previous` com dado velho → voto macro errado.

### Retail Sales MoM (id 256)
- **Store:** `2026-10-01 23:36`, 415 linhas. Último `2026-09-16 (1.2%)`, próximo `2026-10-15 (forecast=None)` vencido há 2.5 dias. Mesmo padrão: consenso real do investing.com nunca foi capturado.

### PPI YoY (id 734)
- **Store:** `2026-10-01 23:36`, 190 linhas. Último `2026-09-10 (5.4%)`, próximo `2026-10-15` vencido. A correção de `id` funcionou (nome confere `U.S. Producer Price Index YoY`), mas o dado continua de 38 dias atrás.

### PCE YoY (id 905 — Core PCE)
- **Store:** `2026-10-01 23:37`, 680 linhas. Último `2026-09-30 (3.0%)`, **sem linha futura agendada**. Como não há `scheduled row`, `pursuit` nunca o seleciona. Fica órfão até sweep completo — que não existe. É o caso mais grave de CR-3.

### Unemployment Rate % (id 300)
- **Store:** `2026-10-01 23:36`, 680 linhas. Último `2026-09-04 (4.1%)`, próximo `2026-10-02 (forecast=4.1)` vencido há 16 dias. `actual` nunca capturado; próxima leitura real de outubro já publicada no investing.com mas nunca buscada.

**Efeito agregado:** o `Scorecard` soma votos macro com 5–6 linhas congeladas + 4 linhas frescas + `FRED` transforms que continuam correntes — o `total` e o `verdict` (Bullish/Bearish) ficam aritmeticamente válidos mas economicamente falsos. `Top Setups` ranqueia ativos sobre premissas desatualizadas. `Economic Heatmap` regional sofre do mesmo (ex.: `AU Retail Sales MoM` parado em `2025-07-31` há 14 meses — ver `docs/DATA_GAP_REPORT.md`).

---

## 6. Solução — Visão Geral

```
ANTES (quebrado):
  a cada 2h → pursuit? → se sim: busca só quem está em ±6h
                         se não: busca só 4 probes
              → 9 chaves nunca buscadas → deadlock

DEPOIS (corrigido):
  a cada 2h → 1) pursuit expandido (janela + retry pós-vencimento)
              2) staleness sweep (quem está velho, busca)
              3) round-robin full sweep (garantia periódica)
              4) observabilidade por chave (idade, cadência, alerta)
```

**Princípios:**
1. **Nunca confiar só no store para decidir quando buscar** — usar também `cadência histórica` e `idade`.
2. **Toda linha agendada vencida com `actual=None` é perseguida até publicar**, não só dentro de ±6h.
3. **Todo indicador é garantido 1×/dia** (round-robin), independentemente de pursuit/staleness.
4. **Staleness é observável e alertável** — `data-health` passa a expor idade por chave.
5. **Mudanças são compatíveis** — `PROBE_KEYS` e `PURSUIT_WINDOW` viram defaults, não são removidos.

---

## 7. Plano de Implementação por Fases

### Fase 0 — Correção Imediata (hotfix, < 2h, sem deploy arriscado)

**Objetivo:** descongelar as 9 chaves hoje.

**Ações:**

1. **Rodar sweep completo manual uma vez:**
   ```bash
   py -m jobs.persist_releases   # sem --only → busca todos os 14 US + regionais pendentes
   # ou, se preferir via investing_calendar direto:
   py -c "from providers.investing_calendar import update_releases; print(update_releases())"
   ```
2. **Validar:**
   ```bash
   py -c "from providers.investing_calendar import load_releases; print(load_releases('Services PMIS')['updated_at'])"
   # deve voltar a 2026-10-18
   ```
3. **(Opcional) Forçar via API se `queue_refresh` estiver disponível:**
   ```bash
   curl -X POST http://localhost:8000/api/refresh/releases
   ```

**Critério de saída:** `updated_at` de `Services PMIS`, `Retail Sales MoM`, `PPI YoY`, `PCE YoY`, `Unemployment Rate %` com data de hoje.

> Esta fase não corrige o scheduler — apenas quebra o deadlock atual. Sem as fases seguintes, o congelamento volta em ~30 dias.

---

### Fase 1 — Correção Estrutural do Scheduler (1–2 dias)

**Arquivo principal:** `jobs/refresh_worker.py`

#### 1.1 Reescrever `_releases_in_pursuit_window()` → `_releases_needing_refresh()`

**Comportamento novo (3 fontes, união):**

```python
_RELEASES_PURSUIT_WINDOW_HOURS = 6.0        # mantido
_RELEASES_POST_DUE_RETRY_HOURS = 72.0      # NOVO: persegue vencidos até 72h após occurrence_time
_RELEASES_STALENESS_DAYS = 4.0             # NOVO: se updated_at > 4 dias, entra no sweep
_RELEASES_FULL_SWEEP_HOURS = 24            # NOVO: sweep completo 1×/dia garantido

def _releases_needing_refresh(now: datetime) -> tuple[list[str], str]:
    """
    Retorna (keys, reason) onde reason ∈ {"pursuit","post_due_retry","stale","full_sweep","maintenance"}.
    União de 4 sinais:
      a) pursuit:     scheduled em ±PURSUIT_WINDOW (como hoje)
      b) post_due:    scheduled vencido com actual=None e (now - occurrence_time) < POST_DUE_RETRY
      c) stale:       updated_at > STALENESS_DAYS  (ou sem updated_at)
      d) full_sweep:  se horas desde último full_sweep > FULL_SWEEP_HOURS
    Se nenhum sinal, fallback para PROBE_KEYS (maintenance) como hoje.
    """
```

**Detalhes:**

- **(b) `post_due_retry`:** seletor `select_releases(key, published=False)` → para cada linha com `actual is None` e `occurrence_time < now` e `(now - occurrence_time) < 72h`, a chave entra. Isso persegue `Retail 2026-10-15` e `PPI 2026-10-15` por 3 dias após o vencimento até o `actual` chegar, em vez de abandonar em 6h.
- **(c) `stale`:** `load_releases(key)["updated_at"]` → se `now - updated_at > 4 dias`, a chave entra. Captura `PCE YoY` (sem linha futura) e qualquer outro órfão. O `PCE` tem cadência ~30 dias, mas `updated_at` de 16 dias já é staleness suficiente para re-buscar (o `actual` de `2026-09-30` pode ter sido revisado, e a próxima linha agendada pode ter surgido).
- **(d) `full_sweep`:** persiste `last_full_sweep_at` em `data/store/refresh_worker_status.json` (ou arquivo dedicado `data/store/releases_last_full_sweep.json`). Se `now - last_full_sweep > 24h`, retorna `keys = list(EVENT_IDS)` (14 US) — ou `all_indicator_specs()` se incluir regionais com throttling. Isso é a garantia de liveness que faltava.
- **Deduplicação + cap:** união dos 3 conjuntos, sem duplicatas. Se `len(keys) > 8`, fatiar em batches com `batch_pause_seconds` (já existe) — o `update_releases` já faz batches de 4 com 8s de pausa.

#### 1.2 Reescrever `_releases()` para usar o novo seletor

```python
def _releases() -> Any:
    from jobs import persist_releases
    from providers import investing_calendar

    keys, reason = _releases_needing_refresh(datetime.now(tz=UTC))
    # reason ∈ {"pursuit","post_due_retry","stale","full_sweep","maintenance"}
    # para observabilidade, logar reason e keys
    summary = investing_calendar.update_releases(keys=keys)
    persist_releases._append_job_log({**summary, "reason": reason, "keys": keys})
    result = {k: summary.get(k) for k in ("ok","failed","requested")}
    result["mode"] = reason
    result["keys"] = keys
    if summary.get("requested") and not summary.get("ok"):
        raise RuntimeError(f"releases refresh failed: {summary.get('failed')}/{summary.get('requested')} failed")
    # se full_sweep, atualizar last_full_sweep_at
    if reason == "full_sweep":
        _record_full_sweep_at(datetime.now(tz=UTC))
    return result
```

**Configuração via `config.py` (opcional, com defaults sensatos):**

```python
RELEASES_PURSUIT_WINDOW_HOURS = int(os.getenv("RELEASES_PURSUIT_WINDOW_HOURS", "6"))
RELEASES_POST_DUE_RETRY_HOURS = int(os.getenv("RELEASES_POST_DUE_RETRY_HOURS", "72"))
RELEASES_STALENESS_DAYS = int(os.getenv("RELEASES_STALENESS_DAYS", "4"))
RELEASES_FULL_SWEEP_HOURS = int(os.getenv("RELEASES_FULL_SWEEP_HOURS", "24"))
```

#### 1.3 Ajustar `build_jobs()` — intervalo e deadline

- Manter `interval = min(RELEASES_REFRESH_HOURS * 3600, 2*3600)` mas documentar que `RELEASES_FULL_SWEEP_HOURS` é independente.
- `deadline_seconds=3600` já comporta full sweep de 14 chaves: 14× (~2s pace + fetch) ≈ 28s + 3 batches × 8s pausa ≈ 52s — folga de 60×.
- Se incluir regionais no full sweep (~70 chaves), deadline deve subir para `5400` (90 min) ou fazer full sweep regional em job separado com cadência `48h`.

---

### Fase 2 — Robustez de Dados e Provider (2–3 dias, paralelo à Fase 1)

#### 2.1 Tratar `forecast=None` em linhas vencidas como `stale`

Em `providers/investing_calendar.py::load_releases`, `consensus_for_label` já lida com `forecast=None` corretamente (retorna `surprise=None`). O fix aqui é no **refresh**, não no consumo: Fase 1(b) já garante re-busca. Adicionalmente:

- Em `_merge_releases`, se `incoming` tem `forecast` não-nulo e `stored` tem `forecast=None` para mesma `occurrence_id`, o merge já sobrescreve — verificar que a condição `stored.get("status") == "live" and incoming_status != "live"` não bloqueia atualização de `forecast` (ela não deve — ambos são `live`).

#### 2.2 Normalizar `occurrence_time` com timezone

Já feito (`replace("Z","+00:00")`), mas auditar se alguma linha futura vem sem `Z` — o fallback `replace(tzinfo=UTC)` em `refresh_worker` já cobre.

#### 2.3 Backfill / migração

- Não é necessário migrar arquivos existentes — `_merge_releases` é idempotente por `(occurrence_time, occurrence_id)`.
- Após deploy da Fase 1, o próximo ciclo `stale`/`full_sweep` re-hidrata automaticamente as 9 chaves.
- Para `AU Retail Sales MoM` parado em `2025-07-31` (14 meses, ver evidência regional), o `stale` guard vai capturá-lo se incluído no sweep regional. Decidir se full sweep regional é diário ou semanal (recomendado: semanal para ~70 chaves, custo ~70×2s + pauses ≈ 3 min).

#### 2.4 Resiliência a 403/429

- `providers/investing_calendar.py::_direct_get_json` já faz `sleep(5 * attempt)` em `429/403/500/502/503` com 3 tries. Manter.
- Adicionar `Retry-After` header se presente (melhoria menor, não bloqueante).

---

### Fase 3 — Observabilidade e Alerta (1 dia, paralelo)

#### 3.1 Estender `GET /api/data-health` com staleness por indicador

**Novo helper em `providers/investing_calendar.py`:**

```python
def staleness_report(now: datetime | None = None) -> list[dict[str, Any]]:
    """Idade e cadência por chave — para data-health e alertas."""
    # para cada key em all_indicator_specs():
    #   updated_at, age_days, cadence_days (via _release_cadence_days), limit_days
    #   status: "current" | "stale" | "empty" | "retired"
```

**Integrar em `api/main.py::data_health()`:**

- Adicionar seção `release_staleness: staleness_report()` ao envelope.
- Cada item: `{key, event_id, region, updated_at, age_days, cadence_days, limit_days, status, reason}`.

#### 3.2 Novo endpoint `GET /api/releases/status` (ou estender `/health`)

- Retornar `refresh_worker_status.json` + `staleness_report()` + `last_full_sweep_at`.
- Frontend pode exibir badge "Atualizado há X dias" por linha do Scorecard (já existe `age_days` por row, mas agora com `is_stale` calibrado por cadência da Fase 1).

#### 3.3 Log estruturado por chave

- Em `jobs/persist_releases.py::_append_job_log`, já existe `warnings: ["failed:<key>:<reason>"]`. Estender para incluir `stale_keys` e `post_due_keys` quando `reason != maintenance`.

#### 3.4 Alerta (opcional, mas recomendado)

- Se `stale` por > `2× cadência` (ex.: `Services PMIS` com cadência ~30d e `age_days > 60`), emitir `logger.warning` com `extra={"alert": "stale_release", "key": key}` — capturável por qualquer agregador de logs.
- Frontend: linha stale mostra `⚠️ Desatualizado há X dias` em vez de valor silenciosamente velho.

---

### Fase 4 — Testes e Validação (1 dia)

#### 4.1 Testes unitários novos

```
tests/test_refresh_worker_releases.py
  - test_pursuit_window_selects_active_keys()
  - test_post_due_retry_selects_overdue_scheduled_without_actual()
  - test_stale_selects_keys_older_than_threshold()
  - test_full_sweep_triggers_after_24h()
  - test_union_dedupes_and_caps_batches()
  - test_no_deadlock_when_store_empty_or_all_overdue()

tests/test_investing_calendar_staleness.py
  - test_staleness_report_marks_current_vs_stale()
  - test_merge_releases_updates_forecast_none_to_value()
```

#### 4.2 Testes de integração (sem rede, com fixtures)

- Mockar `fetch_occurrences` para retornar payloads com `actual=None` vencidos e verificar que `post_due_retry` os re-busca.
- Verificar que `PCE YoY` sem linha futura é capturado via `stale`/`full_sweep`.

#### 4.3 Validação manual pós-deploy

```bash
# 1. Verificar que as 5 chaves reportadas estão frescas
py -c "from providers.investing_calendar import load_releases; \
  [print(k, load_releases(k)['updated_at']) for k in \
   ['Services PMIS','Retail Sales MoM','PPI YoY','PCE YoY','Unemployment Rate %']]"

# 2. Verificar que data-health expõe staleness
curl -s http://localhost:8000/api/data-health | python -m json.tool | grep -A2 staleness

# 3. Verificar que ingest_log mostra full_sweep
tail -n 5 data/store/ingest_log.jsonl | python -m json.tool

# 4. Smoke do Scorecard: Surprise/Forecast preenchidos para os 5
curl -s "http://localhost:8000/api/scorecard?symbol=XAUUSD" | python -m json.tool | grep -A5 "Services PMIS"
```

---

## 8. Cronograma Sugerido

| Fase | Duração | Dependência | Entrega |
|---|---|---|---|
| **Fase 0** | 30 min | nenhuma | Store descongelado hoje |
| **Fase 1** | 1–2 dias | Fase 0 | `refresh_worker.py` + `config.py` corrigidos |
| **Fase 2** | 2–3 dias | Fase 1 (paralelo) | Robustez de merge + backfill regional |
| **Fase 3** | 1 dia | Fase 1 | `data-health` com staleness + logs |
| **Fase 4** | 1 dia | Fases 1–3 | Testes + validação manual |

**Total estimado:** 3–5 dias corridos (com paralelismo).

---

## 9. Riscos e Mitigações

| Risco | Mitigação |
|---|---|
| Full sweep diário de 14 chaves aumenta carga no investing.com (rate limit 403) | Batches de 4 com 8s pausa já existem; 14 chaves ≈ 52s, 1×/dia é trivial. Monitorar `failed` em `ingest_log`. |
| Full sweep regional (~70 chaves) estoura deadline de 1h | Fazer sweep regional em job separado com cadência `48h` e `deadline=5400`, ou limitar a `US` no sweep diário e regional semanal. |
| `PCE YoY` sem linha futura nunca terá `scheduled` para pursuit | `stale` (4 dias) + `full_sweep` (24h) garantem re-busca mesmo sem linha futura — coberto. |
| Mudança de `RELEASES_REFRESH_HOURS` via `.env` não surte efeito (cap 2h) | Documentar que `FULL_SWEEP_HOURS` é a knob de garantia; `REFRESH_HOURS` é só frequência de checagem. |
| Teste com store vazio (`known is False`) | Fase 1 mantém fallback `known is False → full sweep` — já correto, só encapsulado em `full_sweep` reason. |

---

## 10. Critérios de Aceite (Definição de "Resolvido de Vez")

- [ ] `Services PMIS`, `Retail Sales MoM`, `PPI YoY`, `PCE YoY`, `Unemployment Rate %` com `updated_at` do dia e `actual`/`forecast` preenchidos quando o investing.com os publica.
- [ ] Nenhum indicador US com `age_days > STALENESS_DAYS (4)` fora de `post_due_retry` por mais de 24h.
- [ ] `GET /api/data-health` expõe `staleness_report` com `age_days`/`limit_days`/`status` por chave.
- [ ] `refresh_worker_status.json` registra `last_full_sweep_at` e `mode` por ciclo (`pursuit`/`post_due_retry`/`stale`/`full_sweep`/`maintenance`).
- [ ] `ingest_log.jsonl` mostra pelo menos 1 `full_sweep` a cada 24h com `requested >= 14`.
- [ ] Testes `test_refresh_worker_releases.py` e `test_investing_calendar_staleness.py` verdes.
- [ ] Scorecard de `XAUUSD` exibe `Surprise`/`Forecast` coerentes para os 5 indicadores (ou `surprise_reason` explícito quando realmente pendente).
- [ ] Nenhuma regressão: `CPI YoY`, `NFP`, `Claims`, `Fed Funds` continuam frescos; gate de identidade continua `ok`.

---

## 11. Checklist de Implementação (para o executor)

- [ ] **Fase 0:** `py -m jobs.persist_releases` → confirmar 5 chaves com `updated_at` de hoje
- [ ] `config.py`: adicionar `RELEASES_POST_DUE_RETRY_HOURS`, `RELEASES_STALENESS_DAYS`, `RELEASES_FULL_SWEEP_HOURS`
- [ ] `jobs/refresh_worker.py`: implementar `_releases_needing_refresh()`, `_record_full_sweep_at()`, reescrever `_releases()`, ajustar `build_jobs()` se necessário
- [ ] `providers/investing_calendar.py`: adicionar `staleness_report()`, auditar `_merge_releases` para `forecast=None→valor`
- [ ] `api/main.py`: expor `staleness_report` em `/api/data-health` (e opcional `/api/releases/status`)
- [ ] `jobs/persist_releases.py`: logar `reason`/`keys` em `_append_job_log`
- [ ] Testes: criar `tests/test_refresh_worker_releases.py` + `tests/test_investing_calendar_staleness.py`
- [ ] Validação manual (seção 4.3) + smoke do Scorecard
- [ ] Atualizar `docs/DATA_GAP_REPORT.md` e `docs/DATA_SOURCES_GAP_REPORT.md` com novo comportamento

---

## 12. Apêndice — Evidências Brutas (para auditoria)

### A. Comando de reprodução do deadlock

```bash
py -c "
from datetime import datetime, timezone
import providers.investing_calendar as ic
from datetime import datetime as _dt, timezone as _tz
now = _dt.now(tz=_tz.utc)
active=[]
for key in list(getattr(ic, 'EVENT_IDS', {})):
    rows = ic.select_releases(key, published=False)
    for r in rows:
        when = _dt.fromisoformat(str(r.get('occurrence_time')).replace('Z','+00:00'))
        if when.tzinfo is None: when=when.replace(tzinfo=_tz.utc)
        if abs((when-now).total_seconds()) <= 6*3600:
            active.append(key); break
print('active=', active if active else 'PROBE-4 (starvation)')
"
# Saída em 2026-10-18T02:50Z: active= PROBE-4 (starvation)
```

### B. Leitura do store por chave (idade)

```bash
py -c "
import providers.investing_calendar as ic
from datetime import datetime, timezone
now = datetime.now(timezone.utc)
for k in sorted(ic.EVENT_IDS):
    p = ic.load_releases(k)
    upd = p.get('updated_at') if p else None
    age = (now - datetime.fromisoformat(upd)).total_seconds()/86400 if upd else 999
    print(f'{k:28s} age={age:.1f}d upd={str(upd)[:19]}')
"
```

### C. Worker status

```bash
cat data/store/refresh_worker_status.json | python -m json.tool
# releases: runs=16, mode=maintenance, requested=4 — 16 ciclos sem tocar 9 chaves
```

---

> **Nota final:** este plano não propõe trocar de provedor nem reescrever o pipeline. O investing.com funciona; o store funciona; o Scorecard funciona. O defeito está em **uma função de 30 linhas** (`_releases` + `_releases_in_pursuit_window`) que decide *o que* buscar. Corrigir essa decisão — com `post_due_retry` + `stale` + `full_sweep` + observabilidade — resolve o problema de forma definitiva e com risco mínimo.

