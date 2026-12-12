# Relatório de alertas sonoros — MetaTrader Dash

> **Reconciliação (2026-12-10):** `historical`. Relatório datado de 22/10, preservado como evidência de correções e remoções. Não usar como catálogo canônico sem revalidar o código atual; consulte [STATUS](../STATUS.md) e [DECISIONS](../DECISIONS.md).

**Data da análise:** 22/10/2026  
**Correções aplicadas:** 22/10/2026  
**Escopo:** código ativo do dashboard (worker MT5 + serviços de alerta), configuração persistida e estado atual do ambiente.  
**Não fazem parte do escopo ativo:** `legacy/streamlit-dashboard/` e `recovered-worktrees/` (cópias antigas); eles são citados apenas no apêndice.

---

## 0. Status após as correções

As seções 1–10 preservam a auditoria original. Esta seção descreve o estado ativo depois das correções.

### 0.1 Catálogo ativo

| Evento | Chave persistida | Tipo de som |
|---|---|---|
| Meta de lucro financeira | `profit_threshold` | Bipe simples configurável |
| Limite de perda financeiro | `loss_threshold` | Bipe simples configurável |
| Margem baixa | `margin_warning` | Bipe simples configurável |
| Margem negativa | `negative_margin` | Bipe simples configurável |
| Margem recuperada | `margin_recovered` | Bipe simples configurável |
| Nova posição | `new_position` | Bipe simples configurável |
| Novo máximo de lucro | `new_max_profit` | Padrão fixo |
| Novo mínimo de lucro | `new_min_profit` | Padrão fixo |
| Lucro cruzou para positivo | `profit_cross_zero_up` | Padrão fixo |
| Lucro cruzou para negativo | `profit_cross_zero_down` | Padrão fixo |
| Take Profit atingido | `tp_hit` | Padrão fixo |
| Stop Loss atingido | `sl_hit` | Padrão fixo |
| Todas as posições fechadas — lucro | `all_positions_closed_profit` | Fanfarra ascendente de vitória |
| Todas as posições fechadas — perda | `all_positions_closed_loss` | Cadência descendente de perda |
| Saque não realizado (operação encerrada com lucro) | `withdrawal_reminder` | Caixa registradora duas vezes + sino longo |

### 0.2 Sons removidos do código ativo

- `smart_money_signal` — o alerta Smart Money continua com desktop/ntfy/histórico, mas sem som.
- `economic_urgent` e `economic_info` — o calendário econômico continua com desktop/ntfy/histórico, mas sem som.
- `indicator_info`, `indicator_warning` e `indicator_critical` — os alertas de indicador continuam com desktop/histórico, mas sem som.
- `price_alert` — os alertas de preço continuam com desktop/histórico, mas sem som.
- `profit_cross_0` — padrão legado morto removido.
- `all_positions_closed` — chave antiga substituída pelas duas chaves de lucro/perda.

As chaves retiradas também são removidas de `sound_settings` ao carregar configurações antigas.

### 0.3 Correções aplicadas

1. `new_max_profit`/`new_min_profit` agora são as chaves reais dos sons de máximo/mínimo, respeitando o `enabled: false` persistido.
2. Cross zero agora usa `profit_cross_zero_up`/`profit_cross_zero_down`, alinhado ao histórico e à configuração antiga.
3. Margem baixa, negativa e recuperada têm chaves e sons separados.
4. `all_positions_closed` agora é disparado pelo `NotificationService` quando a conta fica flat; o P/L realizado é acumulado a partir do `TradeJournalService`.
5. O primeiro snapshot válido apenas semeia `last_position_count`; posições pré-existentes não são mais tratadas como novas no startup.
6. `RealtimeScanner` recebe a instância correta de `PriceAlertService` (`price_alerts`), corrigindo o `AttributeError` silencioso.
7. Para padrões melódicos, `frequency`/`duration` são explicitamente ignorados, sem fingir que customizam a sequência.
8. Configurações antigas são migradas: `max_profit` → `new_max_profit`, `min_profit` → `new_min_profit`, `zero_cross_up/down` → `profit_cross_zero_up/down`; chaves retiradas são removidas na leitura.
9. Testes de regressão cobrem semeadura inicial, transição para flat, som de lucro/perda, chaves de configuração, migração e padrões distintos.

