# Reconciliação da documentação — 2026-12-10

## Escopo e base

- Branch: `feature/drex-integration-and-fixes`.
- HEAD de código: `7c518b8c21b853bfa3a2faa373256b434f77f925`.
- Desenho aprovado: `docs/superpowers/specs/2026-12-10-documentation-governance-design.md`.
- Plano: `docs/superpowers/plans/2026-12-10-documentation-governance.md`.
- Reorganização não destrutiva: nenhum documento excluído e nenhuma lógica de produção alterada.
- Não foram lidos segredos, iniciados serviços/MT5/providers nem realizadas mutações Git.

## Baseline antes das edições

| Comando | Resultado |
|---|---|
| `py -3.14 -m pytest -q` | **1406 passed, 3 skipped in 546.14s (0:09:06)** |
| `npm run build` | **Vite build concluído em 2.89s**; 451 módulos transformados |

A contagem atual é, portanto, 1406. Relatórios anteriores com 1403 ou outras contagens são fotografias de seus respectivos commits e não devem ser apresentados como validação atual.

## Movimentações realizadas

| Origem | Destino |
|---|---|
| `docs/AI_AGENT_LENS_ANALISE_INTEGRACAO.md` | `docs/history/AI_AGENT_LENS_ANALISE_INTEGRACAO.md` |
| `docs/AUDIT_AND_IMPLEMENTATION_PLAN.md` | `docs/history/AUDIT_AND_IMPLEMENTATION_PLAN.md` |
| `docs/EVOLUTION_PLAN_ICT_SMC.md` | `docs/history/EVOLUTION_PLAN_ICT_SMC.md` |
| `docs/FORENSIC_STATUS_2026-09-29.md` | `docs/history/FORENSIC_STATUS_2026-09-29.md` |
| `docs/IMPLEMENTATION_PLAN_REVISADO.md` | `docs/history/IMPLEMENTATION_PLAN_REVISADO.md` |
| `docs/IMPLEMENTATION_STATUS_2026-09-29.md` | `docs/history/IMPLEMENTATION_STATUS_2026-09-29.md` |
| `docs/KRONOS_ANALISE_INTEGRACAO.md` | `docs/history/KRONOS_ANALISE_INTEGRACAO.md` |
| `docs/PLANO_ALERTAS_ICT_IA.md` | `docs/history/PLANO_ALERTAS_ICT_IA.md` |
| `docs/PLANO_DREX_SYSTEMONE.md` | `docs/history/PLANO_DREX_SYSTEMONE.md` |
| `docs/ROUND2_COMPLETION.md` | `docs/history/ROUND2_COMPLETION.md` |
| `docs/ROUND3_FIXES.md` | `docs/history/ROUND3_FIXES.md` |
| `docs/RELATORIO_ALERTAS_SONOROS.md` | `docs/forensics/2026-10-22-alertas-sonoros.md` |
| `docs/relatorio-auditoria-codigo-antigo-2026-11-22.md` | `docs/forensics/2026-11-22-auditoria-codigo-antigo.md` |

Verificação executada: `13 moves verified`, com assert de destino presente e origem ausente para cada par.

## Consulta Value Profile read-only

O banco foi aberto por URI `file:data/ops.sqlite?mode=ro` com `sqlite3.connect(..., uri=True)`. Consulta agregada:

```sql
SELECT COUNT(*) AS runs, MIN(created_at), MAX(created_at)
FROM ict_vp_runs
WHERE status = 'completed';
```

Resultado em 2026-12-10:

- **9 runs concluídos** entre `2026-12-04T06:19:17` e `2026-12-09T10:33:44`.
- Run mais recente: `vp-e2d829f46a20416f92682b3fc08e501c`.
- Janela: 90 dias; fontes `live` e `replay`.
- Processamento: 631/631; incluídas 565; excluídas 66; falhas 0.
- `partial=false`; `conclusion=no_measured_effect`.

Esses dados são observação do ambiente local. **Não comprovam aceite operacional, revisão dos ativos, invariância de notificações, checkpoint/resume real ou utilidade estatística.** O default de código/template continua `ICT_VP_SYMBOLS={}` e Fases B/C continuam não implementadas.

## Divergências históricas preservadas e reconciliadas

- O plano VP registra 1406 testes e revisão independente; a verificação anterior registra 1403 e self-review. Como não há cadeia única de run ID/artefato/reviewer para unificar essas execuções, ambos os textos permanecem históricos. A baseline nova desta reconciliação é 1406/3 skipped e está documentada acima.
- “Sem commit” em relatórios antigos é fotografia da execução original; banners/addendums apontam integração posterior quando conhecida.
- Checkboxes permanecem como transcrição e não são usados como estado.

