# Plano priorizado das divergências — dificuldade × impacto medido

> **Data:** 23/10/2026, ~01:45 UTC. **Base:** `docs/PARITY_REGISTER.md` (66 páginas, D-01…D-55) e a verificação do relatório “o que é barato e o que realmente move o total”. **Escopo:** plano. Nenhuma correção foi aplicada e nenhum store foi gravado; a única mudança foi o texto de D-55 no registro (a causa dos stores regionais parados).
>
> **Medição:** em memória, sobre o store de 22/10, com as barras diárias de 22/10 excluídas (foram gravadas com a sessão aberta; §8 do registro) e o livro FXSSI congelado (`fixtures/crowd_reference/fxssi_book.json`). Referências: o print do Top Setups de 22/10 06:18 (04:18 UTC; 54 linhas × 18 colunas = 972 células), as capturas do Top Setups de 20/10 23:41 e 20/10 01:10, e as 25 capturas do Asset Scorecard de 22/10 20:19–20:28 (18:19 UTC). Horários de captura em hora local (UTC+2).
>
> Siglas: **TS** = Top Setups; **AS** = Asset Scorecard.

---

## 1. Resposta curta

1. **O maior ganho de dado pelo menor esforço é atualizar os 64 stores regionais.** Eles estão parados desde 18/10 14h UTC, e não só porque o worker morreu. O job `regional-releases` roda no start do worker e depois a cada 168 h, e pula quando a última varredura tem menos de 168 h. Na prática o atraso fica entre 7 e 14 dias: o worker de 22/10 pulou às 04:42 UTC e só varreria em 29/10. Hoje há **16 linhas vencidas sem actual em 15 chaves**. Um comando resolve hoje (0.1) e uma mudança pequena no worker resolve de vez (1.1). Efeito: a coluna CPI do TS vai de 26 para 37–44/54, e o refresh também alcança o Eco Strength, o Economic Calendar, os heatmaps e o Data Updates Log.
2. **A única regra que sobe o total sozinha é o limiar de ±2 do trend, de 0,5 % para 0,4 % (2.1).** O trend melhora nas três capturas (34→39, 28→38 e 30→33 de 54). Entre os itens dos níveis 0 a 2, é o único que aumenta linhas exatas: TS de 8 para 10/54 e AS de 5 para 8/25.
3. **Total certo não é paridade.** Dos 17 Scores que batem com o print de 06:18, só 8 são linhas certas célula a célula; os outros 9 batem porque dois erros se anulam. Se uma coluna inteira ficasse igual ao print, o Score subiria no máximo +2 (crowd), e com o CPI *cairia* 5. Por isso este plano conta o total em **linhas exatas** e trata Score/Total como efeito colateral.
4. **O pacote medido junto** (refresh regional + JP PCE + limiar do trend + confiança do consumidor da zona do euro) dá no AS **10/25 ativos exatos** (hoje 5), 290–291/306 marcas macro (283), ECO 20–21/25 (17), Technical 18/25 (14) e Total 10–11/25 (8). Sem a fonte nova de confiança do consumidor (4.1), o AS fica em 8/25 ativos exatos. No TS o pacote dá 796–803/972 células (777) e 10/54 linhas exatas (8). O Score do TS fica em 15–16/54 (hoje 17) porque os acertos por compensação somem.
5. **No status das páginas**, 9 páginas têm o dado no próprio export (tabela de acessibilidade, SVG ou fixture já extraído) e ainda não estão travadas. **3.1–3.4 travaram 8 delas em 23/10** (REF-15, REF-09, REF-48/53/54 e REF-30/33/47 — Dados P2/P5 → P1); resta REF-14 (3.5). Feitas todas, Dados vai de 45/10/4/0/7 para 54/8/4/0/0 (P1/P2/P3/P4/P5).

---

## 2. Como o impacto é medido

Cada item é avaliado em três eixos:

- **Dado:** células do TS contra o print de 06:18 (de 972) e marcas macro do AS contra as 25 capturas (de 306).
- **Total:** **linhas exatas**, isto é, linhas em que tudo bate. No TS são as 18 células (de 54 linhas). No AS são as 14 marcas macro, o Technical, o Sentiment e o Total (de 25 ativos). Score e Total certos aparecem como “exatas + compensadas”.
- **Página:** mudança do status de Dados no registro.

### 2.1 Por que corrigir dado quase não move o Score