---

## 1. Resumo executivo (auditoria original)

- Todos os sons são **gerados em tempo de execução** com `winsound.Beep` (Windows). Não existem arquivos `.wav`/`.mp3` nem controle de volume próprio.
- O catálogo tem **18 chaves sonoras alcançáveis** no código, sendo:
  - **6 padrões melódicos** (sequências de beeps);
  - **12 bipes simples** configuráveis por frequência/duração.
- Existe ainda **1 padrão legado morto** (`profit_cross_0`) e o tipo `default`, que é bloqueado pelo serviço.
- O som global está **ligado** neste ambiente (`ENABLE_SOUND_ALERTS=true`).
- Os disparos de monitoramento rodam dentro do **worker operacional** (`services/operational_worker.py` → `OperationalRuntime` → `NotificationService`). A API mantém uma instância de `AlertService` apenas para ler/gravar configuração e histórico.
- **Os alertas ICT/SMC não tocam som**: o notifier do `services/ict/alert_worker.py` usa apenas desktop e ntfy.
- Foram encontrados **dois descasamentos de chave** que fazem configurações de desligamento não funcionarem:
  1. `new_max_profit`/`new_min_profit` na configuração **não desligam** os sons reais `max_profit`/`min_profit`.
  2. `profit_cross_zero_up`/`profit_cross_zero_down` (UI antiga) **não controlam** os sons reais `zero_cross_up`/`zero_cross_down`.
- O controle por tipo cobre poucos eventos e **não existe tela de configuração de som no frontend atual**; a configuração é feita por API/arquivo.

---

## 2. Arquitetura do caminho sonoro

```
Evento de mercado/conta
        │
        ▼
AlertService.alert_*()  ──────────────┐
PriceAlertService                     │
IndicatorScanner                      ├──► AlertService.send_sound_alert(alert_type, freq, dur)
SmartMoneyAutomation                  ┘
        │
        ▼
SoundNotificationProvider.send()
        │  global habilitado? tipo informado? throttle de 1 s?
        ▼
SoundNotificationProvider._play_sound()
        │
        ├─ tipo com padrão fixo ──► sequência de winsound.Beep(...)
        └─ tipo simples ──────────► um winsound.Beep(freq, dur)
```

### Arquivos principais

| Arquivo | Papel |
|---|---|
| `services/notifications/sound.py` | Provider de som, padrões, clamp de frequência/duração e throttle global. |
| `services/alert_service.py` | Orquestra alertas de conta, mercado e financeiros; decide o `alert_type`. |
| `services/notification_service.py` | Loop de monitoramento (1 s) que dispara margem, novas posições, TP/SL, cross zero, calendário etc. |
| `services/price_alert_service.py` | Alertas de preço por símbolo. |
| `services/indicators/indicator_scanner.py` | Alertas de indicadores por severidade. |
| `services/smart_money_automation/facade.py` | Alertas de sinais Smart Money. |
| `services/operational_runtime.py` | Monta o worker e injeta `AlertService`/`NotificationService`. |
| `api/main.py` | Expõe leitura e alteração das configurações de som. |
| `data/alerts_config.json` | Configuração efetiva persistida de som por tipo. |
| `.env` | `ENABLE_SOUND_ALERTS` (padrão global). |

---

## 3. Catálogo completo de sons (auditoria original)

> **Histórico:** este catálogo descreve o estado anterior às correções. O catálogo ativo está na seção 0.1.