## Resultados finais

### Estrutura, links e template

O agregado `verify_all_docs.py` executou novamente os checks das Tasks 1–6:

- 13 movimentações confirmadas;
- documentos canônicos e quatro seções de status presentes;
- README/quick start/fonte oficial/runbooks verificados;
- `.env.example` fail-closed, sem a opção deprecada e com as 12 chaves documentadas anteriormente ausentes;
- banners/addendums presentes;
- **66 arquivos Markdown** verificados sem links locais quebrados nem referências operacionais aos caminhos antigos fora das exceções históricas explícitas.

`git diff --check` terminou sem erros de whitespace. O Git emitiu somente avisos informativos de normalização LF→CRLF em arquivos modificados.

### Testes e build posteriores à reorganização

| Comando | Resultado final |
|---|---|
| `py -3.14 -m pytest -q` | **1406 passed, 3 skipped in 184.30s (0:03:04)**; exit 0 |
| `node --test tests/ict_vp_chart.test.mjs tests/ict_vp_diagnostic.test.mjs tests/ict_vp_navigation.test.mjs` | **47 tests, 47 pass, 0 fail, 0 skipped** em 1057,41 ms; exit 0 |
| `npm run build` | **Vite build concluído em 872 ms**; 451 módulos transformados; exit 0 |

A baseline e a validação final tiveram a mesma contagem 1406/3 skipped; suas durações diferentes são registradas separadamente. Nenhum teste foi convertido em skip e nenhuma falha foi omitida.

### Limites que permanecem

- Não houve smoke com MT5, browser real, providers, desktop/ntfy ou chamadas NVIDIA/Drex.
- Não houve restart real, soak, checkpoint/resume operacional nem revisão humana dos ativos VP.
- Os nove runs VP continuam evidência local, não aceite operacional nem autorização para B/C.
- A lacuna de budget Drex e as opções ICT sem consumidor permanecem problemas de código/decisão em `STATUS.md`; esta tarefa não os corrigiu.
- Nenhum commit foi criado e a instalação global do graphify não foi alterada.
- `docs/forensics/2026-12-10-consolidation-residuals-review.md` apareceu durante a execução e descreve outra branch (`integration/consolidate-features`). Foi preservado sem edição e não faz parte desta reconciliação nem do índice criado aqui; sua análise foi separada após atualização da integração.

## Correções da revisão independente

A revisão final encontrou uma divergência crítica de automação e três importantes, todas confirmadas no código e corrigidas em uma única passagem:

- `AUTOMATION_STATES.md`, README, quick start, fonte oficial e STATUS agora documentam armamento no save, rearmamento pelo `AutomationWatch`, falha latched e conta flat por ciclo;
- IA/README/STATUS distinguem v2/v3 selecionável, limites diário/por braço no transporte e teto horário no reviewer, incluindo a ressalva do gate global para Drex;
- README/quick start/STATUS alertam que `stop_dashboard.bat` tem alcance global e pode atingir EdgeFinder/outro checkout; a mudança para PIDs/ownership ficou pendente.

A regressão documental `verify_review_fixes.py` falhou antes das correções e passou depois. Dois achados menores ficaram diferidos no ledger: cinco banners sem link adicional para DECISIONS e a classificação de `AUTOMATIONS_CURRENT_STRUCTURE.md` no índice.

### Validação após a revisão

| Comando | Resultado pós-revisão |
|---|---|
| `py -3.14 -m pytest -q` | **1406 passed, 3 skipped in 615.84s (0:10:15)**; exit 0 |
| `node --test tests/ict_vp_chart.test.mjs tests/ict_vp_diagnostic.test.mjs tests/ict_vp_navigation.test.mjs` | **47 tests, 47 pass, 0 fail, 0 skipped** em 5307,48 ms; exit 0 |
| `npm run build` | **Vite build concluído em 1.97s**; 451 módulos; exit 0 |
| `verify_all_docs.py` + `verify_review_fixes.py` | Todos os checks verdes; 66 arquivos Markdown sem links locais quebrados |

Verificação adicional no estado final de entrega: `py -3.14 -m pytest -q` → **1406 passed, 3 skipped in 429.90s (0:07:09)**, exit 0. As três durações das execuções completas foram preservadas; nenhuma foi substituída por uma estimativa.
