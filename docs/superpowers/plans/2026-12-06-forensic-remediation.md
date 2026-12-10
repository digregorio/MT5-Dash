# Forensic Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task, directly and sequentially. Steps use checkbox (`- [ ]`) syntax for tracking. Do not dispatch subagents: the user's provider failed with concurrent agent calls and the preserved preference is direct execution.

**Goal:** Corrigir os defeitos comprovados do laudo sem reintroduzir falsos positivos, alterar contratos silenciosamente ou transformar pesquisa inconclusiva em patch operacional.

**Architecture:** Plano coordenador com três subplanos independentes por entrega: segurança, backtest/estatísticas e ICT/observabilidade. Os contratos ainda abertos têm gates explícitos; não fazem parte da autorização para implementar as correções já delimitadas. Testes usam dados sintéticos, relógio controlado e armazenamento temporário.

**Tech Stack:** Python 3.14, pytest, pandas, numpy, SQLite; PowerShell no Windows. React/Vite apenas se um contrato aprovado exigir adaptar consumidores de resultados.

**Spec:** `docs/forensics/2026-12-06-laudo-motores-alertas-backtest.md` (laudo revisado, 44 entradas avaliadas), acompanhado de `docs/forensics/2026-12-06-laudo-motores-alertas-backtest-repro.py`.

**Status:** proposta de implementação para revisão. Nenhuma tarefa de código foi executada por este plano; decisões propostas abaixo ainda não são decisões aprovadas pelo usuário.

## Global Constraints

- “Não houve sessão de mercado, conta real, rede ou execução de ordens.” Preservar essa fronteira em testes; medições MT5 só no gate G2, com autorização separada e somente leitura.
- “O motor não é exposto pela API”: não criar endpoint nem ampliar o alcance do backtest nesta remediação.
- “Nenhuma correção desse item deve ser aplicada”: ICT-01 está retirado; não inverter o conjunto `keep_ids`.
- “UNIQUE global é regressivo”: preservar índice parcial `IDEA_*`, recorrência genérica após cooldown e outbox transacional.
- “BT-03 não afeta a trilha MTF”: preservar e testar a saída MTF, além de corrigir o ramo não-MTF.
- Não uniformizar `target_on_first_bar`, remover conversão cambial genericamente, habilitar `ICT_AI_GATE` ou trocar o host ICT por preferência subjetiva.
- Não modificar `edgefinder-clone/`, `shared-contracts/` de origem EdgeFinder, `recovered-worktrees/` nem `legacy/`.
- Preservar alterações do usuário. A árvore está suja; não usar `git add .`, reset, checkout restaurador ou copiar somente HEAD para executar este plano.
- Não instalar dependências, operar conta, enviar notificações reais, migrar banco de produção ou habilitar flags para validar testes.
- Na execução futura, criar ambiente isolado preservando também arquivos modificados/não rastreados necessários; um worktree de HEAD puro não reproduz o objeto periciado. Usar `using-git-worktrees` para decidir essa preparação, sem descartar o workspace atual.
- Commits sugeridos são limites de revisão, não autorização para incluir trabalho alheio. Só fazer stage dos hunks da tarefa após inspeção; se inseparáveis do trabalho prévio, entregar patch sem commit e pedir orientação.

## Review Focus

1. Leitura parcial, `None`, NaN ou infinito não vira zero nem limpa latch financeiro — testes S1/S2.
2. Falha SMC não impede SL/TP de posição existente nem reutiliza estado de outra execução — S5 e B1.
3. Histórico só de warmup, índice não sequencial e posição no fim do período não vazam para as métricas — B2/B4.
4. Ausência de perdas, todos breakeven e posições abertas não produzem PF falso, ranking incorreto ou JSON inválido — B5/B6.
5. R disponível somente no futuro, timeout sem payoff e checkpoint antigo não autorizam gate econômico — gate G3 e testes de contrato nele definidos.

## Escolha de abordagem

| Alternativa | Vantagem | Motivo da escolha/rejeição |
|---|---|---|
| Patch único dos 44 itens | Uma entrega | Rejeitado: os 44 incluem retirados, hipóteses e contratos incompatíveis com correção automática |
| Apenas Fase 0 | Menor risco inicial | Insuficiente como plano completo; deixa a honestidade estatística sem sequência rastreável |
| Entregas por subsistema, com gates | Revisão e rollback pequenos, mantendo pendências visíveis | **Recomendação deste plano**; aproveita as fases do §6 do laudo |