### 3.1 Padrões melódicos (6 ativos + 1 legado)

Esses tipos **ignoram** `frequency`/`duration` personalizados: o `_play_sound` verifica o padrão antes de aplicar os parâmetros livres.

| # | Evento | Chave sonora | Quando dispara | Sequência (Hz × ms) | Duração aprox. | Proteção contra repetição | Estado atual |
|---|---|---|---|---|---|---|---|
| 1 | Lucro cruzou para positivo | `zero_cross_up` | Profit global passa de ≤ 0 para > 0 | 523×100, 659×100, 784×100, 1046×300 | 600 ms | Cooldown de 60 s no `NotificationService`; primeira leitura é silenciosa | Ativo (sem chave própria na config) |
| 2 | Lucro cruzou para negativo | `zero_cross_down` | Profit global passa de ≥ 0 para < 0 | 1046×100, 740×100, 622×100, 523×300 | 600 ms | Cooldown de 60 s; primeira leitura é silenciosa | Ativo (sem chave própria na config) |
| 3 | Take Profit atingido | `tp_hit` | Deal de fechamento com lucro e comentário/reason de TP | 1500×100, pausa 50 ms, 2000×300 | ~450 ms | Verificação a cada 5 s; ticket processado uma vez | Ativo |
| 4 | Stop Loss atingido | `sl_hit` | Fechamento com prejuízo por SL, stop-out ou `reason=3` (fechamento por EA) | 900×150, pausa 50 ms, 500×300 | ~500 ms | Verificação a cada 5 s; ticket processado uma vez | Ativo |
| 5 | Novo máximo de lucro | `max_profit` | `current_profit > max_profit` | 523×100, 659×100, 784×300 | 500 ms | 5 s interno no `AlertService` | **Efetivamente ativo**, apesar de `new_max_profit` estar `false` |
| 6 | Novo mínimo de lucro (maior loss) | `min_profit` | `current_profit < min_profit` | 400×300, 300×300, 200×500 | 1100 ms | 5 s interno no `AlertService` | **Efetivamente ativo**, apesar de `new_min_profit` estar `false` |
| 7 | Lucro cruzou zero (legado) | `profit_cross_0` | Nenhum chamador atual | 600×150, pausa 50 ms, 1000×300 | ~500 ms | — | **Código morto** (legado) |

> O padrão `profit_cross_0` existe em `sound.py`, mas não é usado pelo `AlertService` atual. O `zero_cross_up/down` é o caminho efetivo.

### 3.2 Bipes simples (frequência/duração configuráveis)

