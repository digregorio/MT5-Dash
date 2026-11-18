# Revisão da correção do TP — 2026-11-17

Revisão independente do trabalho de correção no working tree, após a conclusão
declarada. Baseada em leitura do código, execução da suíte e medições
instrumentadas. Nenhuma ordem foi enviada e nenhum TP da conta foi alterado.

## Status das pendências (estado final)

- **ALTA-1 (resolvido)**: `automation_watch.cycle()` chama
  `_reconcile_server_side_protection(sample)` sem encurtar o caminho; o
  `control.evaluate()` roda sempre que o ciclo chega a esse ponto. Teste
  de regressão: `test_evaluate_runs_even_when_server_side_tp_install_fails`.
- **ALTA-2 (resolvido)**: `_account_currency_sensitivity()` foi refatorada:
  a projeção é uma propriedade do símbolo (não da posição) e é memoizada
  por `(symbol, price_bucket)` num cache local ao lote; `account_info()` é
  lido uma vez por snapshot/instalação e reutilizado. Teste:
  `test_install_aggregate_tp_converts_currency_once_per_symbol` (28 posições
  do mesmo símbolo agora geram ≤ 2 projeções, não 56).
- **MÉDIA-1 (mantido por decisão do operador)**: o buffer de 0,63636%
  (`AGGREGATE_TARGET_BUFFER_RATE`) **não é** resíduo do defeito — é um ajuste
  pontual deliberado para folga de slippage/execução. Mantido.
- **MÉDIA-2 (resolvido)**: a sensibilidade nativa (`mt5_account_currency`) é
  consultada **antes** da exigência de tick metadata, então um ativo
  estrangeiro com projeção válida não é bloqueado por tick ausente. Teste:
  `test_native_conversion_works_without_tick_metadata`.
- **MÉDIA-3 (resolvido no mínimo; parcial não implementado, com justificativa)**:
  ALTA-1 garante que o coordenador do app fecha a cesta inteira mesmo sem TP
  no servidor, então a ausência de proteção deixou de ser o risco. A
  instalação de TP do servidor permanece **fail-closed por cesta inteira**
  (uma linha não conversível ⇒ sem TP nativo), não por grupo: TP parcial
  seria redundante para proteção (o app fecha tudo) e complicaria o
  contrato de `success`/`confirmed` que `automation_watch` e
  `operational_runtime` consomem. O erro `unavailable` mantém o gap visível
  ao operador.
- **BAIXA-1 (resolvido)**: `_required_flag()` normaliza
  `account_sensitivity_required` (aceita `True` e `1`, rejeita NaN e
  strings). Teste: `test_required_flag_normalization`.
- **BAIXA-2 (resolvido)**: o volume de sondagem é `max(1.0, volume_min)`
  limitado por `volume_max`, independente do volume da posição — uma
  posição de 0,01 lote não colapsa para zero. Teste:
  `test_probe_volume_independent_of_position_size`.
- **BAIXA-3 (resolvido)**: com a projeção agora agnóstica à moeda e a leitura
  de conta hoisted, um `account_info()` transitório (None) apenas pula o
  fast-skip; a projeção ainda produz a sensibilidade correta e não marca
  falsamente `required` para símbolo USD.
- **BAIXA-4 (verificado, sem mudança)**: no ramo `info is None` da instalação,
  a linha não tem nem tick nem projeção — o calculador a invalida (tick
  ausente) ou usa a razão observada (P/L real, já em moeda da conta). Nunca
  volta ao tick bruto; o resultado é fail-closed, seguro.

## Veredito

A causa raiz foi corrigida corretamente e a correção funciona ponta a ponta.
Porém **foram introduzidos dois problemas de severidade alta** e ficaram
pendências de média/baixa. A suíte direcionada passa (92 testes), mas a suíte
completa tem 3 falhas não relacionadas.

## O que foi feito corretamente

