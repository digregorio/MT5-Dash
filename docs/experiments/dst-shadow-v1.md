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