O Score de uma linha é a soma de 18 marcas. Quando uma linha tem dois erros de sinais opostos, o Score bate por acaso, e corrigir um deles faz o Score deixar de bater. Hoje isso explica mais da metade dos acertos: 17 Scores certos = 8 linhas exatas + 9 compensadas.

Teto por coluna, no estado de hoje: quanto o total mudaria se uma coluna inteira ficasse igual ao print, com as outras como estão.

| coluna | células erradas /54 | Score do TS | Total do AS |
|---|---:|---:|---:|
| crowd | 19 | **+2** | não impressa por célula |
| trend | 20 | +1 | não impressa por célula |
| spmi | 16 | +1 | +1 |
| pce | 9 | +1 | 0 |
| mpmi | 16 | 0 | 0 |
| nfp, claims, adp, jolts | 0 | 0 | 0 |
| gdp, retail, urate | 2 cada | −1 cada | 0 |
| seasonality | 8 | −1 | não impressa por célula |
| rates | 22 | −2 | 0 |
| ppi | 9 | −2 | 0 |
| cot | 19 | −4 | não impressa por célula |
| cnsmr | 23 | −4 | −1 |
| cpi | 28 | **−5** | −2 |

Exemplos medidos (refresh regional + JP PCE + limiar do trend, contra o print de 06:18):

- **GB-POUND:** o refresh acerta o CPI, mas seasonality (+1 × −1) e rates (0 × +1) continuam errados. O Score, que batia por compensação, passa a +6 × +5.
- **UK100:** o CPI é acertado; crowd, cnsmr e rates continuam errados, e o Score fica +1 × +2.
- **USDCHF:** o limiar acerta o trend; cnsmr (−1 × 0) continua errado, e o Score fica −4 × −3.
- **CH-FRANC, AU-DOLLAR e DAX:** o trend era a única célula errada, e as três viram linhas exatas.

**Regra do plano:** uma correção é aceita ou rejeitada pelo dado (células e marcas) e pelas linhas exatas, nunca pelo Score. Uma regra que sobe o Score derrubando células está ajustando compensações.

### 2.2 Cenários medidos

**TS contra o print de 06:18**

| cenário | células /972 | Score /54 (exatas + compensadas) | Bias /54 |
|---|---:|---:|---:|
| S0 — hoje | 777 | 17 (8 + 9) | 36 |
| S1 — refresh regional, forecasts do store | 788 | 17 (8 + 9) | 37 |
| S1′ — refresh regional com o consenso impresso | 795 | 15 (8 + 7) | 36 |
| S2 — JP Household Spending como “PCE YoY” | 780 | 17 (8 + 9) | 35 |
| T — limiar do trend 0,4 % | 782 | 18 (10 + 8) | 37 |
| S1 + S2 + T | 796 | 16 (10 + 6) | 36 |
| S1′ + S2 + T | **803** | 15 (**10** + 5) | 35 |

**AS contra as 25 capturas**

| cenário | marcas macro /306 | ECO /25 | Technical /25 | Total /25 (exatos + compensados) |
|---|---:|---:|---:|---:|
| S0 — hoje | 283 | 17 | 14 | 8 (5 + 3) |
| S1 | 286 | 19 | 14 | 7 (5 + 2) |
| S1′ | 287 | 18 | 14 | 6 (5 + 1) |
| S2 | 285 | 17 | 14 | 8 (5 + 3) |
| S3 — confiança do consumidor da zona do euro (simulada) | 285 | 19 | 14 | 8 (6 + 2) |
| T | 283 | 17 | 18 | 10 (8 + 2) |
| S1 + S2 + T | 288 | 19 | 18 | 9 (8 + 1) |
| S1 + S2 + S3 + T | 290 | **21** | 18 | **11** (10 + 1) |
| S1′ + S2 + S3 + T | **291** | 20 | 18 | 10 (**10** + 0) |

Notas:

