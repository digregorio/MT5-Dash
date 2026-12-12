# ICT Value Profile — Fase A: operação e limites do diagnóstico

Data do desenho: 2026-12-02. Este documento descreve a Fase A implementada. As Fases B/C continuam **não implementadas**.

## 0. Reconciliação operacional na integração

Runs locais podem existir, mas **runs concluídos não equivalem a aceite operacional**. Nenhuma contagem, conclusão ou aprovação foi copiada do checkout de referência. A evidência local precisa ser auditada quanto à configuração dos ativos, baselines de ideias/notificações, checkpoint/resume real e integridade/proveniência M15 antes de qualquer aceite explícito.

O default de código continua `ICT_VP_SYMBOLS={}`. O mapa medido presente em `.env.example` não altera esse default nem representa aprovação humana. `no_measured_effect` e `candidate_for_phase_c` não autorizam promoção automática, e as Fases B/C continuam fora do escopo. Estado e pendências: `docs/STATUS.md`.

## 1. Pergunta e fronteira

O diagnóstico mede se POC, VAH e VAL da sessão anterior ajudam a explicar os resultados de sweeps e ideias ICT **já persistidos**. A pergunta primária é:

> Para ideias `live` com entrada `limit`, o ponto médio da zona estar dentro ou fora da value area da sessão anterior está associado a uma diferença de E[R] líquido?

A Fase A é observacional e somente leitura sobre a população existente. Ela não cria entradas, pools, alvos ou ordens; não altera `ict_ideas`, setups, stops, score, tier, features, modelos, replay atual ou notificações; não treina calibração; não adiciona gates de automação. Uma associação positiva ou negativa é evidência para revisão, não promessa de edge nem prova de causalidade.

**Não existe rótulo fixo de 2R.** Os outcomes são os já definidos pelo ciclo de vida ICT: acerto do alvo de liquidez antes do stop, stop ou tempo. O braço M5 é secundário; `limit` é o braço primário.

## 2. Arquitetura canônica

| Camada | Código | Responsabilidade |
|---|---|---|
| Perfil puro | `services/ict/value_profile.py` | Sessão NY, bins, cobertura, POC/VAH/VAL; sem relógio, store ou MT5. |
| Observações causais | `services/ict/vp_observations.py` | Anota uma ideia sem mutá-la e congela outcomes no cutoff. |
| Persistência | `services/storage/sqlite_store.py`, schema atual 17 (tabelas VP desde o schema 16) | `ict_vp_runs`, `ict_vp_profiles` e `ict_vp_observations`; checkpoints transacionais. |
| Estatística | `services/ict/vp_metrics.py` + `services/ict/ideas.py:outcome_stats()` | Coortes separadas, bootstrap e conclusão pré-registrada. |
| Execução | `services/ict/vp_runner.py` + hook `maybe_vp_diagnostic()` em `services/ict/alert_worker.py` | Fila, retomada e blocos cooperativos no worker ICT existente. |
| API | `api/main.py` + `services/ict/vp_api.py` | Enfileirar e ler artefatos; GETs do diagnóstico não recalculam perfil nem bootstrap. |
| Dashboard | `src/ict/vpDiagnostic.js` + `src/ict/ValueProfileDiagnostic.jsx` | Progresso, cobertura, coortes, exclusões e conclusão. |
| Gráfico | `src/ict/vpChart.js` + camada `valueProfile` em `src/ict/layers.js`/`IctChart.jsx` | Sobreposição histórica opcional, desligada por padrão. |

A API continua bridge-only e não abre threads de trabalho. O runner usa barras M15 já cacheadas no SQLite; não chama MT5, `replay_symbol`, `train_models` ou notifier. O hook é executado antes do early return por worker indisponível, portanto uma fila pode avançar mesmo sem MT5, desde que o worker ICT esteja executando e os dados necessários já existam no cache.

## 3. Configuração e revisão obrigatória por ativo

Defaults de código:

```env
ICT_VP_DIAGNOSTIC_ENABLED=true
ICT_VP_DIAGNOSTIC_MAX_SECONDS=2.0
ICT_VP_MIN_COVERAGE=0.90
ICT_VP_MAX_BINS=512
ICT_VP_SYMBOLS={}
```