| # | Evento | Chave sonora | Quando dispara | Padrão de fábrica | Estado atual |
|---|---|---|---|---|---|
| 8 | Meta de lucro financeira | `profit_threshold` | Alerta financeiro do tipo `profit` ou `profit_pct` atinge o valor | 1000 Hz / 500 ms | Condicional: nenhum alerta financeiro configurado |
| 9 | Limite de perda financeiro | `loss_threshold` | Alerta financeiro do tipo `loss` ou `loss_pct` atinge o valor | 500 Hz / 1000 ms | Condicional: nenhum alerta financeiro configurado |
| 10 | Margem baixa | `margin_warning` | `margin_level < 200%` (histerese de 10 p.p. para sair) | 2000 Hz / 1000 ms | Ativo |
| 11 | Margem negativa | `margin_warning` | Transição de free margin positiva → negativa | 3000 Hz / 1000 ms no código, **substituído por 2000/1000** pela config | Ativo, mas com som igual ao de margem baixa |
| 12 | Margem recuperada | `margin_warning` | Transição de free margin negativa → positiva | 1200 Hz / 500 ms no código, **substituído por 2000/1000** pela config | Ativo, mas com som igual ao de margem baixa |
| 13 | Nova posição | `new_position` | Contagem de posições aumenta; alerta por ticket novo | 800 Hz / 300 ms | Ativo |
| 14 | Alerta de preço | `price_alert` | Preço acima/abaixo/igual/cruzou o valor configurado | 1500 Hz / 800 ms | Ativo (há 1 alerta ADAUSD cadastrado) |
| 15 | Indicador crítico | `indicator_critical` | Severidade `CRITICAL` | 1500 Hz / 500 ms | Inativo na prática: scanner sem indicadores registrados |
| 16 | Indicador em alerta | `indicator_warning` | Severidade `WARNING` | 1200 Hz / 300 ms | Inativo na prática |
| 17 | Indicador informativo | `indicator_info` | Severidade `INFO` | 1000 Hz / 200 ms | Inativo na prática |
| 18 | Todas as posições fechadas | `all_positions_closed` | Fechamento de todas as posições | 1500 Hz / 1000 ms | Inativo no runtime atual; só há chamada no legado |
| 19 | Evento econômico urgente | `economic_urgent` | Evento de alto impacto em 10–20 min **e** com posições abertas | 2000 Hz / 1000 ms | Ativo |
| 20 | Evento econômico informativo | `economic_info` | Evento de alto impacto em 55–65 min | 1000 Hz / 500 ms | Ativo |
| 21 | Sinal Smart Money | `smart_money_signal` | Sinal BUY/SELL gerado com alertas habilitados | BUY 1500/800; SELL 1000/800 | Condicional: `ENABLE_SIGNALS=false` neste ambiente |

> A numeração acima é só do relatório; no código os tipos são identificados pelas chaves. As 14 linhas desta tabela usam **12 chaves únicas**, porque `margin_warning` aparece em três comportamentos (margem baixa, negativa e recuperada).

### 3.3 Tipos reservados / não utilizáveis

| Chave | Situação |
|---|---|
| `default` | O `AlertService.send_sound_alert` rejeita `default` ou tipo vazio. Só seria possível chamando o provider diretamente. |
| `profit_cross_0` | Padrão legado sem chamador. |
| `financial_alert` | Não é um tipo sonoro: é o tipo de histórico; o som é mapeado para `profit_threshold`/`loss_threshold`. |

---

## 4. Configuração e precedência

### 4.1 Ordem de decisão

1. **Global:** `alert_settings.sound_enabled` em `data/alerts_config.json`; se ausente, usa `ENABLE_SOUND_ALERTS` do `.env` (padrão `true`).
2. **Tipo:** `sound_settings[alert_type].enabled`; se a chave não existir, o tipo é considerado habilitado.
3. **Parâmetros:** `sound_settings[alert_type].frequency/duration` substituem os valores passados pelo chamador — **somente para tipos de bipe simples**.
4. **Provider:** se o global estiver desligado, retorna `False`; se o tipo não for informado, bloqueia; se o throttle de 1 s não tiver passado, descarta o som.

### 4.2 Estado efetivo neste ambiente

Fonte: `.env` + `data/alerts_config.json`.

| Item | Valor atual | Efeito |
|---|---|---|
| `ENABLE_SOUND_ALERTS` | `true` | Som global ligado |
| `alert_settings.sound_enabled` | ausente | Mantém o valor do `.env` |
| `profit_threshold` | ON, 1000/500 | Bipe de meta financeira |
| `loss_threshold` | ON, 500/1000 | Bipe de limite de perda |
| `margin_warning` | ON, 2000/1000 | Bipe único para margem baixa, negativa e recuperada |
| `new_position` | ON, 800/300 | Bipe de nova posição |
| `new_max_profit` | **OFF** | **Ignorado**: o som real usa a chave `max_profit` |
| `new_min_profit` | **OFF** | **Ignorado**: o som real usa a chave `min_profit` |
| `all_positions_closed` | **OFF** | Respeitado, mas não há chamador no runtime atual |
| `price_alert` | ausente | Fallback 1500/800, ligado |
| `indicator_critical/warning/info` | ausentes | Fallback ligado, mas scanner vazio |
| `tp_hit` / `sl_hit` | ausentes | Fallback ligado |
| `zero_cross_up/down` | ausentes | Fallback ligado |
| `economic_urgent/info` | ausentes | Fallback ligado |
| `smart_money_signal` | ausente | Fallback ligado, mas sinais desligados |

