# Verificação — ICT Value Profile Diagnostic, Fase A

> **Reconciliação (2026-12-10):** o plano associado registra **1406** testes e “revisão independente”, enquanto esta verificação registra **1403** e **self-review**. Sem cadeia única de run/artefato/reviewer, não se deve unificar retrospectivamente essas execuções. A baseline de 10/12 confirmou **1406 passed, 3 skipped**, registrada separadamente em `docs/forensics/2026-12-10-documentation-reconciliation.md`. A expressão “revisão independente” permanece histórica e não é atribuída a esta reconciliação. Consulte também `docs/DECISIONS.md`.

Execução: 2026-12-03, no worktree isolado `ict-value-profile-diagnostic`.

## Atualização pós-revisão final — 2026-12-03

A única onda de correções da revisão final foi concluída sem commit e sem ampliar o escopo da Fase A. As regressões foram escritas antes das mudanças de produção. O RED focado registrou **18 failed / 32 passed** em Python e **8 failed / 33 passed** em Node; os casos de `undefined` no gráfico, o wording parcial ativo e a asserção determinística `bootstrap["valid"] == 1000` já passavam, como esperado para comportamento existente.

Resultados novos, posteriores a todas as mudanças de código desta onda:

- Python focado: **71 passed**, 0 failed, em 22.56s.
- Node focado: **55 passed**, 0 failed/skipped.
- Regressão Python completa: **1403 passed, 3 skipped**, 0 failed, em 394.81s.
- Regressão Node completa: **64 passed**, 0 failed/skipped.
- Build: Vite 8.2.1, **449 modules transformed**, exit 0, em 2.21s.
- Chromium sintético: `ok:true`, `fixtures_only:true`, **21 assertions**, incluindo `zero-runtime-exceptions`, exit 0.
- `git diff --check`: exit 0, sem erros de whitespace; somente os avisos informativos LF/CRLF já registrados para `scripts/verify_ict_browser.mjs`, `services/storage/sqlite_store.py` e `tests/test_sqlite_store.py`.

Evidência RED/GREEN e saídas brutas desta onda estão em `.superpowers/sdd/2026-12-02-ict-value-profile-diagnostic/final-fix-logs/`; o relatório completo é `.superpowers/sdd/2026-12-02-ict-value-profile-diagnostic/final-fix-report.md`.

Correções verificadas:

1. A população congelada agora normaliza cada `detected_at` pela regra histórica de offset usada pelas observações e aplica `[since, cutoff)` em UTC; a comparação textual SQL não decide mais elegibilidade. Limites exatos, offsets positivo/negativo, sufixos mistos e transição DST têm regressões com stores temporários.
2. A validação de configuração é compartilhada e ocorre mesmo com perfil persistido. Reuso exige expected bars, algoritmo, timeframe, sessão e price step iguais; expected bars também integra o hash de identidade. Mudanças para 5 e 0 barras produzem `insufficient_coverage` e `invalid_symbol_config`, respectivamente, sem sobrescrever o perfil da execução anterior.
3. O resumo final afirma diretamente `requested=1000`, `valid=1000` e `seed=20261202`; POST com fontes vazias/não suportadas retorna 422; níveis nulos/indefinidos/malformados não viram preço zero; e execução `failed` com resumo parcial informa falha/dados preservados no painel e no gráfico, sem o texto de processamento ativo.
4. O inventário da Task 8 foi reconciliado com `review-task-8.diff`: `src/styles.css` e `tests/ict_ui_races.test.mjs` não são mudanças da Task 8. Os comandos e resultados históricos de teste não foram alterados.

Não houve mudança de dependências, schema, `.env`/`.env.ai`, banco operacional, MT5, provedor real ou comportamento B/C. As três exclusões Python continuam sendo os testes opt-in `live_provider`, sem `PROVIDER_SMOKE=1`. **Aceite operacional, configuração real de ativos e utilidade estatística permanecem pendentes/não validados.** As seções 1–6 abaixo preservam o registro anterior da Task 9; os números desta atualização são os resultados pós-correção atuais.

## Resultado e significado — registro anterior da Task 9

**Os testes de implementação e o smoke sintético passaram.** Isso não significa “utilidade estatística validada”. Nenhuma execução operacional de 90 dias foi realizada; não há `run_id` real, configuração real de ativos revisada, efeito medido ou evidência para iniciar Fase B/C.

