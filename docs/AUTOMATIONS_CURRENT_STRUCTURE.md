# Estrutura histórica das automações operacionais

> Documento de inventário criado antes da substituição integral. Ele descreve o código existente no momento da remoção; não é o contrato da nova implementação.

> Não usar este inventário para operar, diagnosticar ou validar proteções financeiras. A fonte oficial é `AutomationControl` + `AutomationRepository` + `AutomationWatch` no worker operacional.

## 1. Objetivo funcional

O sistema anterior combinava quatro proteções de fechamento de posições:

1. **Stop Loss**: fecha todas as posições quando `profit <= limite`.
2. **Take Profit**: fecha todas as posições quando `profit >= limite`.
3. **Seek Zero**: tenta fechar no entorno de zero, com um modo inferido a partir do sinal do profit ou ativado por gatilhos negativo/positivo.
4. **Equity Seeker**: fecha todas as posições quando o equity cruza uma meta, inferindo se deve cruzar para cima ou para baixo.

Além da configuração, havia um estado operacional separado: armado/desarmado, flags de disparo, lado inferido, flags de execução em andamento e timestamps/erros publicados no snapshot.

## 2. Persistência

### Arquivo

`data/alerts_config.json` armazenava automações dentro da configuração geral de alertas:

```json
{
  "automation": {
    "schema_version": 2,
    "stop_loss_enabled": false,
    "stop_loss_value": null,
    "stop_loss_percentage": null,
    "take_profit_enabled": false,
    "take_profit_value": null,
    "take_profit_percentage": null,
    "seek_zero_enabled": false,
    "seek_zero_trigger_negative_enabled": false,
    "seek_zero_trigger_negative_value": null,
    "seek_zero_trigger_positive_enabled": false,
    "seek_zero_trigger_positive_value": null,
    "equity_seeker_enabled": false,
    "equity_seeker_target": null
  }
}
```

### Caminho de escrita

`TradeAutomation` criava `ConfigManager(data_storage, "alerts")`. Cada mutação chamava `ConfigManager.update("automation", **updates)`, que carregava todo o JSON, alterava a seção e delegava a gravação atômica de `DataStorage`.

### Normalização legada

Na inicialização, o serviço aceitava booleanos textuais, convertia alvos de equity inválidos para estado desativado e migrava os campos legados `seek_zero_trigger_enabled`/`seek_zero_trigger_value` para o gatilho negativo ou positivo.

## 3. Modelo em memória

`services/trade_automation.py` mantinha dezenas de atributos mutáveis:

### Configuração

- `stop_loss_enabled`, `stop_loss_value`, `stop_loss_percentage`
- `take_profit_enabled`, `take_profit_value`, `take_profit_percentage`
- `seek_zero_enabled`
- `seek_zero_trigger_negative_enabled`, `seek_zero_trigger_negative_value`
- `seek_zero_trigger_positive_enabled`, `seek_zero_trigger_positive_value`
- `equity_seeker_enabled`, `equity_seeker_target`
- `armed`

### Estado de disparo

- `stop_loss_triggered`, `stop_loss_last_profit`
- `take_profit_triggered`, `take_profit_last_profit`
- `seek_zero_triggered`, `seek_zero_side`
- `seek_zero_trigger_negative_fired`, `seek_zero_trigger_positive_fired`
- `equity_seeker_triggered`, `equity_seeker_side`

### Estado de concorrência

- `_stop_loss_execution_in_progress`
- `_take_profit_execution_in_progress`
- `_seek_zero_execution_in_progress`
- `_equity_seeker_execution_in_progress`
- `_lock` (`threading.RLock`)

Também existiam propriedades legadas duplicadas para o antigo gatilho único do Seek Zero.

## 4. APIs e comandos antigos

### HTTP

`api/main.py` expunha:

- `GET /api/automation`: devolvia o campo `automation` do snapshot do worker.
- `GET /api/automation/events`: lia `audit.json` do bridge e o espelho SQLite.
- `POST /api/automation/validate`: fazia validação duplicada, tentando primeiro um método inexistente/variável da classe e depois usando fallback inline.

### Comandos do bridge

`OperationalRuntime.execute_command()` reconhecia:

- `SET_STOP_LOSS`
- `SET_AUTOMATION_CONFIGURATION`
- `SET_TAKE_PROFIT`
- `SET_SEEK_ZERO`
- `SET_SEEK_ZERO_NEGATIVE`
- `SET_SEEK_ZERO_POSITIVE`
- `SET_SEEK_ZERO_TRIGGERS`
- `SET_EQUITY_SEEKER`
- `RESET_AUTOMATION`
- `DISABLE_ALL_AUTOMATION`
- `ARM_AUTOMATION`