> Observação: o arquivo atual não contém as chaves `price_alert` e `indicator_*` previstas no default de `services/data_storage.py`; como o arquivo existe, o `setdefault("sound_settings", {})` não faz merge das chaves ausentes. Elas continuam funcionando por fallback.

### 4.3 API de configuração

| Método | Rota | Função |
|---|---|---|
| `GET` | `/api/alerts` | Devolve `sound_enabled`, `sound_settings`, histórico e alertas financeiros. |
| `PUT` | `/api/alerts/sound` | Liga/desliga o som global. |
| `PUT` | `/api/alerts/sound/{alert_type}` | Altera `enabled`, `frequency` (50–20000) e `duration` (50–10000) de um tipo. |
| `PUT` | `/api/alerts/financial/enabled` | Liga/desliga todos os alertas financeiros. |
| `POST` | `/api/alerts/financial` | Cria alerta financeiro com configuração de som própria. |
| `POST` | `/api/alerts/price` | Cria alerta de preço. |

Não foi encontrada uma rota de “testar som”. O frontend atual (`src/main.jsx`) também não possui a tela `AlertCenter`; as abas são apenas Console operacional, Análise, Alertas ICT/SMC e Contexto. A tela de configuração de som aparece em uma cópia antiga em `recovered-worktrees/codex-7b1e/src/main.jsx`, não no código ativo.

---

## 5. Gatilhos, cadências e comportamento

### 5.1 Loop de conta (a cada 1 s)

O `NotificationService._execute_cycle()` executa:

- **Margem negativa:** `check_negative_margin` reage apenas à transição de estado; cooldown de 60 s. Leitura `None` é ignorada para não gerar beep fantasma.
- **Margem baixa:** `check_margin_warning` entra no alerta abaixo de 200% e só rearma depois de subir acima de 210% (histerese de 10 p.p.); cooldown de 60 s.
- **Alertas financeiros:** `check_financial_alerts` compara o lucro atual com thresholds em valor absoluto ou percentual da equity. Cada alerta configurado dispara uma vez até a condição deixar de ser verdadeira.
- **Novas posições:** `check_new_positions` compara a contagem atual com a última vista e alerta os tickets excedentes.
- **Cross zero:** `check_profit_cross_zero` estabelece a primeira leitura como baseline silenciosa e usa cooldown de 60 s.
- **TP/SL:** `_check_tp_execution` consulta deals dos últimos 5 minutos a cada 5 s; o conjunto `_processed_tp_tickets` evita repetição.
- **Calendário econômico:** `check_upcoming_events` a cada 60 s. Evento de alto impacto a 55–65 min gera `economic_info`; a 10–20 min, somente com posições abertas, gera `economic_urgent`.
- **Indicadores:** teoricamente a cada 60 s via `RealtimeScanner`, com dedupe de 5 min por símbolo+indicador. No runtime atual, porém, nenhum indicador é registrado no `IndicatorScanner`.
- **Smart Money:** varredura a cada 60 s, com dedupe/cooldown próprios do `SmartMoneyAutomation`; depende de `ENABLE_SIGNALS`.

### 5.2 Alertas de preço

`PriceAlertService.check_price_alerts()` suporta:

- `above`: preço atual ≥ preço-alvo;
- `below`: preço atual ≤ preço-alvo;
- `equals`: tolerância de 0,1% ou 0,0001;
- `cross`: exige leitura anterior e detecta cruzamento nos dois sentidos.