O `.env.example` desta integração também contém um mapa medido de ativos, com `price_step`/`expected_m15_bars` e a data da medição em comentários. Esse conteúdo não é um default vazio nem um aceite: revise cada entrada e a especificação atual da corretora antes de usar o diagnóstico operacionalmente.

- `ICT_VP_DIAGNOSTIC_ENABLED` habilita o hook, mas **não inicia trabalho por si só**: é preciso um POST ou o botão da UI para criar uma execução.
- `ICT_VP_DIAGNOSTIC_MAX_SECONDS` é um orçamento cooperativo por bloco, verificado entre ideias e antes da finalização; não é preempção rígida de uma operação já iniciada.
- `ICT_VP_MIN_COVERAGE` é a cobertura mínima do perfil; o padrão é 0,90.
- `ICT_VP_MAX_BINS` limita o perfil a 512 bins por padrão. Exceder o limite exclui a observação; o passo nunca é aumentado implicitamente.
- `ICT_VP_SYMBOLS` é um objeto JSON sem curinga. A chave pode ser o símbolo da corretora ou o símbolo canônico; a entrada exata da corretora tem precedência. O valor contém `price_step` e, opcionalmente, `expected_m15_bars` (padrão 96).

Exemplo **inteiramente sintético**, sem recomendação para qualquer ativo real:

```env
ICT_VP_SYMBOLS={"ATIVO_DE_EXEMPLO":{"price_step":0.25,"expected_m15_bars":96}}
```

Antes de uma execução operacional, o operador deve revisar, para cada ativo:

1. identidade broker/canônica e aliases, sem assumir que uma configuração vale para outro símbolo;
2. `price_step` adequado ao instrumento e à resolução desejada, sem inferência silenciosa de tick size;
3. `expected_m15_bars` da sessão 17:00→17:00 confirmada para aquele ativo, incluindo pausas e particularidades do calendário;
4. disponibilidade e integridade das barras M15 fechadas no cache;
5. regra histórica de offset servidor→UTC usada pelo backfill ICT.

O padrão `{}` não faz fallback: cada ideia sem entrada válida é preservada como exclusão `missing_symbol_config`. Configuração inválida gera `invalid_symbol_config` ou erro fatal de configuração da execução, conforme o campo. A configuração, os símbolos e os limites são copiados para a execução no momento da fila; editar `.env` depois não reescreve uma execução congelada.

## 4. Sessão, perfil e cobertura

### Sessão anterior e validade

- A referência é o `detected_at` da própria ideia, correspondente ao fechamento da barra de detecção.
- Seleciona-se somente a sessão 17:00→17:00 `America/New_York` imediatamente anterior, já fechada. `ZoneInfo` aplica o DST real de Nova York.
- Timestamps naive do servidor são convertidos barra a barra com a regra histórica `backfill.offset_rule()`; limites persistidos `*_utc` são UTC explícito.
- O perfil é válido de `session_end_utc`/`valid_from_utc` até as 17:00 NY seguintes (`valid_until_utc`). O overlay não se estende além desses limites.
- Somente ativos 24/7 (crypto) negociam todas as sessões 17:00→17:00. Para os demais, uma sessão vazia **ou parcial** que feche num sábado ou domingo NY recua até a última sessão cheia (ideia de segunda usa o perfil de sexta); a `profile_id` reflete a sessão recuada. Falha em dia útil é lacuna real e exclui de imediato, sem recuo.
- `expected_m15_bars` deve refletir a sessão real do ativo, não 24h: crypto e FX em dia útil preenchem 96 barras; índices/metais e petróleo WTI operam ~92 (pausa diária); Brent spot opera ~84. Com o padrão 96, o Brent (84/96 = 0,875 < 0,90) seria excluído mesmo em sessão cheia. Valores medidos do cache estão em `.env.example`.
- A cohort primária usa apenas M15. Não há fallback automático para H1 nem mistura de M15/H1.

### Algoritmo `range_uniform_v1`

