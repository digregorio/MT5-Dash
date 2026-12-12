# Plano — Inteligência dos alertas ICT/SMC com avaliação estatística e IA (VyceAI)

> **Reconciliação (2026-12-10):** `historical/partially_integrated`. O plano menciona provedores, eventos e defaults antigos. O fluxo vigente está no README, em `IA.md`, [STATUS](../STATUS.md) e [DECISIONS](../DECISIONS.md); o corpo permanece como registro de hipóteses e antipadrões.

Data: 24/10/2026. Escopo: `services/ict/*`, `api/main.py` (rotas `/api/ict/*`), `src/pages/IctAlerts.jsx`, integração com o provedor de IA já usado pelo EdgeFinder (`edgefinder-clone/providers/ai_commentary.py`).

Nada neste plano executa ordens. O worker ICT continua somente leitura (GET_RATES/GET_TICKS), e a IA nunca define tamanho de posição.

---

## 0. Resumo

**O que os dados mostram (11 dias de alertas, 62 ativos):**

- **Volume:** 10.429 alertas. Pico de 1.271 notificações push num único dia (19/10). O ntfy recusou envios por cota diária esgotada 57 vezes nos logs.
- **O score não separa vencedores de perdedores:** a correlação de postos entre o score e o resultado em R é de +0,12 em 261 ideias executadas na simulação.
- **Resultado geral:** taxa de acerto de 25,3% para alvo de 2R (IC95% 20,4–30,9%). O ponto de equilíbrio a 2R é 33,3%, então o conjunto atual perde dinheiro (E[R] = −0,22 por trade executado).
- **Faixa A+ (score ≥ 80):** é a única promissora, com 36,4% de acerto e E[R] +0,12. A amostra é pequena (n = 44, IC95% 23,8–51,1%), então ainda não prova vantagem.
- **Stops:** 73,6% dos trades simulados foram stopados. O stop fica exatamente na borda da zona, sem margem. Com entrada na borda próxima da zona e stop 0,5 ATR além dela, o resultado geral passa a ficar perto de zero (E[R] +0,01) e a faixa A+ sobe para +0,30.
- **Duplicação:** uma mesma ideia de trade vira em média 3 setups (2.308 setups correspondem a 766 ideias independentes), porque cada timeframe e cada tipo de zona gera o seu.
- **Bugs que distorcem o score:**
  - o bônus EdgeFinder (+10) nunca é aplicado, porque o contrato usa `constructive/unfavorable/mixed` e o motor espera `bullish/bearish`;
  - o bônus "HTF alinhado" (+25) é dado mesmo quando o HTF não tem viés;
  - setups de FVG somem exatamente quando o preço chega na entrada;
  - o OTE e o alvo usam swings que se formaram depois do setup (look-ahead).

**O que o plano faz, em ordem:**

1. **Fase 0:** corrige os defeitos determinísticos e reduz o ruído.
2. **Fase 1:** mede o resultado de cada ideia automaticamente (método das três barreiras) e mostra o histórico real na tela.
3. **Fase 2:** troca o score heurístico por uma probabilidade calibrada no histórico do próprio projeto (meta-labeling).
4. **Fase 3:** adiciona a IA (DeepSeek V4.1 via VyceAI) como revisora de contexto, com prompts específicos do projeto. Ela começa em **modo sombra**: a opinião aparece na tela, mas só passa a filtrar alertas depois de provar, contra os resultados medidos, que melhora a seleção.
5. **Fase 4:** redesenha a tela e as notificações em torno de "ideias", não de eventos.
6. **Fase 5:** avaliação contínua (relatório semanal, recalibração, custo).

**Divisão de papéis:** a estatística dá a probabilidade, e a IA revisa e explica. Modelos de linguagem verbalizam confiança de forma excessiva e erram contas (seção 3), então a probabilidade nunca vem deles.

---

## 1. Diagnóstico medido

### 1.1 Volume e ruído (alertas de 04/10 a 24/10)

| Tipo | Alertas | Vai para push? |
|---|---:|---|
| PRICE_APPROACHING | 2.933 | não |
| SWEEP_DETECTED | 2.616 | não |
| PRICE_IN_ZONE | 2.197 | **sim** (high) |
| MSS_CONFIRMED | 1.247 | **sim** (warning), cerca de 125/dia |
| PRICE_AT_CE | 726 | **sim** (high) |
| ZONE_CREATED | 399 | não |
| SETUP_READY | 264 | **sim** |
| ZONE_INVALIDATED | 24 | não |
| KILLZONE_OPEN | 23 | não |

- **Pushes:** 4.434 no período, com 1.271 em 19/10, 1.163 em 20/10 e 899 em 23/10. O `worker.log` mostra `ntfy.sh error 429 … daily message quota reached`.
- **Os 264 SETUP_READY são parecidos demais:**
  - todos têm as mesmas cinco confluências (HTF, Sweep, Displacement, Zona, "sem notícia");
  - 230 vêm de CHoCH e 34 de BOS;
  - os quartis do score são 77/77/84, ou seja, o score quase não varia.
- **Repetição:** em 66 de 139 combinações símbolo + direção + hora houve mais de um setup.

### 1.2 Resultado dos setups (replay somente leitura do `data/ops.sqlite`)

**Método:**
- **Base:** cada setup armazenado (tabela `setups`, 2.308 com payload completo) foi reproduzido contra as barras M15 já cacheadas (`ict_bars`).
- **Ordem:** limite na entrada do motor (CE da zona) e stop na invalidação do motor. A ordem só é cancelada se o TP1 do motor for atingido antes do preenchimento.
- **Janela de preenchimento:** 24 h (M15), 72 h (H1) e 7 dias (H4).
- **Regra conservadora:** a barra que toca stop e alvo conta como stop, e o alvo nunca é creditado na barra do preenchimento.
- **Duplicatas:** ideias com mesmo símbolo e direção em até 4 h foram unidas (fica a de maior score), o que deixa 766 ideias, 658 com barras suficientes.

| Faixa de score (ideias) | n | Preenchidas | Acerto a 2R | E[R] a 2R | MFE mediano |
|---|---:|---:|---:|---:|---:|
| < 55 | 51 | 43% | 13,6% | −0,59 | 0,23R |
| 55–69 (watch) | 349 | 40% | 23,4% | −0,28 | 0,25R |
| 70–79 (A) | 90 | 60% | 25,9% | −0,22 | 0,52R |
| ≥ 80 (A+) | 168 | 26% | 36,4% (IC 23,8–51,1) | **+0,12** | 1,68R |
| **Todas** | 658 | 40% | **25,3% (IC 20,4–30,9)** | **−0,22** | 0,46R |

Ponto de equilíbrio a 2R: 33,3%. Acerto e E[R] são calculados sobre os trades preenchidos.

**Cortes com diferença visível** (E[R] a 2R; amostras pequenas são só pistas):