- **S1 × S1′.** S1 mantém o forecast do store, que falta em 5 das linhas preenchidas (UK PPI, CA CPI ×2, CA PPI, NZ CPI). S1′ usa o par actual/forecast impresso pelo fornecedor; esses valores vêm do investing.com, a mesma fonte do store (D-53), então S1′ é a estimativa realista do refresh. No TS, S1′ usa só releases até 21/10, porque o print é de 04:18 UTC de 22/10; no AS inclui o CA PPI de 22/10 (12:30 UTC).
- **S3** não é comparável com o print de 06:18: o flash de 22/10 é posterior a ele.
- **Ruído de medição.** O crowd dos 31 símbolos com book de opções (`config.OPTIONS_PROXY_MAP`, entre eles BITCOIN, PLATINUM e NATGAS) vem da cadeia ao vivo, que o harness não congela; quando a cadeia de um símbolo falha, o card cai para o livro de varejo. Em execuções seguidas isso mudou BITCOIN e PLATINUM, e o TS perdeu 1 célula. Os números acima são de execuções que reproduzem S0 (777), isto é, com o feed respondendo (item 1.9).

### 2.3 O que falta para mais linhas exatas

Depois de S1 + S2 + T, o TS tem 10 linhas exatas e **9 linhas a uma célula de ficar exatas**: trend em 3 (US-DOLLAR −1 × −2, SPX500 −2 × −1, BITCOIN +2 × −2), crowd em 3 (USOIL, PLATINUM, RUSSELL), cnsmr em 2 (AUDUSD +1 × +2 e USDCHF −1 × 0; nas duas, o clone só tem a perna USD, porque o store não tem confiança do consumidor de AU nem de CH) e spmi em 1 (NZ-DOLLAR). Nenhuma delas depende de rates nem da confiança do consumidor da zona do euro. Nas 21 linhas com 1 a 3 células erradas, as colunas que mais aparecem são cnsmr, rates e trend (7 linhas cada) e crowd (6).

---

## 3. Plano por dificuldade

Legenda: **★★** maior impacto do plano · **★** maior impacto do nível.

### Nível 0 — operacional (minutos, sem código)

Os dois itens gravam no seu store, por isso ficam com você.

**0.1 ★★ Refresh avulso dos releases regionais** — D-17, D-25, D-37, D-53, D-55

- **Comando:** `py -3 -m jobs.persist_releases`, sem `--only` (78 chaves: 14 US + 64 regionais, em lotes de 4 com pausa de 8 s). `--only` não serve: valida contra as 14 chaves US e rejeita as regionais (item 1.2).
- **O que preenche:** 16 linhas vencidas sem actual em 15 chaves: UK CPI e PPI (21/10), UK desemprego (20/10), CA CPI (19 e 21/10), CA PPI (22/10), NZ CPI (21/10), NZ Services PMI (18/10), CN GDP, varejo e desemprego (19/10), JP CPI (22/10), JP PMIs (23/10) e AU PMIs (22/10).
- **Dado:** TS +11 a +18 células, todas de CPI (a coluna vai de 26 para 37–44/54); AS +3 a +4 marcas, ECO +1 a +2.
- **Total:** nenhuma linha exata a mais. Score do TS 17 → 15–17 e Total do AS 8 → 6–7, por compensação (§2.1).
- **Fora dos scorecards (pelos valores impressos, não medido nas páginas):** o Eco Strength (REF-16) fecharia 3 dos 6 níveis de D-17 (GBP desemprego 4,7 e CPI 3,5; CAD CPI 3,1). O único `store-pending` do Economic Calendar (UK CPI de 21/10, REF-61) passa a ter actual. Parte das 7 linhas `vintage` dos heatmaps (D-25) e o Data Updates Log (REF-62) também mudam.
- **Risco:** o anti-bot do investing.com, que é a razão da cadência semanal. É uma execução só.
- **Executado em 23/10:** 78 chaves ok, 0 falhas; 15 das 16 linhas preenchidas (CA CPI de 21/10 segue sem actual na fonte). D-17 fechou 3 dos 6 níveis (GBP desemprego e CPI, CAD CPI) e abriu o do NZD; REF-61 resolvida (UK CPI 3,5 = o print); D-38/Economic calendar e o vintage do UK nos heatmaps mudaram; TS modo fixture: 629 → 640/972 células.

**0.2 Reiniciar o worker e a API** — §8, D-46, D-54

- **Comandos:** `py -3 -m jobs.refresh_worker`, e reiniciar a API da porta 8174, que roda código anterior a D-52/D-55.
- **Efeito:** regrava as 33 barras diárias de 22/10 com o fechamento e volta a atualizar releases US, COT, a tabela persistida do TS e o histórico de score.
- **Limite:** não resolve os regionais. Reiniciado agora, o job regional pula (a última varredura tem menos de 168 h) e só volta em 30/10 (item 1.1).
- **Executado em 23/10:** worker e API da 8174 reiniciados com o código novo (`/health` ok; `/api/assets/EURO/scorecard-pack` serve o índice como ele mesmo, D-52). O limite acima caiu com o 1.1: o job regional agora persegue linhas vencidas a cada 2 h.

