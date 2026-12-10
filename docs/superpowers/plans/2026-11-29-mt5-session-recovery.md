# Plano: recuperação automática da sessão MT5

**Spec:** `docs/superpowers/specs/2026-11-29-mt5-session-recovery.md`
**Execução:** inline, TDD, worktree isolada; sem commits/deploy implícitos.

## Restrições globais

- Nunca carregar `.env`/dados operacionais nem usar terminal real nos testes.
- Não alterar a implementação do circuit breaker nem repetir mutações.
- Preservar last-good, plano de proteção, validade por thread e owner único.
- Capturar erros nativos no owner, imediatamente após a leitura que falhou.
- Testar com `py -3.14 -B -m pytest`; suíte completa antes da entrega.

## Task 1: ciclo de vida, leituras e ownership

**Arquivos:** `services/mt5_service.py`, `tests/test_mt5_session_recovery.py`.
**Interface produzida:** recuperação compartilhada por leituras autoritativas;
`connection_status()` retorna diagnóstico serializável sem credenciais.

- [x] RED: sessão antes conectada passa a retornar `None`; a leitura é inválida,
  caches deixam de validar dados, próxima aquisição recupera com parâmetros
  originais e `initialize` + conta + posições confirmam a sessão.
- [x] RED: falhas repetidas respeitam backoff; leitores concorrentes dividem
  uma tentativa; timeout mantém owner único; todos os acessos nativos e
  `last_error` ocorrem no owner; posições vazias válidas continuam válidas.
- [x] GREEN: centralizar handshake e invalidação; mover nativas da montagem
  de posições para o owner; manter o caminho de comandos inalterado.
- [x] Verificar arquivo novo e regressões de segurança existentes.

**Comando:** `py -3.14 -B -m pytest -q -ra tests/test_mt5_session_recovery.py tests/test_execution_boundary.py tests/test_server_side_tp.py tests/test_phantom_flat_alert.py`.
**Expected:** testes novos falham pelas ausências acima antes da mudança;
comando completo passa após implementação.

## Task 2: catálogo inválido e retomada do universo ICT

**Arquivos:** `services/operational_runtime.py`, `services/mt5_service.py`,
`services/ict/alert_worker.py`, testes novos e `tests/test_ict_alert_worker.py`.
**Interface consumida:** recuperação e diagnóstico da Task 1.

- [x] RED: `GET_ASSETS` com `symbols_get() is None` gera erro explícito contendo
  operação e erro capturado no owner; não retorna sucesso com `[]`.
- [x] RED: após falha/catálogo vazio, ICT preserva nomes anteriores e resolve
  catálogo recuperado sem esperar uma hora nem apagar registros.
- [x] GREEN: usar aquisição autoritativa de símbolos; conservar contrato para
  catálogo vazio válido; não tratar falta de ticks/velas como sessão perdida.
- [x] Verificar testes do catálogo, ICT e runtime.

**Expected:** regressões falham antes, passam após a alteração localizada.

## Task 3: diagnóstico publicado e integração fail-closed

**Arquivos:** `services/operational_runtime.py`, testes novos.
**Interface consumida:** `connection_status()` da Task 1.

- [x] RED: snapshot publica perda de sessão, tentativas, backoff e erro sem
  credenciais; polling inválido retém posições/conta anteriores e proteção.
- [x] RED: após recuperação, polling publica dados válidos e limpa degradação.
- [x] GREEN: acrescentar diagnóstico aos snapshots normais e de status, sem
  alterar os gates de segurança nem simular saúde com cache antigo.
- [x] Verificar integração com MT5 simulado e armazenamento temporário.

**Expected:** `valid=False/stale_data=True` durante falha e estado real de
conexão; depois `valid=True/stale_data=False`, sem ordens de negociação.

## Task 4: validação completa, revisão e documentação

- [x] Executar `py -3.14 -B -m pytest -q -ra` e registrar contagens reais.
- [x] Revisão independente somente leitura do diff completo, testes e spec.
- [x] Corrigir achados importantes com regressão RED→GREEN, repetir suíte.
- [x] Conferir `git diff --check`, arquivos alterados e ausência de segredos.
- [x] Documentar resultado, restrições e aceite operacional ainda pendente.

