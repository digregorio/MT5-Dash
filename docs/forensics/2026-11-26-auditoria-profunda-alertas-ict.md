# Auditoria profunda — pipeline de alertas ICT

**Data do relatório:** 27/11/2026 (auditoria realizada sobre o estado de 26/11/2026)  
**Working tree:** `C:\Users\aland\Metatrader Dash\MT5-Dash`, branch `feature/drex-integration-and-fixes`, `HEAD=a8bc9198e4544e128c5f7dba80e12d1b92861514`  
**Escopo:** configuração e universo, aquisição de dados, motor ICT, ciclo de vida de ideias, persistência e outbox, notificações, IA revisora, avaliação e replay, API, interface e ramo DEMA Supertrend (DST).  
**Nenhuma alteração de código de produção, configuração, banco ou processos foi feita nesta auditoria.**

## 1. Parecer executivo

O pipeline **está vivo e produzindo dados**, mas **ainda não deve ser tratado como um sistema de alerta confiável de ponta a ponta nem como base para ligar promoções ou gates automáticos**. A arquitetura evoluiu muito: MT5 isolado no worker, API bridge-only, barras fechadas, ideias com M5 e trade limit, outbox transacional, watermarks, catch-up, revisão sombra e métricas com custo. Entretanto, as novas camadas introduziram falhas de consistência que os testes existentes não cobrem.

O achado mais grave é que um catch-up com várias transições pode persistir todos os eventos da ideia sem gravar todos os alertas e outboxes correspondentes; após reload, os eventos constam como ja vistos e nenhum alerta perdido e recriado. Em outras palavras, a outbox protegeu a primeira transicao, mas nao provou durabilidade do conjunto.

Há dois problemas operacionais de alta relevancia: o limiar publicado de notificacao nao e aplicado, e a rota ativa de contexto ICT usa o offset invertido, enquanto a versao correta registrada depois e inalcançavel. A interface tambem pode misturar velas de uma ideia com niveis de outra durante a troca.

Na camada de pesquisa, os indicadores atuais de sombra e calibracao nao sustentam promocao: podem aprovar amostras fragilizadas, misturar M5 e limit, tratar 30 pares sem operacoes como comparacao valida e nao usar R liquido nos gates. O modo sombra e a exigencia de aprovacao humana continuam corretamente ativos, entao nao ha gate automatico ligado; o risco e decisao humana baseada em numeros enganosos.

Prioridade imediata: 1) durabilidade atomica do ciclo de vida, 2) politica real de notificacao, 3) contrato temporal e contexto, 4) correcao do motor e dos pools, 5) reconstrucao estatistica antes de qualquer promocao.

## 2. Metodo e legenda

Etiquetas de evidencia:

- **[R] Reproduzido:** exercitado nesta auditoria com dublês, banco SQLite temporario ou funcao pura; nao alterou producao.
- **[O] Observado:** estado coletado ao vivo em API, logs ou SQLite, com horario; e fotografia, nao garantia permanente.
- **[C] Confirmado por codigo:** caminho e causa-raiz claros, mas efeito nao exercitado integralmente.
- **[L] Limitacao/modelagem:** comportamento pode ser intencional ou depender de premissas, mas precisa de decisao e medicao.

Severidade: P0 = perda silenciosa ou nucleo do alerta; P1 = alta, pode invalidar operacao ou pesquisa; P2 = media/baixa ou condicional.

Foram executados, sem chamar provedores reais nem enviar ordens:

- `py -3.14 -m pytest -q tests -k "ict or fase" --maxfail=20`: 267 passed, 2 skipped, 699 deselected.
- Suíte completa: 962 passed, 3 skipped, 3 failed.
- `npm run build`: sucesso, 443 modulos transformados; bundle de 684,60 kB com aviso de chunk acima de 500 kB.
- SQLite aberto em modo somente leitura com query_only; `PRAGMA quick_check` retornou ok.

As tres falhas gerais estao fora do ICT e estao detalhadas na secao 9. Os testes verdes nao invalidam os achados reproduzidos: eles demonstram exatamente lacunas de regressao nao cobertas.

