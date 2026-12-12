# DST-shadow — captura operacional e guards de intents

**Data:** 2026-12-10  
**Estado:** aprovado em 2026-12-10

## 1. Objetivo

Religar o experimento shadow sem alterar o comportamento live. A captura deve receber todo evento produzido pelo ledger, inclusive fechamento cujo feed/toast está deliberadamente desligado, sempre em banco separado e fail-open.

## 2. Hook mínimo

No ciclo de cada símbolo, em `services/ict/alert_worker.py`:

1. `before = checkpoint(self._dst_tracker, symbol, timeframe)` antes de `process_bars`;
2. `events = self._dst_ledger().process_bars(...)` preservando o retorno;
3. `capture_from_worker(self, symbol=..., timeframe=..., bars=bars, signals=sigs, before=before, events=events)` antes de `_retry_dst_intents()`.

A ordem preserva prefixo, eventos opened/closed e retentativa. A flag default `DST_SHADOW_FILTERS_ENABLED=false` não produz I/O. O caminho existente de manifesto, validação de banco separado e tratamento de erros é reutilizado sem duplicação.

O `else` morto após o `continue` de fechamento será removido sem alterar mensagens nem status.

## 3. Aceite após `6b6f1f7`

Testes de integração no worker provarão:

- abertura e fechamento chegam ao shadow;
- ledger fecha normalmente;
- fechamento não emite feed/toast e vira `suppressed/dst_closed_alerts_disabled`;
- abertura preserva seu alerta;
- falha injetada na captura não altera ledger, alertas nem retry;
- disabled não abre banco e manifesto inválido não quebra o ciclo;
- retry posterior não duplica eventos por identidade.

## 4. `intent_inputs` e stubs

Dois testes confirmarão o bug original já corrigido: stub real carrega `time` e `intent_inputs` tolera ausência sem `KeyError`.

Para `open_sig` sem `time`, a decisão segura será **não gerar intent acionável nem chamar provider**: retornar `actionable=False`, `enabled=False`, `mode="shadow"`, demais campos `None`. O ledger pode registrar o evento, mas o retry o expira; demais símbolos continuam processados. Nenhum alerta é inventado para timestamp ausente.

## 5. Drex hermético

`test_reviewer_uses_actual_drex_version` recebe `METATRADER_DASH_AI4_API_KEY=sk-test` via `monkeypatch.setenv`, mantendo o mock de `review_idea` e bloqueio de rede. Não haverá skip nem remoção do gate como se Drex funcionasse sem provider.

## 6. Fora de escopo

Sem ativação default do shadow, enforcement de filtros, alteração de estratégia, novo banco operacional, alteração de resultados históricos ou reintrodução do alerta de fechamento removido pelo usuário.
