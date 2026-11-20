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
