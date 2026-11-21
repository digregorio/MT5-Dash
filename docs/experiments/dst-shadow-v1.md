# DST shadow v1

Coleta opt-in, sem vetar alertas/trades nem alterar Drex. DEMA(200) e
Supertrend(12, 3.0) permanecem iguais. O manifesto congela universo, datas e
regras. Spread, custos, slippage e fills reais não estão modelados.

Em development, a inspeção somente leitura (sem R) encontrou 177 entradas;
chop marcou 51, spike 18 e a união 58. As medianas de flips, ATR relativo e
distância DEMA em ATR foram 2, 1,0612 e 2,1425; p90: 3, 1,4729 e 4,5910.
SPOTBRENT não tinha barras M15 no recorte. A inspeção não usou exatamente a
janela móvel do worker; as contagens justificam os limiares, não mostram edge.
O hash original e as datas estão no manifesto; detalhes de cobertura estão no
plano. Flips e ATR relativo são proxies, não KSTS. O spike-proof do KSTS muda
flips no gerador de sinais, não apenas a aceitação de entradas.

## Procedimento operacional

Os comandos abaixo são somente leitura para `data/ops.sqlite`; apenas o
arquivo separado `data/dst-shadow-v1.sqlite` e o diretório de saída são
gravados. Executar `prepare` antes do início do holdout, habilitar a coleta
somente com autorização operacional e não alterar o gate Drex.

```powershell
python scripts/evaluate_dst_shadow.py inspect-development --ops-db data/ops.sqlite --manifest docs/experiments/dst-shadow-v1.manifest.json --output-dir data/dst-shadow-v1/development
python scripts/evaluate_dst_shadow.py prepare --ops-db data/ops.sqlite --experiment-db data/dst-shadow-v1.sqlite --manifest docs/experiments/dst-shadow-v1.manifest.json --as-of 2026-11-22T00:00:00 --output-dir data/dst-shadow-v1/preparation
$env:DST_SHADOW_FILTERS_ENABLED = "true"
# Reiniciar o worker pelo procedimento existente, sem alterar o gate Drex.
# Somente depois do endpoint de holdout mais 48 horas de tolerância:
python scripts/evaluate_dst_shadow.py report --ops-db data/ops.sqlite --experiment-db data/dst-shadow-v1.sqlite --manifest docs/experiments/dst-shadow-v1.manifest.json --as-of 2026-12-23T00:00:00 --output-dir data/dst-shadow-v1/holdout
```

Para desabilitar a coleta, remova a variável do processo e reinicie o worker
conforme o procedimento existente:

```powershell
Remove-Item Env:DST_SHADOW_FILTERS_ENABLED
```

O relatório é descritivo e usa o baseline reconciliado de trades fechados.
Trades abertos, cruzamentos de fronteira, clocks inválidos, capturas ausentes
e resultados de replay são reportados separadamente. Custos, spread,
slippage e fills reais continuam não modelados; nenhum relatório autoriza
promoção automática ou alteração do DST em produção.

## Verificação registrada

Em 20/11/2026, a suíte focada de shadow/DST e integrações relacionadas foi
executada com:

```powershell
python -m pytest tests/test_dst_shadow_filters.py tests/test_dst_shadow_store.py tests/test_dst_shadow_capture.py tests/test_dst_shadow_replay.py tests/test_dst_shadow_analysis.py tests/test_dst_shadow_cli.py tests/test_dema_supertrend.py tests/test_dema_supertrend_tracker.py tests/test_dst_gate_context.py tests/test_dst_durable_history.py tests/test_dst_alert_audit.py tests/test_dst_history_endpoint.py tests/test_ict_alert_worker.py -q
```

Resultado: **148 passed**. A suíte completa `python -m pytest tests -q` também
foi executada: **1007 passed, 3 skipped, 3 failed**. As três falhas são
preexistentes e fora do escopo deste experimento: o double de alerta sem
`_flush_extreme_alerts` em `test_operation_cycle_reset.py` e as duas
expectativas de TP com swap em `test_tp_calculator_cash_sensitivity.py`.
Nenhuma chamada de bridge, LLM ou rede real foi usada.

### Verificação atual do worktree

Em 21/11/2026, a suíte completa foi executada no worktree `feature/dst-shadow-v1`,
sobre o commit `0bfe79f` com as alterações locais presentes no momento da
execução:

```powershell
python -m pytest tests -q
```

Resultado: **1030 passed, 3 skipped**. Este resultado cobre as alterações
locais de correção do relatório CLI, consistência do snapshot SQLite do painel,
validação de payloads malformados e as correções locais de TP/testes; não
significa que essas alterações estejam commitadas.