O alerta é marcado como `triggered` e não repete até ser resetado. O caminho principal no runtime é o `NotificationService` (a cada 2 s). O `RealtimeScanner` também tenta verificar, mas recebeu `AlertService` no lugar de `PriceAlertService` em `operational_runtime.py`; essa chamada falha silenciosamente e é registrada apenas em `debug`.

### 5.3 Indicadores

`IndicatorScanner._trigger_alert()` escolhe o som pela severidade:

- `CRITICAL` → `indicator_critical` (1500/500)
- `WARNING` → `indicator_warning` (1200/300)
- `INFO` → `indicator_info` (1000/200)

O dedupe é por `symbol:indicator_name` e tipo de alerta, com cooldown de 300 s. No entanto, o runtime ativo cria o scanner **sem registrar nenhum indicador**; a versão legada do Streamlit registra divergências M15/H1/H4. Portanto, neste ambiente os sons de indicador não devem ocorrer.

### 5.4 Smart Money

`SmartMoneyAutomation.alert_new_signal()` usa:

- BUY: 1500 Hz / 800 ms;
- SELL: 1000 Hz / 800 ms;
- alert_type `smart_money_signal`.

Além do som, envia desktop e ntfy. Neste ambiente `ENABLE_SIGNALS=false`, então o caminho não é exercitado.

### 5.5 ICT/SMC — sem som

O `Notifier` do `services/ict/alert_worker.py` monta apenas:

- `DesktopNotificationProvider`;
- `NtfyNotificationProvider` (se `NTFY_ENABLED` e `NTFY_TOPIC`).

Não há `SoundNotificationProvider` nesse worker. Os tipos `ZONE_CREATED`, `SETUP_READY`, `PRICE_APPROACHING`, `PRICE_IN_ZONE`, `PRICE_AT_CE`, `SWEEP_DETECTED`, `MSS_CONFIRMED`, `ZONE_INVALIDATED` e `KILLZONE_OPEN` são, portanto, silenciosos.

---

## 6. Sons “silenciosos” ou não conectados

| Evento | Comportamento |
|---|---|
| Alertas ICT/SMC | Desktop + ntfy, sem som. |
| `session_transition` | Apenas `add_alert` (histórico); não toca som. |
| `alert_position_closed` | Apenas notificação desktop; não toca som. |
| `alert_profit_threshold` | Método existe e chamaria som, mas não tem chamador no código atual. |
| `all_positions_closed` | Só é chamado no legado `trade_automation.py`; no worker atual não há chamador. |
| `alert_new_signal` | Só ocorre se `ENABLE_SIGNALS=true`; desligado neste ambiente. |
| `indicator_*` | Só ocorrem se houver indicador registrado; o runtime atual não registra. |
| `profit_cross_0` | Padrão existe, mas nenhum caminho o utiliza. |
| `default` | Bloqueado pelo guard do `send_sound_alert`. |

---

## 7. Achados e riscos (auditoria original)

> **Histórico:** os itens 1–3, 5–8 e 16 foram corrigidos ou removidos conforme a seção 0.3. Permanecem como registro da análise.

### Alta prioridade

1. **Configuração de máximo/mínimo não desliga o som.**
   - `data/alerts_config.json` usa `new_max_profit` e `new_min_profit`.
   - `AlertService` envia `SOUND_MAX_PROFIT = "max_profit"` e `SOUND_MIN_PROFIT = "min_profit"`.
   - Como a chave não coincide, o `enabled: false` é ignorado. Na prática, os dois sons continuam ativos.

2. **Cross zero também tem chave divergente.**
   - A UI antiga grava `profit_cross_zero_up`/`profit_cross_zero_down`.
   - O som real usa `zero_cross_up`/`zero_cross_down`.
   - Qualquer tentativa de desligar ou ajustar esses dois tipos pela UI/API com o nome antigo não terá efeito.

