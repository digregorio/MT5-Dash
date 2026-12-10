# Verificação da remediação forense — Fase 0

**Execução:** 2026-12-06/07
**Branch:** `feature/forensic-remediation`
**Base:** `7c518b8c21b853bfa3a2faa373256b434f77f925`
**Escopo concluído:** S1–S6 do plano `docs/superpowers/plans/2026-12-06-forensic-safety.md`.

Este documento registra somente a Fase 0. Não declara os 44 itens do laudo resolvidos. BT-01 e os demais contratos dependentes de G1–G8 continuam pendentes.

## Preservação e baseline

- Worktree isolada criada sem descartar a árvore original. Os 68 arquivos modificados/não rastreados relevantes foram comparados por SHA-256: **68 iguais, 0 divergências**.
- Inventário: `%LOCALAPPDATA%\Temp\opencode\forensic-remediation-bootstrap\preservation-inventory.json`.
- Baseline focada: **194 passed in 101.26s**.
- Reprodução forense antes dos patches: R1–R8 e R11–R14 terminaram em `OK`, sem sessão MT5, rede ou conta.
- O script histórico não foi reescrito para passar após as correções. SHA-256 preservado: `1C00552F576C38F5C135645C12017E1970E5ADF31F92B80DB52048DDF027FF19`.

## Entregas e evidências

| Tarefa | Commit | IDs | Testes da tarefa | Suíte Python completa |
|---|---|---|---|---|
| S1 | `4f3b332` | ACC-01 | 45 passed | 1513 passed, 3 skipped |
| S2 | `d053914` | ACC-01 | 38 passed | 1523 passed, 3 skipped |
| S3 | `3d104a4` | DST-01 | 53 passed | 1539 passed, 3 skipped |
| S4 | `4bf3197` | SIG-03 | 15 passed | 1544 passed, 3 skipped |
| S5 | `84f12b3` | BT-03, BT-10 | 6 passed | 1550 passed, 3 skipped |
| S6 | `f0e579d` | BT-11, BT-10 | 9 passed | 1553 passed, 3 skipped |

A suíte agregada da Fase 0, incluindo a suíte-base do coordenador e os testes novos, terminou em **245 passed in 134.26s**. Os testes completos usaram `py -3.14 -m pytest -q`; os logs estão em `%LOCALAPPDATA%\Temp\opencode\forensic-remediation-bootstrap\pytest-full-S*.log`.

## Comportamentos verificados

- **S1:** profit/equity desconhecidos, NaN ou infinitos não disparam nem rearmam alertas; equity inválida não gera limiar percentual; valores válidos continuam rearmando.
- **S2:** equity `None` chega como `None`; falhas financeiras e de cada etapa independente não cancelam as seguintes; timeout não gera cross nem flat; exceções são registradas com stack trace.
- **S3:** stops devem ser finitos, positivos e no lado de risco. Seeds forenses 25/29 não produzem mais stop inicial invertido nem `stop_loss` com R positivo; fechamento válido sobrevive à reentrada rejeitada; falha de escrita reverte cursor.
- **S4:** a thread executa `run_watchlist_tasks(self)` de fato. Flag desligada e watchlist vazia não criam scan; MT5 desconectado não executa etapas; a segunda leitura da watchlist é autoritativa. `ENABLE_SIGNALS` não teve seu default alterado.
- **S5:** falha SMC ou estado ausente no ramo não-MTF não impede SL/TP básico; não abre nova entrada sem análise; ramo MTF permanece em SL; serviço original é restaurado após exceção.
- **S6:** `symbol_info=None` e `trade_tick_value=0` retornam `BacktestResult` válido, com `error`, zero trades e período preservado. Histórico vazio legítimo mantém `error=None`; serialização estrita funciona; serviço original é restaurado.

## Decisões de implementação

- S5: `BacktestEngine.run` delega a `_run_with_service` em `try/finally`, evitando reindentar o motor inteiro e garantindo restauração em retornos antecipados e exceções.
- S3: a fixture de fechamento preserva as intenções das aberturas válidas anteriores; o teste rejeita somente a nova intenção inválida.
- Os hunks preexistentes de lucro diário em `notification_service.py` não foram incluídos nos commits S2/S4.

