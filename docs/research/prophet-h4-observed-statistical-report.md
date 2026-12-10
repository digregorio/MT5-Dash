# Relatório estatístico completo — Prophet H4 observacional Pepperstone

**Versão:** observacional v2  
**Avaliação:** `evaluation-20261205T181134207553Z`  
**Estado:** concluída; holdout aberto uma vez; artefatos preservados sem reavaliação  
**Veredito:** XAUUSD e NAS100 — `insufficient_evidence`  
**Uso permitido:** pesquisa offline. Não autoriza sombra, dashboard, ICT, ordens, banco operacional ou runtime.

## 1. Resumo executivo

O ensaio mede se o Prophet prevê melhor que referências simples a amplitude relativa da próxima barra H4. A hipótese foi testada separadamente para XAUUSD e NAS100. No holdout, o Prophet teve skill pontual positiva contra o baseline campeão `seasonal_median` nos dois ativos: **2,68%** em XAUUSD e **3,53%** em NAS100. Isso, isoladamente, não é evidência suficiente:

- Em **XAUUSD**, o limite inferior bootstrap contra o baseline campeão foi −1,67%; além disso, os limites inferiores não foram positivos contra todas as referências. O ganho pontual existiu, mas não passou o critério estatístico pré-registrado.
- Em **NAS100**, o limite inferior contra `seasonal_median` foi −15,80%, e o Prophet teve MAE maior que `ewma010`, `mean20` e `median20`. O ganho frente à referência campeã de desenvolvimento não se generalizou para os demais baselines.
- As bandas nominais de 80% tiveram cobertura observada de **83,72%** em XAUUSD e **75,57%** em NAS100, ambas na faixa nominal de 72–88%. O interval score do Prophet foi melhor que a melhor referência em XAUUSD e pior em NAS100.
- O classificador manteve ambos como `insufficient_evidence`, pois o conjunto é **observacional, não confirmatório**: não há denominador independente de slots programados nem histórico observado de chegada/revisão das barras. A série não permite afirmar a cobertura real do mercado/feed ou a disponibilidade causal operacional.

**Conclusão prática:** os resultados pontuais são promissores apenas de forma limitada para XAUUSD e desfavoráveis/inconsistentes para NAS100; nenhum deles demonstra a vantagem robusta exigida. Não há liberação para sombra.

## 2. Pergunta, alvo e unidade estatística

Para cada origem `t`, o alvo é a amplitude percentual da barra-alvo observada:

```text
y(t+1) = 100 × (high(t+1) − low(t+1)) / close(t)
```

O MAE é expresso em **pontos percentuais do fechamento anterior**. O modelo prevê amplitude, não direção, níveis de preço, retorno, P/L ou risco. Os dois ativos são hipóteses distintas; não foi calculada uma métrica combinada.

Na via observacional, o destino é a próxima barra de uma sequência contígua aceita pela política de intervalos observados, não um calendário independente de cotações. A base do OHLC Bid/Last não está registrada (`MT5_OHLC_basis_unrecorded`). Os timestamps `open_at_utc`/`close_at_utc` foram consumidos como serializados, sem reaplicar UTC+2/+3. A disponibilidade foi reconstruída como o fechamento (`reconstructed_as_of`), não observada em logs de ingestão.

## 3. Fonte, partições e tamanhos

Fonte congelada: snapshot local `mt5-snapshot-20251205`, identificado pelo usuário como feed Pepperstone. Ativos: `XAUUSD` e `NAS100`, timeframe H4. Não foram completados OHLC, combinados feeds ou usados valores sintéticos.

| Partição UTC | Intervalo inclusivo / exclusivo | Duração |
|---|---|---:|
| Aquecimento | 2025-11-17 00:00 → 2026-05-18 00:00 | 26 semanas |
| Desenvolvimento | 2026-05-18 00:00 → 2026-08-10 00:00 | 12 semanas |
| Holdout final | 2026-08-10 00:00 → 2026-11-30 00:00 | 16 semanas |

