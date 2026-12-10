# Branch Consolidation — Design

> **Revisão 2026-12-10 (correção do usuário — substitui as seções de resolução abaixo):**
> Trabalho é **merge cuidadoso apenas, sem código novo**. Por hunk conflitante,
> mantém-se **verbatim um lado existente** (novo) e descarta-se o legado inteiro
> (código + testes dele). Proibido: helpers de ligação, ports/adaptações de teste,
> baselines/manifesto novos, fixes de bug — incompatibilidades são **reportadas**, não corrigidas.
> Vencedores aprovados: prophet puro; research merge (seed do lado research);
> sqlite schema 16/idempotente (HEAD); DST fluxo ledger (HEAD) com descarte dos testes
> de worker do dst-shadow; TP margin-zero (forensic verbatim); backtest **modular G3
> wholesale** (spec `2026-12-08-backtest-contract-v1.md` supersede o legado e diz
> "must not be ported"); dema `_summarize_trades` forense; `profit.py` direcional
> forense/econ; Strategies.jsx com os dois imports existentes. Resíduos conhecidos
> (reportar, não corrigir): fingerprints research x VP (39 testes), captura shadow
> não-ligada no worker, bug latente de stubs em `intent_inputs`.

Data: 2026-12-10
Status: aprovado pelo usuário (abordagem A; forensic primeiro; diff-of-difs no trabalho sujo; branch única pronta para PR, main intocada)

## Intenção e por quê

O repositório acumulou features em paralelo a partir de um tronco comum, vários
worktrees com trabalho não-commitado e nenhuma branch mergeada na `main`
(parada em `a5522bf`, 2026-10-27). O objetivo é consolidar todas as features
numa **única branch de integração à frente da main**, pronta para PR, sem perda
de dados e sem mover a `main` neste trabalho. Limpeza final (apagar branches/
worktrees mergeados) acontece só depois que o PR for mergeado, com ok separado.

## Fatos da árvore (verificados 2026-12-09/10)

```
main a5522bf (parada)
└─ tronco 113 commits ──► a8bc919 ──┬─ feature/dst-shadow-v1                (+17 desde a8bc919)
                                     └─ +2 ──► 15bb796 (115)
                                          ├─ feature/ict-ai-operational-remediation (+1: 699e104)
                                          ├─ origin/feature/drex-integration-and-fixes (+31: 2eebab8)
                                          │    └─ research/historical-offline-g1     (+21: 347520c)
                                          └─ feature/drex-integration-and-fixes LOCAL (+2: 7c518b8)
                                               ├─ feature/prophet-h4-validation   (+5)
                                               ├─ feature/forensic-remediation    (+40 desde drex local; tip c3861fc)
                                               └─ feat/backtest-modular-generico (+10)
```

- União de commits únicos vs `main` ≈ 242 (recount exato na Task 1; era 230
  antes dos +12 commits G2 do forensic).
- Local `feature/drex-integration-and-fixes` diverge do homônimo remoto
  (+2/−31): **todos os comandos deste plano usam hashes ou a base `7c518b8`
  explícita**, nunca o nome ambíguo.
- Sem upstream/push: `feature/forensic-remediation`, `feature/prophet-h4-validation`.
- Conflitos previstos (`git merge-tree`): backtest×forensic em
  `services/backtest/{engine,metrics,models,reporting}.py` (semântico);
  `tests/test_ict_performance_api.py` em todo merge que cruza `15bb796` para o
  lado research; `services/storage/sqlite_store.py` com ict-ai;
  `services/ict/alert_worker.py`+`services/tp_calculator.py` com dst-shadow.
  Prophet é limpo contra drex/backtest/forensic.

## Trabalho não-commitado (diff-of-difs, 2026-12-10)

- Worktree principal (drex local): 46 arquivos modificados + 39 untracked —
  versão **mais nova** do AI-command-center (mtimes 09/12) + automation/pre-trade.
- Worktree forensic: 46 modificados + 36 untracked. Dos 34 arquivos comuns,
  19 patches idênticos e 15 divergentes (versão forensic é mais antiga nos
  arquivos de IA); porém o forensic sujo contém trabalho **único** de economia
  G2: `services/economics_policy.py`, `shared-contracts/mt5_economics.v1.json`
  (+ exceção no `.gitignore`), guards de moeda em `backtest/{profit,engine,
  models,reporting}`, `tp_calculator`, `market_close_service`, `mt5_service` e
  seus testes. Conclusão: **nenhuma das duas sujidades é descartável**; resgatar
  as duas em branches `rescue/*`, com commit economics separado no forensic.
