# Decisões do projeto

Índice ADR curto para MetaTrader Dash + ICT/SMC. O estado de implementação e aceite está em [`STATUS.md`](STATUS.md); relatórios datados são evidência, não decisões automaticamente vigentes.

**Estados:** `accepted` · `rejected` · `pending` · `superseded`.

## ADR-001 — Árvore oficial e posse do MT5

- **Estado:** `accepted`
- **Decisão:** `C:\Users\aland\Metatrader Dash\MT5-Dash` é a árvore oficial. `services.operational_worker` é o único dono do MT5; a API apenas lê snapshots e enfileira comandos.
- **Evidência:** `OFFICIAL_SOURCE_OF_TRUTH.md`, `api/main.py`, `services/operational_runtime.py`.
- **Substitui:** referências históricas a `D:\Downloads\MetaTrader Dash`, inclusive `history/IMPLEMENTATION_PLAN_REVISADO.md`.

## ADR-002 — Legado fora do runtime

- **Estado:** `accepted`
- **Decisão:** Streamlit, `TradeAutomation` e recuperações em `recovered-worktrees/` não pertencem ao runtime. `services/smart_money_automation/*` não alimenta a aba ICT sem decisão e normalização explícitas.
- **Consequência:** não iniciar, importar, testar ou usar esses caminhos para decisões financeiras.
- **Antipadrão:** autoexecução legada, múltiplos donos do MT5 e decisões destrutivas com dados inválidos.

## ADR-003 — Credencial única global de IA

- **Estado:** `superseded` por ADR-004
- **Data original:** 2026-10-24
- **Decisão histórica:** uma única credencial `.env.ai` para root + EdgeFinder, com limite compartilhado de 300 chamadas.
- **Por que não é vigente:** o código atual possui provedores e budgets distintos; o EdgeFinder ainda lê `VYCEAI_API_KEY`. O antigo texto não deve orientar configuração.

## ADR-004 — IA multi-provider e credenciais por escopo

- **Estado:** `accepted`
- **Decisão:** o root usa `.env.ai` e `services/ai/settings.py` para provedores/braços, incluindo NVIDIA NIM e Drex. O EdgeFinder mantém configuração própria (`VYCEAI_API_KEY`, `VYCEAI_BASE_URL`, `VYCEAI_MODEL`).
- **Evidência:** `IA.md`, `services/ai/settings.py`, `edgefinder-clone/config.py`.
- **Limite conhecido:** a central ICT usa somente `drex-max-finance` por default nesta integração. Limites em código e testes offline não são aceite de providers nem garantia de enforcement operacional; `DREX_BUDGET_UNLIMITED` está sem consumidor e pendente de reconciliação em `STATUS.md`.

## ADR-005 — ICT desktop-only por padrão

- **Estado:** `accepted`
- **Decisão:** notificações ICT permanecem desktop-only por padrão (`ICT_NOTIFY_NTFY=false`), separadas das notificações operacionais.
- **Consequência:** não generalizar essa escolha para todos os providers do dashboard.

## ADR-006 — Ntfy global

- **Estado:** `pending`
- **Pergunta:** desligar ntfy globalmente ou mantê-lo somente para notificações operacionais fora do ICT?
- **Proteção documental:** `.env.example` permanece com `NTFY_ENABLED=false` e tópico vazio; configuração local não decide esta ADR.

## ADR-007 — AI Agent Lens somente parcial

- **Estado:** `accepted`
- **Decisão:** aproveitar contrato versionado, contexto determinístico e materialização barata. Rejeitar score de cinco fatores, Pine/TradingView, receptor inseguro e firehose.
- **Evidência:** `history/AI_AGENT_LENS_ANALISE_INTEGRACAO.md`, `services/context/`, `services/ict/prompts/review_v3.py`.

## ADR-008 — Kronos não integrado neste momento

- **Estado:** `rejected` nas condições registradas em 2026-11-15
- **Decisão:** não integrar ao dashboard nem aos alertas sem nova evidência de ganho.
- **Motivos:** amostra insuficiente, limitações de `predict()`, validação com vazamento/duplicação e métrica sem baseline/custos.
- **Evidência:** `history/KRONOS_ANALISE_INTEGRACAO.md`. Os antigos spec/plano Kronos estão `superseded` por esta decisão.