| Ativo | Barras observadas no snapshot | Pares contínuos após preparação | Barras aquecimento / desenvolvimento / holdout | Pares desenvolvimento congelados | Pares holdout pontuados |
|---|---:|---:|---:|---:|---:|
| XAUUSD | 1.602 | 1.600 | 762 / 360 / 480 | 359 | 479 |
| NAS100 | 1.606 | 1.604 | 766 / 360 / 480 | 359 | 479 |

Há uma transição ambígua por ativo no snapshot. As partições têm 100% de cobertura **estrutural em relação aos arquivos derivados** (762/762, 360/360 e 480/480 em XAUUSD; 766/766, 360/360 e 480/480 em NAS100). Cada holdout tem 480 barras observadas, mas apenas 479 pares origem-alvo avaliáveis. A exclusão comum registrada foi `no_scheduled_target:2026-11-27T20:00:00+00:00`, sem salto para uma barra posterior.

> Essa razão estrutural não é cobertura de calendário de mercado. Sem agenda independente e completa de sessões de cotação/barra para cada símbolo, não se pode contar fechamentos programados versus barras ausentes.

## 4. Congelamento e modelos

A seleção foi feita só no desenvolvimento (359 pares por ativo); depois o holdout de 16 semanas foi avaliado uma vez.

| Ativo | Prophet congelado | Baseline campeão de desenvolvimento | Limite de treino observado no freeze |
|---|---|---|---:|
| XAUUSD | `prophet_005_dw2` | `seasonal_median` | 1.119 linhas |
| NAS100 | `prophet_001_dw2` | `seasonal_median` | 1.123 linhas |

As quatro variantes Prophet avaliadas no desenvolvimento foram `prophet_001_off`, `prophet_005_off`, `prophet_001_dw2` e `prophet_005_dw2`. `001`/`005` representam `changepoint_prior_scale` 0,01/0,05; `off` desliga sazonalidades explícitas; `dw2` usa sazonalidades diárias e semanais explícitas de ordem 2. Em cada origem do holdout, o ajuste walk-forward foi expansivo e causal segundo os horários reconstruídos.

Referências pontuais: `last`, `mean20`, `median20`, `ewma010` (alpha 0,10) e `seasonal_median` (mesmo dia da semana/slot em até 84 dias, com fallback). O campeão permaneceu congelado como `seasonal_median` por ter o menor MAE no desenvolvimento.

As bandas nominais de 80% foram calibradas no desenvolvimento por quantis empíricos 10%/90% dos resíduos, separadamente por modelo e ativo, com limites inferiores não negativos. São bandas empíricas calibradas, não intervalos nativos nem garantia probabilística.

## 5. Resultado principal do holdout

Skill é `1 − MAE(Prophet)/MAE(baseline)`; positivo favorece Prophet, negativo favorece o baseline. A coluna bootstrap apresenta os quantis 2,5%–97,5% da distribuição de skill reamostrada em blocos móveis de duas semanas. O critério pré-registrado de evidência/promocão usa especialmente o limite inferior unilateral e exige limite inferior > 0 contra **cada** baseline.

### 5.1 XAUUSD

| Referência | MAE do baseline | Skill Prophet | Quantis bootstrap 2,5%–97,5% | Limite inferior > 0? |
|---|---:|---:|---:|---|
| `last` | 0,4070 | +28,86% | +23,32% a +35,96% | Sim |
| `mean20` | 0,3111 | +6,94% | +0,98% a +13,68% | Sim |
| `median20` | 0,3016 | +4,00% | −1,56% a +10,95% | Não |
| `ewma010` | 0,3080 | +5,97% | −0,70% a +13,41% | Não |
| `seasonal_median` (campeão) | 0,2975 | **+2,68%** | **−1,67% a +5,99%** | **Não** |