### Nível 1 — baixa (até ~1 h cada: um arquivo e um teste)

**1.1 ★★ Varredura regional por calendário** — D-55

- **Onde:** `jobs/refresh_worker.py`. O job `regional-releases` passa a rodar a cada 2 h, como o `releases`. A varredura completa continua semanal pelo arquivo de relógio; entre duas varreduras, o job refresca só as chaves regionais com linha vencida sem actual. É o critério `pursuit`/`post_due_retry` da varredura US, com janela de 7 dias: as linhas CN estão vencidas há 95 h, fora das 72 h usadas para os EUA.
- **Impacto:** torna 0.1 permanente. Cada release regional entra em até 2 h, em vez de 7 a 14 dias. O custo típico é de 0 a 5 chaves por dia.
- **Executado em 23/10.**

**1.2 `--only` aceitar as chaves regionais** — D-55

- **Onde:** `jobs/persist_releases.py:108` valida contra `EVENT_IDS` (14 chaves US). Deve validar contra `all_indicator_specs()` (78). A docstring de `_regional_releases` fala em 68 chaves; são 64.
- **Impacto:** operacional; permite refrescar uma chave sem varrer as 78.
- **Executado em 23/10.**

**1.3 ★ Pins do modo fixture com corte de barras na data da captura** — D-04, §8

- **Onde:** os 3 testes que falham hoje (`tests/test_top_setups_captures.py::test_the_fixture_mode_measurement_against_the_22_10_capture` e dois de `tests/test_asset_scorecard_reference.py`) passam a ler só as barras anteriores à captura, como o `before=` do Technical Scanners (D-35).
- **Impacto:** a suíte volta a verde (hoje 675 passed, 3 failed). Com o corte, os 3 passam; isso foi conferido. É pré-requisito de toda mudança de regra, porque D-04 exige que cada regra mova os números do teste.
- **Executado em 23/10:** suíte 678/678 verde; os pins do modo fixture seguem as medições congeladas (TS 9/31/640/972 após 0.1+2.1+2.2).

**1.4 Teste que grava no store real**

- **Onde:** `tests/test_phase6_cot_wave2.py::test_persist_job_run_fixture_seeds_store` redireciona `_DAILY_DIR` e `_HISTORY_DIR`, mas não `STORE_DIR` nem o ingest log. Cada execução da suíte regrava `data/store/cot_history/*_XAUUSD.json` e acrescenta uma linha `fixture_seed` em `data/store/ingest_log.jsonl`.
- **Impacto:** integridade da fonte única.
- **Executado em 23/10:** `STORE_DIR` redirecionado com as barras; COT snapshots e `ingest_log.jsonl` caem no store do teste.

**1.5 `_last_cot` lê o relatório mais antigo** — D-38

- **Onde:** `api/others_service.py:518` usa `reports[-1]`. Os arquivos `legacy_` e `disaggregated_XAUUSD.json` vão do mais novo para o mais antigo (13/10 → 14/07), e `hp_XAUUSD.json` vai ao contrário. A correção é usar o maior `report_date`.
- **Impacto:** o Data Updates Log mostra o COT com 9 dias, não 100. O teste que trava o bug (`tests/test_others_service.py`, “age_days > 30”) e o texto de D-38 mudam junto.
- **Executado em 23/10:** `_last_cot` lê o maior `report_date` (relatório de 13/10, 9 dias); D-38 e o teste re-pinados (`age_days <= 14`).

**1.6 `newer` antes de `revised`** — D-25

- **Onde:** `api/economic_heatmap_service.py:280–285` marca como `revised` uma linha do store que é um release mais novo que o impresso.
- **Impacto:** 2 linhas (CA rank 1, NZ rank 3) passam de `revised` para `newer`; D-25 e D-27 precisam ser recontados.
- **Executado em 23/10:** 15 `revised` + 2 `newer` no overlay congelado; D-25 recontado e a separação está resolvida. D-27 não muda: a sobreposição do Economic Data não tem classe `newer` e segue em 0 `revised`.

