# Estados e regras das automações

A interface mostra separadamente configuração persistida, armamento do operador e estado atual do worker. Salvar um plano nunca arma uma regra nem autoriza um fechamento por si só.

## Proteções disponíveis

- **Stop Loss:** fecha as posições quando o profit é menor ou igual ao limite absoluto, ou ao percentual negativo calculado sobre o equity atual. Configurar valor e percentual ao mesmo tempo é inválido.
- **Take Profit:** fecha quando o profit atinge o limite absoluto ou o percentual positivo do equity atual. As modalidades são mutuamente exclusivas.
- **Seek Zero:** pode combinar gatilho negativo de recuperação e gatilho positivo de proteção. O gatilho negativo estabelece o lado de recuperação; o positivo estabelece o lado de preservação. O fechamento é solicitado quando o profit volta à vizinhança de zero, de acordo com o lado estabelecido.
- **Equity Seeker:** ao armar, compara o equity atual com a meta e define a direção de cruzamento. Se já estiver na meta, aguarda um movimento que estabeleça direção antes de reagir.

## Estado agregado

```text
DESABILITADO / NÃO CONFIGURADO
  └─ plano habilitado e válido → CONFIGURADO, DESARMADO
       └─ operador arma com MT5 conectado → MONITORANDO
            ├─ sem posições → AGUARDANDO POSIÇÃO → DESARMADO (auto, ver abaixo)
            ├─ dados de conta ausentes → AGUARDANDO DADOS
            ├─ direção ainda não inferida → INFERINDO DIREÇÃO
            ├─ condição de regra verdadeira → DISPARADO
            │    ├─ fechamento confirmado → COOLDOWN, DESARMADO
            │    └─ falha de fechamento → ERRO (revisão manual antes de rearmar)
            └─ perda de conexão → DEGRADADO, sem apagar configuração
```

## Desarme automático ao ficar sem posições

Limites e metas são escopados à operação que os armou. Quando uma leitura autoritativa da conta (snapshot validado: identity, tickets íntegros, amostra fresca ≤3s) confirma `positions_count == 0`, o plano é desarmado automaticamente e o evento `auto_disarmed_flat` fica registrado. Assim, uma meta de equity/TP/SL do trade anterior nunca pode fechar a próxima posição no instante em que ela abre. Para a operação seguinte, o operador revisa os valores e arma novamente de forma explícita.

Opt-out controlado: `OPERATIONAL_AUTO_DISABLE_WHEN_FLAT=false` restaura o comportamento persistente (apenas para quem aceita o risco documentado).

A interface detalha estado, distância ao gatilho e leitura corrente por proteção. O estado da conta e o estado do worker são apresentados como telemetria, não como substitutos de armamento.

## Guardas de segurança

1. As mutações dependem de `OPERATIONAL_ALLOW_COMMANDS=true` no servidor.
2. Armamento requer worker vivo, MT5 conectado, plano habilitado, ao menos uma regra ativa e validação sem erros.
3. A rota `POST /api/automation/validate` é somente dry-run. Nunca enfileira comandos nem altera o plano.
4. A API bridge-only não executa código MT5. Somente o worker operacional possui essa conexão.
5. O serviço começa desarmado em cada inicialização; persistir configuração não persiste a autorização de execução.
6. Cada transição relevante é registrada em `data/automation_events.jsonl`, além do audit de comandos do worker.
7. Falhas de persistência do log não alteram o cálculo da regra nem bloqueiam uma decisão de fechamento.

## Esquema e migração

O plano dedicado é persistido em `data/automation_control.json` (`automation-control/2`). Se ainda não existir, o repositório lê a seção `automation` de `data/alerts_config.json` sem removê-la nem modificá-la. A primeira gravação cria o arquivo dedicado; os limites absolutos, percentuais e gatilhos positivo/negativo continuam disponíveis.

`GET /api/automation/events?limit=10&offset=0` combina o JSONL de transições com o `audit.json` do bridge e retorna eventos mais recentes primeiro.