## Limites e pendências

- Nenhuma mudança de conversão cambial, desempate OHLC, período/warmup, PF/Sharpe, calibração, UNIQUE global, `target_on_first_bar` ou `ICT_AI_GATE` foi feita.
- BT-04 continua dependente de medição por ativo/broker; BT-01 depende do contrato G1; CAL-01/02 dependem de G3; hipóteses e durabilidade seguem seus gates.
- A busca no diff committed por `currency_conversion`, `UNIQUE(`, `target_on_first_bar` e `ICT_AI_GATE` não encontrou alterações nesses mecanismos.
- Não houve sessão de mercado, conta real, rede, envio de notificações ou execução de ordens. Os testes usam fixtures e dependências substituídas.

## Entregas posteriores liberadas

| Tarefa | Commit | IDs/escopo | Evidência final da tarefa |
|---|---|---|---|
| B1 | `8479fc8` | BT-08/BT-10: contexto e estado isolados por run | 16 focados; 1560 passed, 3 skipped |
| B2b | `921de84` | BT-07: threshold zero e contadores nas cinco interfaces | 34 passed, 3 skipped; full 1578/6 |
| B2c | `6e27dcc` | BT-09: min/max/step e volume inválido | 49 passed, 3 skipped; full 1600/6 |
| B4a | `596a6e2` | BT-06/BT-12: END reconcilia equity/drawdown | 59 focados; full 1603/6 |
| B6 seguro | `f27469b` | DST-02: expectancy e ranking por fechados | 83 focados; full 1607/6 |
| O1 | `9f37012` | INT-02: borda modular sem período extra | 39 focados; full 1624/6 |
| O2 | `7266870` | ICT-01/INT-01 retirados: contratos preservados | 86 + 2 nominais; full 1629/6 |
| O5 | `561d0c4` | DST-06: seed observável sem replay fictício | 54 focados; full 1635/6 |
| Revisão final | `e88122b` | saída SMC customizada e erro no relatório | 11 safety; full 1637/6 |

A entrega clássica/DST terminou em **300 passed, 3 skipped**; a entrega ICT/DST em **270 passed**. A suíte completa final, após as duas correções de revisão, terminou em **1637 passed, 6 skipped in 454.50s**.

## Revisão final da branch

- Revisão própria em duas passagens, sem subagente por preferência explícita do usuário. O pacote cobriu os commits `7c518b8..561d0c4`; depois disso, o passe de correção foi verificado novamente pela suíte completa.
- **Importante corrigido:** a conversão SMC instanciava `TradingSignal` sem o campo obrigatório `reasoning`, fazendo a saída customizada cair sempre no fallback. `test_valid_smc_state_uses_custom_exit` falhou com SL e passou a executar a saída customizada TP.
- **Importante corrigido:** `BacktestService.generate_report` descartava `error`. `test_structured_error_survives_facade_report` falhou com `KeyError` e agora preserva a mensagem sem remover campos do relatório.
- Nenhum achado Critical restante; nenhum Minor foi introduzido deliberadamente nesta entrega.
- Houve timeouts em execuções completas anteriores de B2c/B4a. Uma execução interrompida de B2c exibiu um `F` não identificado, sem cache do pytest para selecioná-lo; `-x` não o reproduziu e as suítes completas subsequentes terminaram verdes. O log final válido é `pytest-full-final-review.log`.

## Escopo intencionalmente não executado

- **G1:** B2a (período/warmup), B3 (desempate/gaps), B4b (equity flutuante), B5 (PF/Sharpe) e a convenção global de breakeven DST.
- **G2:** economia por ativo/broker e custos; nenhuma medição MT5 foi realizada.
- **G3/G4/G5:** calibração/shadow, janela de notícias e taxonomia/status ICT.
- **G6/G7/G8:** durabilidade, retenção e hipóteses sem evidência suficiente.
- ICT-01 e INT-01 continuam retirados, não “corrigidos”; O2 apenas blinda o comportamento demonstrado como correto.