1. Somente barras cuja abertura está dentro da sessão e cujo fechamento, pela duração M15, não ultrapassa o fim são aceitas. Barras que cruzam a fronteira ficam de fora.
2. Aberturas UTC duplicadas contam uma única vez; a última barra duplicada prevalece, como na série ICT.
3. `coverage = min(1, observed_unique_bars / expected_m15_bars)`. Cobertura abaixo do mínimo exclui com `insufficient_coverage`.
4. Os preços usam bins inteiros de largura `price_step`. Em cada vela, o tick volume é distribuído proporcionalmente ao comprimento da interseção `[low, high]` com cada bin; o volume total é conservado. Uma vela de range zero atribui todo o volume ao bin do fechamento.
5. POC é o ponto médio do bin de maior volume; empates escolhem o menor preço.
6. A value area parte do POC e cresce contiguamente até conter pelo menos 70% do volume, escolhendo o vizinho de maior volume e, em empate, o de menor preço. VAL e VAH são as bordas externas dos bins selecionados.
7. Mais de 512 bins, no padrão, exclui com `too_many_bins`; preço/volume inválido ou ausência de barras também é explícito.

### Tick volume não é book

O resultado é uma aproximação baseada em **tick volume de candles**, distribuído uniformemente pelo range. Ele não mede volume real negociado, agressão compradora/vendedora, bid/ask, profundidade, ordens pendentes ou liquidez de book. A distribuição dentro da vela é uma hipótese do algoritmo, não uma reconstrução de ticks individuais. Toda leitura visual e estatística deve manter essa limitação.

## 5. Ciclo de vida e semântica congelada

### Navegação e apresentação

- A aba dedicada **Value Profile** (`#vp`) concentra o diagnóstico; **Alertas ICT/SMC** permanece dedicada a ideias, gráfico, resultado medido e feed.
- Execução/progresso, cobertura, seletores de coorte, comparação primária e conclusão ficam no fluxo principal. **Observações e exclusões**, **diagnósticos secundários** e **execuções anteriores e continuações** começam recolhidos em `<details>`, sem alterar os dados ou o controller.
- Ao abrir uma observação, a UI navega para `#ict/<idea_id>`. A execução selecionada é preservada em `sessionStorage` sob `ict_vp_run_id` e usada pelo gráfico da ideia em `vp_run_id`, mantendo a camada **VP anterior** correta ao alternar entre abas.

### Início

Na aba **Value Profile** (`#vp`), clique em **Iniciar diagnóstico**. A UI envia:

```json
{"days": 90, "sources": ["live", "replay"]}
```

O POST retorna 202 e apenas cria `queued`. `days` deve ser inteiro positivo; as fontes aceitas são `live` e/ou `replay`. Só uma execução `queued`/`running` é permitida; conflito retorna HTTP 409. Se o heartbeat do worker estiver ausente/velho, a UI ainda permite enfileirar, mas deixa claro que o trabalho não está rodando e será retomado quando o worker voltar.

No momento da fila são congelados:

- `cutoff_at`, janela `days` e fontes;
- lista ordenada de IDs de ideias elegíveis e `total`;
- configuração de símbolos, cobertura e limite de bins.

Novas ideias não entram no total. Outcomes resolvidos depois do cutoff ficam vazios/não resolvidos na observação. Cada observação guarda hash da ideia, identidade `live`/`replay` e os braços `limit` e `m5` separadamente. O runner não grava na ideia original.

### Estados e checkpoints

| Estado | Significado |
|---|---|
| `queued` | Persistida, ainda sem processamento. |
| `running` | O worker processou ou está processando blocos. |
| `completed` | Finalizada sem `processing_error`. |
| `completed_with_errors` | Finalizada com uma ou mais ideias excluídas por `processing_error`. |
| `failed` | Erro fatal da execução; `error` e `completed_at` são persistidos. |
| `stalled` | **Somente apresentação**: execução ativa cujo heartbeat excede `max(120, 3 × ICT_TICK_POLL_SECONDS)` segundos. Não é gravado como estado do run. |