## ADR-009 — TradingView não é segunda fonte

- **Estado:** `rejected` pelo operador
- **Decisão:** não adicionar TradingView como segunda fonte nem reutilizar seu receptor para o market context.
- **Evidência:** `superpowers/plans/2026-11-15-market-context-producer.md`.

## ADR-010 — DST somente em sombra até evidência

- **Estado:** `accepted`
- **Decisão:** não aplicar filtros DST em produção nem substituir o filtro completo antes da avaliação prospectiva.
- **Escopo:** os módulos de captura estão no HEAD desta integração; o hook no worker foi adicionado nesta worktree e ainda não foi commitado. `DST_SHADOW_FILTERS_ENABLED=false` permanece o default; evidência offline não é aceite live.
- **Gate:** holdout e tolerância documentados no plano; enforcement permanece desligado.

## ADR-011 — Value Profile é diagnóstico, não promoção

- **Estado:** `accepted`
- **Decisão:** Fase A somente observa ideias existentes; não altera sinais, scores, notificações, ordens ou modelos. Fases B/C exigem gates humanos e continuam não implementadas.
- **Evidência:** `ICT_VALUE_PROFILE_DIAGNOSTIC.md`, `services/ict/vp_runner.py`, `services/ict/vp_metrics.py`.
- **Consequência:** runs concluídos, inclusive `no_measured_effect`, não ativam automação nem comprovam aceite.

## ADR-012 — Buffer TP histórico e parcial por grupo

- **Estado:** `accepted` (reconciliação de 2026-12-14)
- **Decisão histórica:** manter buffer de 0,63636% como folga de execução e não implementar TP parcial por grupo por redundância/complexidade contratual.
- **Decisão vigente (2026-12-14):** `execution_margin_rate = 0.0` em `services/tp_calculator.py` é o comportamento vigente até que exista medição autorizada de slippage realizado em histórico de deals pós-`e26fdf1`; o buffer histórico de 0,63636% permanece registrado como `superseded` e não deve ser reintroduzido sem nova evidência e ADR explícita. A não adoção de TP parcial por grupo permanece registrada, sem autorizar reintrodução automática.
- **Evidência:** `docs/forensics/2026-11-17-tp-fix-review.md` (MÉDIA-1: buffer superestima o alvo após a correção da causa raiz), commit `e26fdf1`, `services/tp_calculator.py`, `tests/test_server_side_tp.py`, `tests/test_tp_calculator_cash_sensitivity.py`, `tests/test_tp_calculator_multi_asset.py` e `docs/STATUS.md`. Confirmação explícita do operador em 2026-12-14.
- **Lição:** não reintroduzir buffer nem somar swap novamente à sensibilidade sem evidência e ADR explícita.

## ADR-013 — Eventos ICT seguem o ciclo de ideias

- **Estado:** `accepted`
- **Decisão:** o fluxo vigente emite eventos `IDEA_*`; alertas antigos de zona/proximidade não são mais emitidos e sweeps/MSS são feed-only.
- **Evidência:** `services/ict/idea_tracker.py`, `services/ict/alert_worker.py`, `tests/test_ict_alert_worker.py`.
- **Pendência relacionada:** remover ou reintroduzir explicitamente opções sem consumidor, conforme `STATUS.md`.

## ADR-014 — GEZEN sem integração nas condições atuais