O laudo é a especificação de evidência, não uma autorização para todas as escolhas de produto. A aprovação deste plano pode liberar S1–S6, B1, B2b/B2c, B4a, a parte segura de B6 e O1/O2/O5. B2a/B3/B4b/B5 e a convenção de breakeven de B6 precisam de G1; O3 precisa de G4 e O4 de G5. B2b/B2c usam a fixture de S5 e não precisam aguardar o contrato de período.

## Estrutura dos arquivos de planejamento

| Documento | Responsabilidade |
|---|---|
| Este arquivo | Ordem, restrições, gates, matriz dos 44 IDs e aceite global |
| [01 — Segurança](2026-12-06-forensic-safety.md) | S1–S6: conta, ciclo, stop DST, scanner, saída não-MTF e construtor de erro |
| [02 — Backtest e estatísticas](2026-12-06-forensic-backtest-statistics.md) | B1–B6: isolamento, período, execução, equity, métricas e ranking DST |
| [03 — ICT e observabilidade](2026-12-06-forensic-ict-operations.md) | O1–O5: agendamento, contratos refutados, notícias, relatórios e transparência |

Ler este arquivo e o laudo antes de qualquer subplano. Os subplanos delimitam arquivos/testes/interfaces; não representam um pedido para executá-los agora.

## Ordem e dependências

```text
Preparação/baseline → S1 → S2 → S3 → S4 → S5 → S6 → revisão da Fase 0
                                                     ↓
                         B1 → [G1] → B2 → B3 → B4 → B5 → B6
                         O1 → O2 → [G4] → O3 → [G5] → O4 → O5
                         G2 / G3 / G6 / G7 / G8: investigação sequencial
```

- B4a pode anteceder B2/B3 se G1 não for aprovado: END precisa reconciliar o P&L mesmo com a política atual. B4b (equity flutuante/excursão) aguarda G1.
- B6 não depende de moeda MT5 nem de G1; é um resultado em R.
- O1/O2 não dependem do motor clássico e podem ser executados depois da revisão da Fase 0, sem agentes paralelos.
- S4 restaura o scanner somente quando `ENABLE_SIGNALS` já estiver habilitado. Não mudar o default `false`; avaliar G6 antes de ampliar rollout.

## Preparação e baseline na execução futura

- [ ] Registrar `git status --short`, HEAD, diff e inventário/hash dos arquivos relevantes não rastreados em artefato temporário aprovado; não chamar isso de custódia completa se faltar arquivo.
- [ ] Confirmar os arquivos de produção descritos nos subplanos. Linhas do laudo são âncoras, não posições imutáveis.
- [ ] Rodar a suíte focada abaixo antes do primeiro patch; registrar resultado real. Os **113 + 2 passes são evidência histórica do laudo**, não um resultado desta etapa de planejamento.
- [ ] Rodar o script forense antes dos patches e preservar a saída. Ele afirma comportamentos defeituosos deliberadamente: após a remediação, suas assertions podem falhar legitimamente. Não alterar o script/hash para fabricar um baseline verde; novos testes de regressão são o critério pós-correção.

```powershell
py -3.14 -m pytest -q tests/test_ict_alert_worker.py tests/test_ict_ideas.py tests/test_ict_calibration.py tests/test_protections.py tests/test_ict_hyperopt.py tests/test_dema_supertrend.py tests/test_dema_supertrend_tracker.py tests/test_ict_audit_delivery_regressions.py --basetemp "$env:LOCALAPPDATA\Temp\opencode\forensic-baseline"
```

## Gates de decisão e pesquisa

Cada gate produz um documento em `docs/superpowers/specs/2026-12-06-forensic-<tema>-decision.md`, com evidência, opções, decisão proposta e aceite humano. Entregar o documento é concluir a investigação, **não** liberar automaticamente o patch. Não criar tarefas de produção vagas para os itens abaixo.

### G1 — Contrato de simulação (BT-01/02/05/06/13, DST-03/04)