- Python focado: **54 passed**, 0 failed.
- Node focado: **29 passed**, 0 failed/skipped.
- Regressão Python completa: **1386 passed, 3 skipped**, 0 failed.
- Regressão Node completa: **52 passed**, 0 failed/skipped.
- Build: Vite 8.2.1, **449 modules transformed**, exit 0.
- Chromium sintético: `ok:true`, `fixtures_only:true`, **21 assertions**, incluindo `zero-runtime-exceptions`.
- `git diff --check`: exit 0, sem erros de whitespace; somente avisos informativos LF/CRLF.

Todos os comandos receberam somente a chave de teste `METATRADER_DASH_AI3_API_KEY=sk-test-only`. `PROVIDER_SMOKE=1` não foi definido. Não houve chamada a provedor real, MT5, banco operacional ou dashboard operacional; não houve restart de serviço.

## Ambiente e artefatos de saída

- Windows/PowerShell; comandos Python com `py -3.14`.
- Navegador observado: `C:/Program Files/Google/Chrome/Application/chrome.exe`.
- O smoke usou fixtures HTTP sintéticos locais; o campo `fixtures_only` foi `true`.
- Saídas brutas capturadas em `.superpowers/sdd/2026-12-02-ict-value-profile-diagnostic/task-9-logs/`:
  - `focused-python.txt`
  - `focused-node.txt`
  - `full-python.txt`
  - `full-node.txt`
  - `build.txt`
  - `browser.txt`
  - `diff-check.txt`

Nos blocos abaixo, `&` é o operador de invocação do PowerShell. A variável de ambiente foi definida no mesmo comando de cada execução.

## 1. Testes focados

### Python

Comando executado:

```powershell
$env:METATRADER_DASH_AI3_API_KEY='sk-test-only'; & py -3.14 -B -m pytest -q tests/test_ict_value_profile.py tests/test_ict_vp_observations.py tests/test_ict_vp_storage.py tests/test_ict_vp_metrics.py tests/test_ict_vp_runner.py tests/test_ict_vp_api.py
```

Saída final observada:

```text
......................................................                   [100%]
54 passed in 28.66s
EXIT_CODE=0
```

### Node

Comando executado:

```powershell
$env:METATRADER_DASH_AI3_API_KEY='sk-test-only'; & node --test tests/ict_vp_diagnostic.test.mjs tests/ict_vp_chart.test.mjs
```

Resumo literal observado após os 29 nomes de teste bem-sucedidos:

```text
ℹ tests 29
ℹ suites 0
ℹ pass 29
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 272.5658
EXIT_CODE=0
```

## 2. Regressão segura completa

### Python completo

Comando executado:

```powershell
$env:METATRADER_DASH_AI3_API_KEY='sk-test-only'; & py -3.14 -m pytest -q
```

Saída final observada:

```text
.....................                                                    [100%]
1386 passed, 3 skipped in 416.21s (0:06:56)
EXIT_CODE=0
```

As três exclusões são os testes marcados `live_provider`: dois em `tests/test_drex_live_contract.py` e um em `tests/test_ict_ai_smoke.py`. O harness exige `PROVIDER_SMOKE=1`; portanto esses skips **não são validação de provedor real**.

### Node completo

Comando executado:

```powershell
$env:METATRADER_DASH_AI3_API_KEY='sk-test-only'; & node --test tests/ict_feed.test.mjs tests/ict_health_status.test.mjs tests/ict_lazy_pages.test.mjs tests/ict_ui_races.test.mjs tests/ict_vp_diagnostic.test.mjs tests/ict_vp_chart.test.mjs
```

Resumo literal observado após os 52 nomes de teste bem-sucedidos:

```text
ℹ tests 52
ℹ suites 0
ℹ pass 52
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 1399.9222
EXIT_CODE=0
```

### Build de produção

Comando executado:

```powershell
$env:METATRADER_DASH_AI3_API_KEY='sk-test-only'; & npm run build
```

Saída observada, sem os códigos ANSI de cor:

```text
> mt5-operational-console@1.0.0 build
> vite build

vite v8.2.1 building client environment for production...
transforming...✓ 449 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                          0.47 kB │ gzip:   0.30 kB
dist/assets/index-C6ye18IC.css          53.60 kB │ gzip:  11.08 kB
dist/assets/NewsCalendar-DPNFa0PL.js     4.16 kB │ gzip:   1.75 kB
dist/assets/Context-C1XKJkhY.js          4.61 kB │ gzip:   1.91 kB
dist/assets/SoundSettings-DZUzbrij.js    7.20 kB │ gzip:   2.81 kB
dist/assets/AiCommand-BoDecX3X.js       16.37 kB │ gzip:   5.25 kB
dist/assets/Analysis-C2GvDVFW.js        18.50 kB │ gzip:   5.62 kB
dist/assets/Strategies-Cb4LTDtt.js      22.82 kB │ gzip:   7.16 kB
dist/assets/IctAlerts-BcnMhBJY.js       66.64 kB │ gzip:  21.19 kB
dist/assets/format-Bcw6ogLC.js         183.15 kB │ gzip:  60.21 kB
dist/assets/index-Dq6C1Q2L.js          389.00 kB │ gzip: 123.42 kB
✓ built in 1.02s
EXIT_CODE=0
```

`package.json` e `package-lock.json` não foram alterados; nenhuma dependência foi adicionada.

### Smoke Chromium sintético

Comando executado:

```powershell
$env:METATRADER_DASH_AI3_API_KEY='sk-test-only'; & node scripts/verify_ict_browser.mjs
```

Resultado observado:

```json
{
  "ok": true,
  "browser": "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "fixtures_only": true,
  "assertions": [
    "lazy-navigation",
    "failed-chunk-reload-recovery",
    "vp-empty-start-offline-queue",
    "vp-active-real-progress",
    "vp-completed-exclusions-and-accessible-chart",
    "vp-cohort-switching",
    "vp-late-response-safety",
    "vp-retained-final-effective-partial",
    "vp-filter-failure-provenance",
    "vp-observation-filters-and-open-idea",
    "included-chart-profile-fixture",
    "vp-run-forwarding-and-opt-in-overlay",
    "vp-excluded-chart-reason-and-no-overlay",
    "vp-single-chart-desktop-mobile-captures",
    "feed-125-items-3-pages",
    "snapshot-query",
    "category-filter",
    "failure-retry",
    "desktop-1440px-no-overflow",
    "mobile-390px-no-overflow",
    "zero-runtime-exceptions"
  ],
  "vp_post": [
    {
      "days": 90,
      "sources": ["live", "replay"]
    }
  ]
}
```

A saída também registrou requests VP sintéticos com os seletores `live`/`replay`, `limit`/`m5`, filtros `included`/`excluded` e `inside`/`outside`/`insufficient_coverage`. As capturas foram gravadas nos artefatos ignorados `task-8-included-desktop.png` e `task-8-included-mobile.png` do workspace SDD. Nenhuma afirmação acima deriva de um dashboard ou banco real.

### Whitespace

Comando executado:

```powershell
$env:METATRADER_DASH_AI3_API_KEY='sk-test-only'; & git diff --check
```

Resultado: `EXIT_CODE=0`, nenhum erro de whitespace. O Git emitiu somente avisos informativos de conversão futura LF→CRLF para:

```text
scripts/verify_ict_browser.mjs
services/storage/sqlite_store.py
tests/test_sqlite_store.py
```

## 3. Arquivos alterados

### Task 9 — documentação e evidência

- Criado `docs/ICT_VALUE_PROFILE_DIAGNOSTIC.md`.
- Criado este relatório em `docs/forensics/2026-12-02-ict-value-profile-diagnostic-verification.md`.
- Modificado `README.md`: seção da Fase A, endpoints, configuração e links.
- Modificado `docs/OFFICIAL_SOURCE_OF_TRUTH.md`: arquitetura canônica, invariantes, endpoints e limites de aceite.
- Modificados os checkboxes/resultados da Task 9 em `docs/superpowers/plans/2026-12-02-ict-value-profile-diagnostic.md`.
- Criado o relatório de execução obrigatório `.superpowers/sdd/2026-12-02-ict-value-profile-diagnostic/task-9-report.md`.

A Task 9 não alterou código de produção, testes, dependências, `.env`/`.env.ai` ou banco de dados.

### Inventário da implementação Tasks 1–8 revisada nesta verificação