### 2.1 Atualidade e riscos do working tree

O grafo Graphify existente tem 9.968 nos, mas foi construído no commit `170c58c7`, enquanto o HEAD e `a8bc919`; por isso foi usado apenas como mapa, nunca como prova. Ha alteracoes nao commitadas em `api/main.py`, `services/ict/alert_worker.py`, `services/ict/idea_tracker.py`, `services/ict/ideas.py`, `services/storage/sqlite_store.py`, `src/pages/IctAlerts.jsx` e varios arquivos novos das Fases 1 a 5. Uma interrupcao ou troca de branch pode perder ou misturar essa entrega.

O `docs/OFFICIAL_SOURCE_OF_TRUTH.md` ainda aponta `D:\Downloads\MetaTrader Dash`; os processos ativos foram verificados neste diretorio `C:\Users\aland\...`. Essa divergencia precisa ser corrigida na documentacao para evitar diagnostico na arvore errada.

Os processos Python ativos foram iniciados em 25/11 as 11:36. O worker ICT e a API carregam arquivos cuja ultima modificacao e anterior a esse horario. `services/ict/ai_reviewer.py` e `config.py` foram modificados em 26/11 as 03:46, portanto o revisor ativo nao inclui essas ultimas mudancas de budget e timeout. Isso nao corrige os defeitos de cache e candidatos, mas deve ser resolvido em um restart controlado.

## 3. Fluxo ponta a ponta verificado

1. Inicializacao e posse: `run_dashboard.bat` inicia worker MT5, API, supervisor ICT, revisor IA e frontend. O worker ICT e o revisor possuem `ProcessLock`; o worker ICT so emite `GET_RATES` e `GET_TICKS`, nunca comandos mutaveis. O supervisor reinicia crashes com backoff.
2. Universo e contexto: `ContractReader` recusa schema incompatível e dados stale ou fixture; aliases tem precedencia contrato, tabela interna, bruto. Sem contrato, o universo pode operar por fallback interno.
3. Aquisição: o runtime operacional retorna somente barras fechadas, separa a barra em formacao e usa fila bulk com cache curto. O worker so analisa estrutura quando a barra fecha e separa `full` de `structural-only` por `ticks_fresh`.
4. Detecção: `engine.py` calcula swings e pivos confirmados, BOS, CHoCH, MSS, sweeps, OB, FVG, breaker, liquidez, dealing range, OTE, PO3, alvos, score e gates.
5. Ideias: `IdeaTracker` deduplica setups sobrepostos, congela features e segue armada, na zona, confirmada, alvo, stop ou tempo, com trade limit paralelo.
6. Entrega: no caminho de producao, ideia mais alerta mais outbox deveriam ser transacionais antes do push. O notificador faz toast Windows, som e ntfy opt-in.
7. Distribuição: a API le SQLite e KV e expõe rotas `/api/ict/*`; o React faz polling do board, health, resultados, feed, detalhe e grafico.
8. Pesquisa e IA: o revisor multi-braço e o Drex operam em sombra; shadow, calibracao, tester, performance e protecoes produzem metricas e relatorios.
9. DEMA/DST: fluxo sinal, processamento de barras, ledger, notificacoes e gate Drex, separado das ideias ICT, mas compartilhando notificador e infraestrutura.

## 4. Estado operacional observado

Fotografia coletada entre 10:07 e 12:37, horario local UTC+1; agregacao do banco as 11:22.