**1.7 “2 Yr Yield” que é de 10 anos** — D-55

- **Onde:** `_LOCAL_SERIES` em `api/scorecard_service.py:821–826` serve `IRLTLT01*` (yield de longo prazo, 10 anos) sob o rótulo “2 Yr Yield (21 day SMA)” para AU, JP, EU e UK.
- **Impacto:** é um caso de mesmo nome, outro dado. A correção é nomear a série verdadeira na evidência ou retirar o fallback. Antes, é preciso medir a coluna rates, porque o fallback pode estar votando.
- **Executado em 23/10:** medido antes da mudança: **0 de 54** células citam `IRLTLT01` (a evidência já vem das taxas locais), então o fallback foi retirado — mudança neutra nos números.

**1.8 ★ Versionar a evidência** — D-50

- **Situação:** `fixtures/` tem 80 arquivos (1,2 MB) e só 1 versionado (`contracts/v1/README.md`). O `.gitignore:48` (`*.json`) ignora os goldens, e o registro e os planos estão fora do git.
- **Impacto:** todo P1 depende de um fixture que hoje não está no git. `pages/` (121 arquivos, 158 MB) pede uma decisão: versionar, usar LFS ou guardar um manifesto com hash.
- **Executado em 23/10:** exceção `!edgefinder-clone/fixtures/**/*.json` no `.gitignore` raiz (o HTML nunca foi ignorado); a decisão foi **versionar com manifesto**: `fixtures/pages_manifest.json` (121 arquivos, 165,9 MB, hashes) gerado por `scripts/pages_manifest.py`. D-50 resolvida.

**1.9 Congelar o crowd de opções no harness live** — D-12, D-45

- **Onde:** `scripts/tools/top_setups_diff.py --live` e `scripts/audit_asset_scorecard_parity.py` congelam o FXSSI, mas os 31 símbolos de `config.OPTIONS_PROXY_MAP` leem a cadeia de opções ao vivo e caem para o livro de varejo quando ela falha.
- **Impacto:** remove o ruído de ±1 célula entre execuções nas medições live citadas em D-04 e D-53.
- **Executado em 23/10:** mesmo padrão do FXSSI espelhado para o livro de opções (`scripts/snapshot_options_books.py`); os dois harnesses congelam os dois livros.

### Nível 2 — média-baixa (regras: meio dia cada, testadas nas 3 capturas)

**2.1 ★★ Limiar de ±2 do trend: 0,5 % → 0,4 %** — D-04, D-06, D-51, D-53

- **Onde:** `_trend_matrix_mark` (`api/scorecard_service.py`, ~linha 3436) dá ±2 quando a distância SMA3/SMA14 é de pelo menos `_TREND_VERY` (0,5 %). A mesma constante serve `_trend_verdict`, que compara um valor normalizado em outra escala. A mudança precisa de uma constante própria para a marca, sem tocar em `_trend_verdict`.
- **Evidência nas três capturas do TS** (trend /54 · Score /54 · células /972):

| limiar | 22/10 06:18 | 20/10 23:41 | 20/10 01:10 |
|---|---|---|---|
| 0,50 % (atual) | 34 · 17 · 777 | 28 · 11 · 785 | 30 · 10 · 786 |
| 0,45 % | 34 · 16 · 777 | 34 · 11 · 791 | 30 · 10 · 786 |
| **0,40 %** | **39 · 18 · 782** | **38 · 11 · 795** | **33 · 10 · 789** |
| 0,35 % | 38 · 18 · 781 | 38 · 12 · 795 | 33 · 9 · 789 |
| 0,30 % | 39 · 17 · 782 | 39 · 13 · 796 | 33 · 9 · 789 |