| Corte | Melhor | Pior |
|---|---|---|
| Timeframe | H4 0,00 | H1 −0,59 (M15 −0,17) |
| Tipo de zona | OB −0,17 | FVG −0,32 · Breaker −0,42 |
| Liquidez varrida | PDH/PDL/PWH/PWL −0,12 (MFE mediano 1,57R) | EQH/EQL −0,25 (MFE mediano 0,00R) |
| Displacement | com FVG −0,11 | sem displacement −0,33 |
| Altura da zona | > 1,5 ATR −0,05 | < 0,5 ATR −0,38 (acerto 20,8%) |
| Classe de ativo | índices +0,16 | commodities −0,38 · cripto −0,36 |
| Killzone (na detecção) | fora −0,19 | dentro −0,24 (sem benefício medido) |
| Notícia (suprimido) | — | 3 de 3 preenchidos foram stopados (n = 8) |

**Variantes de execução** (mesmas ideias, alvo 2R). Aqui a ordem é cancelada se o preço atingir 2R antes do preenchimento, a regra realista para um alvo de 2R. Por isso há bem menos preenchimentos que na tabela anterior, que só cancelava no TP1 distante do motor.

| Entrada / stop | Preenchidas | Acerto | E[R] |
|---|---:|---:|---:|
| CE / borda da zona (atual) | 75 de 667 | 16,0% | −0,49 |
| CE / zona + 0,5 ATR | 111 | 30,6% | −0,06 |
| Borda próxima / zona + 0,5 ATR | 196 | 32,7% (IC 26,5–39,5) | +0,01 |
| Mesma, só A+ | 26 | 42,3% (IC 25,5–61,1) | +0,30 |

**Zonas (primeiro toque PRICE_IN_ZONE/AT_CE, n = 2.445):** a taxa de reação de 1 ATR antes de o preço fechar através da zona foi igual com score ≥ 70 (58,6%) e < 70 (59,1%). O score de zona não discrimina.

**Limites desta medição:**
- três semanas, um só regime de mercado;
- trades sobrepostos;
- resolução M15;
- sem spread nem comissão (o resultado real é pior, sobretudo em cripto e commodities);
- o payload é o último gravado de cada setup, não o do momento do alerta;
- os números com o TP1 do motor estão contaminados pelo look-ahead do dealing range, por isso as conclusões usam alvos fixos em R.

Fuso: alertas em hora local (UTC+2) e barras em hora do servidor (UTC+3). Conferido nos alertas de MSS: hora local + 1 h = hora do servidor.

---

## 2. Defeitos de lógica (com arquivo e linha)

| # | Defeito | Onde | Efeito |
|---|---|---|---|
| D1 | O motor espera `bullish/bearish`, mas o contrato EdgeFinder envia `constructive/unfavorable/mixed` (`edgefinder-clone/api/catalog.py:169`) | `services/ict/engine.py:585` | O bônus EdgeFinder (+10) nunca é aplicado em dados reais. O teste passa porque usa "bullish". |
| D2 | `effective_bias = bias or structure["trend"]` e `"htf_aligned": True` fixo | `engine.py:680`, `engine.py:617` | Sem viés H4, o próprio M15 vira "HTF" e ganha +25. |
| D3 | Setups só aceitam zonas `active/mitigated`, e o FVG vira `partial` no CE, que é a entrada | `engine.py:552` | O setup de FVG expira no momento em que seria acionado. |
| D4 | O dealing range usa as últimas 120 barras, mas é aplicado a sweeps/MSS de até 80 barras atrás | `engine.py:679`, `engine.py:535` | OTE, desconto/prêmio e TP1 usam swings posteriores ao setup (look-ahead), e o score muda a cada ciclo. |
| D5 | Killzone e notícia avaliadas no relógio de agora, não na barra do MSS | `engine.py:541` | O mesmo setup ganha ou perde 5% conforme a hora em que é reanalisado. |
| D6 | Stop na borda da zona, sem margem e sem considerar o extremo do sweep; nenhuma altura mínima de zona | `engine.py:623` | 74% de stops; zonas finas geram R irreais. |
| D7 | `tp2` com os dois ramos iguais; `std_dev_targets` e os pools opostos não são usados como alvo | `engine.py:629` | O alvo é o topo do range de 120 barras, quase sempre a 5R ou mais (639 de 658 ideias). |
| D8 | OTE contado duas vezes (+15 e ×1,10); `sweep_minor` inalcançável (`MAJOR_POOLS` contém todos os pools); pesos `killzone`/`no_high_impact_event` definidos e nunca lidos | `engine.py:593`, `engine.py:66`, `engine.py:60` | O score tem poucos graus de liberdade reais. |
| D9 | Deduplicação só por zona e timeframe | `engine.py` (`build_setups`, final) | Cerca de 3 setups por ideia; o mesmo trade notifica várias vezes. |
| D10 | Todo BOS/CHoCH (fractal 3/3, sem filtro de tamanho) gera push `warning` | `services/ict/alert_worker.py:47`, `:407` | Cerca de 125 pushes/dia sem decisão associada. |
| D11 | Proximidade ignora direção e setup; OB mitigado continua alertando para sempre; zonas com score ≥ 50 entram | `alert_worker.py:449`, `engine.py:894` | 5.856 alertas de preço; o push "preço na zona" dispara também para zonas contra o viés. |
| D12 | O motor sempre roda com `DEFAULT_CONFIG` (o worker não passa `config=`) | `alert_worker.py:338` | Nenhum parâmetro do motor é ajustável por `.env`. |
| D13 | O alerta SETUP_READY grava só `setup_id`, `invalidation`, `targets` e `tier`; a linha de `setups` é sobrescrita a cada ciclo | `alert_worker.py:424` | Não existe registro de como o setup era no momento do alerta, o que impede auditoria e aprendizado. |
| D14 | `created_at` em hora local e barras em hora do servidor; o offset fica só na memória do worker | `alert_worker.py:503` | Qualquer cálculo de resultado precisa adivinhar o fuso. |
| D15 | EQH/EQL criados em pares (3 topos iguais geram 3 pools), sem checar se o nível foi rompido entre os topos; PWH/PWL calculados com semanas parciais no M15; pools de sessão em hora do servidor e killzones em hora de NY | `engine.py` (`liquidity_pools`) | Liquidez "falsa" dispara sweeps; o pior grupo medido é EQH/EQL. |

---

## 3. O que a pesquisa e a documentação dizem