- Worker MT5 conectado; API `bridge_only=true`; snapshot fresco; filas high e bulk sem descarte no recorte.
- ICT `RUNNING/full`, engine `2026-10-24.3`, 3.820 ciclos no primeiro recorte, 23 simbolos mapeados, catalogo com 1.741 simbolos e nenhum nao resolvido.
- Universo efetivo: 23 simbolos vezes H4, H1 e M15. Watermarks: 69 linhas, todas `ok=1`.
- Watchdog sem stall; 13 ideias em acompanhamento no recorte: 7 armadas, 6 confirmadas; 2 notificacoes soft no dia, orcamento 20, nenhum drop.
- Contratos compartilhados: existem apenas `market_context.v1.json` e um `zones.v1.json` residual. Nao existem `universe.v1.json`, `instrument_aliases.v1.json` nem `context.v1.json`. `GET /api/context` retorna `unavailable`. O fallback interno mantem o universo, mas EdgeFinder e o blackout de noticias ficam sem fonte valida nesse caminho.
- IA: `ICT_AI_GATE=false`, `configured=true`, prompt v2, corrida com quatro braços; orcamento e provedor ativos. No recorte, revisoes validas recentes coexistiam com timeouts e 429; o Drex respondia em cerca de 0,5 a 0,7 segundos nos logs.
- Modelo de calibracao: `ship=false`, n=240, skill 0,002, minimo 300; portanto nao ha probabilidade validada autorizando notificacao por E[R].
- Shadow: operar n=64, E[R] -0,054; aguardar ou descartar n=201, E[R] +0,617; diferenca -0,671; `gate_ready=false`.
- Comparacao v2 por v3: zero pares; promocao exige aprovacao humana e esta bloqueada.
- Tester: `published=false`; drift: 35 grupos, baseline insuficiente e nenhum candidato de kill.
- Outbox: 43 registros, 31 entregues com push verdadeiro e 12 registrados com push falso; zero pendentes no recorte. Isso e positivo, mas nao comprova ausencia de perda em falhas parciais passadas.
- Banco: cerca de 220 MB, 15.385 zonas, 771 setups, 442 ideias, 15.148 alertas, 2.908 revisoes de IA, 639 decisoes Drex e 176.685 barras.

### 4.1 Os 69 de 69 fresh nao sao prova plena

O watermark grava `last_attempt` e `last_success` com `datetime.now()` local e sem fuso, enquanto `parse_epoch` interpreta valores naive como UTC e `last_closed_bar` vem no relogio do corretor. Neste host UTC+1, uma gravacao local 10:15 e interpretada como 10:15 UTC, uma hora no futuro; a classificacao pode atrasar stale. Em host atras de UTC ocorre o oposto. Ademais, `classify` usa somente `last_success`, não `last_closed_bar`. Logo, fresh significa, na pratica, que `GET_RATES` respondeu, não necessariamente que a ultima barra avançou. Corrigir com timestamps UTC explicitos, campos separados `open_at` e `close_at`, migracao dos dados naive e classificacao por progresso esperado por simbolo, timeframe e sessao. Testar UTC+1, UTC-5, UTC+5:30, mercado fechado e cache sem nova barra.

## 5. Resultados obtidos e como interpretá-los

### 5.1 M5 confirmado versus trade limit

Janela de 90 dias, 26/11:

| Braço | n | Acerto alvo ou stop | IC95 do acerto | E[R] bruto | E[R] liquido modelado |
|---|---:|---:|---:|---:|---:|
| M5 confirmado | 58 | 40,35% | 28,62 a 53,30% | +0,407R | +0,357R |
| Limite na borda | 173 | 22,09% | 16,54 a 28,87% | -0,108R | -0,158R |

O custo usado e constante `ICT_COST_R=0,05R`; liquido aqui e um desconto contabil, nao slippage nem spread reais por ativo.

A comparacao direta e invalida: o M5 contem majoritariamente ideias confirmadas, enquanto o limite contem outra populacao. Nao foi provada paridade causal entre os braços. Alem disso, o E[R] do M5 e sensível a outliers: mediana menos 1R. Removendo os quatro maiores ganhos, a media cai de +0,407R para -0,034R. Nao e evidencia de edge estável.

Por direcao no recorte M5: curto n=36, E[R] +0,982R; longo n=22, E[R] menos 0,534R. Por timeframe: H1 +0,814R (n=29), H4 menos 0,149R (n=16), M15 +0,183R (n=13). Sao pistas de regime e amostra, nao filtros prontos para producao; exigem holdout temporal e controle de comparacoes múltiplas.

### 5.2 IA e revisoes