- Demais sujos: prophet (mt5_import + reports), backtest (data_validator +
  teste de calendário), detached fix-mt5-session-recovery,
  detached ict-ob-proximal-cap (só untracked; código só existe ali),
  research (`tests/conftest.py` possivelmente phantom EOL — verificar).
- `recovered-worktrees/codex-7b1e/` é clone aninhado com diff idêntico ao
  worktree principal (hash conferido duas vezes) — intocado até a limpeza final.
- Detached `f730d01` é commit gêmeo de `b24a128` (mesmo parent, patch-id
  idêntico `8ccc3bd…`) — descartável só na limpeza final, após confirmar tree igual.
- Refs `refs/t3/*` (37 checkpoints de orquestração): **intocadas** em todo o plano.

## Abordagens consideradas

- **A (escolhida):** branch de integração única a partir de `7c518b8`, merges
  sequenciais em ordem ancestral do mais isolado ao mais conflitivo, gates de
  teste por passo, tags de checkpoint por etapa, branches de origem intactas
  até o PR mergear. Preserva histórico (bisectável) e cada passo é revertível.
- **B (rejeitada):** cherry-pick só dos commits únicos — cadeias de 17–40
  commits interdependentes viram conflito-por-commit; perde proveniência.
- **C (rejeitada):** mergear cada feature direto na main — main instável no
  meio do processo, rollback vira revert em main, foge ao objetivo.

## Ordem de integração e racional

1. **prophet-h4-validation** (+ rescue prophet) — limpo, prova o processo.
2. **research/historical-offline-g1** — traz consigo os +31 do origin/drex;
   conflito esperado só em `test_ict_performance_api.py`.
3. **feature/ict-ai-operational-remediation** (+1) — conflito em
   `sqlite_store`; decisão de schema revisada, nunca automática.
4. **feature/dst-shadow-v1** — preservar os fixes de durabilidade do tronco
   (pós-`a8bc919`) em `alert_worker`/`tp_calculator`.
5. **feature/forensic-remediation** (+ rescue economics) — aprovado: **forensic
   primeiro**; seus contratos/testes entram no engine vigente.
6. **feat/backtest-modular-generico** (+ rescue data_validator) — por último
   entre as branches commitadas; onde o modular supersede o forensic, mantém-se
   o modular **e portam-se as asserções/contratos** do forensic que faltarem.
7. **Rescues restantes:** principal (AI/automation canônico), mt5-session,
   ob-proximal — conflitos resolvidos guiados pelas suítes próprias de cada um.

## Restrições globais (invioláveis)

- `main` não se move; nenhum merge/apagamento nas branches de origem.
- Proibido: `git reset --hard`, `git clean -fdx`, `git stash` entre worktrees,
  resolução "aceita tudo de um lado" nos 5 arquivos quentes sem ler o outro lado.
- Backup antes de qualquer merge: tags `backup/pre-consolidation-2026-12-10/*`
  em todos os tips, branches `rescue/*` commitadas e pushadas, bundle fora do repo.
- Não normalizar line-endings durante merges (CRLF Windows gera churn fantasma);
  revisar diffs com `--ignore-cr-at-eol` quando necessário.
- Scan de segredos nos diffs de `.env*` antes de qualquer push das rescues.
- Testes rodam no worktree de integração (cópia limpa, sem `data/` de produção).

## Verificação

- Por passo: suíte focada da área mergeada verde (ou falha pré-existente
  idêntica ao baseline — nunca falha nova).
- Final: `pytest` completo (sem marcador `live_provider`), testes JS
  `node --test` sobre `tests/*.test.mjs`, `vite build`.
- Baseline na base `7c518b8` levantado antes do primeiro merge para atribuir
  falhas corretamente.

## Rollback

A qualquer momento: `git reset --hard <checkpoint>` **somente na branch de
integração** (nunca nas origens, nunca em worktree alheio). Como backup não
toca origens, o pior caso é abandonar a branch de integração inteira.

## Fora de escopo

Mover a main, abrir mão de qualquer branch/worktree, apagar refs `refs/t3/*`,
remover `recovered-worktrees/`, e qualquer mudança funcional além da resolução
de conflitos estritamente necessária.