A cada ideia, perfil opcional + observação idempotente + contadores/heartbeat são gravados em uma única transação. Após cada bloco, o resumo parcial é persistido sem IC bootstrap. A retomada remove os IDs já observados da fila congelada, evitando duplicatas e progresso fictício. A finalização é uma unidade separada: se o orçamento acabar, o próximo bloco calcula o resumo final.

O resumo final usa 1.000 reamostragens e seed `20261202`. As últimas 20 execuções terminais são preservadas; execuções ativas nunca são expurgadas. Perfis sem referência são removidos apenas na poda.

## 6. API e uso da UI

### Endpoints

| Contrato | Uso |
|---|---|
| `POST /api/ict/vp/diagnostic/runs` | Corpo `{"days":90,"sources":["live","replay"]}`; retorna 202 e o run enfileirado. Não calcula perfil. |
| `GET /api/ict/vp/diagnostic?run_id=&source=live&kind=limit` | Sem `run_id`, seleciona o mais recente. Retorna `run`, `runs`, `summary`, `roadmap`, `effective_status`, `worker_heartbeat` e as chaves aditivas `source` e `kind`, que ecoam os seletores da resposta. |
| `GET /api/ict/vp/diagnostic/observations?run_id=&status=&group=&limit=50` | Retorna `items`, `total` e `limit`. `total` é a contagem completa do filtro, não apenas a página. `limit` varia de 1 a 500. |
| `GET /api/ict/vp/diagnostic/observations/{idea_id}?run_id=` | Retorna a observação com `profile` embutido; sem run, usa a observação da execução mais recente da ideia. Ausência retorna 404. |
| `GET /api/ict/chart?...&idea_id=...&vp_run_id=...` | Acrescenta `value_profile`, nullable, sem remover chaves existentes. Só uma observação incluída do run correspondente fornece o perfil; ausente/excluída retorna `null`, nunca uma aproximação pelas barras atuais. |

Filtros de observações: `status=included|excluded`; para incluídas, `group=inside|outside`; para excluídas, `group` é o motivo, por exemplo `insufficient_coverage`. Os GETs do diagnóstico apenas leem store e artefatos persistidos. O comportamento já existente de `/api/ict/chart` para obter suas barras permanece inalterado; o acréscimo VP não faz uma chamada MT5 própria.

As chaves `source` e `kind` no GET do relatório são aditivas ao contrato original e servem para identificar a coorte selecionada na apresentação. Dentro de cada comparação persistida, `source` e `kind` também identificam sua coorte; `live`/`replay` e `limit`/`m5` nunca são agregados numa única taxa.

### Painel

- Progresso é `processed/total`, nunca `included/total`; texto equivalente acompanha `<progress>`.
- A UI mostra item atual, heartbeat do run e do worker, incluídas, excluídas, pendentes, falhas e os cinco motivos de exclusão mais frequentes.
- Os seletores escolhem execução, fonte e braço. A tabela e o SVG acessível mostram os mesmos valores de E[R] líquido e IC.
- Polling: 5 s para `queued`/`running`/`stalled`; 60 s fora desses estados. Cancelamento e sequência impedem respostas atrasadas de sobrescrever uma seleção nova.
- Em falha transitória, o último relatório válido e observações com proveniência conhecida são preservados e marcados como prévia parcial/dados preservados. Um resultado final retido após falha de atualização não anuncia conclusão final.
- As observações e exclusões são filtráveis; clicar numa ideia abre seu detalhe ICT.

### Overlay histórico

Com uma execução selecionada e uma ideia aberta, ative **VP anterior** (`valueProfile`), desligada por padrão. Para perfil incluído, o gráfico existente desenha uma value area e exatamente POC/VAH/VAL somente entre `valid_from_utc` e `valid_until_utc`. Os preços entram no autoscale apenas com a camada ativa. Perfis parciais são identificados como provisórios. A nota sempre recorda: tick volume proporcional, diagnóstico, não liquidez de book. Sem perfil ou com exclusão não há formas nem preços VP; o motivo permanece visível na tabela de observações.

## 7. Definições exatas das métricas

### Elegibilidade e outcomes