Foram observadas 2.908 revisoes historicas; 1.198 validas, ou seja, 41,2 por cento, e 1.710 invalidas ou com erro. Muitos erros sao antigos (403, 503, 400) e nao devem ser atribuídos integralmente aos braços atuais. No estado ao vivo, timeouts e 429 continuam; o circuit breaker ja abriu por falhas consecutivas em 25/11.

Na sessao ao vivo: 56 revisoes, 139 em cache, 1 invalidas, 74 falhas, 382 puladas, 766 ciclos e 5 erros recentes. Os quatro braços estao configurados; o circuit breaker mostra 3 falhas para minimaxai, stepfun-ai e moonshotai, e zero para drex-max-finance. O orçamento de hoje mostra 4 chamadas de cliente, todas por minimaxai, e 6 revisoes hoje.

Sombra: amostra rotulada 265, minimo 100 para o gate, `gate_ready=false`. Comparacao v2 por v3: zero pares; `ready_for_human_approval=false` com motivos incluindo amostra rotulada abaixo de 100, E[R] de operar nao supera aguardar, IC95 nao positivo e pares abaixo de 30. O Drex retornou decisoes GO, NO_GO e aguardar nos logs ao vivo.

### 5.3 Ruído do feed

Dos 15.148 alertas, 10.895 sao SWEEP_DETECTED (71,9 por cento) e 2.697 MSS_CONFIRMED (17,8 por cento); juntos, 89,7 por cento. Nas últimas 24 horas do recorte: 1.064 sweeps e 266 MSS. Esses eventos nao geram push por projeto, mas dominam o feed e a paginacao da interface. E necessario separar observacao estrutural de alerta acionavel e oferecer filtros e paginacao no servidor.

## 6. Achados priorizados

A seguir, os achados mais importantes com referencia exata, etiqueta de evidencia, cenario e correção ou teste sugerido.

| ID | Severidade | Achado | Local | Evidência |
|---|---|---|---|---|
| P0-01 | P0 | Ciclo de vida persiste eventos sem todos os alertas ou outboxes | `services/ict/idea_tracker.py:190-200`; `services/ict/ideas.py:502-520`; `services/ict/idea_tracker.py:248-256` | [R] |
| P1-01 | P1 | Limiar de notificacao nao aplicado | `services/ict/idea_tracker.py:136-141`; `config.py:223-225` | [R] |
| P1-02 | P1 | Rota de contexto duplicada e offset invertido | `api/main.py:1165-1220`; `api/main.py:1245-1314` | [R] + [O] |
| P1-03 | P1 | Estrutura publicada nula no contexto | `alert_worker.py:825-836`; `market_context.py:354-356`; `engine.py:245-280` | [R] + [O] |
| P1-04 | P1 | Cache e candidatos da IA anulam TTL, v3 e justiça | `services/ict/ai_reviewer.py:211-235`; `services/ict/ai_reviewer.py:260-301` | [R] |
| P1-05 | P1 | Promocao sombra pode aprovar amostras fragilizadas | `services/ict/shadow.py:19-111` | [R] |
| P1-06 | P1 | Cobertura M5 incompleta altera resultado | `services/ict/ideas.py:169-195` | [R] |
| P1-07 | P1 | Idempotencia do outbox nao cobre o evento inteiro | `services/storage/sqlite_store.py:1064-1126` | [R] |
| P1-08 | P1 | Tester destrutivo apaga replay antes de validar | `services/ict/tester.py:56-84` | [R] |
| P1-09 | P1 | Harness de lookahead certifica verde sem dados | `services/ict/analysis.py:64-89`; `services/ict/analysis.py:176-209` | [R] |
| P1-10 | P1 | Calibracao contamina features e labels | `services/ict/calibration.py:36-53`; `services/ict/calibration.py:208-272` | [C] |
| P1-11 | P1 | Motor: pools, sweeps, displacement e arredondamento de RR | `services/ict/engine.py:555-596`; `services/ict/engine.py:662-710`; `services/ict/engine.py:927-929` | [R] |
| P1-12 | P1 | Watermark mistura fuso local, UTC e relogio do corretor | `services/ict/alert_worker.py:609-613`; `services/ict/watermark.py:29-41` | [R] |
| P1-13 | P1 | UI pode misturar velas de uma ideia com niveis de outra | `src/pages/IctAlerts.jsx:525-551`; `src/ict/IctChart.jsx:174-177` | [C] |
| P1-14 | P1 | DST: gate apos abertura, catch-up com dados futuros e falha aberta | `services/ict/alert_worker.py:1210-1295` | [C] |
| P2-01 | P2 | Supervisor duplicado pode entrar em loop de crash | `run_dashboard.bat:58-63`; `services/ict/alert_worker.py:1590-1594` | [C] |
| P2-02 | P2 | Outbox nao prova entrega final | `services/ict/notifier.py:132-176` | [C] |
| P2-03 | P2 | Board limita antes de priorizar | `services/storage/sqlite_store.py:667-674`; `api/main.py:1445-1455` | [C] |
| P2-04 | P2 | Filtro de revisoes aplicado depois do LIMIT | `services/storage/sqlite_store.py:768-775`; `api/main.py:2085-2091` | [C] |
| P2-05 | P2 | Track-record mistura relogios e ignora days no replay | `api/main.py:1496-1501`; `api/main.py:1598-1600` | [C] |