## Limite de rollback e reprodutibilidade

- A suíte validou o estado combinado da worktree, incluindo as alterações e dependências preexistentes não commitadas. Não foi executada uma matriz independente “cada commit × dependências sujas”.
- Reverter um commit S/B/O nesta worktree não restaura `7c518b8` nem o estado independente daquela revisão. Rollback deve ser tratado como reversão de patch sobre a mesma árvore preservada, não como retorno a um baseline limpo.
- Os 68 arquivos preexistentes foram preservados por hash, mas essa custódia não substitui testes isolados por revisão. Dependências não rastreadas, incluindo `services/context/shared_contract.py`, `services/ict/ai_cohorts.py` e `services/ict/ai_command.py`, continuam fora dos commits de remediação.
- A verificação final de 1637 testes comprova o HEAD integrado testado, não a reprodutibilidade independente de cada commit intermediário.

## Passada posterior à revisão

- `test_numeric_string_threshold_reaches_real_delivery` reproduziu `TypeError` nos quatro tipos de alerta financeiro antes da correção. `_trigger_financial_alert` agora aplica `_as_float` ao limiar persistido; os quatro tipos chegam à entrega real com mensagem e histórico. A leitura desconhecida continua protegida por S1.
- `test_enable_signals_defaults_false_in_fresh_process` executa a configuração real sem `ENABLE_SIGNALS` no ambiente e confirma `False`. Os testes anteriores de S4 continuam cobrindo os ramos true/false e o target real do scanner.
- `test_non_mtf_without_analysis_does_not_generate_or_accept` caracteriza SMC, protocolo, legacy e automation: sem análise SMC, o produtor não é chamado e generated/accepted permanecem zero. Nenhuma lógica de B2b foi alterada; MTF mantém seu caminho independente.
- O comportamento de O1 não foi alterado. A comparação antiga/nova confirmou `310 → 30` e `910 → 30` nas bordas exatas usadas pelos testes.
- Os espaços finais apontados por `git diff --check` foram removidos do laudo e deste documento; o diff da worktree terminou com exit 0 antes dos commits desta passada.
- Suíte completa da passada: **1646 passed, 6 skipped in 617.30s**, registrada em `pytest-full-review-followup.log`.

## G1 — contrato de simulação concluído

**Contrato aprovado:** `docs/superpowers/specs/2026-12-08-forensic-simulation-decision.md`, opção A.
**Plano executado:** `docs/superpowers/plans/2026-12-08-forensic-g1-simulation.md`.

| Tarefa | Commit | Resultado |
|---|---|---|
| B2a / BT-01 | `e207b2c` | Warmup apenas no prefixo, período inclusivo, sem posição herdada, fim/contexto cortados e datas inválidas explícitas |
| B3 / BT-02/BT-13 | `1ea24f0` | Stop-first, gap adverso no open, TP no nível, preenchimento customizado correspondente e reentrada sem stop retrospectivo |
| B4b / BT-06 | `82fa6a5` | Equity no close com flutuante e spread único, DD observado, END preservado e OHLC desconhecido como `None` |
| B5 / BT-05/BT-06 | `dd227fd` | PF opcional, breakeven separado, Sharpe diário observado `ddof=1`/252, relatório `N/D` e JSON estrito |
| DST-03 | `65cba7a` | `closed=wins+losses+breakevens`, open fora do denominador, win rate/expectancy coerentes e ranking preservado |

- Baseline G1: 154 passed, 3 skipped. Entrega G1 com suíte-base do coordenador: **350 passed, 3 skipped in 139.32s**.
- Suíte completa após as cinco tarefas: **1684 passed, 6 skipped in 830.63s**, registrada em `g1-task5-full.log`.
- Verificação final da implementação e da documentação G1: **1684 passed, 6 skipped in 272.70s**, registrada em `g1-final-head-full.log`.
- Revisão própria do diff G1 `c5f57a7..65cba7a`, sem subagente: nenhum achado Critical/Important restante. Não houve mudança de moeda, custo, slippage ou trajetória intrabar inventada.
- G2 permanece como próximo passo: medições read-only por ativo/broker/moeda exigem autorização e plano próprios. Os demais IDs fora de G1 continuam abertos; este relatório não declara os 44 itens resolvidos.