Cada comando era recebido por `OperationalWorker`, executado no runtime, concluído pelo bridge e registrado em `audit.json` e SQLite.

## 5. Ciclo de execução

`services/trade_safety_service.py` executava uma thread dedicada, normalmente a cada `0.5s`:

1. verificava conexão MT5 e circuit breaker;
2. lia uma amostra de account;
3. calculava profit, equity e real equity (`equity - credit`);
4. chamava Stop Loss, Take Profit e Seek Zero;
5. chamava Equity Seeker;
6. verificava gatilhos automáticos do Seek Zero;
7. lia posições e podia desativar tudo ao ficar flat;
8. calculava uma zona de urgência para reduzir o intervalo a `0.1s`.

O `TradeAutomation` executava os fechamentos diretamente pelo `MT5Service.close_all_positions()`. Depois exigia um novo snapshot forçado, válido e vazio para considerar o fechamento confirmado. Em falhas, enviava notificações por `AlertService` e algumas regras tentavam novamente no ciclo seguinte.

## 6. Semântica das regras antigas

### Stop Loss

- valor absoluto: `profit <= stop_loss_value`;
- percentual: `profit <= equity * stop_loss_percentage / 100`;
- valor e percentual eram mutuamente exclusivos;
- valor zero era rejeitado quando ativo;
- após disparo, a flag evitava repetição até a condição ser limpa ou o estado ser resetado.

### Take Profit

- valor absoluto: `profit >= take_profit_value`;
- percentual: `profit >= equity * take_profit_percentage / 100`;
- valor e percentual eram mutuamente exclusivos;
- valor zero e percentuais inválidos eram rejeitados;
- falha de fechamento não deveria bloquear a tentativa seguinte.

### Seek Zero

- ao ativar manualmente, inferia lado `positive` ou `negative` pelo profit atual;
- do lado positivo, fechava quando profit chegava perto de zero (`<= 1.0`);
- do lado negativo, fechava quando profit recuperava para perto de zero (`>= 1.0`);
- gatilho negativo podia ativar o modo recovery quando `profit <= valor negativo`;
- gatilho positivo podia ativar o modo protection quando `profit >= valor positivo`;
- após fechamento confirmado, desativava o Seek Zero.

### Equity Seeker

- target positivo obrigatório;
- se equity inicial estivesse abaixo do target, esperava subida;
- se estivesse acima, esperava queda;
- se estivesse praticamente igual ao target, aguardava primeiro um movimento para inferir direção;
- ao cruzar a direção, fechava todas as posições e desativava a regra.

## 7. Snapshot

`OperationalRuntime._automation_snapshot()` misturava configuração, estado e telemetria em um único objeto. Além dos campos de configuração, publicava:

- `armed`;
- `*_triggered`;
- `seek_zero_side`;
- `*_fired`;
- `last_check_at`;
- `last_error`;
- `checked_at`.

Esse objeto era incluído em `GET /api/snapshot` e em `GET /api/automation`.

## 8. Estado duplicado

Havia uma segunda representação parcial em `services/state_store.py`, `AutomationState`, contendo somente Stop Loss e Take Profit. O `TradeSafetyService` atualizava flags nesse store, enquanto a maior parte da UI lia o objeto do `TradeAutomation` publicado no snapshot. Isso criava duas fontes de verdade.

## 9. Frontend

Havia duas implementações concorrentes:

1. `function LegacyAutomations` dentro de `src/main.jsx`, com salvamento individual por regra, validação e comandos antigos.
2. `src/components/Automations.jsx`, importado como `AutomationControl`, com rascunho conjunto, salvamento conjunto, armamento e histórico.

O dashboard renderizava o componente importado, mas a função antiga continuava no mesmo módulo. Os estilos antigos permaneciam em `src/styles.css`; os estilos recentes foram adicionados em `src/components/automations.css`.

## 10. Problemas estruturais identificados

- configuração geral de alertas e automação compartilhavam o mesmo arquivo;
- modelo de configuração e modelo de execução eram o mesmo objeto mutável;
- regras, side effects, persistência, notificações e fechamento MT5 estavam acoplados;
- existiam métodos e campos legados coexistindo com a API nova;
- validação estava duplicada entre frontend, API, runtime e serviço;
- o state store mantinha apenas uma visão parcial e divergente;
- havia duas UIs no código;
- snapshot de telemetria dependia de atributos opcionais e sofreu o erro `name 'a' is not defined` quando a expansão foi colocada no método errado;
- eventos eram obtidos indiretamente do audit geral, sem um contrato próprio de execução de automações.

Este documento encerra o inventário da estrutura antiga. A implementação seguinte deve usar novos nomes, novos módulos, novo contrato e nova persistência dedicada.