### Detalhes dos achados críticos e altos

**P0-01 — Perda silenciosa de transicoes do ciclo de vida.** `ideas.apply` coloca todas as transicoes novas na ideia em memoria. O tracker publica uma a uma; se o segundo commit falha, `_publish` apenas retorna. O `upsert_ideas` final ou o proprio primeiro commit pode gravar o objeto completo com todos os eventos. No reload, `seen` contem tudo e nenhum alerta ou outbox pendente e recriado. Reproducao: tres eventos `na_zona`, `confirmada`, `alvo`; apenas `na_zona` commitou; a ideia persistida ficou com `armada`, `na_zona`, `confirmada`, `alvo`; apos reload, nenhum evento pendente. Correcao: persistir ciclo de vida e todos os alertas ou outboxes novos em uma unica transacao, ou manter cursor de transicao confirmada e nunca incluir no estado duravel eventos cujo outbox nao foi confirmado. O push deve ocorrer somente apos commit; falhas de canal viram outbox pendente com retentativa. Testar falha no segundo de tres commits, crash apos o primeiro e reload.

**P1-01 — Limiar de notificacao e um botao morto.** `ICT_NOTIFY_MIN_SCORE` e lido e publicado, mas `notify_score` nunca e usado. Sem modelo com `source=model`, `gate_ready=true` e E[R] valido, `eligible` retorna verdadeiro. Reproducao: scores 55, 69, 70 e 80 retornaram `eligible=True` e `should_notify_armada=True`. Isso contradiz README e interface, que prometem somente A/A+ ou E[R] validado. Decidir explicitamente a politica: fallback por score ou tier quando nao houver modelo apto, fail-closed, ou atualizar documentacao. Testar 54, 55, 69, 70, 79 e 80, com e sem modelo.

**P1-02 — Rota de contexto duplicada e offset invertido.** Ha dois handlers GET para `/api/ict/context/{symbol}`. O primeiro, que vence o roteamento, calcula `server_now = UTC - offset`; o segundo usa `UTC + offset`. Para um corretor em UTC+2, o erro e de quatro horas. Consultas ao vivo a EURUSD, US500 e AUDNZD retornaram `unavailable`, embora existam envelopes materializados. `ICT_CONTEXT_ENABLED` so e checado no handler inalcançavel. Manter uma unica rota e funcao de frescor; testar offsets +2, -5, +5:30, zero, Z, horario de verao, flag desligada e quantidade de rotas igual a um.

**P1-03 — Estrutura publicada nula no contexto.** O worker procura `type=SWEEP_DETECTED` e `type=MSS_CONFIRMED`, mas sweeps nao tem `type` e eventos de estrutura sao `BOS` ou `CHOCH`. Nos envelopes EURUSD H4, H1 e M15, todos os campos de `structure` estavam nulos; em 359 setups com os campos, todos eram JSON nulo. Regime e momento estavam presentes, entao o problema e parcial, nao ausencia total. Criar um adaptador explicito de `engine.structure` para `market-context/v1.structure`, calcular `bars_since_*` por indices ou barras e testar o contrato com fixture golden.