## G2 — Trilha A concluída; Trilha B coletada; Trilha C pendente de revisão

**Contrato:** `docs/superpowers/specs/2026-12-09-forensic-g2-offline-decision.md`.
**Plano:** `docs/superpowers/plans/2026-12-09-forensic-g2-offline.md`.
**Base adicional:** `docs/superpowers/specs/2026-12-08-forensic-g2-economy-decision.md`.

| Entrega | Commit | Evidência offline |
|---|---|---|
| Núcleo puro do coletor | `3b7375d` | Tolerância por `currency_digits`, sondas ±1/±10/grande, clamp, campos novos, login hasheado e razões distintas |
| CLI opt-in | `70fcefc` | Dry-run direto sem MT5/sessão/arquivo, allowlist, conta divergente e algo trading bloqueados, schema e hashes |
| BT-04 fail-closed | `0bc7903` | Sem tabela FX/FX atual/fallback; moeda divergente/ausente e tick_size zero retornam erro; mesma moeda preserva P&L |
| D9 swap | `e63611c` | Cross ou moeda ausente produz `amount=None, exact=False`; mesma moeda preserva cálculo |
| DOC-05 margem | `e26fdf1` | `execution_margin_rate=0.0`, `protected_target_profit=target`, projeções e instalação compatíveis |
| Schema da CLI | `c52fb2c` | Schema inválido retorna código 4 sem publicar arquivo |
| P1 informativa | `a0bd942` | Zero por arredondamento em ±1 tick não veta as sondas de 10 ticks/grande |

- Testes focados: coletor **16 passed**, backtest **107 passed/3 skipped**, market close **17 passed**, TP **35 passed**. O dry-run direto retornou 0 e apenas imprimiu a matriz.
- Suíte completa final: **1710 passed, 6 skipped in 437.62s**, registrada pelo `task-done` de G2 no ledger `2026-12-09-forensic-g2-offline`.
- Nenhuma chamada MT5 real foi feita nesta Trilha A; adapters foram usados apenas em testes. Nenhum `order_send`, `order_check`, `symbol_select`, `history_*`, `copy_rates_*` ou `shutdown` foi autorizado.
- USD é a moeda da conta nos brokers usados; isso não prova a semântica do tick_value por ativo/broker. Nenhuma regra de desbloqueio foi criada e nenhum ID econômico foi declarado totalmente verificado.

### Handoff da coleta real — pendente

Antes de qualquer execução são necessários login e servidor concretos, terminal aberto/logado, confirmação humana de **algo trading desligado** e todos os ativos da matriz já presentes no Market Watch. `account_info().trade_expert` é apenas a permissão para Expert Advisors, não a posição do botão; a allowlist é a proteção efetiva. O coletor não adiciona símbolos; ausência/invisibilidade fica `not_measured` com razão.

Comando após essa preparação, para uma única execução read-only:

```powershell
py -3.14 scripts/collect_mt5_economics.py --collect --account <login> --out docs/forensics/
```

Revisar o JSON, `script_sha256`, `terminal.build` e `account.currency_digits` antes de qualquer Trilha C. Duas coletas em horários distintos e revisão humana são necessárias para desbloquear símbolos. `history_deals_get`, slippage/comissão realizados e calibração futura de `execution_margin_rate` exigem autorização separada.

## G2 — Evidência real coletada e estabilidade