MAE Prophet: **0,2896**. Viés médio (previsão − observado): **−0,0653**. Resultado pontual positivo contra todas as cinco referências, mas não houve limite inferior bootstrap positivo contra `median20`, `ewma010` nem o campeão sazonal. Portanto, falha o critério de evidência por interseção.

### 5.2 NAS100

| Referência | MAE do baseline | Skill Prophet | Quantis bootstrap 2,5%–97,5% | Limite inferior > 0? |
|---|---:|---:|---:|---|
| `last` | 0,4049 | +12,54% | −1,33% a +25,55% | Não |
| `mean20` | 0,3239 | −9,34% | −26,82% a +4,99% | Não |
| `median20` | 0,3149 | −12,47% | −28,55% a +2,39% | Não |
| `ewma010` | 0,3213 | −10,22% | −26,37% a +3,72% | Não |
| `seasonal_median` (campeão) | 0,3671 | **+3,53%** | **−15,80% a +14,08%** | **Não** |

MAE Prophet: **0,3542**. Viés médio (previsão − observado): **−0,0447**. Embora o skill contra o campeão sazonal seja positivo, Prophet perdeu para `mean20`, `median20` e `ewma010`; nenhuma comparação teve limite inferior bootstrap positivo.

## 6. Intervalos de previsão

Cobertura calculada inclusivamente (`lo ≤ observado ≤ hi`). O interval score é o Winkler para nível nominal de 80% (`largura + 10 × penalidade de cada lado`); menor é melhor. A referência de comparação reportada pelo avaliador é a menor média entre as bandas dos cinco baselines.

| Ativo | Cobertura Prophet | Largura média Prophet | Interval score Prophet | Melhor score de referência | Comparação |
|---|---:|---:|---:|---:|---|
| XAUUSD | 83,72% (401/479) | 1,0358 | 1,4295 | 1,4627 (`median20`) | Prophet melhor em 0,0333 |
| NAS100 | 75,57% (362/479) | 0,9249 | 1,8334 | 1,7254 (`median20`) | Prophet pior em 0,1080 |

As coberturas estão dentro da faixa de guarda pré-registrada (72–88%). A condição de score, contudo, só é satisfeita por XAUUSD. A banda aceitável não reverte a falta de evidência para erro pontual ou a limitação de proveniência observacional.

## 7. Estabilidade temporal e regimes

### 7.1 Skill por metades de oito semanas

| Ativo | Referência | Semanas 1–8 | Semanas 9–16 |
|---|---|---:|---:|
| XAUUSD | `seasonal_median` | −0,69% | +5,40% |
| NAS100 | `seasonal_median` | −19,71% | +15,08% |

O gate requer skill estritamente positivo nas duas metades contra o campeão. Nenhum ativo satisfaz esse gate. Em XAUUSD a primeira metade ficou ligeiramente negativa; em NAS100 a diferença entre metades é grande, sinalizando forte instabilidade temporal.

### 7.2 Skill por regime

Regime alto/baixo foi definido pela mediana dos últimos 20 alvos conhecidos em cada origem, comparada ao limiar congelado no desenvolvimento. Os números abaixo são skill de MAE por regime contra cada referência; valores negativos favorecem o baseline.

| Ativo | Regime | N | `last` | `mean20` | `median20` | `ewma010` | `seasonal_median` |
|---|---|---:|---:|---:|---:|---:|---:|
| XAUUSD | Alto | 238 | +27,71% | +7,82% | +3,23% | +6,25% | +3,86% |
| XAUUSD | Baixo | 241 | +30,10% | +5,93% | +4,86% | +5,67% | +1,32% |
| NAS100 | Alto | 126 | +17,44% | −2,13% | −6,46% | −4,48% | +18,95% |
| NAS100 | Baixo | 353 | +8,28% | −15,72% | −17,66% | −15,16% | −13,32% |

Ambos os ativos têm pelo menos 50 observações em cada regime. NAS100 apresenta skill negativo contra todas as referências no regime baixo. XAUUSD teve skill pontual positivo nos dois regimes contra o campeão, mas isso não elimina a incerteza bootstrap nem o resultado da primeira metade temporal.