- **Estado:** `rejected` nas condições avaliadas em 2026-12-12.
- **Escopo/base:** GEZEN MTF Candle Intelligence V1.3.3; `fix/api-zombie-consolidated`, HEAD `f4ecb59`, com alterações documentais locais.
- **Decisão:** não integrar como filtro, bônus de score ICT, dependência TradingView ou estratégia autônoma agora. Leitura visual manual é plausível, sem feature autorizada.
- **Motivos:** 21/393 ideias elegíveis selecionadas; somente 14 desfechos `limit`, sem ganho demonstrado contra ICT ou cor H4, com intervalo de incerteza amplo. Classificação/terceira vela é o incremento específico; manutenção e redundância não se justificam com esta evidência. Insuficiência de evidência não prova prejuízo.
- **Evidência:** [AEI-001](ANALISES_ESTRATEGIAS_INDICADORES.md#aei-001), com método, reprodução, limitações e critério de reabertura. Mantida a ADR-009.
- **Implementação/aceite:** nenhuma alteração de runtime ou aceite operacional; sem commit de integração nesta tarefa.

## ADR-015 — Under-Zero Cross sem integração agora

- **Estado:** `rejected` para integração nas condições avaliadas em 2026-12-12; não é refutação da hipótese de trading.
- **Escopo/base:** texto Under-Zero Cross de @nanaT3__7717 fornecido pelo operador; árvore `fix/api-zombie-consolidated`, HEAD observado ao fim da exploração `be42ddf`, com alterações locais preexistentes.
- **Decisão/recomendação técnica:** não adicionar filtro/score ICT, alertas/aba ou estratégia autônoma de produção agora. Eventual pesquisa offline isolada exige autorização e regras congeladas; não foi implementada nem autorizada por esta análise.
- **Motivos:** ausência de evidência quantitativa e de comparação incremental; inclinação H1, stop de pullback, resistência D1/H4 e sequência intrabar ainda incompletos. Primitivas EMA/MACD existem, mas não o contrato completo H1/M15 com parcial+breakeven. Pouco custo de cálculo não elimina custo de validação/manutenção.
- **Evidência:** [AEI-002, adendo de 2026-12-12](ANALISES_ESTRATEGIAS_INDICADORES.md#aei-002), com regras, fontes, comparação estática, alternativas, matemática das saídas e condições de reabertura. Desempenho **não testado**; não aplicar os resultados GEZEN a esta estratégia.
- **Fronteiras/aceite:** mantidas ADR-002/009/010/011; ADR-012 refere-se a parcial por grupo, não rejeita automaticamente parcial por operação. Sem mudança operacional ou aceite humano de integração nesta tarefa.

## ADR-016 — Swing Breakout Gold H1 sem integração agora

- **Estado:** `rejected` para integração nas condições avaliadas em 2026-12-12; hipótese de trading não refutada.
- **Escopo/base:** Swing Breakout Gold 1H Strategy — WillyAlgoTrader v1.0.0; Pine fornecido e publicação pública, branch `fix/api-zombie-consolidated`, HEAD observado `40ce6e2`, com alterações locais preexistentes.
- **Decisão/recomendação técnica:** não adicionar filtro/score ICT, aba/alertas, port ou estratégia de produção agora. Preservar a hipótese para eventual pesquisa offline isolada, ainda dependente de autorização; não foi executada ou implementada.
- **Motivos:** entrada de continuação por swing difere do contrato ICT, mas há possível sobreposição com DEMA/Supertrend e nenhuma comparação incremental comum. Backtest declarado pelo autor não foi reproduzido e omite custos relevantes; pendentes/reversão netting/trailing por fechamento exigem simulador próprio. Teto nominal 5% não é bloqueio rígido por causa do lote mínimo e não cobre custos/gaps.
- **Evidência:** [AEI-003](ANALISES_ESTRATEGIAS_INDICADORES.md#aei-003), com regras, fontes, comparação, matemática reproduzível, limitações e critério de reabertura. Desempenho **não testado** pelo projeto; revisão estática não certifica Pine nem execução real.
- **Fronteiras/aceite:** mantidas ADR-001/002/009/010/011. Sem mudança operacional, commit de integração ou aceite humano por esta tarefa; regras mais definidas que AEI-002 não provam maior retorno.

## ADR-017 — Backtest monetário somente com metadado verificado e direcionais

- **Estado:** `accepted` para implementação offline; aceite operacional não avaliado.
- **Base:** `integration/consolidate-features` @ `6b6f1f70e618e4beba17555a7a08e230641c8635`, com alterações locais de hardening ainda não commitadas.
- **Decisão:** o engine exige policy por servidor/moeda/símbolo. Metadado aprovado é usado diretamente; tudo fora do escopo retorna `BacktestResult(status="failed", economics_basis="blocked", error_code=..., error=...)`, sem FX atual, tabela de fallback ou default USD.
- **Direcionais e resultado:** `tick_value_profit/loss` é obrigatório quando a policy o exige e chega a fechamento normal/END, MTM e adverse. Resultados expõem status, erro, economia, custos e snapshot. Runs monetários sem base são `legacy_unverified` e, junto de falhas/bloqueados, ficam fora da matriz/ranking; runs R permanecem elegíveis.
- **Evidência:** `services/economics_policy.py`, `services/backtest/{engine,models,metrics,reporting,facade}.py`, `services/backtest_matrix.py`, gate de 85 testes e `docs/ANALISES_ESTRATEGIAS_INDICADORES.md#aei-005`.
- **Limite:** nenhuma coleta nova, ampliação da policy ou aceite operacional. Snapshot não é câmbio histórico; fonte histórica não-USD indisponível na worktree.

## ADR-018 — DST-shadow captura no worker, sem alerta de fechamento

- **Estado:** `accepted` para experimento offline e desligado por default.
- **Base:** `integration/consolidate-features` @ `6b6f1f70e618e4beba17555a7a08e230641c8635`, com alterações locais de hardening ainda não commitadas.
- **Decisão:** o worker captura checkpoint antes do ledger e eventos antes do retry, em banco separado e fail-open. O fechamento é gravado no shadow, mas continua `suppressed/dst_closed_alerts_disabled`, sem feed/toast. `open_sig` sem `time` é inactionable, expira e não chama provider.
- **Evidência:** `services/ict/alert_worker.py`, `services/dst_shadow_capture.py`, `services/storage/dst_shadow_store.py`, gate de 83 testes e `docs/ANALISES_ESTRATEGIAS_INDICADORES.md#aei-006`.
- **Limite:** `DST_SHADOW_FILTERS_ENABLED=false` permanece default; holdout e utilidade dos filtros não foram avaliados e não autorizam enforcement nem aceite operacional.

## ADR-019 — Main preservada, integração única; feature só concluída no merge

- **Estado:** `accepted` (decisão do operador, 2026-12-12; transplantada para a integração em 2026-12-14).
- **Decisão:** a pasta oficial `C:\Users\aland\Metatrader Dash\MT5-Dash` é o código atualizado e fica em checkout na branch de integração; `main` é preservada sem commits diretos; existe uma única branch de integração de longa duração, `integration/consolidate-features`, onde todas as features são mergeadas; toda modificação futura nasce em branch própria derivada da integração e só é considerada concluída após o merge, com testes/build verdes e `docs/STATUS.md` atualizado. A regra operacional completa está em [`../AGENTS.md`](../AGENTS.md#estrutura-de-branches-e-definição-de-concluído-regra-permanente).
- **Escopo/base:** governança da árvore oficial e da integração; estado de transição descrito em `docs/STATUS.md` (checkout oficial a ser colocado na integração pela limpeza `docs/superpowers/plans/2026-12-12-consolidation-cleanup.md` e `docs/superpowers/plans/2026-12-14-consolidation-operational-unblock.md`).
- **Motivos:** features concluídas em branches paralelas nunca entravam no código oficial (ex.: backend modular de backtest, research offline, DST shadow), enquanto código sem uso real permanecia sem destino. Sem merge, não há fonte única de verdade nem como afirmar "está implementado".
- **Evidência:** inventário de branches/worktrees de 2026-12-12 e planos de limpeza acima; reconciliação documental de 2026-12-14.
- **Consequência:** o estado encontrado em 2026-12-12 está fora da regra até a limpeza terminar; nada muda operacionalmente por esta ADR (sem restart, sem MT5, sem ordem). Complementa a ADR-001 (árvore oficial e posse do MT5); não a substitui.

## Regra para novas decisões

Cada ADR deve informar estado, escopo/branch, evidência e, quando houver, commit de integração e ADR substituída. Decisão tomada e aceite operacional são campos distintos. Para tentativas regressivas, registrar a lição no ADR ou no relatório ligado antes de repetir a abordagem.