- O dashboard foi recuperado pelo restart operacional: o PID antigo 29964, de 2026-12-07, foi substituído. `/health` passou a `MONITORING`, `stale_data=false`, worker vivo e snapshots atualizando.
- A documentação oficial confirma que `ACCOUNT_TRADE_EXPERT` é permissão para Expert Advisor, não a posição do botão Algo Trading. O gate foi corrigido em `aceff8c`; a allowlist, sem ordens/histórico/seleção, é a proteção efetiva.
- Outro defeito do coletor foi corrigido em `6872274`: `symbol_info_tick` não é mais chamado quando `visible=False`. A segunda execução deixou de produzir erros de atributo e passou a registrar `symbol_not_in_market_watch` com metadados preservados.
- Execução útil 1, em `2026-12-09T12:25:44Z`, preservada como `2026-12-09-mt5-economics-pepperstonebs-mt5-live01-run2.json`: 11 verificados e 13 não medidos, sem falhas.
- Execução útil 2, em `2026-12-09T12:32:49Z`, preservada como `2026-12-09-mt5-economics-pepperstonebs-mt5-live01.json`: os mesmos 11 verificados e 13 não medidos, sem falhas. Todas as classificações coincidiram com a execução anterior.
- A execução inicial, com cinco erros por tick indevido em símbolos invisíveis, foi substituída e não é usada para estabilidade. As duas execuções úteis preservadas são as comparadas acima.
- `terminal.build=6380`, `account.currency_digits=2`, `currency=USD`, `server=PepperstoneBS-MT5-Live01`; `script_sha256=e75678faa39ee71db305bffe04938d8adecaf8e012749b414c5aa87a9725f14b` confere com a CLI atual.
- Não houve `order_send`, `order_check`, `symbol_select`, `history_*`, `copy_rates_*` ou `shutdown` durante a coleta.
- Verificados: USDJPY, EURUSD, GBPUSD, AUDUSD, XAUUSD, JPN225, HK50, GER40, UK100, US30 e US500. USDJPY apresentou `asymmetric=true` e exige análise direcional antes de qualquer regra.
- Não medidos: EURJPY/EURCHF e outros fora do Market Watch; JP225/US100/EU50/USOIL/WTI/SILVER ausentes; BTCUSD/ETHUSD com `native_zero` nas sondas pequenas. Nenhum ratio foi inventado para esses casos.
- Suíte completa após as correções: **1711 passed, 6 skipped in 1014.25s**, em `g2-real-collection-full.log`.

Neste ponto, a Trilha C ainda aguardava revisão humana. Nenhuma regra de desbloqueio havia sido implementada, e slippage/comissão/histórico de deals permaneciam fora desta autorização.

## G2 — Matriz confirmada, histórico realizado e decisão para prosseguir

- O usuário confirmou a inclusão de EURJPY, EURCHF, AUS200, FRA40 e SWI20 no Market Watch, confirmou os equivalentes JPN225/NAS100/XAGUSD e decidiu excluir EU50, USOIL e WTI por não existirem equivalentes na plataforma. A matriz explícita passou a ter 20 símbolos, sem JP225/US100/SILVER duplicados.
- Execução 4, em `2026-12-09T20:29:19Z`, preservada como `2026-12-09-mt5-economics-pepperstonebs-mt5-live01-run4.json`: **18 verificados e 2 não medidos**, sem falhas.
- Execução 5, em `2026-12-09T20:34:21Z`, preservada como `2026-12-09-mt5-economics-pepperstonebs-mt5-live01.json`: os mesmos **18 verificados e 2 não medidos**, sem falhas; todas as classificações e razões coincidiram com a execução 4.
- Verificados nas duas execuções: USDJPY, EURJPY, EURCHF, EURUSD, GBPUSD, AUDUSD, XAUUSD, JPN225, HK50, GER40, UK100, AUS200, US30, NAS100, US500, FRA40, SWI20 e XAGUSD. SWI20 teve apenas P1 informativa com `native_zero`; 10 ticks e movimento grande foram verificados. USDJPY continua `asymmetric=true` e exige regra direcional na Trilha C.
- BTCUSD/ETHUSD permanecem `not_measured/native_zero` nos JSONs brutos porque 1 e 10 ticks no volume mínimo valem menos de um centavo; a sonda grande foi verificada nos dois. Nenhum valor foi substituído ou reclassificado no arquivo.
- Validação complementar autorizada do `data/ops.sqlite` já persistido, aberto em modo read-only, usando somente operações completas (`deal_count=2`, `partial_exits=0`), `gross_profit`, direção, entrada, saída e volume. Não houve nova chamada `history_deals_get`, escrita ou restart.
- BTCUSD: **269/269** operações de 0,01 lote da conta atual, mesmo servidor e USD, dentro de `0,01 + 1% do esperado`; 72 BUY e 197 SELL; erro absoluto máximo **0,005 USD**. Movimentos entre 10,55 e 1417,29 no preço confirmaram a sensibilidade em escala real.
- ETHUSD: **10/10** operações de 0,01 lote do mesmo servidor e USD dentro da tolerância, com erro máximo **0,0048 USD**. Evidência secundária: outro login e somente SELL; não há 10 registros da conta atual nem cobertura BUY histórica. A sonda grande BUY/SELL já estava verificada.
- A alavancagem 1:1000 reduz margem, não multiplica o P&L. A conciliação é a quantidade de ticks percorrida: por exemplo, BTCUSD BUY 0,01 com movimento desfavorável de 259,04 produziu esperado -2,5904 e bruto real -2,59; ETHUSD SELL 0,01 com movimento favorável de 10,27 produziu esperado 0,1027 e bruto real 0,10.
- Decisão explícita do usuário: **prosseguir com a solução existente, sem bloquear o projeto nem criar outra rodada de ajustes por milésimos de centavo**. O histórico realizado é evidência complementar para a Trilha C; as limitações de escopo do ETHUSD continuam declaradas.