3. **Um único `margin_warning` cobre três eventos diferentes.**
   - Margem baixa, margem negativa e margem recuperada usam a mesma chave.
   - A configuração 2000/1000 sobrescreve os valores 3000/1000 (negativa) e 1200/500 (recuperada).
   - Não é possível desligar ou diferenciar “margem negativa” de “margem recuperada” sem alterar código.

4. **Frequência/duração personalizadas não funcionam nos padrões melódicos.**
   - `max_profit`, `min_profit`, `zero_cross_up/down`, `tp_hit` e `sl_hit` executam sequência fixa.
   - A API/UI permite editar `frequency` e `duration` desses tipos, mas o provider ignora esses valores. O usuário acha que configurou algo que não terá efeito.

### Média prioridade

5. **Cobertura de configuração incompleta.**
   - Só existem chaves para 7–8 tipos no arquivo/UI, mas o catálogo tem 18 tipos.
   - `smart_money_signal`, `tp_hit`, `sl_hit`, `economic_urgent`, `economic_info`, `price_alert` e `indicator_*` não aparecem na tela antiga.
   - No frontend atual não há tela nenhuma de som.

6. **Indicadores não registrados no runtime atual.**
   - `IndicatorScanner` é criado, mas `register()` nunca é chamado em `operational_runtime.py`.
   - Os três sons de indicador são, hoje, código não exercitado.

7. **Injeção incorreta no `RealtimeScanner`.**
   - `operational_runtime.py` passa `price_alert_service=alerts` (o `AlertService`) em vez de `price_alerts` (o `PriceAlertService`).
   - O caminho de alerta de preço do scanner falha em `AttributeError` silencioso; o `NotificationService` ainda cobre o caso principal, mas há duplicidade de responsabilidade e perda de robustez.

8. **Novas posições no startup podem gerar rajada.**
   - `AlertService.last_position_count` começa em 0.
   - Se o worker iniciar com posições abertas, todas podem ser tratadas como “novas” no primeiro snapshot. O histórico mostra rajadas de `new_position`; o throttle de 1 s limita os bipes, mas não o histórico.
   - Isso também explica parte dos 82 eventos `new_position` na amostra de histórico.

9. **Throttle global de 1 s pode descartar alertas legítimos.**
   - O limite é do provider inteiro, não por tipo.
   - Em uma sequência de margem + nova posição + cross zero, só o primeiro som toca; os demais são descartados sem registro de “não tocado”.

10. **`winsound.Beep` é síncrono e bloqueante.**
    - O padrão mais longo (`min_profit`) leva ~1,1 s.
    - Ele roda na thread de alertas; em rajadas, pode atrasar o ciclo de monitoramento. Não há fila assíncrona.

11. **Som somente no Windows.**
    - Em Linux/macOS o provider retorna `False` e registra erro; não há fallback.

12. **Histórico não comprova reprodução.**
    - `alert_history.json` registra o evento mesmo quando o som está desligado, o tipo está desabilitado, o throttle descartou ou o `winsound` falhou.
    - Não existe campo `sound_played`, então não é possível auditar se o operador realmente ouviu.

### Baixa prioridade

13. **Configuração relida do disco a cada som.**
    - `send_sound_alert` chama `load_alerts_config()` em toda emissão. É simples, mas gera I/O e pequena janela de corrida com gravações da API.

14. **API aceita qualquer `alert_type`.**
    - O limite é 64 caracteres; não há validação contra o catálogo. Isso permite criar chaves órfãs que nunca serão usadas.

15. **Sem cobertura de testes dos padrões.**
    - `tests/test_sound_alerts.py` cobre apenas baseline e cooldown de cross zero; não valida sequências, chaves, override de configuração nem throttle.

16. **Código legado confuso.**
    - `profit_cross_0`, `alert_profit_threshold`, o botão “Test Sound Alert” do Streamlit e chamadas em `legacy/.../trade_automation.py` não representam o comportamento atual.

---

## 8. Recomendações

