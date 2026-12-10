# ICT — Recorte proximal de order blocks: plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Medir se aprofundar a entrada `limit` em OBs altos melhora a expectativa líquida por oportunidade sem alterar o motor ICT operacional.

**Architecture:** Um experimento offline lê oportunidades congeladas geradas pelo replay causal e reaproveita `ideas.evaluate()` para simular dois braços desde a detecção. Um relatório pareado separa efeito de execução, perda de fills, censura e qualidade dos dados; nenhum resultado é publicado no dashboard ou aplicado ao worker.

**Tech Stack:** Python, pytest, NumPy para reamostragem e artefatos JSON. Sem dependências novas.

**Spec:** [Escopo específico deste experimento](#escopo-do-experimento) e [desenho de pesquisa histórica](../specs/2026-12-01-historical-research-design.md), §§ 8–12, para fidelidade, janelas e custos. Este plano não depende de uma infraestrutura `services/research/` que ainda não esteja disponível e aprovada.

## Global Constraints

- Proposta para aprovação; não autoriza implementação, aquisição real ou mudança live. Fixar a base de código e os hashes dos inputs antes da campanha real.
- Somente `limit`, ideias M15 com OB primário, H4 como contexto causal. M5 é resolução de barras, não um segundo braço de entrada. Excluir FVG, breakers e outros timeframes da conclusão primária.
- Não modificar `engine.py`, `order_blocks()`, `ideas.py`, `ICT_ENGINE_CONFIG`, IDs, mitigação, score, calibração, API ou notificações. Sem cópia de código do VOB, MT5, SQLite operacional ou escrita em `ict_ideas`.
- Sem `hyperopt`: a variante, o corte temporal e os custos são fixados antes de consultar o holdout. Fixture sintético prova comportamento; não é evidência econômica.
- Se não houver dataset congelado, política de relógio demonstrada para o feed, cobertura auditada e custos de base/stress, o trabalho pode entregar testes e diagnóstico bruto, mas o resultado para decisão é `inconclusivo`.

## Escopo do experimento

**Abordagens consideradas.** Alterar o detector deixaria o teste dependente de mudanças de geometria, IDs e seleção de setups. Reutilizar `exit_experiments.py` como está começa pelo preenchimento já observado, exclui oportunidades sem fill e grava no store. A opção recomendada é **replay pareado da entrada sobre as mesmas ideias congeladas**, em módulo de pesquisa separado.

**População.** Usar a primeira detecção de cada ideia de replay M15 cujo OB seja a zona primária, já elegível pelo motor atual, com `zone.top - zone.bottom > levels.atr`. Congelar `idea_id`, instante de detecção, OB, direção, ATR usado para os níveis (referência MSS), entrada original, stop e primeiro alvo. Capturar as ideias antes de qualquer filtro por fill ou outcome. Congelar configuração efetiva, universo (uma série por instrumento canônico), intervalos UTC, política de relógio, custos, hashes e cutoff. H4 deve estar fechado no instante de decisão. O enriquecimento posterior por confluência não redefine o par.

**Braços.** `original` usa os níveis congelados. `cap_1atr` preserva OB, distal, invalidação, stop, alvo e instante inicial; muda apenas `levels.entry_ref`: long `bottom + ATR`, short `top - ATR`. Arredondar em direção à borda distal para não exceder o cap, com incremento de preço explícito por instrumento. Caso não haja um preço negociável estritamente entre distal e entrada original, registrar variante inválida; não substituir silenciosamente pela entrada original. `min_rr`, escolha de alvo, desconto/OTE e progresso **não são reavaliados** nesta fase; ela não mede ideias que o motor rejeitou nem efeito de trocar alvo.

**Execução.** Reusar janela e comportamento `limit` nativos, incluindo alvo antes de fill, stop conservador no candle de fill e ausência de saída por alvo nesse mesmo candle. Reavaliar os braços desde a detecção, não desde `zone_entry` do baseline. Usar M5 quando a cobertura permite; registrar resolução/contingência M15 e que toque OHLC é proxy de fill, não evidência bid/ask. Cortar a trajetória no primeiro buraco de cobertura não explicado; nunca usar barras após cutoff nem fabricar fechamento. Para cada braço, distinguir `closed` (inclusive saída por tempo), `not_entered` comprovado, `censored` (inclui aberto no cutoff e cobertura insuficiente) e `invalid`. Só `not_entered` comprovado vale zero R e zero custo.

**Leitura.** O alvo primário é `Δ E[R líquido por oportunidade] = média(cap − original)` no holdout, com o mesmo denominador nos dois braços. O par só entra quando os dois R são conhecidos, incluindo zeros de não-fill; mostrar também o total elegível, contagens e motivos de pares incompletos. Atribuir cada **par** à semana UTC de detecção, inclusive quando não há entrada; usar reamostragem por semanas comuns aos braços e instrumentos. Mostrar fill, perdas/ganhos de fill, R por trade preenchido, saídas por tempo, custos e resultados por ativo/direção. Não misturar com M5 confirmado nem interpretar R como retorno de carteira.

**Decisão de pesquisa.** Proposta inicial: pelo menos 100 pares completos, 20 semanas com pares, 95% de reamostragens válidas e no máximo 5% de pares incompletos no holdout, por cenário. Qualidade de relógio/cobertura não demonstrada ou custo não atribuível a um trade preenchido sempre bloqueia uma conclusão, mesmo dentro dos 5%. Com esses requisitos, IC95% de Δ acima de zero em custos base e stress e E[R] líquido do cap positivo nos dois cenários → `favorável`; IC inteiramente abaixo de zero no cenário base → `desfavorável`; demais casos → `inconclusivo`. Um resultado favorável só abre revisão humana para a etapa seguinte, nunca promoção.

## Mapa de arquivos

| Arquivo | Responsabilidade |
|---|---|
| `services/ict/ob_entry_experiment.py` (novo) | Geometria, avaliação de par e custos; funções puras, não importadas pelo worker. |
| `services/ict/ob_entry_report.py` (novo) | Campanha sobre inputs congelados, denominadores, IC pareado e exportação explícita. |
| `tests/test_ict_ob_entry_experiment.py` (novo) | Long/short, mercado sintético, paridade nativa, gaps, não-fill e custos. |
| `tests/test_ict_ob_entry_report.py` (novo) | Corte temporal, pares, incerteza, qualidade e isolamento do runner. |
| `docs/superpowers/plans/2026-12-05-ict-ob-proximal-cap.md` | Protocolo, comandos e gates de aceite. |

## Review Focus

- Instrumento com grade grossa ou preço fora da grade não fabrica um braço elegível (T1).
- Alvo atingido sem fill e lacuna antes do possível fill não recebem o mesmo status (T1).
- Par originalmente não preenchido permanece na população, sem depender de `zone_entry` do baseline (T1/T2).
- A mesma oportunidade não vira duas observações ao trocar de braço ou ao aparecer no limite temporal (T2).
- Aparente melhora por perda de cobertura, risco menor ou custo ausente não passa o gate de decisão (T1/T2).

## Task 1 — Simular o par desde a detecção

**Files:** Criar `services/ict/ob_entry_experiment.py` e `tests/test_ict_ob_entry_experiment.py`. Ler `services/ict/ideas.py:169-202,345-423` e `services/ict/backfill.py:115-175`; não editá-los.

**Interfaces:** `entry_for_cap(idea: dict, *, tick_size: float) -> float | None`; `evaluate_pair(idea: dict, m15: list[dict], m5: list[dict], *, tick_size: float, cutoff: datetime) -> PairResult`; `net_r(gross_r: float, *, entry: float, stop: float, roundtrip_price: float) -> float`. `PairResult` contém `opportunity_id`, `symbol`, `detected_at`, `direction`, `original`, `cap_1atr`; cada braço tem `status`, `entry`, `stop`, `target`, `gross_r`, `reason`, `fill_interval`, `exit_interval` e `resolution_interval` (limites UTC compatíveis com as barras observadas; `None` quando indisponível). Não converter o horário de abertura da barra em instante exato de fill. Datas de campanha são UTC-aware; a ponte para timestamps no formato nativo é explícita, fixa para a campanha e validada antes da avaliação.

- [x] Escrever `test_cap_mirrors_long_and_short` e `test_coarse_tick_rejects_variant`: zona `[100,104]`, ATR `2`, stop `99`, alvo `110`, tick `0,25` → entrada `102`; espelho em `100`: `[96,100]`, stop `101`, alvo `90` → entrada `98`. Stop/alvo/ideia original idênticos antes e depois. Tick `4` no primeiro caso → `None`, sem fallback.
- [x] Escrever `test_baseline_matches_native_limit`, `test_cap_can_miss_fill`, `test_gap_and_open_are_not_no_fill` e `test_cost_scales_with_risk`: candle anterior à detecção não preenche; candle pós-detecção com mínima `103` preenche só o original; alvo de `110` alcançado em barra posterior sem tocar `102` → cap `not_entered` se caminho completo, `censored` se faltar barra antes; fill seguido de cutoff antes do desfecho também é `censored`. Incluir par em que o alvo chega sem fill **nos dois braços**. Com custo em preço `0,30`, risco `5` debita `0,06R`, risco `3` debita `0,10R`.
- [x] Rodar `py -3 -m pytest tests/test_ict_ob_entry_experiment.py -q`; esperar RED pela ausência do contrato novo.
- [x] Implementar as funções e os resultados acima. Usar decimal ou unidades de tick no arredondamento. Reusar `ideas.evaluate()` sobre cópias independentes, com as mesmas barras de cada caminho, prefixo de cobertura verificável e sem compartilhar estado resolvido entre os braços. Aceitar `not_entered` apenas quando a expiração do limite ou a chegada ao alvo sem fill for observável no trecho íntegro. Sem calendário auditado, tratar descontinuidade como falta de cobertura, não como mercado fechado. `net_r` recebe custo de ida e volta em preço, sem somar o `0,05R` operacional; carregamento, quando aplicável, integra o custo em preço.
- [x] Rodar `py -3 -m pytest tests/test_ict_ob_entry_experiment.py tests/test_ict_ideas.py tests/test_ict_ideas_coverage_regressions.py -q`; esperar zero falhas. Commit de execução, se autorizado: `feat(ict): simulate paired OB limit entries offline`.

## Task 2 — Relatório pareado, holdout e gate de qualidade

**Files:** Criar `services/ict/ob_entry_report.py` e `tests/test_ict_ob_entry_report.py`. Usar `PairResult` de T1. Não chamar as CLIs de `backfill`, `hyperopt` ou `exit_experiments`.

**Interfaces:** `run_campaign(manifest_path: Path, output_dir: Path) -> dict`; `summarize_pairs(pairs: list[PairResult], *, spec: CampaignSpec) -> dict`. `CampaignSpec` declara as séries primárias, hashes, intervalos de desenvolvimento e holdout `[start,end)`, embargo, cutoff de desfechos, qualidade/relógio, parâmetros fixos e custos por série/vigência para `base` e `stress`. `run_campaign` lê um pacote local de ideias de replay congeladas e barras; gera `campaign.json`, `pairs.jsonl` e `report.json` em destino novo, fora dos caminhos operacionais. Conferir hashes e negar destino com dados operacionais, sobrescrita ou links que escapem do destino permitido.

- [x] Escrever `test_opportunity_denominator_keeps_proven_no_fills`: dois pares completos com R líquidos `(0,60; 0)` e `(-1,06; 1,00)` para `(original; cap)`, mais um par censurado → `n_total=3`, `n_complete=2`, `delta_net_r=0,73`; relatório conta a perda de fill sem trocar o denominador. Escrever `test_missing_cost_does_not_pass_quality_gate`: cenário sem custo no braço preenchido → líquido desconhecido e `inconclusivo`, sem fallback para `0,05R`.
- [x] Escrever `test_temporal_boundaries_and_unique_pairs` e `test_campaign_repeatable_and_offline`: decisão no fim exclusivo do holdout fica fora; intervalo de fill que toca o fim exclusivo fica censurado; decisão de desenvolvimento com trajetória chegando ao holdout não pode ser usada para seleção; pares duplicados causam erro; agrupar pela detecção, não pelo dia do fill de cada braço. Usar fixture em `tmp_path`; duas execuções em destinos distintos têm conteúdo semântico igual; hash alterado e destino existente falham sem sobrescrita. Cobrir amostra/IC insuficientes com `test_small_sample_is_inconclusive` e censura acima de 5% com `test_censoring_blocks_favorable_result`, ainda que o efeito aparente seja positivo.
- [x] Rodar `py -3 -m pytest tests/test_ict_ob_entry_report.py -q`; esperar RED pela ausência do contrato novo.
- [x] Implementar o runner com inputs imutáveis e sem dependência de store/MT5. Gerar as ideias para a campanha usando a função pura `backfill.replay_symbol()` sobre dataset aprovado, em processo isolado, com config explícita e política de relógio congelada; exportar **todas** as ideias elegíveis antes de filtrar por resultado. Se já houver adaptador histórico aprovado, reutilizar seu export; se não houver export demonstrável, parar na fixture, sem inventar um coletor operacional neste plano.
- [x] Implementar resumos por amostra e cenário. No holdout usar decisão e qualquer fill avaliável dentro da janela; um possível fill que toca/cruza a fronteira fica censurado; saída pode usar apenas a cauda congelada. Cortar desenvolvimento antes do holdout com embargo e purga. Usar 2.000 reamostragens, seed `20261205`, percentis 2,5/97,5 e a grade de todas as semanas UTC que intersectam o holdout, inclusive vazias, atribuindo os pares pela detecção e usando os mesmos sorteios nos dois braços; Δ do sorteio é soma dos deltas / contagem de pares completos sorteados. Publicar protocolo/configuração, universo, motivos de exclusão, denominadores e `favorável`, `desfavorável` ou `inconclusivo`. Identificar inversão de sinal por ativo/direção e quantos pares mudaram fill; não vazar sinal de seleção para o holdout.
- [x] Rodar `py -3 -m pytest tests/test_ict_ob_entry_experiment.py tests/test_ict_ob_entry_report.py tests/test_ict_ideas.py tests/test_ict_ideas_coverage_regressions.py tests/test_ict_replay.py tests/test_ict_engine.py -q`; esperar zero falhas. Confirmar por diff que nenhum arquivo operacional mudou e por fixture que não houve escrita em SQLite. Commit de execução, se autorizado: `feat(ict): report paired OB holdout with costs`.

## Gates e fila posterior

1. **Agora:** aprovar este escopo. Implementar T1 e T2 com fixtures em ambiente isolado. A aprovação do plano não autoriza campanha contra o MT5 ou banco operacional.
2. **Campanha:** aprovar separadamente snapshot, relógio/offset histórico, cobertura, universo, janelas, incremento de preço e cenários de custo. Rodar a comparação congelada uma vez e revisar o relatório sem ativar configuração alguma. Se faltarem dados ou qualidade, entregar `inconclusivo`, não afrouxar regras retroativamente.
3. **Depois, se houver evidência:** abrir outro desenho para medir o efeito no motor completo (gates `min_rr`/progresso e nova escolha de alvo). A hipótese **vela do extremo vs. última oposta** também é outro teste: usar o range integral da vela selecionada em cada braço, sem combinar com o cap. Pode ser pesquisada separadamente, mas não faz parte deste primeiro lote. Qualquer mudança de detecção live exige `detection_mode`, versionamento e aprovação conforme a [fonte oficial do ICT](../../OFFICIAL_SOURCE_OF_TRUTH.md#ict--smc--fonte-canônica-da-aba-alertas).
4. **Melhorias independentes:** agrupamento por IoU só no gráfico se houver casos de caixas redundantes ocupando as vagas; manter ideia focada, IDs e quantidade de setups intactos. CE como diagnóstico se houver uso claro: distinguir toque, primeira chegada ao CE e invalidação, sem alterar a entrada nem `mitigated`. Dar a cada item seu próprio plano quando houver demanda.
5. **Fora da fila atual:** `Precise`/`Middle`/corpo como stop, volume direcional no score/revisor/alertas, `Bodies` no range operacional, VI/OG e integração integral do VOB. A métrica de volume alinhado fica como hipótese de ablação futura, não feature a persistir agora.

## Registro de execução — 2026-12-05

- Execução inline em worktree isolado `ict-ob-proximal-cap`; checkout principal e arquivos operacionais preservados. Nenhum commit, merge ou push foi criado.
- T1 e T2 implementadas somente com fixtures sintéticas e pacotes JSON locais. Nenhuma campanha histórica, aquisição MT5 ou abertura do SQLite operacional ocorreu.
- TDD: os contratos novos e as regressões de revisão foram observados em RED antes das correções. A suíte planejada terminou com **83 testes aprovados**.
- Três rodadas de revisão independente cobriram estado congelado, resolução de não-fill, semanas vazias, `entry_locked`, gaps depois do fill, paths e finitude numérica; todos os achados receberam regressão e correção.
- Para campanha real continuam como gates separados: fingerprint de código/dependências, snapshot/relógio/cobertura/custos aprovados e revisão de publicação atômica/TOCTOU se houver execução concorrente ou destino não confiável.