**Review Focus:** concorrência de leitores e timeout de inicialização em voo;
erros nativos capturados antes de sobrescrita; late results/caches; perda de
sessão após sucesso; circuito aberto; ausência de cotações em mercado fechado;
nenhum replay de mutações; recuperação do catálogo e do universo sem force.

## Ledger

- Baseline: 27 passed in 21.17s (exit 0), seleção ICT/resiliência/runtime.
- Ruling: usar este plano como ledger persistente, sem scripts de commits — a
  worktree está detached e não há autorização para integrar/commitar; custo:
  progresso fica nos arquivos até o usuário decidir a integração.
- Pre-flight: Task 2 consome aquisição/erros da Task 1; Task 3 consome diagnóstico
  da Task 1. Usar apenas métodos explícitos, sem modificar circuit breaker.
- Task 1: complete — RED 10 failed/2 passed; GREEN 36 passed in 26.51s
  (arquivo novo + execution boundary, server-side TP e phantom-flat).
- Task 1 adicional: timeout de initialize em voo, configuração sob circuito
  aberto e validade por thread com leituras reais do serviço: passaram.
- Task 2: RED confirmado — GET_ASSETS não levanta erro; ICT conserva erro por
  uma hora mesmo depois de catálogo restaurado (2 failed, 17 passed, 16.26s).
- Task 2: complete — GREEN 48 passed in 40.90s (session recovery, ICT,
  automation resilience e runtime contract), exit 0.
- Task 3: RED confirmado — quatro casos falham por ausência de
  `mt5_connection` no snapshot (4 failed, 18 deselected, 8.40s).
- Task 3: complete — GREEN 76 passed in 51.92s, exit 0 (seleção completa
  de sessão/ICT/runtime e segurança). Conta, posições, ciclo e arquivo de
  proteção preservados em falha; polling retoma leituras novas após handshake.
- Em progresso: Task 4 — suíte completa e revisão independente somente leitura.
- Task 4: suíte padrão: 5 failed, 1346 passed, 3 skipped in 372.07s.
  Falhas: `test_on_demand_review_valid`,
  `test_reviewer_full_flow_validates_and_caches`,
  `test_reviewer_retries_invalid_reply_then_records_invalid`,
  `test_reviewer_provider_error_is_recorded`, `test_reviewer_hourly_cap`.
  As mesmas cinco falhas foram reproduzidas em cópia limpa de HEAD via
  `git archive` em diretório temporário. Fixtures configuram credencial/modelo
  legado, mas ICT_AI_MODELS seleciona primeiro outro provedor (`not_configured`).
  Dois arquivos AI com override só no processo: 57 passed in 4.00s.
- Task 4: suíte completa com `ICT_AI_MODELS=deepseek-v4.1` somente no processo
  de teste: 1351 passed, 3 skipped in 385.60s; skips de provedores reais.
- Final review: revisão independente somente leitura: No, três bloqueios.
  Verificação no código confirma: handshake sem identidade fixada (Critical);
  aquisição expirada reconecta durante montagem e cacheia posições antigas
  (Important); backoff contabilizado como sucesso no HALF_OPEN (Important).
- Final: Ruling: corrigir os três bloqueios na integração existente, sem alterar
  o circuit breaker — afetam identidade e validade de dados, não estilo; custo
  se errado: indisponibilidade conservadora até intervenção autorizada.
- Final: minor (deferred): primeiro timeout pode conservar evento `configure`
  em `last_error`; caller ainda recebe timeout correto. Não alterar nesta passada.
- Final: Ruling: aceite operacional não avaliado permanece pendente — testes
  simulados não autorizam deploy nem comprovam recuperação real; custo: exige
  validação operacional separada antes de declarar o incidente resolvido.
- Final: Ruling: falhas AI preexistentes ficam fora do diff — reproduzidas em
  HEAD limpo; apresentar suíte padrão e override separadamente, sem mudar
  configuração operacional; custo: suíte padrão continua com cinco falhas.
- Final: Ruling: ausência de cotações não implica sessão perdida; manter gate
  autoritativo e retry de universo no ciclo comum — evita tempestade de reconnect
  em mercado fechado; custo: outros defeitos de mercado precisam diagnóstico próprio.