1. **Unificar as chaves de evento** em um mapa único, por exemplo:
   - `new_max_profit` → `max_profit`
   - `new_min_profit` → `min_profit`
   - `profit_cross_zero_up` → `zero_cross_up`
   - `profit_cross_zero_down` → `zero_cross_down`

   O mapa deve ser usado tanto pelo `AlertService` quanto pela API/UI.

2. **Separar os eventos de margem** em `margin_warning`, `negative_margin` e `margin_recovered`, cada um com som e chave próprios.

3. **Ou aplicar `frequency`/`duration` aos padrões melódicos, ou esconder/desabilitar esses campos na UI** para tipos que usam sequência fixa. O comportamento atual induz o operador ao erro.

4. **Criar a tela de configuração de som no frontend atual**, listando todos os 18 tipos, com botão “testar” e indicação de quais são padrão fixo.

5. **Registrar os indicadores** no `IndicatorScanner` ou remover os três tipos de som do catálogo até que exista um indicador real.

6. **Corrigir a injeção** `price_alert_service=price_alerts` em `OperationalRuntime.create()`.

7. **Semear `last_position_count`** com a contagem do primeiro snapshot válido para não tratar posições pré-existentes como novas.

8. **Adicionar fila/thread dedicada para som**, com throttle por tipo e registro de `sound_played`/`sound_suppressed_reason`.

9. **Adicionar fallback** para plataformas sem `winsound` (ou documentar explicitamente que o recurso é Windows-only).

10. **Ampliar os testes** para:
    - cada chave do catálogo;
    - override de `enabled`, `frequency` e `duration`;
    - throttle global;
    - descasamento de chaves (regressão);
    - comportamento de primeira leitura e startup com posições abertas.

---

## 9. Evidência do histórico atual

Amostra de `data/alert_history.json` (arquivo limitado aos 200 eventos mais recentes):

| Tipo | Eventos |
|---|---:|
| `new_position` | 82 |
| `new_max_profit` | 60 |
| `new_min_profit` | 30 |
| `profit_cross_zero_down` | 10 |
| `profit_cross_zero_up` | 9 |
| `negative_margin` | 4 |
| `margin_recovered` | 3 |
| `margin_warning` | 2 |
| **Total** | **200** |

Período: 21/10/2026 19:51 → 22/10/2026 22:31 (horário de Nova York, conforme `TimeService`).

> O histórico mostra **eventos**, não necessariamente sons reproduzidos. Em especial, `new_max_profit` e `new_min_profit` aparecem apesar de a configuração dizer `false`, o que reforça o descasamento de chaves descrito na seção 7. O throttle de 1 s e o `enabled` do provider podem ter impedido parte dos bipes.

---

## 10. Apêndice — código legado / cópias

Os caminhos abaixo **não são o runtime atual**, mas contêm chamadas sonoras que podem confundir buscas no repositório:

- `legacy/streamlit-dashboard/services/trade_automation.py`
  - `loss_threshold` (500/1000)
  - `profit_threshold` (1000/500)
  - `zero_cross_up`/`zero_cross_down`
  - `tp_hit` ou `loss_threshold`
- `legacy/streamlit-dashboard/app.py`
  - botão “Test Sound Alert” chama `send_sound_alert(1000, 500, "default")`; no código atual esse tipo é bloqueado pelo guard.
- `recovered-worktrees/codex-7b1e/`
  - duplicata antiga de `trade_automation.py`, `operational_runtime.py`, `api/main.py` e `src/main.jsx` (inclui a tela `AlertCenter`).
- `recovered-worktrees/codex-7b1e/src/main.jsx`
  - usa as chaves antigas `profit_cross_zero_up/down` e `new_max_profit/new_min_profit`.

Nenhum desses caminhos é iniciado por `run_dashboard.bat`; o launcher atual sobe worker operacional, API, worker ICT, calendário e Vite.