Somente observações `included`, da fonte selecionada e com `timeframe=M15`, entram nas comparações. Há quatro coortes independentes: `live/limit`, `live/m5`, `replay/limit` e `replay/m5`.

- `zone_mid = (zone.top + zone.bottom) / 2`.
- `zone_in_value = (VAL <= zone_mid <= VAH)`, inclusive nas bordas.
- **Dentro**: `zone_in_value=true`. **Fora**: complemento elegível com `zone_in_value=false`; não é uma baseline previamente agregada.
- `n_observations`: todas as observações incluídas no lado.
- `n` de `outcome_stats`: outcomes `alvo`, `stop` ou `tempo` com `result_r` disponível no cutoff.
- `decided = wins + losses`: somente `alvo` e `stop`; timeouts não entram na taxa de acerto.
- `unresolved = n_observations - n`.
- `win_rate = wins / decided`, com IC95% de Wilson quando `decided>0`.
- `exp_r`: média de `result_r` sobre outcomes resolvidos, **incluindo timeouts**.
- `exp_r_net`: E[R] bruto menos `ICT_COST_R`, preservando a definição existente de custos.
- `delta_exp_r_net = exp_r_net(inside) - exp_r_net(outside)`, dentro da mesma fonte e do mesmo braço.

### Diagnósticos secundários

- `zone_poc_ahead_atr = direction_sign × (POC − zone_mid) / ATR`, com `direction_sign=1` para compra e `-1` para venda. Positivo significa POC no lado do alvo; os grupos são `ahead`, `behind`, `at`.
- `sweep_nearest_value_atr`: distância absoluta do preço varrido ao nível mais próximo entre POC/VAH/VAL, dividida por ATR, com `sweep_nearest_value_level`.
- `stop_nearest_value_atr`: a mesma distância para o stop, com `stop_nearest_value_level`.

Esses grupos, M5 e replay fora da replicação exigida são secundários/exploratórios; ranking bruto não decide conclusão nem promoção.

### IC da diferença

O bootstrap reamostra com reposição clusters `(canonical_symbol, detected_at[:10])`, mantendo todas as linhas de cada cluster juntas. O IC usa percentis 2,5% e 97,5% das diferenças válidas. O relatório informa reamostragens solicitadas/válidas, seed, número de clusters e unidade. Prévias parciais usam `bootstraps=0` e `delta_ci95=null`; a UI não inventa IC.

### Conclusões pré-registradas

| Conclusão | Condição exata |
|---|---|
| `candidate_for_phase_c` | `live/limit` tem pelo menos 30 outcomes decididos dentro **e** 30 fora; o IC95% da diferença primária exclui zero; `replay/limit` tem pelo menos 30 decididos por lado e diferença com o mesmo sinal não zero da primária. |
| `no_measured_effect` | `live/limit` atinge 30 decididos por lado e o IC95% da diferença inclui zero. |
| `inconclusive` | Todos os demais casos: amostra insuficiente, IC ausente, replicação ausente/insuficiente, sinal divergente ou demais combinações. |

`candidate_for_phase_c` só autoriza considerar revisão humana; não liga automação nem implementa Fase C. `no_measured_effect` significa “não medido nesta execução”, não inexistência de efeito. Efeitos negativos permanecem visíveis e podem satisfazer a regra de associação; nenhum ranking descarta o resultado.

## 8. Exclusões e falhas

Excluir não é descartar silenciosamente: a linha permanece no run, entra nos contadores e pode ser filtrada. Em exclusões normais, `profile` e `diagnostics` são nulos.