**P1-04 — Cache e candidatos da IA anulam TTL, v3 e justiça.** `candidates` considera qualquer linha como cache, sem status, prompt ou TTL; `review_idea` so aplica essas regras depois. Reproducoes: erro expirado de 2020 removeu o candidato; v3 ativo com apenas cache v2 removeu o candidato; v3 ativo com cache v3 ainda selecionou o candidato porque o hash de selecao e v2. Consequencias: starvation, trabalho repetido e nenhum par v2 por v3. Criar um unico helper `cache_decision` usado por candidatos e revisao, ordenar filas de forma justa e contar apenas inscricoes reais como escritas. Testar TTL expirado, v2 para v3, todos os braços com cache, braço sem provedor e fallback.

**P1-05 — Promocao sombra pode aprovar amostras fragilizadas.** Quatro defeitos estatisticos: 1) `_rs` usa `result_r` e, se ausente, `limit_r`, enquanto o rotulo vem de `outcome` do M5; 2) o gate exige apenas E[R] operar maior que E[R] aguardar, nao E[R] operar maior que zero; 3) o IC da diferenca e `IC inferior operar menos IC superior aguardar`, nao um IC pareado; 4) `paired_v2v3` calcula medias de subconjuntos potencialmente disjuntos. Reproducao: 2 operacoes negativas e 98 aguardares negativos geraram `gate_ready=True`; 30 pares somente aguardar geraram `ready_for_human_approval=True`. Exigir outcome e R do mesmo braço, minimo por braço e por R valido, politica operar versus nao operar na mesma ideia, bootstrap pareado ou agrupado, E[R] liquido maior que zero e IC da diferenca real. Testar 2 por 98, mistura M5 e limit, 30 pares todos aguardar e custo maior que zero.

**P1-06 — Cobertura M5 incompleta altera o resultado.** Uma unica M5 que reproduz high e low de uma H1 e considerada completa; a reproducao substituiu uma barra de 60 minutos por uma de 5 minutos. Isso altera janelas, holding e outcomes. Exigir grade ou cobertura temporal esperada; na duvida, preservar a barra coarse e marcar `m5_coverage=incomplete`. Testar 1 de 12, buraco intermediario, fim de semana e reclaim.

**P1-07 — Idempotencia do outbox nao cobre o evento inteiro.** Reproducoes em SQLite temporario: retry identico gerou 2 alertas e 1 outbox; transicao final seguida de transicao antiga fez regredir o estado de `alvo` para `confirmada`; mesmo `id` com transicoes diferentes retornou true, gravou 2 alertas mas apenas 1 outbox; atualizacao sem `pushed` transformou `delivered/pushed=true` em nulo. Inserir ou reclamar primeiro `(idea_id, transition_key)` com `ON CONFLICT ... DO NOTHING/RETURNING`; impedir regressao por versao ou sequencia monotona; fazer update atomico e preservar `pushed` quando omitido. Testar retry, regressao, conflito de chave primaria e concorrencia.

**P1-08 — Tester destrutivo.** `None`, `{}` ou replay sem `ideas` e tratado como valido; o codigo apaga o replay antigo antes do upsert. Reproducao com upsert falhando mostrou que os dados antigos ja haviam sido removidos. Validar estrutura e sucesso do replay, usar staging e substituicao transacional, e atualizar estado ou treinar somente apos commit. Testar replay vazio inesperado e excecao de persistência.

**P1-09 — Harness de lookahead certifica verde sem dados.** Sem comparacoes, retorna `ok=True`; no ultimo corte, `extended` pode ser idêntico ao truncado; setup presente em apenas uma janela e sempre classificado como `dropped_by_cap`; somente `features` sao comparados. Walk-forward sem folds retorna `stable=True`; timeouts recebem `y=0`. Exigir `insufficient_data`, cobertura futura efetiva, comparacao de score, tier e bias, e mesma populacao rotulada nos dois lados.

