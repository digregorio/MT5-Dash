# Status vigente do projeto

**Branch verificada:** `integration/consolidate-features`
**HEAD commitado observado:** `6b6f1f70e618e4beba17555a7a08e230641c8635` (`feat(dst): disable feed and external alerts for closed Supertrend trades (user-requested)`)
**Última reconciliação documental:** 2026-12-12
**Validação final desta integração:** **pendente**. O hardening continua na working tree, sem commit. A baseline no HEAD registrou `46 failed, 2723 passed, 2 skipped, 3 deselected, 110 warnings, 3 errors`; a execução ampliada posterior registrou `45 failed, 2777 passed, 5 skipped, 110 warnings, 3 errors`, mas não usou o marker da baseline e antecede o estado final. O gate `py -3.14 -m pytest -q -m "not live_provider"`, os testes `node --test tests/*.test.mjs` e o build `npm run build` ainda não foram executados no estado final; nenhum resultado verde foi presumido.

> Este documento descreve código e evidências, não autorização operacional. Testes verdes, runs concluídos e implementação no HEAD são estados diferentes de aceite humano em produção. As modificações de hardening ainda não commitadas não são atribuídas retroativamente a outro HEAD.

## 1. Vigente no HEAD

| Item | Estado e evidência | Limites/antipadrão relacionado |
|---|---|---|
| Árvore e fronteira operacional | `accepted`. A árvore oficial é `C:\Users\aland\Metatrader Dash\MT5-Dash`; `services.operational_worker` é o único dono do MT5 e `api.main` é bridge-only. Ver `OFFICIAL_SOURCE_OF_TRUTH.md`, `api/main.py` e `services/operational_runtime.py`. | Não executar a partir da antiga árvore `D:` nem criar um segundo dono do MT5. |
| Inicialização | `run_dashboard.bat` usa Python 3.14 e coordena oito papéis: worker, API, supervisor ICT, filho ICT, AI reviewer, reconciliação, calendário e frontend. Ver `README.md` e `QUICK_START.md`. | `start_services.bat` é launcher parcial, não substituto do caminho canônico. |
| Automação financeira | `AutomationControl` + `AutomationRepository` + `AutomationWatch`; salvar plano habilitado tenta armar e o watch pode rearmar após restart/reconnect com amostra válida. `PRE_TRADE_MAX_POSITIONS`/`PRE_TRADE_MAX_DD_PCT` limitam armamento, nunca comandos `CLOSE_*`. | Falha de fechamento latched e recusa de risco não rearmam automaticamente. Pré-configuração flat é distinta de uma operação que já teve posição; desconhecido não é flat. |
| Análise de trades | Histórico multi-conta/corretora, deduplicação por `(account_key, position_id)`, prevalência do histórico e proteção contra moedas incompatíveis. Evidência datada: `forensics/2026-11-19-auditoria-analise-trades.md`. | Não somar moedas distintas nem usar `exit_time` como identidade. |
| ICT/SMC | Motor e worker ICT são read-only. O fluxo vigente usa `IDEA_ARMED`, `IDEA_IN_ZONE`, `IDEA_CONFIRMED`, `IDEA_TARGET`, `IDEA_STOP`, `IDEA_TIMEOUT` e `IDEA_CANCELLED`; sweeps/MSS são feed-only. Ver `services/ict/idea_tracker.py` e `alert_worker.py`. | Eventos antigos de zona/proximidade não são emitidos; não reintroduzir execução de ordens no worker ICT. |
| IA revisora | Modo sombra, braço central default `drex-max-finance`, payload/prompt v2 default e v3 selecionável por `ICT_REVIEW_PROMPT_VERSION`. Candidatos default: `armada,na_zona`. `vyce_client.chat` e `_systemone` reservam budgets; o reviewer também faz o gate horário. Ver `IA.md` e `services/ai/settings.py`. | IA não executa ordens. Reserva local de budget não é aceite live nem promessa de enforcement operacional Drex. |
| Contexto e contratos | EdgeFinder permanece separado; `trade_history.v1.json` é exportado sob demanda pelo Dash. O SQLite WAL é o store principal, mas JSON/JSONL residual continua no bridge, configuração e estados operacionais. | Não usar o plural `trades_history.v1.json` nem afirmar que JSON ficou apenas para configuração. |
| Value Profile — código | Fase A, aba dedicada e tabelas VP estão presentes; as tabelas foram introduzidas no schema 16 e o schema atual do store é 17. Runbook ativo em `ICT_VALUE_PROFILE_DIAGNOSTIC.md`. | Código integrado não equivale a aceite; ver seção 2. Fases B/C continuam não implementadas. |
| Validação automatizada | A baseline reproduzível do HEAD está em `forensics/2026-12-10-consolidation-hardening-baseline.md` e seu sumário; os resultados posteriores e seus limites estão em `forensics/2026-12-10-consolidation-hardening-verification.md`. O checker documental da Task 4 passou com 159 arquivos/170 links locais, 13 caminhos antigos e 13 banners verificados. | Não copiar contagens de outros checkouts nem transformar baseline/execução posterior falhas em aprovação. O PASS documental não é suíte global: pytest completo com marker, Node e build no estado final pertencem ao gate posterior. |