- **Distribuição:** o fornecedor imprime ±2 em 41, 42 e 46 das 54 linhas. O clone imprime ±2 em 27, 24 e 30 a 0,5 %, e em 38, 34 e 35 a 0,4 %. Entre 0,40 % e 0,50 % caem 26 linhas nas três capturas somadas, e o fornecedor imprime ±2 em 22 delas. Abaixo de 0,40 % há só 2 ou 3 linhas por captura, e o Score de 01:10 cai de 10 para 9; por isso o limiar proposto é 0,4 % e não 0,3 %.
- **Totais:** linhas exatas do TS 8 → 10 (06:18). No AS, ativos exatos 5 → 8, Total 8 → 10 e Technical 14 → 18. No modo fixture, que é o que a suíte trava, Score · Bias · células vão de 3 · 32 · 629 para 6 · 31 · 634, e o Technical do AS de 14 para 18.
- **Efeito colateral a registrar:** em D-53, a marca de trend do AS casa em 7/25 e passaria a 2/25, porque o AS vota ±1 (D-51); as palavras de trend (22/25) não mudam. O ganho do Technical do AS vem dessa mesma diferença estrutural (o ±2 do clone faz o papel de dois votos ±1 do fornecedor), então não conta como segunda prova da regra. A prova são as três capturas do TS.
- **Risco:** continua sendo calibração, porque o indicador exato não é publicado (D-06). Os 5 erros de sinal ficam, e o clone segue com menos ±2 que o fornecedor.
- **Re-pin:** `test_top_setups_captures` (3/32/629), os dois de `test_asset_scorecard_reference`, D-04 e D-53.
- **Executado em 23/10:** constante própria da marca a 0,4 % (`_trend_verdict` intacto). Confirmado nas três capturas (trend 34 → 39 na de 06:18); modo fixture: Score 3→9, Bias 32→31, células 629→640 (com 0.1 e 2.2); AS Technical 14→18 e trend_mark 7→2; live (audit 04:23): Technical 17, trend_mark 4. D-04, D-51 e D-53 recontados.

**2.2 JP Household Spending como “PCE YoY” do iene** — D-55

- **Onde:** `api/currency_marks.py` (`US_ONLY_LABELS`, `_leg_row`). PCE deixa de ser só dos EUA na perna JPY e passa a ler `JP Household Spending YoY`, que já está no store. A evidência da célula nomeia essa série, nunca “PCE”.
- **Evidência:** o fornecedor imprime −3,1 % × −3,5 % (08/10) sob “PCE YoY” em JP-YEN e NIKKEI; é o Household Spending japonês (D-55).
- **Impacto:** TS +3 células (JP-YEN, NIKKEI, USDJPY) e AS +2 marcas. Score 17 (=), Bias 36 → 35, Total 8 (=).
- **Limite:** nos seis cruzados JPY, a regra leva a célula de 0 para −1 e o print diz +1. O fornecedor não aplica base − quote ali, então os cruzados continuam errados como hoje e o ganho vem só das três linhas acima.
- **Executado em 23/10:** pce do TS 24 → 26, marcas macro do AS +2; a evidência nomeia `JP Household Spending YoY`. D-55 recontado.

### Nível 3 — média (extrair do export e travar: Dados → P1; 0,5 a 2 dias cada)

Estes itens não mudam os números do TS nem do AS; mudam o status das páginas.

| # | página | o que o export tem | esforço | Dados |
|---|---|---|---|---|
| 3.1 | REF-15 Put & Call Walls (D-09) | 14 call walls e 10 put walls já extraídos em `fixtures/crowd_reference/walls.json` (o serviço não lê) e a curva de open interest de 131 strikes na tabela de acessibilidade | baixa-média | P2 → P1 |
| 3.2 | REF-09 COT Trends | `fixtures/cot_reference/charts.json` guarda 6 dos 23 valores por linha, e eles não alinham com o clone; é preciso redecodificar as linhas inteiras | baixa-média | P2 → P1 |
| 3.3 ★ | REF-48, REF-53, REF-54 (D-26) | tabelas de acessibilidade: Yield Curve com 9.205 linhas diárias desde 02/01/1990 (53 rótulos de eixo) e uma vista de 1.921; Credit Spreads com 252 × 4 (969 células preenchidas) e 365 linhas; BTC/GOLD com 113 linhas (110 com valor) | média | 3 × P5 → P1 |
| 3.4 ★ | REF-30, REF-33, REF-47 (D-26) | SVG com barras e ticks numéricos: GDP Growth Forecast 2,2/2,0/2,2/2,4/2,8 %; Balance of Trade −105,38 … −114,91 (os “≈ −104 a −115” da medição preliminar liam o zero no baseline do rótulo; ver 3.4); Interest Rate Projections com 29 barras e 8 linhas | média | 3 × P5 → P1 (precedente: REF-08 e REF-63 são P1 por decodificação de SVG) |
| 3.5 | REF-14 Net Options Volume (D-03) | corte de 13 instrumentos em `fixtures/crowd_reference/net_options_volume.json` | média, depois de uma decisão de produto (série × corte transversal) | P5 → P1 |