A coleta da matriz e a revisão humana estão concluídas. A Trilha C pode ser planejada com as 18 verificações estáveis e a evidência histórica complementar, mantendo versionamento por servidor/ativo e tratamento direcional de USDJPY. Nenhuma regra monetária de produção, `economics_version` ou `economics_basis` foi implementada nesta etapa; slippage e comissão realizada continuam fora do escopo.

## G2 — Trilha C implementada e verificada em 2026-12-10

- `services/economics_policy.py` e `shared-contracts/mt5_economics.v1.json` implementam a resolução exata por servidor, moeda e nome bruto do símbolo. O contrato contém os 20 ativos revisados, sem login, preços ou tick values congelados; divergência/ausência produz `blocked`. `.gitignore` tem exceção específica para esse contrato, sem liberar dados operacionais ou os JSONs forenses brutos.
- Backtest clássico: `BacktestEngine(..., economics_policy=None)` exige `verified_metadata` também para mesma moeda, não consulta FX e retorna erro estruturado para ativo desconhecido. `trade_tick_value_profit/loss` são usados pelo sinal do P&L; USDJPY direcional exige ambos válidos.
- `BacktestResult` e `generate_report` declaram `economics_version`, `economics_basis`, `costs` e `spread_points`; sem spread informado, o resultado fica explicitamente `costs='gross'`.
- TP vivo: `MT5Service` anexa a policy às posições e à instalação. A prioridade permanece projeção nativa → sensibilidade observada → metadado verificado. Nativa/observada declara `account_currency_projection`; fallback exige `verified_metadata`. Metadado bloqueado não pode mais inferir entrada e virar um desvio de validação. O agregado declara `economics_bases` por símbolo e `mixed` apenas no sumário quando necessário.
- Swap em pontos: mesma moeda preservado; cross só usa metadado com versão/base verificadas. `NotificationService` e `OperationalRuntime` propagam esses campos no payload existente. Ausência ou versão/base divergente mantém `amount=None, exact=False`.
- Não houve nova sessão/coleta MT5, ordem, `history_deals_get`, alteração de `data/`, mudança no coletor ou reclassificação dos JSONs brutos. DEMA Supertrend, UI clássica e G3–G8 não foram alterados.
- Verificação focada: policy 10 passed; backtest 116 passed/3 skipped; TP 41 passed; market close/swap 19 passed.
- Suíte completa final: **1738 passed, 6 skipped in 748.66s (12m28s)**, registrada em `g2-track-c-full.log`. `git diff --check` dos arquivos da Trilha C retornou 0.

A limitação da evidência secundária de ETHUSD permanece registrada no contrato (`same_server_secondary_sell_only`); isso não foi ocultado pelo desbloqueio. USDJPY só admite o caminho direcional. Slippage, comissão realizada, calibração de `execution_margin_rate`, UI clássica e G3–G8 continuam como trabalhos separados.