## 8. Sensibilidade do bootstrap

O bootstrap principal usa blocos móveis de duas semanas, 10.000 réplicas, `PCG64(20261205)`, amostragem pareada e quantis lineares. Como sensibilidade, foram calculados blocos de uma e três semanas. A tabela mostra somente o limite inferior de 2,5% em percentagem; nenhum baseline abaixo de zero dá suporte positivo robusto.

| Ativo | Referência | 1 semana | 2 semanas (principal) | 3 semanas |
|---|---|---:|---:|---:|
| XAUUSD | `last` | +22,98% | +23,32% | +24,29% |
| XAUUSD | `mean20` | +1,01% | +0,98% | +1,17% |
| XAUUSD | `median20` | −2,20% | −1,56% | −0,91% |
| XAUUSD | `ewma010` | −0,60% | −0,70% | −0,43% |
| XAUUSD | `seasonal_median` | −1,61% | −1,67% | −1,72% |
| NAS100 | `last` | −0,05% | −1,33% | −2,02% |
| NAS100 | `mean20` | −24,43% | −26,82% | −29,54% |
| NAS100 | `median20` | −27,14% | −28,55% | −31,01% |
| NAS100 | `ewma010` | −23,95% | −26,37% | −28,59% |
| NAS100 | `seasonal_median` | −9,26% | −15,80% | −18,09% |

Conclusão de sensibilidade: as conclusões para as comparações fracas não dependem de um único tamanho de bloco. Em XAUUSD, `seasonal_median`, `median20` e `ewma010` permanecem com limites inferiores negativos nos três tamanhos. Em NAS100, os limites contra o campeão sazonal são negativos e pioram com blocos maiores; comparações contra `mean20`, `median20` e `ewma010` também são amplamente negativas.

## 9. Portas de decisão e vereditos

O protocolo confirmatório requer, entre outras salvaguardas: amostras mínimas por fase, cobertura de pelo menos 98% de barras esperadas em cada partição, pelo menos 250 pares no teste, 16 semanas e 50 pares por regime; skill de pelo menos 5% e limite inferior > 0 contra cada baseline; skill positivo nas duas metades contra o campeão; nenhum regime abaixo de −5% contra o campeão; cobertura 72–88%; e interval score não pior que a melhor referência. Além das portas quantitativas, a promoção a sombra exige proveniência confirmatória e depois um período de sombra prospectiva com chegada/geração UTC reais.

| Porta | XAUUSD | NAS100 |
|---|---|---|
| Holdout: pares / semanas | 479 / 16 | 479 / 16 |
| Falhas de ajuste exigidas | 0 | 0 |
| Skill contra campeão ≥ 5% | Não: 2,68% | Não: 3,53% |
| Limite inferior > 0 contra todos os baselines | Não | Não |
| Skill positivo nas duas metades contra campeão | Não | Não |
| Nenhum regime abaixo de −5% contra campeão | Sim (skill positivo em ambos) | Não (regime baixo −13,32%) |
| Banda: cobertura 72–88% | Sim | Sim |
| Interval score ≤ melhor referência | Sim | Não |
| Proveniência confirmatória da sequência | Não | Não |
| **Veredito publicado** | **`insufficient_evidence`** | **`insufficient_evidence`** |

O status observacional é conservador por construção: mesmo que as portas numéricas passassem, uma sequência observada sem calendário independente e sem horário histórico de disponibilidade não se torna `eligible_for_shadow`.

## 10. Integridade, reprodutibilidade e limitações