- [ ] Comparar comportamento atual e proposto em fixtures dos testes B2–B6.
- [ ] Propor: indicadores aquecidos no prefixo, nenhuma entrada anterior ao início, nenhuma posição herdada do warmup, intervalo inclusivo `[start_date,end_date]` e END na última barra desse intervalo.
- [ ] Propor: stop-first no helper OHLC; gap adverso de stop na abertura; reentrada na barra de saída continua permitida, mas a nova entrada não recebe high/low retrospectivo dessa mesma barra. Saídas customizadas ficam identificadas, sem prometer cobertura OHLC idêntica.
- [ ] Propor: PF `None` quando há ganho e nenhuma perda, zero quando não há ganho nem perda; breakeven separado e win rate sobre trades fechados. Sharpe sobre fechamentos diários observados, `ddof=1`, anualização declarada de 252, sem inventar fins de semana ausentes.
- [ ] Separar equity no fechamento de barra de limite conservador de excursão OHLC: não chamar nenhuma dessas séries de trajetória intrabar observada.
- [ ] Obter aprovação antes de B2/B3/B5. Custos DST seguem explicitamente brutos; introduzir custo calibrado depende de G2, não de escolher um valor arbitrário.

### G2 — Economia por ativo/broker (BT-04, DOC-05, custos DST-04)

- [ ] Revisar `docs/forensics/2026-11-17-tp-asset-specificity.md` e os consumidores de `services/backtest/profit.py` e do buffer TP.
- [ ] Especificar coletor **read-only e opt-in**, sem `order_send`, para moeda da conta, símbolo do broker, tick size, `trade_tick_value_profit/loss`, bid/ask e `order_calc_profit` BUY/SELL em movimentos positivos/negativos de um tick e volume mínimo. Não implementar nem executar acesso MT5 neste pedido.
- [ ] Pedir autorização separada para coletar forex e CFDs disponíveis, incluindo USDJPY, JP225, HK50 e GER40 quando existirem; indisponíveis ficam registrados como não medidos, nunca substituídos por ratios inventados.
- [ ] Comparar por ativo, broker, conta e instante: valores por tick versus lucro de referência; tolerância proposta de 1% mais um centavo da moeda da conta, a aprovar antes da coleta. Registrar ausência de cobertura histórica de câmbio.
- [ ] Só depois propor regra monetária versionada e revalidar/remover buffer TP. Bloquear P&L não verificável em vez de USD fixo ou fallback 1,08 silencioso.

### G3 — Economia do gate e shadow (CAL-01/02, DOC-02)

- [ ] Mapear `labelled → train → predict → IdeaTracker.eligible` separadamente de `shadow_report → paired_v2v3 → decisão advisory`; manter IA desligada e aprovação humana para promoção.
- [ ] Desenhar população de classificação (`alvo/stop`) e econômica (`alvo/stop/tempo`, R finito do mesmo braço), corte temporal de resolução, folds e agrupamento por ideia/coorte/modelo. Não preencher R ausente com RR teórico.
- [ ] Fixar antes de codificar como o score condicional binário ordena a população econômica com timeouts e como substituir ou renomear `predict.exp_r`; incluir impacto nos consumidores. Não usar apenas uma média nova no relatório enquanto `eligible` continua confiando no número antigo.
- [ ] Especificar testes `test_timeouts_with_observed_r_enter_economic_not_binary_population`, `test_unresolved_future_r_is_purged`, `test_limit_payoff_is_never_borrowed_by_m5`, `test_old_economic_checkpoint_cannot_rank`, `test_timeout_population_changes_gate_and_eligibility` e `test_shadow_timeout_pairs_keep_idea_cluster_unit`.
- [ ] Fixture mínima da população: alvo `+2R`, stop `-1R`, tempo `-0.5R` ⇒ classificação `n=2`, economia `n=3`, média `1/6R`; timeout sem R ⇒ contagem de ausência, sem ganho sintético. Teste ponta a ponta usa amostra determinística suficientemente grande para os mínimos vigentes, sem diminuir os thresholds de produção.
- [ ] Versionar evidência/checkpoint e pré-registro de promoção. Revisar `docs/IA.md` e testes temporais/shadow existentes antes de propor o subplano de implementação; sem aprovação, CAL-01/02 permanecem abertos.

### G4 — Janela de notícias (DOC-03)

- [ ] Propor BEFORE=30 min preservando o atual e AFTER=`ICT_NEWS_BLACKOUT_AFTER_MIN`, comparando **segundos exatos**, sem arredondamento inteiro que prolongue o blackout.
- [ ] Definir API opcional compatível entre `services/ict/engine.py` e `alert_worker.py`, usada também por chamadores diretos/replay, e política para múltiplos eventos sobrepostos. O3 adota a proposta apenas após aprovação.