**Executado em 23/10 (3.1–3.4):** 3.1 REF-15 — as 24 paredes (14 call + 10 put) e a curva de open interest de 131 strikes passaram do fixture para o serviço, com os valores travados por teste; 3.2 REF-09 — as 23 linhas inteiras redecodificadas com a âncora do centro do rótulo (D-52), **84 valores com erro máximo 0.0** contra o clone; 3.3 REF-48/53/54 — tabelas de acessibilidade extraídas (9.205 + 1.921, 252 × 4 com 969 células preenchidas + 365, 113 com 110 valores) e servidas verbatim; 3.4 REF-30/33/47 — barras e linhas decodificadas do SVG: GDP **2,2/2,0/2,2/2,4/2,8 %** (as medidas aqui), BoT **−105,38 … −114,91** (as “≈ −104 a −115” desta tabela são a leitura com o zero no baseline do rótulo; com a âncora do centro — o topo das barras senta no `0` — a série fica ~1,4 abaixo) e IRP **20 barras + 8 linhas** (USD 4,00→4,25 %, GBP 3,75→4,25 %, EUR 2,65→3,15 %, JPY 1,25→1,75 %; as duas vistas de linha batem em centavos e as “29 barras” contam as 24 marcas coloridas + parte dos rects estruturais).

Placar de Dados (P1/P2/P3/P4/P5): **53/8/4/0/1 com 3.1–3.4 executados** (antes do Bloco C: 45/10/4/0/7; cadeia: 3.1 → 46/9/4/0/7, 3.2 → 47/8/4/0/7, 3.3 → 50/8/4/0/4, 3.4 → 53/8/4/0/1) → 3.5: 54/8/4/0/0.

REF-41 (Unemployment Rate) fica em P2: a tabela de acessibilidade dela tem 22 linhas vazias.

### Nível 4 — alta (fonte nova: dias, com dependência externa)

**4.1 Confiança do consumidor da zona do euro** — D-53, D-55

- **Impacto (S3):** AS ECO +2, macro +2 e 1 ativo exato a mais. Com o limiar do trend, o pacote chega a 10 ativos exatos e ECO 21. No TS não é mensurável contra 06:18, porque o flash é posterior ao print.
- **UK e JP:** saldo zero. O fornecedor zera o mesmo release em GB-POUND e JP-YEN e o vota em UK100 e NIKKEI (D-55).
- **Coluna cnsmr:** 23/54 células erradas no TS, a segunda pior depois do CPI. As duas linhas do TS a uma célula de ficar exatas por cnsmr (AUDUSD e USDCHF) erram pela perna que falta, AU e CH (§2.3). Uma fonte de AU e CH pode fechar as duas; o efeito nos outros pares de AUD e CHF não foi medido.
- **Infra:** uma chave regional nova no `investing_calendar` (id do evento, spec, região) e a perna EUR na regra de consumer confidence.

**4.2 Yields de 2 anos fora dos EUA (coluna rates)** — D-55

- **Situação:** é a coluna com mais células erradas no TS depois de CPI e cnsmr (22/54). Com cnsmr e trend, é a que mais aparece nas 21 linhas quase certas (§2.3): GBPUSD, GB-POUND, UK100 e EURGBP (UK), JP-YEN e NIKKEI (JP) e CA-DOLLAR (CA). As economias que importam são, portanto, UK, JP e CA.
- **Impacto:** teto de +5 marcas no AS, realista até 3. No Score, o teto da coluna inteira é −2 (§2.1), e nenhuma das 9 linhas a uma célula de ficar exata depende de rates: só vira ganho de total quando as outras células dessas linhas convergirem.
- **Pré-requisito:** 1.7. As séries OECD do FRED usadas hoje são de 10 anos; uma de 2 anos precisa de outra fonte.

### Não fazer (medido e rejeitado)

| ideia | medição | por quê |
|---|---|---|
| CHINA50 lendo releases CN | +3 marcas macro, mas o Total da linha CHINA50 se afasta do impresso (−4 → −6) | o fornecedor imprime CN QoQ/MoM e o store só tem YoY; é o caso de mesmo nome, outro dado (D-55) |
| crowd dos cruzados = base − quote das linhas de índice | clamp 7/21 e sinal 9/21, contra 8/21 hoje | sem ganho real |
| percentuais exatos de crowd | 0/22 | livros de outro momento, sem feed (D-01, D-45) |
| média de 1 dia do Momentum (D-35) | 5 definições, todas 0/23 | o feed e o período do original não são publicados |
| aceitar uma regra porque sobe o Score | — | ajusta compensações (§2.1) |