**P1-10 — Calibracao contamina features e labels.** `confluent` entra no vetor, mas confluencias podem ser anexadas apos a detecçao. O walk-forward fatia por `detected_at`, sem purgar `resolved_at` ou label posterior ao inicio do teste. O treino usa RR planejado, nao R realizado ou confirmation RR. Congelar features por estagio, purgar labels indisponiveis no corte, separar live e replay e usar R efetivo. Nao ligar `ship` ou `gate_ready` antes disso.

**P1-11 — Motor: pools, sweeps, displacement e arredondamento de RR.** Sweep na primeira barra e ignorado porque a varredura inicia em `max(1, ...)`; pool pre-existente com `index=0` e sweep na barra 0 nao emite. Reclaim multibarra de killzone e removido antes de `liquidity_sweeps` avaliar o reclaim; reproducao retornou pools sem o high e nenhum sweep. Displacement pode ter direcao oposta ao FVG porque associa apenas pelo indice central. RR e arredondado antes do gate; 1,496R vira 1,50R e passa no default 1,5R. `atr_period` nao chega aos ATRs locais. Corrigir identidade e ciclo de pool, direcao do displacement, comparacao de RR bruto e propagacao de ATR.

**P1-12 — Watermark mistura fusos.** Ja descrito na secao 4.1. Corrigir com campos UTC explícitos e classificacao por progresso esperado.

**P1-13 — Interface pode misturar dados de ideias diferentes.** `detail` e `chart` nao sao associados a `{ideaId, timeframe}`; durante a troca de A para B, velas de A podem ser desenhadas com niveis de B. Erro com `data=null` nao limpa a serie anterior. Polling por `setInterval` e `Promise.all` permite sobreposicao e resposta antiga vencer. Associar estado ao recurso, abortar ou sequenciar requisicoes, limpar o canvas e usar `allSettled` quando independente.

**P1-14 — DST.** `process_bars` abre e persiste antes do gate. Em catch-up, somente a ultima abertura recebe Drex e o gate usa a ultima barra e o vetor completo, nao o prefixo da abertura: lookahead e possivel lado errado. Se `annotate` falha apos um `NO_GO`, a excecao salta o veto e o alerta e emitido em modo `enforce`. Falha de entrega e consumida sem retry; mute nao silencia o push de entrada DST. Processar cada abertura com `sigs[i]`, `bars[:i+1]` e contexto da entrada; aplicar veto independentemente da persistência; persistir gate pendente para restart; separar dedup de entrega; aplicar mute antes do toast.

## 7. Pontos fortes a preservar

- Worker ICT sem `MetaTrader5` e sem superficie de execucao; comandos somente leitura.
- Barra em formacao separada; analise limitada a barras fechadas; stop antes de alvo em candles ambíguos; confirmacao M5 com swing estritamente anterior.
- `known_setups` so avanca apos persistencia no caminho de criacao; catch-up nao faz push acionavel; protecoes nao alteram o ciclo de vida.
- SQLite WAL, `busy_timeout`, transacao `BEGIN IMMEDIATE` no commit de ideia, dedupe persistido para sweeps e MSS, rotacao de JSONL.
- API e UI com `AbortController` no detalhe e grafico, validacao de velas, outcomes com incerteza e separacao visual entre M5, limit, live e replay.
- IA em sombra, Drex fail-open explicitamente documentado, orcamentos e cache por hash; promocao exige humano.
- `PRAGMA quick_check` retornou ok e 267 testes ICT ou de fases passaram.

## 8. Falhas da suíte geral fora do ICT

Três falhas na suíte completa estao fora do escopo ICT:

1. `test_operation_cycle_reset.py::test_notifications_alert_new_extremes_from_the_tracker_only`: o dublê `Alerts` não implementa `_flush_extreme_alerts`, chamado por `services/notification_service.py:581`. Falha de contrato do teste ou do dublê.
2. `test_tp_calculator_cash_sensitivity.py::test_swap_is_cash_offset_not_price_sensitivity[110.0-10.0]`: regressão real introduzida no HEAD `a8bc919`. `services/tp_calculator.py:193` inclui swap em `observed_profit`, embora `:219-220` afirme que swap é offset de caixa e não sensibilidade de preço. Valor observado 140,25 contra esperado 125,13.
3. `test_tp_calculator_cash_sensitivity.py::test_swap_is_cash_offset_not_price_sensitivity[90.0--10.0]`: mesma causa, valor observado 113,42 contra esperado 125,13.