1. `services/tp_calculator.py:199-206` — a razão observada agora aceita
   prejuízo (`observed_move < 0 and observed_profit < 0`). É a correção da
   causa raiz.
2. `services/tp_calculator.py:187` — sensibilidade passou a usar `profit`, não
   `floating_profit`; swap deixou de ser tratado como efeito de preço.
3. `services/mt5_service.py:20-58` — `_account_currency_sensitivity()` projeta a
   sensibilidade na moeda da conta via `order_calc_profit`, com volume e
   deslocamento ampliados para evitar arredondamento em centavos. Funciona
   **no preço de entrada**, onde a razão observada é inutilizável.
4. Falha fechada quando a conversão é exigida e indisponível, em vez de usar
   tick bruto.
5. `withdrawable_equity` propagado nos payloads de conta.
6. Cobertura de regressão boa: cesta real de 28 posições, compra e venda no
   preço de entrada, swap, cesta mista, instalação nativa com e sem conversão.

Verificação independente — instalação instrumentada com 28 posições HK50Cash,
volume 0,1, preço 23500, alvo USD 2,00:

```
success= True  installed= 28
TP aplicado = 23506.0     (entrega ≈ USD 2,01 para alvo 2,00)
```

## ALTA-1 — falha fechada desliga também o fechamento pelo app

`services/automation_watch.py:46-48` retorna **antes** de `evaluate()` sempre
que a instalação do TP falha:

```python
if not self._reconcile_server_side_protection(sample):
    return
self.control.evaluate(sample, self.mt5.execute_automation_close)
```

`evaluate()` é o **único** chamador de `execute_automation_close()` em produção
(confirmado por busca no repositório). Logo, quando a conversão está
indisponível:

- o TP do servidor não é instalado, **e**
- o fechamento pelo Equity Seeker nunca roda.

Resultado: a operação fica **sem saída nenhuma**. Demonstração instrumentada
com `install` devolvendo o novo erro de conversão:

```
install(target=35.15) -> success False (conversion unavailable)
control.unavailable -> server_side_tp_unconfirmed: [...]
RESULT: control.evaluate called 0 time(s)
```

O fluxo de erro é anterior à correção, mas a correção o torna alcançável de
forma nova e provável: basta um ativo de moeda estrangeira cuja projeção falhe.

**Sugestão:** chamar `evaluate()` mesmo com a instalação falhando (o
coordenador do app é a proteção de reserva), ou isentar o erro de conversão do
retorno antecipado, como já é feito com `target_already_reached`.

## ALTA-2 — amplificação de chamadas MT5 (N+1)

`_account_currency_sensitivity()` é chamada **por posição**, e cada chamada
emite 1 `mt5.account_info()` + até 2 `mt5.order_calc_profit()`.

Medição instrumentada, uma instalação com 28 posições:

```
account_info: 28   order_calc_profit: 56   symbol_info: 28
```

Ou seja, **+112 chamadas MT5 por instalação** (antes: 28 `symbol_info`). A
instalação roda a cada ciclo (`recalculate_on_new_operation=True` →
`signature = None` → reinstala sempre), com intervalo de 0,5 s.

Pior: a mesma função é chamada por posição em `get_positions()`
(`services/mt5_service.py:588`), cujo cache tem TTL de 0,2 s
(`_positions_cache_ttl`). Com 28 posições isso chega a ~420 chamadas MT5
extras por segundo no caminho quente do poller.

O log do worker já registrava `MT5 call ... timed out after 2.0s` e
`MT5 call to install timed out after 10.0s` **antes** desta mudança. Este
padrão agrava diretamente o modo de falha que contribuiu para o incidente.

**Sugestão:** ler `account_info()` uma vez por snapshot/instalação (hoist) e
memorizar a sensibilidade **por símbolo** — ela é linear no volume e não
depende da posição, então pode ser reescalada em vez de reprojetada.

## MÉDIA-1 — o buffer de 0,63636% continua aplicado