### G5 — Taxonomia e transparência (REP-01, DOC-01/02, DST-05)

- [ ] Inventariar `ideas.FINAL_STATES`, `reports.RESOLVED_STATES`, `state`, `outcome`, braço e consumidores de contagens em API/UI. Propor campos aditivos `final_count`, `traded_count` e `terminal_without_trade_count`, sem mudar silenciosamente denominadores antigos.
- [ ] Definir como exibir `ICT_AI_GATE` configurado versus aplicação efetiva, sem ligá-lo. Deixar explícita a diferença entre gate estatístico e revisão LLM advisory.
- [ ] Para DST-05, definir timezone da barra e regra de sessões/killzones com exemplos DST; até aprovação, expor ausência de classificação, não inventar sessão a partir de timestamp naive.

### G6 — Restart, deals e scanner (ACC-02/03/04, SIG-01/02, INT-01 residual)

- [ ] Inventariar estado de alertas por conta/servidor, latches de limiar, baseline de preço e tickets de deals. Propor TTL/reset e recuperação; baseline no primeiro boot continua silenciosa.
- [ ] Reproduzir restart com janela >5 minutos, frescor >120 s e troca de conta; distinguir “detectado após reinício” de transição observada. Cursor e efeito/outbox devem ser atômicos ou explicitamente at-least-once, não prometer exactly-once de desktop.
- [ ] Após S4, reproduzir sinal antigo atrás de 51 registros e duas chamadas concorrentes; usar barreira/eventos determinísticos, não `sleep` como prova de corrida. Corrigir SIG-02 apenas se a reprodução existir; investigar cooldown genérico com a mesma disciplina, sem UNIQUE global.
- [ ] Produzir especificação de durabilidade antes de migração. Falha de escrita não pode avançar cursor em memória nem consumir notificação. SL individual segue log até nova decisão de produto.

### G7 — Retenção e histórico (INT-03/04)

- [ ] Inventariar todos os leitores de JSONL diário/legado e escritores de `alert_history`; medir volume sem expor conteúdo de conta.
- [ ] Definir prazo de retenção, consumidor legado, dry-run, backup/arquivo e recuperação de interrupção. Sem prazo aprovado, adicionar apenas observabilidade; **não expurgar** o legado automaticamente.
- [ ] Reproduzir perda de atualização com dois escritores reais somente se encontrados; ausência de escritor na API permanece registrada. Não migrar todo histórico para SQLite para corrigir hipótese não demonstrada.

### G8 — Hipóteses e tempo (ICT-02/03, ACC-05, PROT-01/02, DOC-04)

- [ ] ICT-02: dataset intrabar que distingue alvo antes/depois da entrada limit; rastrear efeito até decisões, sem uniformizar primeira barra.
- [ ] ICT-03: fixture com dois hosts sobrepostos e critério de qualidade mensurável; sem critério, preservar primeira inserção.
- [ ] ACC-05: comentários anonimizados de broker com falso positivo verificável antes de trocar matching de saque.
- [ ] PROT-01: fixtures aware/naive atravessando DST, offset dinâmico versus estático; propor fonte temporal única sem presumir erro universal de 1 h.
- [ ] PROT-02: escolher calendário ou barras negociadas com fixture sexta→segunda; não alterar cooldown até a escolha.
- [ ] DOC-04: proposta defensiva usa `_num` rejeitando bool/não finito; contagem aceita apenas inteiro não negativo (inclusive numpy inteiro e string numérica integral). Valores fracionários/inválidos seguem ausência de dado conforme contrato atual de `check_arm`, não zero; propor política fail-closed separadamente se necessária. Aprovar contrato antes de patch com impacto em armamento.

## Matriz de rastreabilidade — 44 entradas, não 44 correções