## 2. Implementado offline, sem aceite operacional

| Item | Evidência disponível | O que ainda falta |
|---|---|---|
| Value Profile Fase A | Implementação e testes offline no código. Runs locais podem existir, mas **runs concluídos não equivalem a aceite operacional**; nenhuma contagem foi importada do checkout de referência. | Revisão humana da configuração dos ativos, baselines de ideias/notificações, checkpoint/resume real, integridade/proveniência M15 e aprovação explícita. Fases B/C continuam **não implementadas**. |
| Durabilidade e Fase 4 ICT | Outbox, watermark, tester, drift e paginação têm implementação e evidência offline datada em `forensics/2026-11-27-verificacao-auditoria-ict.md`. | Gate atual, backups/restauração reais, restarts/soak, providers reais, custos e crescimento de estado. |
| IA e budgets | O código de `vyce_client.chat`, `drex_adapter._systemone` e `AiReviewer._hour_slot()` possui testes offline para limites compartilhados. | Não houve validação live de providers, quota remota, custo ou leitura humana nesta tarefa. Isso **não é aceite de enforcement operacional Drex**. |
| Notificações | Providers e formatos estão implementados e cobertos por testes locais. | Entrega desktop/ntfy real e leitura humana; `delivered` significa submissão aceita, não leitura. `delivery_unknown` não deve sofrer retry cego. |
| Integração MT5 e UI real | Código e build/testes são evidências separadas de aceite. | Smoke controlado com MT5, browser real, ticks, filas e navegação completa; nenhum foi executado nesta reorganização documental. |
| Backtest — economia por ativo/broker | `implemented_offline` nesta worktree. Policy por servidor/moeda/símbolo e direcionais verificados em todos os caminhos monetários; falhas usam `BacktestResult` tipado e matriz exclui failed/blocked/legacy. Evidência: `ANALISES_ESTRATEGIAS_INDICADORES.md#aei-005` e gate G2 de 85 testes. | Nenhuma nova coleta ou aceite operacional; snapshot não é câmbio histórico e inventário não-USD indisponível na worktree. |
| Laboratório ORB Fade G1/G2 | G1/G2 executados nos seis exports M1 locais em 2026-12-16. Replay E0 `matched` nas três vias; manifesto v2 final em `forensics/evidence/orb-reversal-g1/final_manifest.json`; G2 com 62.839 records, somente `gross`/`net=null`, ledger de 495 linhas inválidas e suíte de 507 testes. Evidência e comandos: `ANALISES_ESTRATEGIAS_INDICADORES.md#aei-004`. | Proveniência temporal `declared_only`; sem calibração/G3, custos, inferência de edge ou aceite operacional. Artefatos brutos locais/Git-ignored; nenhum MT5/provider/ordem iniciado. |
| DST shadow | `implemented_offline` nesta worktree. Checkpoint antes do ledger e eventos antes do retry em banco separado; fechamento capturado sem feed/toast, abertura preservada e falha fail-open. Evidência: `ANALISES_ESTRATEGIAS_INDICADORES.md#aei-006` e gate DST de 83 testes. | `DST_SHADOW_FILTERS_ENABLED=false` por default; holdout e utilidade dos filtros não avaliados. Nenhum enforcement ou aceite de ganho incremental. |

## 3. Pendente de decisão ou evidência