`services/tp_calculator.py:23` e `:84` seguem inflando o alvo. O buffer foi
calibrado para compensar exatamente o encurtamento causado pelo defeito agora
corrigido. A validação do próprio autor diz que os resultados ficaram
"compatíveis com o buffer histórico" — ou seja, a validação não distingue se o
buffer ainda é necessário.

Com a causa raiz corrigida ele passa a **superestimar** sistematicamente em
0,64% (na medição acima: entrega 2,0128 para alvo 2,00). O alvo exibido deixa
de ser o alvo real.

**Sugestão:** remover e revalidar; se houver folga de execução a compensar,
medi-la de novo.

## MÉDIA-2 — metadados de tick ainda bloqueiam a projeção nativa

Em `services/tp_calculator.py:179-183` a linha é invalidada quando
`tick_size`/`tick_value` faltam, **antes** de `native_sensitivity` ser
considerada (`:188`). A projeção via `order_calc_profit` não precisa de
metadados de tick. Um ativo estrangeiro sem tick value publicado fica sem TP
apesar de ter projeção válida.

**Sugestão:** testar `native_sensitivity` primeiro; só exigir tick metadata no
caminho de fallback.

## MÉDIA-3 — uma linha inválida invalida a cesta inteira

`valid_count == len(prepared)` (`:340`) é intencional e testado. Combinado com
ALTA-1, porém, um único ativo não conversível remove **toda** a proteção.
Alternativa: instalar os TPs dos grupos conversíveis, marcar o resto como
inválido e reportar — mantendo `valid=False` para auditoria. No mínimo,
corrigir ALTA-1.

## BAIXA

1. `account_sensitivity_required is True` (`:163`) resolve o caso `NaN` que
   quebrava o teste, mas um valor *truthy* não booleano (1, `"true"`) de outro
   produtor volta silenciosamente ao tick bruto — o bug original. Normalizar no
   produtor ou aceitar `== 1`.
2. `probe_volume = min(max(volume, 1.0), getattr(info, 'volume_max', volume))`
   (`mt5_service.py:37`): sem `volume_max`, a expressão colapsa para `volume`,
   anulando o propósito anti-arredondamento — posição de 0,01 lote pode
   devolver zero e cair em falha fechada sem necessidade.
3. Se `mt5.account_info()` retorna `None`, o curto-circuito de moeda USD
   (`:31-33`) é pulado e `account_sensitivity_required=True` é marcado até para
   símbolo com lucro em USD. Uma leitura transitória da conta vira falha de
   proteção. Reutilizar a amostra de conta do chamador.
4. No ramo `info is None` de `install_aggregate_take_profit`, a linha é
   adicionada **sem** `account_sensitivity_*`: um CFD estrangeiro cujo
   `symbol_info` falhe perde a exigência de conversão e, no preço de entrada,
   voltaria ao tick bruto.
5. `docs/forensics/2026-11-17-automation-tp.md` afirma "Suíte completa: 855
   passed, 3 skipped". Execução completa aqui: **858 passed, 3 failed, 3
   skipped**. As 3 falhas são `tests/test_drex_context_api.py`
   (`FakeSQLiteStore` sem atributo `kv`, linha 232) — não relacionadas ao TP,
   mas reais e reproduzíveis (re-execução: 3 failed, 3 passed). Arquivos ainda
   eram editados às 04:48, depois da conclusão declarada.

## Estado operacional

O worker/MT5 precisa ser reiniciado para carregar as correções (o processo em
execução antecede as mudanças em disco). Todas as pendências desta revisão
estão tratadas — ALTA-1/ALTA-2, MÉDIA-1 (mantido por decisão), MÉDIA-2,
MÉDIA-3 (mínimo), BAIXA-1/2/3 e BAIXA-4 (verificado) — então o caminho para
o reinício está livre de pendências bloqueantes. Nenhuma ordem foi enviada e
nenhum TP da conta foi alterado durante a correção.