| ID | Destino | Aceite/limite |
|---|---|---|
| BT-01 | G1 → B2 | Sem trades nem equity anteriores ao período |
| BT-02 | G1 → B3 | Política explícita; não reconstrução intrabar |
| BT-03 | S5 | SL/TP independente de falha SMC; MTF preservado |
| BT-04 | G2 | Nenhuma remoção cambial genérica |
| BT-05 | G1 → B5 | PF e breakeven com contrato JSON seguro |
| BT-06 | B4 + G1 → B5 | Equity reconciliada e Sharpe diário declarado |
| BT-07 | B2 | Zero preservado e contadores semânticos |
| BT-08 | B1 | Runs isolados sem caches obsoletos |
| BT-09 | B2 | Volume finito respeita min/max/step |
| BT-10 | S5/S6, B1–B5 | Nova suíte do motor clássico |
| BT-11 | S6 | Erro de metadados retorna resultado válido |
| BT-12 | B4 | END integra equity/drawdown |
| BT-13 | G1 → B3; G2 | Gap-stop modelado; slippage/custos não inventados |
| DST-01 | S3 | Stop válido no backtest e ledger |
| DST-02 | B6 | Expectancy real por bucket |
| DST-03 | G1 → B6 | Breakeven separado, abertos fora do denominador |
| DST-04 | G1/G2, B6 | Aviso bruto preservado; sem custo arbitrário |
| DST-05 | G5 | Timezone/sessões antes de preencher campos |
| DST-06 | O5 | Primeiro seed continua só na última barra |
| ICT-01 | O2 | Retirado: apenas teste do comportamento correto |
| ICT-02 | G8 | Sem patch de primeira barra |
| ICT-03 | G8 | Sem troca de host sem critério |
| CAL-01 | G3 | Economia inclui timeouts observados com causalidade |
| CAL-02 | G3 | Shadow/pareamento com população econômica correta |
| ACC-01 | S1/S2 | Unknown preservado e ciclo isolado |
| ACC-02 | G6 | Durabilidade por conta sem replay indevido |
| ACC-03 | G6 | Escopo/watchlist e restart explícitos |
| ACC-04 | G6 | Frescor/cursor definidos, SL continua log |
| ACC-05 | G8 | Falso positivo demonstrável antes de patch |
| PROT-01 | G8 | Teste DST antes de uniformizar offset |
| PROT-02 | G8 | Aprovar significado de “barras” |
| REP-01 | G5 → O4 | Contagens finais separadas de trades |
| INT-01 | O2/G6 | Retirado; residual de atomicidade investigado |
| INT-02 | O1 | Borda modular não espera barra extra |
| INT-03 | G7 | Retenção aprovada antes de expurgo |
| INT-04 | G7 | Hipótese, não perda atual afirmada |
| SIG-01 | S4 → G6 | Testar janela >50 após scanner funcional |
| SIG-02 | S4 → G6 | Corrida só vira patch após reprodução |
| SIG-03 | S4 | Target da thread realmente executa |
| DOC-01 | G5 → O4 | Documentação alinhada a emissão real |
| DOC-02 | G3/G5 → O4 | Status honesto; nenhuma habilitação automática |
| DOC-03 | G4 → O3 | AFTER>30 e janelas independentes |
| DOC-04 | G8 | Contrato numérico defensivo explicitado |
| DOC-05 | G2 | Revalidar buffer após economia por ativo |

## Aceite e entrega

- [ ] Revisar o plano e aprovar seu escopo antes de iniciar código; gates sem decisão continuam bloqueados.
- [ ] Em cada tarefa: RED observado por comportamento, patch mínimo, GREEN e revisão de diff; testes de caracterização já corretos podem começar verdes.
- [ ] Depois de cada subplano: executar seus testes e a suíte-base; investigar qualquer falha nova. Não atribuir falha ao baseline sem comparação.
- [ ] Executar `git diff --check` e revisar também arquivos novos, que ainda não aparecem no diff normal. Registrar comandos, outputs, IDs encerrados e pendências em `docs/forensics/2026-12-06-remediation-verification.md` durante a execução, não agora.
- [ ] Entregar por fase, sem misturar alterações não relacionadas. Rollback de código não pode apagar registros/outbox; migrações de durabilidade precisam de plano próprio aprovado em G6/G7.
- [ ] Não declarar “laudo resolvido” enquanto gates estiverem abertos; declarar exatamente quais IDs e contratos foram verificados.

## Checklist da elaboração deste plano

- [x] Ler o laudo revisado e conferir interfaces atuais dos motores e testes relacionados.
- [x] Separar entregas por subsistema, gates e itens retirados.
- [x] Definir arquivos, testes, dependências e resultados esperados nos subplanos.
- [x] Mapear os 44 IDs uma única vez na matriz e revisar limites de evidência.
- [x] Validar referências internas, seções obrigatórias e formatação dos quatro documentos; os arquivos de implementação ausentes estão declarados como criações futuras.
- [ ] Aprovação humana do plano e dos contratos propostos.
- [ ] Execução das tarefas e verificação de produção remediada (fora deste pedido).
