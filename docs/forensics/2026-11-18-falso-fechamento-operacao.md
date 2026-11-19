# Falso "Operação encerrada — prejuízo" às 05:04 (2026-11-18)

Investigação do alerta recebido às **05:04** informando prejuízo e fechamento de
operações quando **nenhuma posição foi fechada**. Inclui o que a tentativa
anterior de correção fez e por que não resolveu.

Nenhuma ordem foi enviada e nenhum processo foi reiniciado durante esta
investigação.

## Veredito

O alerta foi construído **inteiramente com estado obsoleto** a partir de uma
leitura de posições que **falhou** (timeout de 3 s do MT5). O código sabia que a
leitura era inválida — está no log — mas a decisão de "conta ficou flat" não foi
bloqueada, porque:

1. `MT5Service._last_positions_snapshot_valid` era **um único booleano
   compartilhado por todas as threads**, então uma leitura bem-sucedida de outra
   thread validava a leitura falha que o `NotificationService` estava segurando;
2. uma lista vazia de posições era aceita como "conta flat" **sem confronto com
   a leitura da conta**, que no mesmo ciclo reportava `profit = -26.31` e
   `margin = 102.76` — ou seja, 16 posições abertas.

As 16 posições continuavam abertas 25 s depois. O número `-25.06` do alerta é o
P/L flutuante da última leitura **válida** (05:03:36), e `46.67 / 11 trades` é o
resultado do fechamento **real** das 02:58.

## Linha do tempo (horário local, Europe/Berlin)

| Instante | Evidência | Leitura |
|---|---|---|
| 02:58:06 | `trade_journal.json`: 11 posições `BTCUST.cfd` com `exit_time_utc = 2026-11-18T01:58:06Z` | fechamento **real** |
| 02:58:09 | `All positions closed: 11 position(s), P/L 46.67 (profit), day 46.67` | alerta correto; fixa `_day_realized_profit=46.67`, `_day_realized_trades=11` |
| 03:50:29 | abre a posição `3038689826` (`BTCUST.cfd` Sell 0.01) | conta passa a **16 posições** |
| 03:50:33 | `ops.sqlite/snapshots`: 16 posições | |
| 05:03:36.875 | `ops.sqlite/snapshots`: 16 posições, soma do flutuante **-25.06** | última leitura **válida** → `_last_positions_profit = -25.06`, `last_position_count = 16` |
| 05:04:28,842 | `NotificationService Circuit mt5: closed -> open` | circuito do MT5 abre |
| 05:04:29,235 | `NotificationService MT5 call to _get_positions_task timed out after 3.0s` | a leitura **falhou** |
| 05:04:29,445 | `get_positions timed out — treating as invalid snapshot, not flat` | o próprio serviço registra que **não** é flat |
| 05:04:29.559 | `ops.sqlite/snapshots`: **0 posições**, profit da conta **-26.31** | par contraditório persistido na curva |
| 05:04:31,713 | `[Desktop] Notification sent: 📉 Operação encerrada — prejuízo` | **alerta falso** |
| 05:04:32,999 | `sound[dashboard] all_positions_closed_loss: played` | som |
| 05:04:33,014 | `All positions closed: 16 position(s), P/L -25.06 (loss), day 46.67` | números 100% obsoletos |
| 05:04:54.042 | `ops.sqlite/snapshots`: **as mesmas 16 posições**, soma -24.17 | **nada foi fechado** |

De onde veio cada número do alerta:

- `16 posições` = `last_position_count`, congelado em 05:03:36;
- `-25.06` = `_last_positions_profit` (P/L **flutuante** de 05:03:36), usado pelo
  fallback `closed_profit = _cycle_closed_profit if closed_count else _last_positions_profit`
  porque `closed_count` era 0;
- `day 46.67 (11 trades)` = resultado do fechamento real das 02:58.

## Causa-raiz

### 1. O flag de validade não pertencia à leitura

`NotificationService._execute_cycle` decide a transição aberto→flat por
`count = 0 if positions.empty else len(positions)` e o único guarda era
`self._is_valid_positions_snapshot()`, que lê o booleano **global**
`MT5Service._last_positions_snapshot_valid`. Esse booleano descreve a última
leitura de **qualquer** thread, não o frame que o chamador está segurando.
Poll (`OperationalPoller`), safety, comandos e notificação compartilham a mesma
instância de `MT5Service`.

Prova de que o flag virou `True` depois de ter sido marcado `False`: o
`_update_trade_journal`, que lê o **mesmo** flag ~2 s antes, viu `False` — caso
contrário teria finalizado os 16 tickets e `closed_count` seria 16, e o alerta
mostraria o resultado **realizado**, não o flutuante `-25.06`. O flag foi
`False` em 05:04:29,445 e `True` na checagem da transição.

Reprodução determinística (código antes da correção): com o flag `True` e um
frame vazio, `check_new_positions(0, <vazio>, closed_profit=-25.06)` é chamado —
o alerta falso. Com o flag `False`, não é chamado.

### 2. Lista vazia aceita como flat sem confronto com a conta

No mesmo ciclo, `account_info` dizia `profit = -26.31` e `margin = 102.76`.
Uma conta genuinamente flat reporta ~0 de flutuante e ~0 de margem. Não havia
nenhuma verificação de consistência entre as duas leituras.

### Fator contribuinte (não é a causa)