| Item | Estado nesta reconciliação | Próxima evidência/decisão necessária |
|---|---|---|
| Gate final da integração | **Pendente.** A baseline 46F+3E é histórica do HEAD e a execução ampliada posterior continua 45F+3E; nenhuma é a fotografia final da working tree. | Executar `py -3.14 -m pytest -q -m "not live_provider"`, `node --test tests/*.test.mjs` e `npm run build` no estado final, registrando falhas sem omiti-las. |
| Manifesto e aprovação research | `docs/research/baselines/2026-12-10-integration-sources.json`: **ausente**. `docs/forensics/2026-12-10-research-baseline-approval.md`: **ausente**. **Aprovação do manifesto research: pendente.** | Gerar e revisar o manifesto somente sobre o commit final limpo; obter aprovação humana e assinatura separada, sem confundir revisões de subprojeto com esse aceite. |
| Budgets Drex | `_systemone` chama `runtime.reserve_attempt` com limites diário, horário e por braço. `DREX_BUDGET_UNLIMITED` permanece declarado, mas sem consumidor no código atual. | Remover/reconciliar a opção legada por decisão explícita e validar providers reais antes de qualquer promessa operacional. |
| Alertas/configurações ICT legadas | `ICT_PROXIMITY_ATR`, `ICT_ALERT_COOLDOWN_SECONDS` e `ICT_PRICE_ALERTS_PER_DAY` permanecem declarados, mas sem consumidor de produção; eventos antigos de proximidade têm regressão exigindo ausência. | Confirmar remoção definitiva ou planejar reintrodução explícita; não documentar como funcionalidade ativa. |
| Ntfy global | `pending`. ICT está desktop-only por padrão, mas não há decisão global registrada para os demais alertas. Template é fail-closed. | Decisão do operador, sem inferi-la de configuração local. Ver ADR-006. |
| Aceite Value Profile | Runs locais não comprovam aceite nem utilidade estatística. `no_measured_effect` não autoriza promoção. | Gates do runbook e aprovação humana; auditar evidência local antes de criar novos runs. |
| Parada da stack | `stop_dashboard.bat` encerra Vite Preview, portas 5173–5175/8000 e módulos homônimos sem filtrar diretório; pode atingir EdgeFinder/outro checkout. | Substituir por parada por PIDs/ownership registrados pelo launcher; até lá, os guias alertam para o alcance global. |
| Decisão histórica de buffer TP | O ADR-012 original registra 0,63636%, mas o código atual declara `execution_margin_rate = 0.0`. | Reconciliar explicitamente decisão e código; não reintroduzir o buffer antigo por presumir que o ADR histórico continua vigente. |
| Aceite operacional geral | Conexão MT5, proveniência live, restart real, providers e aprovações humanas não foram exercidos. | Executar somente com autorização e registrar evidência datada. |

## 4. Rejeitado ou fora de escopo

| Item | Estado | Justificativa/evidência |
|---|---|---|
| Kronos no dashboard/alertas agora | `rejected` nas condições atuais | Amostra insuficiente, `predict()` sem caminhos independentes, métrica sem baseline/custos e vazamento/duplicação. Ver `history/KRONOS_ANALISE_INTEGRACAO.md`. |
| TradingView como segunda fonte | `rejected` pelo operador | Registrado no plano de market context; não reintroduzir receptor/dependência. |
| AI Agent Lens completo | Integração completa rejeitada; apenas contrato/contexto aproveitados | Score de cinco fatores, Pine/TradingView, receptor inseguro e firehose rejeitados. Ver `history/AI_AGENT_LENS_ANALISE_INTEGRACAO.md`. |
| Streamlit e `TradeAutomation` legados | Fora de operação | Não iniciar, importar, testar ou usar como fonte financeira. Ver `OFFICIAL_SOURCE_OF_TRUTH.md`. |
| Cópia direta de scripts Pine | `rejected` | Lookahead, repainting, pivôs tardios, séries não reprodutíveis e licença. |
| Páginas sem fonte/licença | Deliberadamente não criadas | Walls por strike e demais itens listados em `history/ROUND2_COMPLETION.md`. |
| Fases Value Profile B/C | **Não implementadas** nem autorizadas | Diagnóstico A não cria pools, targets, scores, ordens ou promoção automática. |