- Em progresso: Task 4 — correções RED→GREEN dos três bloqueios.
- Final: identidade RED: 4 failed, 22 deselected in 4.03s; GREEN: 55 passed
  in 30.73s na seleção sessão/resiliência/execution/TP/phantom-flat.
  Identidade inicial fixada por instância e watch bloqueia mutações de outra
  identidade, inclusive remoção de TP com conta flat; intenção preservada.
- Final: Ruling: não criar troca automática de identidade nesta correção —
  reconfiguração de transporte não autoriza reaproveitar proteção de outra
  conta; custo: troca intencional exige ciclo operacional autorizado separado.
- Final: aquisição revogada RED: 2 failed, 3 passed in 5.78s (reconexão tardia
  e retorno de ticket antigo após reconfiguração); GREEN: 55 passed in 31.49s
  na seleção sessão/execution/TP/phantom-flat. Geração agora cobre aquisição,
  leituras subsequentes e gravação dos caches; dados revogados não reconectam.
- Final: circuit breaker RED: 4 failed, 31 deselected in 8.63s para as entradas
  posições/conta/símbolos/initialize em backoff; cache RED: 2 failed,
  35 deselected in 6.50s. Todas fechavam HALF_OPEN sem nova chamada nativa.
  Hipótese confirmada: `_run_with_timeout` contava todo retorno normal como
  sucesso; usar resultado de confirmação capturado por tarefa no owner,
  preservando valores públicos e a implementação do circuit breaker.
- Final: circuit breaker GREEN: 6 passed, 31 deselected in 8.20s; seleção
  sessão/ICT/supervisor/runtime/resiliência/execution/TP/phantom-flat:
  98 passed in 68.63s. Cache e backoff não incrementam sucessos; leitura nativa
  nova e válida fecha HALF_OPEN; nenhum contrato público foi alterado.
- Em progresso: Task 4 — repetir as duas suítes completas após as correções.
- Task 4 pós-correções: suíte padrão: 5 failed, 1361 passed, 3 skipped in
  412.62s. São exatamente as cinco falhas AI acima, com `not_configured`.
  Log completo: `C:/Users/aland/AppData/Local/Temp/opencode/mt5-recovery-final-standard.log`.
- Task 4: `git diff --check HEAD` sem erros; verificação adicional de whitespace
  nos três arquivos novos sem erros; AST dos seis arquivos Python alterados
  válido. Diff de `services/circuit_breaker.py` e `config.py` permanece vazio.
  Oito arquivos no escopo (quatro serviços, dois testes, plano e spec), apenas
  credenciais fictícias no teste. Worktree ainda detached e não commitada;
  nenhuma integração, implantação ou operação real foi executada.
- Task 4 pós-correções: suíte completa com `ICT_AI_MODELS=deepseek-v4.1`
  somente no processo de teste: 1366 passed, 3 skipped in 517.80s, exit 0.
  Skips: dois contratos DREX e smoke ICT AI exigem `PROVIDER_SMOKE=1`;
  provedores reais não foram acionados. Log completo:
  `C:/Users/aland/AppData/Local/Temp/opencode/mt5-recovery-final-override.log`.
- Final: fixed identidade —
  `test_implicit_recovery_refuses_a_different_account_and_resumes_original` e
  `test_watch_rejects_other_identity_before_any_protection_mutation`
  RED→GREEN; suíte controlada 1366 passed/3 skipped, sem falhas.
- Final: fixed aquisição revogada —
  `test_expired_acquisition_cannot_reconnect_return_or_cache_late_data` e
  `test_reconfiguration_revokes_entire_inflight_positions_acquisition`
  RED→GREEN; suíte controlada 1366 passed/3 skipped, sem falhas.
- Final: fixed sucesso falso de sessão no circuit breaker —
  `test_session_backoff_cannot_close_half_open_circuit_without_native_probe` e
  `test_cached_session_data_is_not_a_half_open_native_probe`
  RED→GREEN; suíte controlada 1366 passed/3 skipped, sem falhas.
- Task 4: complete — revisão independente e única passada de correções
  concluídas, seleção de segurança 98 passed, duas suítes completas registradas.
  Ressalva explícita: suíte padrão não está verde pelas cinco falhas AI
  preexistentes; não foi alterada configuração operacional para ocultá-las.
- Entrega: implementação preservada nesta worktree isolada, sem commit, merge,
  push, deploy ou restart. Aceite operacional real permanece pendente de
  autorização e implantação separadas; não declarar o incidente real resolvido.