A contenção do dono único do MT5 (fila serializada) produziu timeouts em série
naquele minuto — o circuito abriu 3 vezes entre 05:04:03 e 05:04:28. A revisão
de 17/11 (`docs/forensics/2026-11-17-tp-fix-review.md`, ALTA-2) já apontava
amplificação de chamadas MT5. Sem os timeouts não haveria leitura falha; sem os
dois defeitos acima, a leitura falha não viraria alerta.

## O que a tentativa anterior fez e por que não funcionou

A tentativa anterior é o commit **`0679e40`** (2026-11-18 01:38,
"feat(alerts): lembrete de saque pelo resultado da operação + frentes
acumuladas"). No `notification_service.py` ele:

- trocou `current_profit = account_info.get('profit', 0.0) if account_info else 0.0`
  por `account_info.get('profit') if account_info else None`;
- passou a pular `_check_profit_cross_zero` quando `current_profit is None`;
- fez `_check_profit_cross_zero` ignorar `None` e `0` exatos;
- adicionou o teste `test_account_timeout_does_not_crash_notification_cycle`.

Isso corrigiu o **canal irmão**: o "Profit Turned Red" fantasma a `$0.00` quando
o `account_info` dava timeout. Falhou por dois motivos independentes:

1. **Corrigiu o sintoma irmão, não o defeito.** O canal de **posições** manteve
   exatamente o mesmo defeito — leitura desconhecida tratada como valor real
   (vazio = flat). `_is_valid_positions_snapshot()`, o fallback
   `_last_positions_profit` e o guarda da transição estão inalterados desde
   `8e1bd83` (2026-10-24).
2. **Nunca foi carregado.** O worker (`PID 6504`) subiu em **2026-11-17
   04:51:37** e continua no ar. Prova direta no log: ele imprime
   `withdrawal reminder scheduled in 1h (day profit 46.67)`, mensagem que só
   existe **antes** de `0679e40`; o código atual imprime
   `withdrawal reminder scheduled: N alert(s), last at X min`. Ou seja,
   `0679e40` (01:38) e `6cea041` (04:50) estão no disco mas **não** na memória.
   O mesmo vale para a API (`PID 25028`) e os demais workers.

## Recorrência

O mesmo "flat fantasma" aparece na tabela `snapshots` (0 posições com
`|profit| > 1`):

| Instante | profit da conta |
|---|---|
| 2026-11-17 02:12:25 | -1.33 |
| 2026-11-17 02:42:05 | -3.15 |
| 2026-11-17 07:56:24 | -20.97 |
| 2026-11-17 08:43:16 | -10.20 |
| 2026-11-18 05:04:29 | -26.31 |
| 2026-11-18 05:14:57 | -19.49 |

Houve 8 timeouts de posições no `NotificationService`; em 05:14:57 a leitura
falhou de novo e o snapshot fantasma foi gravado, mas o flag permaneceu `False`
e **não** houve alerta — o guarda funcionou por sorte. O alerta das 09:13:21
(0,44 s depois de outro timeout, sem fechamento correspondente no journal)
também é suspeito.

## Correção aplicada

### `services/mt5_service.py`

A validade passou a ser **por thread** (`_mark_positions_snapshot` +
`threading.local`). Cada chamador enxerga o resultado da **sua** leitura; a
leitura bem-sucedida de outra thread não valida mais o frame alheio. O atributo
`_last_positions_snapshot_valid` continua sendo atualizado como "última leitura
de qualquer thread", apenas para introspecção.

### `services/notification_service.py`

- `positions_valid` é capturado **junto da leitura** e usado na transição, no
  journal e na persistência do snapshot;
- `_account_confirms_flat` rejeita um frame vazio que contradiz a conta
  (tolerância de 0,01 em `profit` e `margin`; leitura ausente **não** confirma
  flat — falha fechada);
- `_save_trade_snapshot_throttled` não persiste mais leitura inválida (era o que
  gravava o ponto fantasma de 0 posições na curva);
- `_update_trade_journal` aceita a validade explícita, eliminando a segunda
  leitura do flag global.

### Testes

`tests/test_phantom_flat_alert.py` — 7 testes de regressão: timeout não anuncia
flat; frame vazio que contradiz a conta não anuncia flat (o caso das 05:04);
conta confirmadamente flat **ainda** anuncia; leitura de conta desconhecida não
confirma flat; leitura inválida não é persistida; frame inválido não finaliza
tickets no journal; validade é por thread.

Suíte completa: **915 passed, 3 skipped**.

Efeito prático no caso real: o ciclo das 05:04 seria pulado; o alerta só sairia
num ciclo posterior em que a conta confirma flat — e nesse ponto o journal já
finalizou os tickets, então a mensagem carrega o resultado **realizado** em vez
do P/L flutuante obsoleto.

## Pendências (decisão do operador)

1. **Reiniciar worker e API** para carregar `0679e40` + `6cea041` + esta
   correção. Nada foi reiniciado nesta investigação.
2. **Política opcional:** exigir `closed_count` (confirmação do journal) para
   anunciar "operação encerrada". Hoje o fallback `_last_positions_profit` ainda
   permite um alerta com P/L flutuante quando o journal não finalizou; com o
   novo guarda isso só pode ocorrer num ciclo confirmadamente flat, mas o número
   exibido ainda pode ser o último flutuante em vez do realizado.
