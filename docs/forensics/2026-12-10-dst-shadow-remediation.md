# DST-shadow — evidência da remediação

**Data:** 2026-12-10
**Base do plano:** `6b6f1f70e618e4beba17555a7a08e230641c8635`
**Especificação:** `docs/superpowers/specs/2026-12-10-dst-shadow-remediation-design.md`
**Plano:** `docs/superpowers/plans/2026-12-10-dst-shadow-remediation.md`

## Escopo verificado

- O worker obtém o checkpoint antes de `process_bars`, preserva os eventos retornados e chama `capture_from_worker` antes do retry final.
- Abertura e fechamento chegam ao banco shadow separado. O fechamento continua `suppressed/dst_closed_alerts_disabled`, sem reintroduzir feed/toast; a abertura mantém seu alerta.
- Exceção injetada na fronteira de captura não altera ledger, alertas ou retry. Com a captura desabilitada ou manifesto inválido, o teste não observa I/O shadow.
- `open_sig` sem `time` produz inputs inactionable, não chama o provider para esse evento e não impede o processamento do símbolo válido seguinte.
- O teste da versão real do prompt Drex usa somente `METATRADER_DASH_AI4_API_KEY=sk-test` via `monkeypatch`; `drex_adapter.review_idea` permanece mockado. O gate de provider não foi removido e não foi adicionado skip.

Nenhuma ativação do shadow, enforcement de filtros, mudança de estratégia ou alteração de produção foi feita pela Task 4. `DST_SHADOW_FILTERS_ENABLED` continua com default `false` em `config.py`.

## RED/GREEN do Drex hermético

O ambiente da verificação tinha `METATRADER_DASH_AI4_API_KEY` ausente e não havia `.env.ai` na raiz desta worktree.

A primeira execução encontrou a linha de `monkeypatch.setenv` já presente como alteração não commitada e passou (`1 passed in 0.96s`). Para não registrar esse resultado como RED, somente essa linha-alvo foi temporariamente removida e depois restaurada, sem tocar no mock ou na produção.

RED controlado, sem a credencial fictícia:

```text
py -3.14 -m pytest tests/test_ict_ai_cohorts.py::test_reviewer_uses_actual_drex_version -q
E           KeyError: 'prompt_version'
1 failed in 1.26s
```

A falha ocorre no retorno `not_configured` do gate de provider, antes da chamada Drex mockada. Após restaurar somente a chave fictícia:

```text
py -3.14 -m pytest tests/test_ict_ai_cohorts.py::test_reviewer_uses_actual_drex_version -q
1 passed in 1.83s

py -3.14 -m pytest tests/test_ict_ai_cohorts.py -q
26 passed in 8.70s
```

O diff final do teste contém somente esta adição:

```python
monkeypatch.setenv("METATRADER_DASH_AI4_API_KEY", "sk-test")
```

## Gates das tasks

Os relatórios das Tasks 1–3 registram os gates focados de **9**, **40**, **45** e **24** testes adjacentes, respectivamente descritos em seus relatórios no diretório SDD deste plano. O gate final desta Task 4 executou o conjunto integrado exigido:

```text
py -3.14 -m pytest tests/test_dst_shadow_capture.py tests/test_dst_shadow_worker_capture.py tests/test_dst_intent_inputs.py tests/test_dema_supertrend_board.py tests/test_dst_shadow_filters.py tests/test_ict_ai_cohorts.py -q
........................................................................ [ 86%]
...........                                                              [100%]
83 passed in 15.83s
```

Confirmação fresca do mesmo gate, com a suíte ampliada em execução paralela: **83 passed in 48.48s**. Execução final após o término da suíte ampliada: **83 passed in 56.15s**.

## Suíte ampliada

Também foi executada a suíte completa do repositório:

```text
py -3.14 -m pytest -q
45 failed, 2764 passed, 5 skipped, 110 warnings, 3 errors in 1117.96s (0:18:37)
Exit code: 1
```

`test_reviewer_uses_actual_drex_version` deixou de falhar. As 45 falhas e 3 erros restantes são nominalmente os mesmos do baseline de consolidação, excluído o caso Drex corrigido; os traces de research apontam `unfingerprinted_dependency: services/dst_shadow_dashboard.py`. A lista nominal completa está no relatório da Task 4. Nenhuma dessas falhas foi omitida ou corrigida fora do escopo.

## Limites e pendências

- Toda a evidência é offline, com fixtures, SQLite temporário, fakes e mocks. Não houve sessão MT5, conta real, chamada ao provider Drex, rede, envio de alertas ou execução de ordens; portanto, este documento não comprova comportamento live nem desempenho financeiro.
- O mock de `review_idea` isola o teste da camada de transporte/API real. A verificação cobre o gate de configuração e a propagação de `drex-ict-battery-v1`, não o contrato com um serviço externo.
- O teste de captura fail-open cobre a exceção injetada e os estados disabled/manifesto inválido especificados. Permanece adiada a ampliação para um segundo símbolo após falha de captura, registrada como Minor na Task 2.
- A suíte completa não está verde: restam 45 falhas e 3 erros de research já documentados no baseline de consolidação. O aceite verde deste plano é o gate integrado de 83 testes, não uma alegação de suíte global verde.
- O resultado vale para o estado combinado desta worktree, que contém alterações de outros subprojetos. Não houve commits; arquivos novos e alterações precisam ser incluídos explicitamente em uma eventual integração.
