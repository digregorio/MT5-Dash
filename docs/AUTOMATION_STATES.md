# Estados e regras das automações

A interface mostra separadamente configuração persistida, armamento e estado atual do worker. **Salvar um plano habilitado tenta armar** as regras no worker contra uma amostra fresca e o risco pré-trade; não é apenas persistir preferências. Falha de infraestrutura, instalação ou armamento revoga os switches para não deixar proteção stale habilitada. Uma recusa `PRE_TRADE_RISK` é diferente: preserva o plano do operador, trava `risk_blocked` e exige save/arm explícito para nova tentativa.

## Proteções disponíveis

- **Stop Loss:** fecha as posições quando o profit é menor ou igual ao limite absoluto, ou ao percentual negativo calculado sobre o equity atual. Configurar valor e percentual ao mesmo tempo é inválido.
- **Take Profit:** fecha quando o profit atinge o limite absoluto ou o percentual positivo do equity atual. As modalidades são mutuamente exclusivas.
- **Seek Zero:** pode combinar gatilho negativo de recuperação e gatilho positivo de proteção. O gatilho negativo estabelece o lado de recuperação; o positivo estabelece o lado de preservação. O fechamento é solicitado quando o profit volta à vizinhança de zero, de acordo com o lado estabelecido.
- **Equity Seeker:** ao armar, compara o equity atual com a meta e define a direção de cruzamento. Se já estiver na meta, aguarda um movimento que estabeleça direção antes de reagir.

## Estado agregado

```text
PLANO DESABILITADO / NÃO CONFIGURADO
  └─ salvar plano habilitado e válido, com regras
       ├─ amostra/risco/armamento confirmados → MONITORANDO
       ├─ recusa PRE_TRADE_RISK → PLANO PRESERVADO + risk_blocked, sem rearme automático
       └─ falha de infraestrutura/instalação/armamento → PLANO DESABILITADO, valores preservados

MONITORANDO
  ├─ conta flat em pré-configuração → AGUARDANDO POSIÇÃO, plano preservado
  ├─ flat após posição/disparo ou plano stale → DESARMADO + PLANO LIMPO
  ├─ dados de conta ausentes → AGUARDANDO DADOS, sem assumir flat
  ├─ direção ainda não inferida → INFERINDO DIREÇÃO
  ├─ condição de regra verdadeira → DISPARADO
  │    ├─ fechamento confirmado → COOLDOWN, DESARMADO
  │    └─ falha de fechamento → ERRO LATCHED, sem rearme automático
  └─ perda de conexão → DEGRADADO, sem apagar configuração

RESTART / RECONNECT
  └─ AutomationWatch pode rearmar plano habilitado persistido após amostra válida,
     exceto falha de fechamento latched, risk_blocked ou escopo flat já encerrado.
```

## Conta flat e escopo da operação

Limites e metas são escopados à operação, mas `positions_count == 0` **não desarma universalmente**:

- uma **pré-configuração** criada enquanto a conta já estava flat é preservada para a próxima operação;
- quando o runtime já viu posição ou disparou fechamento, uma leitura autoritativa flat limpa o runtime e os switches do plano, registrando `auto_disarmed_flat`;
- após restart sem escopo volátil, `operation_started` diferencia plano stale de operação encerrada, que é limpo, de pré-configuração flat, que é mantida;
- uma leitura desconhecida/inválida nunca é tratada como flat.

Amostra autoritativa exige identidade de conta, tickets íntegros e frescor validado. Opt-out controlado: `OPERATIONAL_AUTO_DISABLE_WHEN_FLAT=false` preserva o comportamento persistente para quem aceita o risco.

## Armamento inicial, restart e desarme explícito

- No caminho normal de salvar, `AUTOMATION_PLAN_REPLACE` já tenta armar sincronamente no worker.
- O runtime em memória começa desarmado, mas `AutomationWatch._ensure_armed()` pode rearmar um plano habilitado salvo após **restart/reconnect**, usando amostra autoritativa. Portanto, não é seguro presumir que todo restart elimina proteção ativa.
- Uma falha de fechamento latched não é rearmada automaticamente. Um plano com `risk_blocked` também não é rearmado pelo watch; somente um novo save ou arm explícito refaz o gate.
- Um desarme explícito não é sobrescrito no ciclo seguinte do mesmo processo. Um novo save ou um restart pode iniciar novo ciclo de armamento; o operador deve verificar o estado confirmado na UI/worker.

A interface detalha estado, distância ao gatilho e leitura corrente por proteção. Telemetria de conta/worker não substitui a confirmação de armamento.

## Guardas de segurança

1. As mutações dependem de `OPERATIONAL_ALLOW_COMMANDS=true` no servidor; o template distribuído permanece `false`.
2. Armamento requer worker/monitor vivo, amostra válida, plano habilitado, ao menos uma regra ativa e validação sem erros.
3. `PRE_TRADE_MAX_POSITIONS` e `PRE_TRADE_MAX_DD_PCT` (`0` desliga cada um) são avaliados antes de armar. Comandos `CLOSE_*` nunca passam por esse gate: o kill-switch continua disponível.
4. `POST /api/automation/validate` é somente dry-run: não enfileira comandos nem altera o plano.
5. A API bridge-only não executa código MT5. Somente o worker operacional possui essa conexão.
6. Persistência de plano habilitado pode resultar em armamento no save ou rearmamento pelo watch; não confundir “runtime começa desarmado” com “restart garante proteção inativa”.
7. Cada transição relevante é registrada em `data/automation_events.jsonl`, além do audit de comandos do worker.
8. Falhas de persistência do log não alteram o cálculo da regra nem bloqueiam uma decisão de fechamento.
9. Falha de fechamento fica latched para revisão; não há rearme silencioso desse estado.

## Esquema e migração

O plano dedicado é persistido em `data/automation_control.json` no formato `automation-control/3`; o leitor também aceita o formato histórico `automation-control/2`. Se o arquivo dedicado ainda não existir, o repositório lê a seção `automation` de `data/alerts_config.json` sem removê-la nem modificá-la. A primeira gravação cria o arquivo dedicado; os limites absolutos, percentuais e gatilhos positivo/negativo continuam disponíveis.

`GET /api/automation/events?limit=10&offset=0` combina o JSONL de transições com o `audit.json` do bridge e retorna eventos mais recentes primeiro.
