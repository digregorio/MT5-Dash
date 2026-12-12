# Plano de implementação oficial

> **Reconciliação (2026-12-10):** `superseded`. Apesar do título histórico, este arquivo não é o plano oficial atual. A árvore `D:\Downloads\MetaTrader Dash` foi substituída por `C:\Users\aland\Metatrader Dash\MT5-Dash` (ADR-001). Não executar a partir deste documento; usar [FONTE OFICIAL](../OFFICIAL_SOURCE_OF_TRUTH.md), [STATUS](../STATUS.md) e [DECISIONS](../DECISIONS.md).

Este arquivo substitui a leitura otimista do plano da worktree. A base oficial é
`D:\Downloads\MetaTrader Dash`; cada fase só é considerada concluída quando há
implementação no código, teste automatizado e verificação no navegador.

## Ordem de reconstrução

1. **Fonte e execução:** `D:` é a única árvore oficial. O worker MT5 tem dono
   único; a API é bridge-only; o dashboard deve ser servido a partir de `D:`.
2. **Automação:** `AutomationControl` mantém o plano e a máquina de estados;
   `AutomationWatch` lê conta e posições autoritativamente; `MT5Service` é a
   única fronteira de fechamento. A configuração nunca arma por acidente.
3. **Resiliência:** heartbeat contínuo, last-good explícito, falha de leitura
   bloqueia fechamentos e não apaga a UI. Reconexão deve reativar o monitor.
4. **ICT e dados:** somente setups com gates verificáveis entram como sinais;
   cache e qualidade precisam ser exibidos; dado stale não pode ser chamado de
   live.
5. **UI:** cada comando confirma o resultado do worker; edição local não é
   sobrescrita por polling; estado degradado permanece visível.

## Critérios de aceite atuais

- `py -3 -m pytest -q` verde.
- `npm run build` verde.
- `/health`, `/api/snapshot` e `/api/automation` respondem a partir do processo
  iniciado em `D:`.
- MT5 indisponível mantém worker vivo e last-good, e rejeita comandos de fechar.
- Reconexão só reativa automação depois de conta e posições válidas.
- No navegador, o plano continua visível durante edição e o armamento fica
  bloqueado com worker/MT5 indisponível.

Pendências de ICT/EdgeFinder da auditoria original permanecem abertas até que
sejam implementadas e testadas na árvore oficial; a documentação da worktree
não é evidência de conclusão.