| Motivo | Causa |
|---|---|
| `missing_symbol_config` | Nenhuma entrada broker/canônica em `ICT_VP_SYMBOLS`. |
| `invalid_symbol_config` | `price_step`/`expected_m15_bars` ausente ou inválido. |
| `invalid_idea` | Campos, direção, ATR, zona, sessão ou timestamp necessários inválidos/ausentes. |
| `no_profile_bars` | Nenhuma barra M15 fechada integralmente contida na sessão. |
| `insufficient_coverage` | Cobertura abaixo de `ICT_VP_MIN_COVERAGE`. |
| `too_many_bins` | Range do perfil excede `ICT_VP_MAX_BINS`. |
| `invalid_volume` | Volume ausente, não finito, negativo ou total não positivo. |
| `invalid_price` | Preço não finito, `high<low` ou close fora de `[low,high]`. |
| `processing_error` | Exceção isolada ao processar uma ideia, inclusive ideia congelada que deixou de existir; incrementa `failed` e pode levar a `completed_with_errors`. |
| `unknown` | Apenas fallback de apresentação para uma exclusão antiga sem motivo. |

Um erro fatal de configuração/execução pode marcar o run inteiro `failed`; isso não é convertido em sucesso estatístico.

## 9. Limites de interpretação e aceite operacional

Testes sintéticos de implementação não validam utilidade estatística. Também não validam provedor real, MT5, banco operacional, restart de serviço, checkpoint/resume em produção nem invariância operacional de notificações. Cobertura configurada pelo operador não é um calendário de mercado inferido automaticamente. Amostras de 30 por lado são somente o gate pré-registrado mínimo, não garantia de poder, estabilidade ou capacidade de generalização. Resultados secundários exigem cautela adicional com multiplicidade e exploração.

A aceitação operacional está **pendente** e exige aprovação nova e explícita. Só então, com valores reais revisados de `ICT_VP_SYMBOLS` e dashboard real já em execução:

1. registrar baselines de contagens/outcomes das ideias e estado de notificações;
2. enfileirar um diagnóstico de 90 dias;
3. observar checkpoints e uma retomada real, sem alterar o banco ou reiniciar serviços apenas para produzir evidência;
4. confirmar que contagens/outcomes e notificações permaneceram inalterados;
5. capturar o `run_id` concluído e revisar cobertura, exclusões, amostra e conclusão.

Runs locais concluídos não equivalem a aceite operacional e nenhuma execução da Fase A é evidência para B/C sem configuração real de ativos revisada, gates operacionais e revisão humana explícita. As Fases B/C continuam **não implementadas**. Os comandos e a evidência histórica de implementação estão em `docs/forensics/2026-12-02-ict-value-profile-diagnostic-verification.md`; o estado vigente está em `docs/STATUS.md`.

## 10. Gates completos das continuações — fora do escopo

### Fase B — value como origem de sweep, exploratória

**Gate de entrada:** somente por decisão humana após revisar uma Fase A concluída e sua cobertura, com decisão explícita de testar descoberta de novas ideias.

Se e somente se esse gate for aprovado, a futura implementação deverá:

- calcular o mesmo snapshot, mas usar VAH/VAL somente como pools `sweep-only`; POC não vira pool até existir regra bilateral e deduplicação;
- criar `pool_class="value"` explicitamente, sem deixar o fallback atual classificá-lo como `session`;
- não permitir value como alvo e provar que toda a cohort não-`value` permanece byte-equivalente;
- manter a futura Fase B sob flag desligada por padrão, com replay puro ou banco separado e `--no-train`, sem escrita na cohort replay atual;
- medir incremento de cobertura e E[R] líquido contra baseline no mesmo recorte; resultado positivo ou negativo pode ser informativo, e ranking bruto não decide promoção ou remoção.

Nenhum código ou flag de configuração da Fase B foi adicionado pela Fase A.

### Fase C — no máximo duas features e sombra prospectiva

**Gate de entrada:** somente após efeito estável e revisão/aprovação humana da Fase A ou B.

Se e somente se esse gate for aprovado, a futura implementação deverá:

- selecionar no máximo duas variáveis conhecidas na detecção, sem busca exaustiva de limiares;
- incluir `zone_side_of_poc` apenas com codificação coerente com a direção do trade;
- versionar modelo/features, validar walk-forward com purge e comparar Brier e E[R] líquido fora da amostra;
- manter notificações inalteradas durante sombra prospectiva;
- exigir evidência prospectiva separada e aprovação humana explícita para qualquer gate operacional.

Nenhum treino, feature, gate ou flag da Fase C foi adicionado pela Fase A.