Isso não afeta o ICT, mas deixa a suíte geral vermelha. Corrigir para `row["profit"]` e adicionar teste de regressão.

## 9. Plano de correção recomendado

### Fase 0 — Conter risco antes de qualquer promocao

- Manter `ICT_AI_GATE=false`, promocao humana e DST em `shadow`.
- Criar checkpoint commitado do working tree; alinhar documentacao ao diretorio real.
- Fazer backup do SQLite e nao executar o tester automático enquanto ele apagar antes de validar.

### Fase 1 — Durabilidade e contrato de alerta

1. Unificar ciclo de vida, alertas e outbox em transacao ou cursor durável.
2. Outbox com claim atomico, lease, retry e estados por canal; nunca marcar `delivered` sem recibo compatível.
3. Aplicar política real de score ou tier; definir catch-up e freshness em UTC.
4. Critério de aceite: falha no segundo commit, crash apos o primeiro, restart, retry de canal e mute não podem perder nem duplicar eventos; score 69 não deve notificar se a política for 70.

### Fase 2 — Contexto e motor

1. Uma unica rota de contexto, offset `UTC + offset`, flag respeitada e adaptador de estrutura.
2. Ciclo de vida de pools e identidade canônica; RR bruto; displacement alinhado; ATR configurado propagado.
3. Critério: fixtures golden com UTC positivos e negativos, reclaim multibarra, primeira barra, FVG oposto, RR 1,496 e IDs equivalentes; contexto não pode conter nulos indevidos.

### Fase 3 — Pesquisa confiável

1. Congelar features por estagio, purgar labels, separar M5 e limit e usar R liquido.
2. Reconstruir shadow com política pareada e IC real; exigir minimo por braço, E[R] maior que zero e amostra OOS.
3. Corrigir lookahead, walk-forward e tester transacional.
4. Critério: 2 por 98 e 30 pares todos aguardar nunca podem promover; remover outliers não pode ser a única evidência; replay vazio não pode apagar dados.

### Fase 4 — Operação e UX

1. Interface por recurso `{ideaId, timeframe}`, abort ou sequencia de requisicoes, loading e stale explícitos e paginação no servidor.
2. Supervisor com lock, outbox observável, metricas por canal e restart do revisor para carregar configuracao atual.
3. Code splitting e índices conforme `EXPLAIN QUERY PLAN`.
4. Critério: troca de A para B ou de timeframe e respostas invertidas nunca podem misturar dados; segunda instância não pode entrar em loop; feed deve mostrar N de M e permitir acesso ao restante.

## 10. Limitações da auditoria

- Não houve teste visual ou funcional no navegador; achados de interface são por código e contratos.
- Não foram injetadas falhas reais no MT5, no banco de produção, no Toast do Windows ou em provedores; reproduções usaram dublês e bancos temporários.
- Métricas históricas não são validação econômica: não há spread nem comissão reais por ativo, execução, slippage, gaps ou independência entre trades sobrepostos.
- O grafo Graphify estava desatualizado e o working tree contém trabalho não commitado; linhas podem mudar após edição.
- `pushed` ou `delivered` não comprova entrega final; os números do outbox devem ser lidos como estado interno.
- Ausência de falhas nos testes selecionados não cobre os cenários reproduzidos; os testes precisam ser adicionados antes de cada correção.

## 11. Conclusão

O projeto já tem uma base operacional e observável muito mais madura que a versão inicial, mas a confiabilidade está comprometida por falhas de transação, tempo, contrato e estatística. A recomendação é congelar promoções e gates e corrigir durabilidade e contexto antes de ampliar o uso. Após as Fases 0 a 3, repetir a suíte completa, `npm run build`, consultas de saúde e uma bateria de falhas injetadas; só então comparar live e replay e considerar aprovacao humana para promocao.