- Os resultados vêm dos artefatos congelados sob `data/research/prophet_h4/`; o holdout não foi recalibrado ou reaberto para esta redação.
- O diretório de avaliação registra hashes SHA-256 em `manifest.json`; os artefatos foram submetidos à auditoria independente, que na execução anterior reportou `ok=True`, sem razões.
- O arquivo `evaluation-20261205T181134207553Z/report.md` conserva o título legado `Prophet H4 confirmatory evaluation`, mas os status internos e o manifesto declaram `mode=observational`, e o motivo é `observed_sequence_not_confirmatory`. Este documento usa a classificação correta e não altera o artefato auditado.
- A série é de uma captura finita. A contagem/cobertura estrutural derivada das próprias barras não revela sessões de cotação históricas omitidas, feriados/encerramentos especiais ausentes ou atrasos/revisões de feed.
- A base de preço MT5 Bid/Last não foi registrada; não se reaplicou conversão de fuso horário. A disponibilidade em fechamento é reconstruída, não observada.
- XAUUSD e NAS100 permanecem duas hipóteses isoladas; não se generaliza para outros metais, índices, feeds, horizontes ou períodos.
- Skill/MAE e interval scores são métricas preditivas da amplitude. Não são evidência de direção, lucratividade ou adequação a decisões de negociação.

## 11. Referências auditáveis

| Artefato | Caminho relativo ao repositório | SHA-256 |
|---|---|---|
| Pré-registro observacional | `data/research/prophet_h4/imports/pepperstone-h4-observed-v2/preregistration.json` | `429181d279e205c737b62d4281bb78e048a35d63fe0627e8a5504d5ef254357c` |
| Reconciliação observacional | `data/research/prophet_h4/imports/pepperstone-h4-observed-v2/observed_reconciliation.json` | `446fbab588e41f5e9c9a81ca4d8faf7e3ed716a0f4a7fa04dcd1743ffa1e4f8c` |
| Manifesto da avaliação | `data/research/prophet_h4/runs/pepperstone-h4-observed-v2/evaluation-20261205T181134207553Z/manifest.json` | `c4b5771129fa92251976664ac58d7ce4cafa20d36f107aaeeb4c3b817f4062f5` |
| Dados de desenvolvimento | `data/research/prophet_h4/runs/pepperstone-h4-observed-v2/evaluation-20261205T181134207553Z/development.json` | `2c68b95d3785fbb10c4aec5d409f9cd2be720c26b40ae27cf84f4fa37039e7d4` |
| Métricas completas | `data/research/prophet_h4/runs/pepperstone-h4-observed-v2/evaluation-20261205T181134207553Z/metrics.json` | `04ff20a1792f55d9b739385c7145403776bbc57aa75051cb4aac9549ee6a72ba` |
| Predições e resultados por origem | `data/research/prophet_h4/runs/pepperstone-h4-observed-v2/evaluation-20261205T181134207553Z/predictions.csv` | `81d1b82beec16c303a119ba63bd4e4ee65d098ed1e8bfa6b8dfbdfb1522a8b95` |
| Cobertura estrutural e exclusões | `data/research/prophet_h4/runs/pepperstone-h4-observed-v2/evaluation-20261205T181134207553Z/coverage.json` | `76ef4192878069d66cfde316816e5c411fb35a13165bc1dadcd395d7ddeef889` |
| Congelamento de desenvolvimento usado na avaliação | `data/research/prophet_h4/runs/pepperstone-h4-observed-v2/evaluation-20261205T181134207553Z/freeze.json` | `1fd6203dd5c0d7b28f2a3e7a4f88745b179e371fcc8ae2bfabc658b8a467642c` |
| Relatório interno do artefato | `data/research/prophet_h4/runs/pepperstone-h4-observed-v2/evaluation-20261205T181134207553Z/report.md` | `6b677069d4412a0d32056e645d5f27829e16a27a9446e63bb4620b58441e134b` |

O relatório consolidado de proveniência e contexto está em [`prophet-h4-pepperstone-report.md`](prophet-h4-pepperstone-report.md). A especificação quantitativa está em [`2026-12-05-prophet-h4-evaluation-protocol.md`](../superpowers/specs/2026-12-05-prophet-h4-evaluation-protocol.md).