- **Evidência sobre ICT/SMC é fraca fora dos fornecedores:**
  - um preprint no SSRN ("Smart Money or Costly Folklore?") não encontrou evidência de que os conceitos funcionem "como ensinados literalmente" ([AInvest](https://www.ainvest.com/news/smart-money-concepts-strategy-tracks-institutions-tracked-2609/));
  - páginas comerciais anunciam 85–97% de acerto em "order block após sweep" ([Botsfolio](https://botsfolio.com/learn/order-block-after-sweep)), sem verificação independente;
  - um autor no TradingView mostrou FVGs parecendo lucrativos num período e perdedores em outro, porque eram medidos contra uma linha de base de 50% que nunca valeu ([TradingView](https://de.tradingview.com/scripts/smart-money-concepts/)).
  - **Conclusão:** medir no próprio histórico, com o ponto de equilíbrio correto para o alvo em R e com intervalos de confiança.
- **Meta-labeling e três barreiras:**
  - López de Prado separa a direção do trade (modelo primário) da chance de o trade dar certo (modelo secundário, usado para filtrar e dimensionar) ([Papers With Backtest](https://paperswithbacktest.com/course/meta-labeling));
  - os rótulos vêm do método das três barreiras: alvo, stop e tempo, o que for tocado primeiro ([explicação](https://paperswithbacktest.com/wiki/triple-barrier-method)).
  - **Aqui:** o motor ICT é o modelo primário, e o que falta é o secundário.
- **Confiança verbalizada por LLMs é exagerada:** métodos de consistência e híbridos calibram melhor que pedir um número ao modelo ([Xiong et al.](https://arxiv.org/abs/2306.13063)). Por isso a probabilidade sai da estatística, e a "convicção" da IA vira só mais uma variável avaliada contra resultados.
- **LLMs erram contas em finanças:** isso vale para aritmética ([arXiv 2511.21756](https://arxiv.org/abs/2511.21756)) e para extração de tabelas ([arXiv 2508.05201](https://arxiv.org/abs/2508.05201)). Todos os números vão prontos no payload, e qualquer número na resposta é conferido contra a entrada.
- **Modo JSON do DeepSeek:**
  - exige `response_format: {"type": "json_object"}`, a palavra "json" no prompt, um exemplo do formato e `max_tokens` suficiente;
  - pode devolver conteúdo vazio, o que pede nova tentativa ([documentação DeepSeek](https://api-docs.deepseek.com/guides/json_mode)).
- **DeepSeek V4:** tem endpoints compatíveis com OpenAI, modo JSON e níveis de esforço de raciocínio ([CometAPI](https://www.cometapi.com/how-to-use-deepseek-v4-pro-api/)). Para esta tarefa, esforço baixo ou nenhum: menos latência e custo, e a resposta fica em `content`.
- **VyceAI é um gateway de terceiros com modelo de créditos** ([kelen.cc](https://en.kelen.cc/share/free-llm-api-stations)), e um verificador de sites atribui baixa confiança ao domínio ([Scam Detector](https://www.scam-detector.com/validator/vyceai-com-review/)). Consequências para o plano:
  - enviar só dados de mercado e do setup, nunca conta, saldo ou posições;
  - manter o provedor configurável, para trocar pela API oficial da DeepSeek sem mudar código;
  - ter limite diário de chamadas;
  - garantir que o sistema funcione sem IA.

*Conteúdo das fontes reescrito por conformidade com licenças.*

---

## 4. Princípios de design

1. **A probabilidade vem da estatística medida no projeto; a IA revisa contexto e explica.** A IA não produz número de probabilidade.
2. **Modo sombra antes de qualquer poder:** a opinião da IA só filtra alertas ou notificações depois de mostrar, com amostra e intervalo de confiança, que as ideias que ela aprova rendem mais que as que ela reprova.
3. **Números só do código:** a IA cita níveis que estão no payload. A validação descarta respostas com preço inventado.
4. **Uma ideia, um cartão:** setups do mesmo ativo e direção, com zonas sobrepostas ou na mesma janela, viram uma ideia com várias confluências.
5. **Toda decisão tem trilha:** um snapshot imutável no momento do alerta, a revisão da IA (com versão do prompt) e o resultado medido.
6. **Fail-closed e offline nos testes:** sem chave, nada quebra; os testes nunca acessam a rede.
7. **Sem execução:** nenhum caminho novo envia comando de negociação.

---

## 5. Arquitetura alvo

```
Worker MT5 (dono do MT5) ──GET_RATES/GET_TICKS──▶ Worker ICT (services/ict/alert_worker.py)
                                                  │ motor (detecção, Fase 0 corrigida)
                                                  │ agrupador de ideias (dedupe)
                                                  │ snapshot imutável ──▶ SQLite ict_idea_snapshots
                                                  │ probabilidade calibrada (Fase 2)
                                                  │ política de notificação
                                                  ▼
Rotulador de resultados (Fase 1) ──lê barras──▶ SQLite ict_outcomes
                                                  ▲
Revisor IA (novo processo, Fase 3) ──VyceAI──▶ SQLite ict_ai_reviews
                                                  │
API (bridge-only): /api/ict/ideas, /api/ict/track-record, /api/ict/ai/*
UI: Fila de decisão (cartões), Histórico real, Opinião da IA
```

O revisor IA roda num processo próprio, como o worker ICT. Se o provedor travar ou ficar lento, a detecção e os alertas continuam. A opinião é anexada à ideia quando chega.

---

## 6. Fases

### Fase 0 — Correções determinísticas e corte de ruído (2–3 dias)

| Tarefa | Detalhe | Aceite |
|---|---|---|
| 0.1 Vocabulário EdgeFinder (D1) | Mapear `constructive`/`strongly_constructive` → alta, `unfavorable`/`strongly_unfavorable` → baixa, `mixed` → neutro. Usar também o `score` normalizado. | Teste com o vocabulário real do contrato. |
| 0.2 HTF real (D2) | Sem viés H4: nada de bônus, e `htf_aligned` reflete o fato. O setup sai como "sem HTF" e no máximo watch. | Teste: H4 insuficiente não gera +25. |
| 0.3 Ciclo de vida da ideia (D3) | Estados `armada → chegando → acionada → resolvida (alvo/stop/tempo) / invalidada / expirada`. FVG `partial` continua válido como entrada. | Teste: FVG tocado no CE vira "acionada", não some. |
| 0.4 Perna causal (D4) | A perna do setup vai do extremo do sweep ao extremo do displacement/MSS. OTE, desconto/prêmio e alvo são medidos nessa perna, que fica congelada no snapshot. | Teste: novas barras não mudam o OTE de um setup já criado. |
| 0.5 Tempo causal (D5) | Killzone e notícia medidas na barra do MSS. "Killzone agora" fica só na apresentação. | Teste determinístico com relógio fixo. |
| 0.6 Stop estrutural (D6) | Stop além do extremo do sweep ou da borda da zona + `ICT_STOP_BUFFER_ATR` (padrão 0,5). Altura mínima de zona `ICT_MIN_ZONE_ATR` (padrão 0,3). Entrada configurável: CE ou borda próxima (padrão: borda próxima, conforme a medição 1.2). | Replay mostra queda na taxa de stop. |
| 0.7 Alvo por liquidez (D7) | Alvo 1 = primeiro pool de liquidez oposto (PDH/PDL, sessão, EQH/EQL não varridos). Alvo 2 = o seguinte. Descartar a ideia se o R até o alvo 1 for menor que `ICT_MIN_RR` (padrão 1,5). Corrigir `tp2`. | Teste com pools sintéticos. |
| 0.8 Score honesto (D8, D12) | Remover pesos mortos e dupla contagem; passar `config` do `.env` ao motor (`ICT_ENGINE_*`). | Teste: config do ambiente chega ao motor. |
| 0.9 Ideias (D9) | Agrupar por símbolo canônico + direção + sobreposição de preço das zonas (ou janela de 4 h). Escolher um representante; as outras zonas e timeframes viram confluência (ex.: "OB H1 dentro de FVG H4"). | Replay: 2.308 setups → cerca de 766 ideias. |
| 0.10 Política de push (D10, D11) | MSS e sweep só no feed. Preço na zona só para zonas de ideias ativas, vindo do lado certo. Limite diário total (`ICT_PUSH_PER_DAY`, padrão 20). Horário silencioso opcional. | Uma semana com no máximo 20 pushes/dia; zero erro 429 do ntfy. |
| 0.11 Snapshot (D13) | Tabela `ict_idea_snapshots` imutável: payload completo (níveis, R, gates, breakdown, ATR, altura/ATR, detalhes de sweep e displacement, contexto EdgeFinder, notícia, spread/ATR) + `engine_version`. | Cada alerta de ideia aponta para um snapshot. |
| 0.12 Horários (D14) | Gravar `created_at_utc` e `server_time` junto com a hora local. | Teste de serialização. |
| 0.13 Liquidez limpa (D15) | Agrupar topos/fundos iguais por cluster, exigir que o nível não tenha sido rompido, usar semana completa (H1/H4) para PWH/PWL e alinhar os pools de sessão às killzones de NY. | Testes de pools. |

### Fase 1 — Medir o resultado de cada ideia (2–3 dias)

- **Módulo `services/ict/outcomes.py`:** rotula cada snapshot pelo método das três barreiras.
  - Ordem limite na entrada dentro da janela de preenchimento; stop; alvos fixos em 1R, 2R e 3R e no alvo de liquidez; tempo máximo por timeframe.
  - Registra MFE, MAE, tempo até preencher e tempo até resolver.
  - Regras conservadoras: barra com stop e alvo conta stop; nada é creditado na barra do preenchimento.
  - Inclui o spread da barra.
- **Tabela `ict_outcomes`:** `snapshot_id`, `status`, `fill_at`, `r_1`, `r_2`, `r_3`, `r_liq`, `mfe_r`, `mae_r`, `resolved_at`, `method_version`.
- **Execução:** a cada 15 min dentro do worker ICT (só leitura de `ict_bars`).
- **Backfill em duas partes:**
  - (a) setups antigos, para registrar a linha de base da seção 1.2;
  - (b) replay causal do motor corrigido sobre as barras em cache, para ter rótulos do motor novo. `replay_symbol` já existe, mas é lento (reanalisa a janela inteira a cada barra) e precisa de otimização ou execução em lote noturna.
- **API `/api/ict/track-record`:** agrupa por tier, timeframe, tipo de zona, liquidez varrida, classe de ativo, killzone e (depois) veredito da IA. Devolve n, acerto, IC de Wilson e E[R], e oculta taxas quando n < 30.
- **UI:** painel "Histórico real", e cada cartão de ideia mostra "parecidos: n, acerto a 2R, IC".
- **Aceite:**
  - o backfill (a) reproduz a seção 1.2 com diferença de até 1 ponto percentual;
  - testes com barras sintéticas para preencher, stop, alvo, tempo e barra ambígua.

### Fase 2 — Probabilidade calibrada (meta-labeling) (2–3 dias, com pelo menos 300 ideias rotuladas do motor novo)

- **Variáveis conhecidas no momento do alerta:**
  - estrutura: timeframe, tipo e altura/ATR da zona, displacement (múltiplo de ATR, FVG), classe da liquidez varrida, pavio/ATR, barras do sweep ao MSS, tipo de MSS;
  - localização: posição na perna, OTE, R até a liquidez oposta;
  - contexto: viés e posição no H4, EdgeFinder (direção e score), minutos até notícia;
  - mercado: classe do ativo, spread/ATR, percentil de volatilidade, hora e dia da semana;
  - histórico recente do ativo.
- **Modelos, em duas etapas:**
  - (1) encolhimento bayesiano por grupo, com a taxa global como prior (beta-binomial). Simples e robusto com pouca amostra.
  - (2) regressão logística regularizada com validação walk-forward por tempo, separando treino e teste para não vazar informação.
- **Verificação:** curva de confiabilidade e Brier score contra a taxa base.
- **Saída:** "P(2R antes do stop) = 34% [27–41], E[R] = +0,05, n = 184 parecidos". O score heurístico fica como "confluência", em segundo plano.
- **Aceite:** no walk-forward, o quintil superior tem E[R] maior que o da base, e o Brier é melhor que a taxa base. Se não passar, a tela mostra só as estatísticas por grupo, sem probabilidade.

### Fase 3 — Revisor de IA com VyceAI / DeepSeek V4.1 (3–4 dias)

| Tarefa | Detalhe |
|---|---|
| 3.1 Cliente | `services/ai/vyce_client.py` no projeto principal, portando o transporte do EdgeFinder (`urllib`, User-Agent explícito por causa do bloqueio Cloudflare 1010, códigos de erro estáveis). Adiciona: nova tentativa com espera crescente para 429/5xx/timeout/conteúdo vazio; registro de tokens e latência por chamada; limite diário `ICT_AI_MAX_REVIEWS_PER_DAY` (padrão 60); circuit breaker. Configuração `VYCEAI_BASE_URL`, `VYCEAI_API_KEY`, `VYCEAI_MODEL` no `config.py` e no `.env.example`. A chave nunca aparece em payload ou log. |
| 3.2 Processo revisor | `services/ict/ai_reviewer.py` (iniciado pelo `run_dashboard.bat`). Lê ideias candidatas no SQLite (deduplicadas, sem supressão por notícia, tier ≥ watch ou probabilidade ≥ limite), monta o payload da seção 7.2, chama o modelo, valida e grava em `ict_ai_reviews` (`idea_id`, `prompt_version`, `model`, `input_hash`, `verdict`, `conviction`, `reasons`, `risks`, `wait_for`, `invalidation`, `summary`, `status`, `tokens`, `latency_ms`). Cache por `input_hash` (mesma entrada não paga duas vezes). Fila com no máximo N por hora. |
| 3.3 Pacote de prompts | `services/ict/prompts/review_v1.py`: prompt de sistema, esquema e exemplos (seção 7). Cada revisão grava a versão do prompt, e qualquer mudança cria versão nova. |
| 3.4 Validação | Enums fechados. 1 a 3 razões e até 3 riscos, cada um citando caminhos que existem no payload. Todo número no texto precisa casar com um número do payload (tolerância de 1 tick). Resumo com até 60 palavras. Falhou: uma nova tentativa com o erro descrito; falhou de novo: grava `status = invalid` e não mostra. |
| 3.5 Modo sombra | A UI mostra "Opinião da IA (em avaliação)". Nada é filtrado. Depois de pelo menos 100 ideias revisadas e rotuladas, compara E[R] de "operar" contra "aguardar/descartar", com IC. Libera o filtro por IA (`ICT_AI_GATE=true`) só se a diferença for positiva e o IC não cruzar zero. |
| 3.6 Sob demanda | Botão "Analisar com IA" no cartão, respeitando o limite diário e o cache. |
| 3.7 Testes offline | `conftest.py` da raiz zera `VYCEAI_API_KEY`. O transporte falso cobre: parse com e sem cerca de código, rejeição de nível inventado, enum inválido, cache, limite, novas tentativas, dica do erro 403/1010 e chave ausente (`not_configured`). Um teste de fumaça real fica separado e só roda com a chave. |

### Fase 4 — Apresentação e notificações (2–3 dias)

**Cartão de ideia** (substitui as linhas por setup):

```
EURUSD · COMPRA · M15 (+ OB H1 dentro de FVG H4)           [acionada há 12 min]
Entrada 1.08560 · Stop 1.08440 · Alvo PDH 1.08790 (1,9R) · Alvo 2 PWH 1.09010 (3,8R)
Histórico parecido: n=184 · 2R antes do stop 34% [27–41] · E[R] +0,05
A favor: sweep da PDL · CHoCH com displacement 2,1 ATR e FVG · zona no OTE da perna
Contra: mínima da Ásia 0,2 ATR abaixo do stop · EdgeFinder misto
IA (em avaliação): AGUARDAR — "esperar fechamento M15 acima de 1.08600; liquidez da
Ásia logo abaixo do stop" · prompt v1 · deepseek-v4.1
[Abrir gráfico]  [Analisar com IA]  [Ver linha do tempo: sweep → MSS → zona → toque]
```

- **Ordenação:** probabilidade calibrada (Fase 2) ou, antes dela, tier + R até a liquidez. A idade da ideia desempata.
- **Grupos:**
  - "Acionadas agora"
  - "Armadas (aguardando retração)"
  - "Resolvidas hoje" (com resultado em R)
  - "Descartadas" (com motivo)
- **Feed estrutural:** agrupado por ideia, como linha do tempo. MSS e sweeps soltos ficam num filtro "estrutura bruta".
- **Histórico real:** por grupo e por veredito da IA, com gráfico de calibração (previsto × observado).
- **Notificações:** só (a) ideia nova acima do limite, (b) preço entrando na zona de ideia ativa, vindo do lado certo, e (c) resumo diário das resolvidas. A mensagem traz níveis, R e probabilidade, e o veredito da IA só depois de validado.

**Aceite:** uma semana com no máximo 20 pushes/dia e zero alerta de preço contra o viés da ideia.

### Fase 5 — Avaliação contínua (contínuo)

- **Relatório semanal automático:**
  - desempenho por grupo;
  - mudança em relação às semanas anteriores;
  - ganho da IA ("operar" × "descartar");
  - taxa de respostas inválidas;
  - custo e latência.
- **Recalibração mensal** do modelo da Fase 2.
- **Prompts:** teste A/B entre versões, comparado nos mesmos tipos de ideia.
- **Chave de desligar:** `ICT_AI_ENABLED=false` volta tudo ao modo sem IA.

**Ordem recomendada:** 0 → 1 → 3 (sombra) e 2 em paralelo assim que houver rótulos → 4 → 5. A Fase 1 é o pré-requisito de tudo: sem resultado medido não dá para saber se a IA ou o score ajudam.

---

## 7. Prompts do projeto (versão `ict-review-v1`)

Os prompts assumem o motor já corrigido na Fase 0 (perna causal, stop estrutural, alvo por liquidez). As definições citadas no prompt de sistema precisam acompanhar o código: a versão do prompt muda sempre que uma definição do motor mudar.

**Parâmetros:**

| Parâmetro | Valor |
|---|---|
| Modelo | `VYCEAI_MODEL` (padrão `deepseek-v4.1`) |
| `temperature` | 0,1 |
| `max_tokens` | 800 |
| `response_format` | `{"type": "json_object"}` |
| Timeout | 60 s |
| Raciocínio estendido | desligado ou esforço baixo; ler só `content` |
| Novas tentativas | 2 (resposta vazia, JSON inválido, 429 ou 5xx) |

### 7.1 Prompt de sistema

```
Você é o revisor de setups ICT/SMC do MetaTrader Dash. Você não executa ordens,
não sugere tamanho de posição e não inventa números. Avalie UM setup já detectado
pelo motor do projeto usando somente os campos do json de entrada.

Definições do motor (não reinterprete):
- Swing: pivô 3/3, confirmado 3 barras fechadas depois.
- MSS: fechamento além do último swing confirmado. CHoCH = contra a tendência
  anterior; BOS = a favor.
- Sweep: pavio além de um pool de liquidez com fechamento de volta em até 3 barras.
  Pools: PDH/PDL (dia anterior), PWH/PWL (semana anterior), máximas e mínimas das
  sessões Ásia/Londres/NY, topos e fundos iguais (EQH/EQL).
- Displacement: corpo ≥ 1,5×ATR(14) fechando no terço extremo da vela; "com FVG"
  quando a vela é o centro de um gap de 3 velas.
- FVG: gap de 3 velas ≥ 0,15×ATR; CE = 50% do gap.
- Order block: última vela oposta antes do rompimento (até 12 barras). Breaker:
  order block invalidado por fechamento, com viés invertido.
- Perna do setup: do extremo do sweep ao extremo do displacement/MSS. Desconto,
  prêmio e OTE (62–79% de retração) são medidos nessa perna.
- Killzones (hora de Nova York): Ásia 18–21h, Londres 02–05h, NY AM 08:30–11h,
  NY PM 13–15h.

Avalie nesta ordem:
1. Maior prazo: htf.h4_bias e htf.h4_leg_side concordam com a direção? Conflito de
   maior prazo pesa mais que qualquer confluência de menor prazo.
2. Liquidez: a liquidez varrida é de maior prazo (PDH/PDL/PWH/PWL ou sessão) ou só
   EQH/EQL? Existe liquidez oposta que sirva de alvo (liquidity.opposing)? Existe
   liquidez do mesmo lado logo além do stop (liquidity.beyond_stop) que pode ser
   caçada antes do movimento?
3. Deslocamento: structure.displacement_atr, structure.displacement_fvg e
   structure.bars_sweep_to_mss (poucas barras = intenção mais clara).
4. Localização: location.side e location.in_ote em relação à direção.
5. Risco: zone.height_atr, levels.targets[0].r. R menor que 1,5 até a primeira
   liquidez oposta indica "aguardar" ou "descartar".
6. Contexto: news.minutes_to_event entre -30 e 30 indica "descartar". edgefinder
   contrário pesa contra. volatility.spread_atr alto pesa contra.
7. Histórico: use stats.similar só se n ≥ 30. Com n menor, diga que a amostra é
   insuficiente e não use a taxa como argumento.

Regras de saída:
- Responda apenas com um objeto json válido no formato do exemplo, sem texto fora dele.
- Use somente preços que aparecem em "levels" ou "liquidity". Não calcule preços.
- Cada razão e cada risco lista em "fields" os caminhos do json que a sustentam
  (exemplo: "sweep.pool", "location.in_ote").
- Não informe probabilidade; a probabilidade do projeto está em "stats".
- Se faltar um dado essencial, use verdict "aguardar" e liste o que falta em "missing".
- Português do Brasil, frases curtas, resumo com no máximo 60 palavras.

Exemplo de saída json:
{"verdict":"aguardar","conviction":"media",
 "reasons":[{"text":"Sweep da PDL seguido de CHoCH com displacement de 2,1 ATR e FVG","fields":["sweep.pool","structure.displacement_atr","structure.displacement_fvg"]}],
 "risks":[{"text":"Mínima da Ásia 0,2 ATR além do stop pode ser caçada","fields":["liquidity.beyond_stop"]}],
 "wait_for":"fechamento M15 acima de 1.08600 (levels.confirmation)",
 "invalidation":"fechamento abaixo de 1.08440 (levels.stop)",
 "target":"PDH 1.08790 (levels.targets[0])",
 "missing":[],
 "summary":"Compra no OTE após sweep da PDL, alvo na PDH com 1,9R. Esperar confirmação: há liquidez da Ásia logo abaixo do stop."}
```

### 7.2 Mensagem do usuário (payload, contrato `ict-review-input-v1`)

```json
{
  "idea_id": "c1f0…", "symbol": "EURUSD", "asset_class": "fx", "direction": "long",
  "timeframe": "M15", "confluent_timeframes": ["H1 OB", "H4 FVG"],
  "detected_at_server": "2026-10-23T15:45:00", "state": "armada",
  "levels": {"entry": 1.08560, "stop": 1.08440, "zone_top": 1.08560, "zone_bottom": 1.08480,
             "confirmation": 1.08600,
             "targets": [{"name": "PDH", "price": 1.08790, "r": 1.9}, {"name": "PWH", "price": 1.09010, "r": 3.8}]},
  "structure": {"mss_type": "CHOCH", "bars_sweep_to_mss": 5, "displacement_atr": 2.1, "displacement_fvg": true},
  "sweep": {"pool": "PDL", "wick_atr": 0.4, "raid_bars": 1},
  "location": {"leg_pct": 0.68, "side": "discount", "in_ote": true},
  "zone": {"kind": "OB", "height_atr": 0.9, "touches": 0},
  "htf": {"h4_bias": "bullish", "h4_leg_side": "discount"},
  "liquidity": {"opposing": [{"name": "PDH", "price": 1.08790, "r": 1.9}],
                "beyond_stop": [{"name": "ASIA_L", "price": 1.08420, "atr_beyond_stop": 0.2}]},
  "session": {"killzone_at_mss": "london_kz", "killzone_now": null},
  "news": {"minutes_to_event": 95, "event": "USD CPI"},
  "edgefinder": {"direction": "mixed", "score": 0.4},
  "volatility": {"atr_percentile_90d": 0.62, "spread_atr": 0.05},
  "checklist": [{"id": "htf_aligned", "ok": true}, {"id": "htf_liquidity_swept", "ok": true},
                {"id": "displacement_fvg", "ok": true}, {"id": "in_ote", "ok": true},
                {"id": "rr_to_liquidity_ge_1_5", "ok": true}, {"id": "news_clear", "ok": true}],
  "stats": {"similar": {"n": 184, "win_2r": 0.34, "ci95": [0.27, 0.41], "exp_r": 0.05},
            "symbol_30d": {"n": 12, "win_2r": 0.25}}
}
```

O payload não contém login, saldo, posições, chave nem histórico de trades do usuário.

### 7.3 Exemplos (few-shot)

- **Composição:** dois exemplos curtos tirados do próprio histórico rotulado, depois da Fase 1:
  - um "operar" que atingiu 2R;
  - um "descartar" com o motivo certo (por exemplo, R até a liquidez menor que 1,5, ou notícia).
- **Sem vazamento:** os exemplos nunca são do mesmo ativo e dia do setup avaliado.
- **Rodízio:** semanal, e a versão do conjunto de exemplos fica gravada na revisão.

### 7.4 Prompt opcional — briefing de killzone (Fase 4/5)

Na abertura de cada killzone, um resumo de até 120 palavras das ideias acionáveis:
- conflitos entre ativos correlacionados (por exemplo, compra em EURUSD e compra em DXY ao mesmo tempo);
- eventos de notícia na janela.

O briefing usa só as ideias e eventos fornecidos e não gera níveis novos.

---

## 8. Métricas de sucesso

| Área | Hoje | Meta |
|---|---|---|
| Pushes por dia | 400–1.271 | ≤ 20, com zero erro 429 do ntfy |
| Ideias duplicadas por trade | cerca de 3 | 1 |
| E[R] a 2R das ideias notificadas | −0,22 (todas) | > 0, com o limite inferior do IC acima de −0,1 depois de 200 ideias rotuladas |
| Calibração (Fase 2) | inexistente | Brier melhor que a taxa base; erro por decil ≤ 5 pontos percentuais |
| IA | inexistente | ganho (E[R] "operar" − "descartar") > 0 com IC; respostas inválidas < 2%; p95 de latência < 60 s; custo dentro do limite diário |

Essas metas são critérios para seguir ou parar, não promessas de resultado. Se a Fase 2 mostrar que nenhuma combinação tem vantagem medível, a decisão correta é exibir isso e não forçar um score.

---

## 9. Riscos e mitigação

| Risco | Mitigação |
|---|---|
| Amostra pequena e overfitting | Walk-forward por tempo, IC de Wilson, n mínimo de 30 por grupo, encolhimento para a taxa base |
| Mudança de regime | Janelas móveis, alerta de deriva no relatório semanal |
| Confiabilidade do VyceAI | Provedor configurável (API oficial da DeepSeek como alternativa), circuit breaker, sistema funciona sem IA |
| Alucinação da IA | Números só do código, validação de níveis e campos, modo sombra |
| Custo | Só candidatas deduplicadas, cache por entrada, limite diário |
| Latência | Processo separado; o alerta nunca espera a IA |
| Custos de execução fora da medição | Spread das barras entra no rotulador da Fase 1 |
| Confiança excessiva do operador | Rótulo "opinião da IA, não recomendação"; sem tamanho de posição; probabilidade com IC e n sempre visíveis |

---

## 10. Decisões que preciso de você

1. **Chave VyceAI:** posso ler `VYCEAI_API_KEY` do `.env` da raiz? Qual limite de chamadas por dia você aceita? (Sugestão: 60.)
2. **Definição de sucesso:** 2R antes do stop é o critério principal? Ou prefere 1,5R ou o alvo de liquidez?
3. **Notificações:** quais você quer no celular? O ntfy gratuito já está estourando a cota diária.
4. **Timeframes:** manter M15 como gatilho (gera mais ruído) ou exigir confirmação em M5, o que precisaria de cache de barras M5?
5. **Ordem:** confirmo começar pelas Fases 0 e 1 (sem IA) e ligar a IA em modo sombra logo em seguida?

---

## 11. Decisões do usuário (24/10/2026)

| Pergunta | Decisão |
|---|---|
| Chave e limite da IA | Usar `VYCEAI_API_KEY`, limite de 300 chamadas por dia (Fase 3, ainda não iniciada). **Superado (24/10):** a credencial real usa nomes de projeto — `METATRADER_DASH_AI_API_KEY` em `.env.ai` (ver §13 e `docs/IA.md`); não existe `VYCEAI_API_KEY` |
| Critério de sucesso | Alvo na liquidez oposta antes do stop |
| Notificações | Só no computador: notificação do Windows com janela e alerta sonoro; nada no celular |
| Gatilho | Exigir confirmação no M5 |
| Escopo autorizado | Fases 0, 1 e 2, mais melhoria da UI, da organização dos alertas e do gráfico |

---

## 12. Análise crítica dos scripts Pine (`Pine Code.txt`)

O arquivo traz cinco indicadores do TradingView:

1. *Smart Money Concepts* (LuxAlgo, Pine v5)
2. *ICT Killzones & Pivots* (TFO, v6)
3. *FVG Volume Profile* (ChartPrime, v6)
4. *ICT Concepts* (LuxAlgo, v5)
5. *Fair Value Gap* (LuxAlgo, v5)

Eles são ferramentas de desenho: nenhum define entrada, stop ou alvo, e nenhum mede resultado. Os painéis só contam ocorrências e taxa de mitigação, o que não é vantagem estatística.

**Licença:** os scripts da LuxAlgo são publicados no TradingView sob CC BY-NC-SA 4.0 (uso não comercial e obras derivadas sob a mesma licença), mas a linha de licença não veio no arquivo colado. O do ChartPrime declara MPL 2.0 no cabeçalho, e o da TFO só traz o aviso de copyright. Por isso nenhum trecho foi copiado: os conceitos aproveitados foram reimplementados no motor Python a partir da ideia.

**Problemas técnicos que impedem copiar a lógica como está:**
- `request.security(..., lookahead = barmerge.lookahead_on)` lendo valores da barra corrente do maior prazo (níveis MTF e FVG MTF do SMC). No histórico isso usa dados futuros e redesenha.
- Pivôs de 50 barras na estrutura "swing" do SMC: o pivô só é confirmado 50 barras depois. Isso serve para desenho, mas é tarde demais para um alerta.
- Limiar automático do FVG baseado na média acumulada desde a primeira barra do gráfico (`ta.cum(...)/bar_index`). O resultado muda conforme o histórico carregado, então não é reproduzível. O motor usa ATR.
- Alertas intrabar (`alert.freq_once_per_bar`, `varip`): disparam antes do fechamento e podem sumir. O motor usa só barras fechadas.

| Conceito | Origem | Decisão | Motivo |
|---|---|---|---|
| MSS = rompimento do swing que **antecedeu** o movimento até a liquidez (zigzag) | ICT Concepts | **Integrar**, medido no replay | O motor aceita qualquer swing 3/3 depois do sweep, o que gera ~125 MSS/dia. Exigir o swing anterior ao sweep é a definição ICT de mudança de estrutura. |
| Topos/fundos iguais como **cluster** (≥2 pivôs dentro de uma faixa de ATR, cancelado se um pivô intermediário rompe a faixa) | ICT Concepts, SMC | **Integrar** | Substitui o par a par sem checagem de rompimento (D15). EQH/EQL foi o pior grupo medido. |
| FVG só quando a vela do meio **fecha além** da borda do gap | Fair Value Gap, ChartPrime | **Integrar**, medido no replay | Remove gaps feitos por pavio com fechamento fraco. Custo zero. |
| Tamanho do gap normalizado (z-score do ChartPrime) | ChartPrime | **Integrar como variável** (gap/ATR) | Entra na probabilidade da Fase 2, não como filtro fixo. |
| Volume dentro do FVG (POC com volume de prazo menor) | ChartPrime | Não integrar agora | Exige volume intrabar e não tem evidência. Fica só o volume relativo da vela de displacement como variável. |
| Máximas/mínimas de sessão (Ásia/Londres/NY em hora de NY) mantidas **até serem mitigadas**, com estatística de acerto | TFO | **Integrar** | Corrige D15 (pools de sessão em hora do servidor, só do dia) e dá alvos de liquidez reais. |
| Strong/weak high/low (extremos da tendência) | SMC | **Integrar** | O weak high/low é o alvo natural (liquidez a ser buscada); entra como candidato de alvo. |
| Filtro de OB em vela de alta volatilidade (troca máxima/mínima quando range ≥ 2×ATR) | SMC | Não integrar | O problema medido foram zonas pequenas (< 0,5 ATR, E[R] −0,38), não grandes (> 1,5 ATR, E[R] −0,05). |
| IFVG, BPR, Volume Imbalance, NWOG/NDOG | ICT Concepts | Não integrar | Mais tipos de zona aumentam o ruído; os breakers (o tipo "invertido" que já existe) foram o pior grupo medido. |
| Janelas de killzone do TFO (Ásia 20–00, NY AM 09:30–11, NY PM 13:30–16) | TFO | Não mudar agora | As definições variam entre autores e a killzone não mostrou efeito medido. Fica registrada como variável para a Fase 2 decidir. |
| Desenho: caixas de zona estendidas até a mitigação com CE, linhas de estrutura com rótulo (BOS/CHoCH/MSS), linhas de liquidez até serem varridas, PDH/PDL/PWH/PWL rotulados, faixas de killzone, extremos strong/weak | todos | **Integrar no gráfico** | Torna o gráfico legível sem mudar a lógica. Fica limitado aos objetos recentes (modo "Present") para não poluir. |
| Ferramenta de posição (caixa de risco e de alvo com R) | prática do TradingView | **Integrar no gráfico** | Mostra entrada, stop, alvo de liquidez e R de cada ideia. |

---

## 13. Estado da implementação (24/10/2026) — FASES 0–2 CONCLUÍDAS; FASE 3 IMPLEMENTADA (SOMBRA)

> **As Fases 0, 1 e 2 estão concluídas e em execução.** A Fase 3 (IA/VyceAI) foi implementada e está em modo sombra: as revisões da IA são coletadas e exibidas na UI, mas não filtram ou reordenam alertas até atingir ≥100 revisões rotuladas com CI positivo. O orçamento diário está em 300 chamadas e a chave foi configurada via `.env.ai` com nomes de projeto (`METATRADER_DASH_AI_API_KEY`), não `VYCEAI_API_KEY`.

### 13.1 O que já está implementado e em execução

- **Motor Fase 0** (`services/ict/engine.py`, `ENGINE_VERSION = "2026-10-24.3"`): vocabulário EdgeFinder, pools de liquidez (HTF, sessão, EQH/EQL e extremos), filtro de fecho do FVG, MSS pré-sweep, OTE causal, alvo na primeira liquidez intacta com R ≥ 1,5, score sem multiplicadores, filtro `max_target_progress` e features `target_progress`/`distance_atr`.
- **Ciclo de vida da ideia** (`services/ict/ideas.py`): `armada → na_zona → confirmada → alvo/stop/tempo`, com finais `expirada/invalidada/descartada/sem_m5`; merge M5/TF gap-aware, retoma de confirmadas, finais imutáveis e estatísticas de resultado.
- **Janelas em tempo de pregão**: as durações (M15 24h/2h/2d, H1 72h/4h/5d, H4 7d/8h/12d) são contadas em minutos cobertos pelas barras fechadas, não pelo relógio. Um fim de semana ou uma pausa de sessão sem barras não consome a janela; o relógio de calendário só alimenta a rede de segurança `horizon` (folga de 2× + 3 dias). Cada ideia ativa guarda `window` = fase, minutos usados/totais e "restam X de pregão", mostrado na API, na UI e nas notificações.
- **Worker M5 racionado**: após o incidente de 24/10 (uma leitura de 1 000 barras M5 por símbolo travou o dono do MT5 durante 86 s e atrasou os alertas), o worker passou a ler 300 barras na primeira vez e 120 nas seguintes, 1 símbolo novo por chamada, backoff de 900 s, só para símbolos a menos de 1 ATR da zona, com pausa se o snapshot MT5 estiver stale e timeout de 10 s.
- **Persistência** (`services/storage/sqlite_store.py`, migração 3): tabela `ict_ideas` e métodos `upsert_ideas/get_idea/list_ideas/known_setup_ids/ideas_for_training/delete_ideas/bar_symbols/last_bar_time/list_bars_since`.
- **Notificações** (`services/ict/notifier.py`): toast do Windows com AUMID registado, sons `winsound`, orçamento diário e ntfy desligado para o ICT (`ICT_NOTIFY_NTFY=false`).
- **Calibração e replay** (`services/ict/calibration.py`, `services/ict/backfill.py`): regressão logística em numpy com prior random-walk, validação fora da amostra, `gate_ready` e backfill causal multiprocessado com ideias `source="replay"`.
- **Worker** (`services/ict/alert_worker.py`): ideias, M5 racionado, alertas `IDEA_*`, estado com offset/ideias/notificações/calibração e treino periódico. O worker continua **read-only** (`GET_RATES`, `GET_TICKS`, `GET_ASSETS`), sem qualquer execução de ordens.
- **API e UI** (`api/main.py`, `src/pages/IctAlerts.jsx`, `src/ict/IctChart.jsx`): `/api/ict/ideas`, `/api/ict/ideas/{id}`, `/api/ict/track-record`, `/api/ict/chart` estendido, quadro de ideias, detalhe, track record, feed e overlay do gráfico.

### 13.2 Resultados medidos no replay causal

Relatório: `data/backtest_reports/ict_backfill_20261024_0728.json` (não versionado, por estar em `data/`). Replay refeito depois das janelas em tempo de pregão: com janelas mais longas em calendário, mais setups são anexados à ideia em andamento e nascem menos ideias distintas — a amostra caiu de 1 085 para 759 ideias, sem mudar o veredito.

- 61 símbolos, **759 ideias** de replay e **492 limit trades** resolvidos.
- Acerto: **17,6%** (IC 95%: 14,4–21,2); E[R] médio **−0,240**; RR médio 4,76.
- Por timeframe: H4 com **23,7%** e E[R] **−0,003** (n=101, praticamente no zero); M15 com 16,4% e −0,24R (n=215); H1 com 15,5% e −0,38R (n=176).
- Por tier: A+ com **+0,82R** (n=8, total +6,5R) e 42,9% de acerto; A com −0,29R (n=92); watch com −0,25R (n=392). O A+ continua a ser a única faixa positiva, mas com 8 trades não é vantagem confirmada.
- M5 confirmado: 9 trades, 1 acerto, −0,755R — amostra insuficiente para validar o modelo M5.

Calibração limit: n=484, `ship=true`, skill de Brier **0,085**, mas `gate_ready=false`: o melhor quinto por E[R] previsto ainda perde **−0,33R** fora da amostra (média −0,41R). Ou seja, o modelo ordena melhor que a média, mas nenhuma faixa tem E[R] positivo; as notificações continuam gateadas por tier **A/A+** (`ICT_NOTIFY_MIN_SCORE=70`), não por E[R]. O modelo pode ser retreinado, mas ainda não deve decidir o que notificar.

### 13.3 O que falta (não concluído)

1. **Calibração com vantagem confirmada**: o modelo `limit` foi retreinado com o novo replay, mas `gate_ready=false` (ver 13.2). As notificações continuam gateadas por tier A/A+ até existir vantagem fora da amostra; o gate por E[R] só liga sozinho quando `gate_ready=true`.
2. **Mais ideias live resolvidas**: o modelo M5 tem poucas amostras e não pode ser validado; precisa de trades confirmados no M5 a fechar.
3. **Fase 3 (IA)** implementada e validada (226 testes offline + smoke live, 36 testes de AI passando): chave em `.env.ai` com nomes de projeto (`METATRADER_DASH_AI_API_KEY`), worker read-only, modo sombra, orçamento 300/dia + 12/hora, circuit breaker (5 falhas / 900s cooldown), cache por input hash. Aguardando ≥100 revisões rotuladas para ativar o gate.
4. **Decisão pendente sobre o ntfy global**: o ICT está só no desktop (`ICT_NOTIFY_NTFY=false`), mas os outros alertas do projeto ainda usam ntfy. Falta decidir se o ntfy deve ser desligado também para o resto.

### 13.4 Como operar o estado atual

- Worker ICT: `py -u -m services.ict.alert_worker` (log em `logs/ict_alerts.log`; o `run_dashboard.bat` trunca o log, por isso mover o antigo para `logs/ict_alerts.pre-*.log` antes de relançar).
- API: `py -u -m uvicorn api.main:app --port 8000` (log em `api.log`).
- UI: `npm run dev` ou o preview do Vite em `http://127.0.0.1:5173`.
- Janelas: contadas em minutos de pregão (barras fechadas). O board e o detalhe mostram "restam X de pregão"; não há hora absoluta de expiração. Uma sexta-feira com o mercado fechado no fim de semana mantém a ideia exatamente onde estava.
- M5 racionado: 300 barras na primeira leitura, 120 nas seguintes, 1 símbolo novo por chamada, backoff de 900 s após falha, só perto da zona (`M5_NEAR_ATR=1.0`), pausa se o snapshot MT5 estiver stale e timeout de 10 s.
- Dependência operacional: o worker ICT só lê o snapshot do worker MT5. Se o worker MT5 ou a API morrerem, o ICT publica `WAITING_WORKER` e tenta de novo a cada 20 s, sem alterar o estado das ideias. A 24/10/2026, entre ~07:27 e ~07:32, o worker MT5 (PID 3528) e a API pararam sem crash no Event Log (o watchdog já tinha sinalizado um call MT5 wedged às 07:17); a conta fechou flat às 07:23 com +14,38 e ambos foram relançados (worker MT5 PID 4348; API e snapshot frescos). O backfill tinha terminado às 07:28:34 e os avisos de lock do `command_queue` cessaram depois disso.
- `recent_errors` no status reflete a última tentativa (é limpo no início de cada ciclo), não o histórico do processo; assim uma falha de rede antiga não fica pendurada na UI depois da recuperação.
- Configuração relevante: `ICT_PUSH_PER_DAY=20`, `ICT_NOTIFY_NTFY=false`, `ICT_M5_BARS_KEEP=7000`, `ICT_IDEA_MIN_SCORE=55`, `ICT_NOTIFY_MIN_SCORE=70`.

### 13.5 Verificação

Em 24/10/2026, a suíte completa passou **226 testes** (`py -3 -m pytest -q -p no:warnings`), incluindo os novos casos de janela em tempo de pregão (`test_windows_count_trading_bars_not_the_calendar_clock`, `test_a_weekend_gap_is_not_trading_time`), o contrato `deadline`/`window` da API e a limpeza dos erros antigos (`test_a_successful_cycle_does_not_keep_errors_from_an_earlier_outage`). O `npx vite build` passou, o screenshot final de `#ict` foi refeito em 1680×2300 (cards, chips, detalhe, gráfico e labels sem sobreposição) e a API respondeu a `/api/ict/ideas?scope=board`, `/api/ict/ideas/{id}` e `/api/ict/track-record`. O worker foi reiniciado com o código novo e as três ideias expiradas pelo relógio antigo foram reavaliadas (`EURGBP H1`, `VIX H4`, `US2000 H4` voltaram a `na_zona`, com 3,7 h / 7,8 h / 5,1 h de pregão restantes).