- Perfil/observações/métricas/runner/API: novos `services/ict/value_profile.py`, `vp_observations.py`, `vp_metrics.py`, `vp_runner.py` e `vp_api.py`.
- Worker/config/store: `services/ict/alert_worker.py`, `config.py`, `.env.example`, `services/storage/sqlite_store.py` e `api/main.py`.
- UI/gráfico: novos `src/ict/ValueProfileDiagnostic.jsx`, `vpDiagnostic.js` e `vpChart.js`; alterações em `src/pages/IctAlerts.jsx`, `src/ict/IctChart.jsx`, `src/ict/layers.js` e `src/styles.css`.
- Testes VP: novos seis arquivos Python `tests/test_ict_value_profile.py`, `test_ict_vp_observations.py`, `test_ict_vp_storage.py`, `test_ict_vp_metrics.py`, `test_ict_vp_runner.py`, `test_ict_vp_api.py` e dois arquivos Node `tests/ict_vp_diagnostic.test.mjs`, `tests/ict_vp_chart.test.mjs`.
- Regressões existentes: `tests/test_ict_alert_worker.py`, `tests/test_ict_api.py`, `tests/ict_ui_races.test.mjs` e `scripts/verify_ict_browser.mjs`.
- Baseline reconciliado antes desta Task 9, conforme ledger SDD: `tests/test_ict_performance_api.py` e `tests/test_sqlite_store.py`.

O trabalho permanece sem commit; nenhum comando de mutação Git foi executado.

## 4. Cobertura da revisão final

Foi feita uma passagem separada de self-review contra `docs/superpowers/specs/2026-12-02-ict-value-profile-diagnostic-design.md`, sem subagente/reviewer, conforme a restrição da execução:

- sessão NY anterior, DST, M15 contido, cobertura, 512 bins, conservação de tick volume e desempates determinísticos;
- observações causais, cutoff, IDs/configuração congelados, ausência de escrita na ideia e separação live/replay/limit/M5;
- schema 16 aditivo, checkpoint perfil+observação+progresso, retomada idempotente, retenção e uma execução ativa;
- orçamento cooperativo, resumo parcial sem IC, bootstrap final por cluster e regras exatas das três conclusões;
- API thin, chaves aditivas `source`/`kind` documentadas, heartbeat/`stalled`, observação/perfil e `value_profile` nullable;
- UI com progresso `processed/total`, polling/cancelamento, proveniência de dados preservados, acessibilidade e overflow 390/1440 px;
- overlay opt-in limitado à validade UTC, sem formas para perfil ausente/excluído e sem autoscale VP quando desligado;
- ausência de `ICT_VP_POOLS`, `pool_class="value"`, `zone_side_of_poc`, treino ou flags B/C no código.

Nenhuma nova violação do spec foi confirmada nessa passagem; portanto nenhum teste ou código adicional foi criado. A ausência de reviewer independente é uma limitação desta revisão, não uma alegação de revisão externa.

## 5. Exclusões conhecidas e limites remanescentes

- **Execução real:** não executada; checkpoint/resume real, contagens/outcomes e notificações operacionais não foram medidos antes/depois.
- **Provedores reais:** não executados; os três skips são opt-in e permanecem sem validação.
- **Utilidade estatística:** não validada. Testes matemáticos/contratuais não demonstram associação em dados reais, poder estatístico, estabilidade temporal ou utilidade econômica.
- **Configuração de ativos:** apenas exemplo sintético documentado; nenhum `price_step`/`expected_m15_bars` real foi aprovado.
- **Dados:** tick volume distribuído pelo range não é volume real nem liquidez de book; cobertura depende do cache M15 e da configuração revisada do calendário do ativo.
- **Exclusões do diagnóstico:** continuam explícitas e filtráveis como `missing_symbol_config`, `invalid_symbol_config`, `invalid_idea`, `no_profile_bars`, `insufficient_coverage`, `too_many_bins`, `invalid_volume`, `invalid_price` e `processing_error`; exclusões não são evidência de efeito nem devem ser removidas do denominador de cobertura.

## 6. Aceite operacional pendente — não executado

Esta etapa opcional foi deliberadamente ignorada por não haver nova aprovação operacional. Não se alterou o banco nem se reiniciaram serviços para produzir evidência.

Quando houver aprovação nova e valores reais revisados de `ICT_VP_SYMBOLS`, com o dashboard real já em execução:

1. registrar baselines de idea counts/outcomes e estado de notificações;
2. enfileirar um diagnóstico de 90 dias;
3. observar checkpoint/resume real;
4. verificar que idea counts/outcomes e notificações permaneceram inalterados;
5. capturar o `run_id` concluído e revisar cobertura, exclusões, amostra e conclusão.

**Estado atual:** `run_id` real = nenhum; aceite operacional = pendente; Fase B = não implementada/não autorizada; Fase C = não implementada/não autorizada. Uma futura Fase A só poderá subsidiar discussão B/C depois de concluir com configuração real revisada e passar por revisão humana; mesmo assim não haverá promoção automática.