### Decisões pendentes (não são ganho de paridade)

- **REF-57/60 × REF-58/59:** as quatro imprimem a captura travada por teste, com o vivo ao lado, mas 57/60 são Dados P3 e 58/59 são P1. O critério precisa ser um só; se as quatro forem P1, Dados vai de 45 para 47 sem nenhuma mudança de código.
- **D-03:** série temporal × corte transversal (3.5).
- **`pages/`:** 158 MB fora do git (1.8).

---

## 4. Sequência recomendada

1. **Agora (você):** ~~0.1 e 0.2. Depois, recontar D-53 e D-55 com `scripts/audit_asset_scorecard_parity.py`.~~ **Executado em 23/10:** 0.1, 0.2 e a recontagem prontos (audit de 04:23 UTC). Os blocos A e B estão completos (1.1–1.9, 2.1, 2.2), cada um com re-pin e registro atualizados.
2. **Bloco A — base confiável (~meio dia):** 1.3 → 1.4 → 1.9 → 1.1 → 1.2 → 1.8. Resultado: suíte verde, medição sem ruído, dado regional sempre fresco e evidência no git.
3. **Bloco B — regras e bugs baratos (~1 dia):** 2.1 → 2.2 → 1.5 → 1.6 → 1.7, cada um com re-pin e o registro atualizado (D-04, D-06, D-25, D-38, D-53, D-55).
4. **Bloco C — páginas (~1 semana):** 3.1 → 3.2 → 3.3 → 3.4; 3.5 depois da decisão de produto.
5. **Bloco D — fontes novas:** 4.1, depois 4.2.

Esperado pelos cenários medidos: ao fim de 0.1, A e B, o AS tem pelo menos 8/25 ativos exatos, 288/306 marcas e ECO 19 (S1 + S2 + T), e o TS tem 796–803/972 células e 10/54 linhas exatas. Com 4.1, o AS chega a 10/25 ativos exatos e 290–291/306 marcas.

**Medido em 23/10 (0.1 + A + B):** AS Total **8/25** ✓, macro **283/306** e ECO **18** — abaixo do esperado porque o S1′ preenche com os forecasts do print (o store real não os traz) e o S3 da confiança do consumidor é o item 4.1; TS modo fixture: Score **9/54** · Bias **31/54** · células **640/972**, e contra o print de 06:18 o AS dá **9/25** linhas exatas, **10/25** scores e **413/450** células (a janela 796–803/972 é o regime S1′ em memória, com forecasts do print).

---

## 5. Reprodução

As medições foram feitas em memória, sem gravar store nem fixtures. Os scripts eram descartáveis; o método fica registrado aqui:

- **Barras:** `_closed_daily_rows` filtrado para excluir datas a partir de 22/10 (para a captura de 20/10 23:41, a partir de 20/10; para a de 20/10 01:10, a partir de 19/10).
- **S1/S1′:** `investing_releases.load_releases` devolve as linhas pendentes com o actual impresso (UK CPI 3,5; UK PPI 4,6; UK desemprego 4,7; CA CPI 3,1; CA PPI 14,5; NZ CPI 3,7; CN desemprego 5,2; CN varejo 1,1). S1′ também preenche o forecast ausente com o impresso (UK PPI 4,3; CA CPI 3,2; CA PPI 14,1; NZ CPI 3,8) e, para o TS, usa só releases até 21/10.
- **S2:** `currency_marks.US_ONLY_LABELS` sem “PCE YoY”, com a perna JPY lendo `Household Spending YoY` do contexto local.
- **S3:** uma linha `Consumer Confidence` simulada no contexto EUR (−17,9 × −17,0 em 22/10).
- **T:** a marca de trend reclassificada pela distância `spread_pct` contra 0,4 %. No modo fixture, o mesmo patch em `_trend_matrix_mark` foi aplicado nos 3 testes pinados.
- **Teto por coluna:** a coluna substituída pelo valor impresso, com as outras como estão.
- **Ruído conhecido:** o crowd de opções dos símbolos de `config.OPTIONS_PROXY_MAP` (1.9).
