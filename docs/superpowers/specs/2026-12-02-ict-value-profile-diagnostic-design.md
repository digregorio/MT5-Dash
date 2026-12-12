# ICT Value Profile — desenho da Fase A (diagnóstico)

> **Reconciliação (2026-12-10):** `implemented_offline`. O desenho foi integrado em `b24a128`; runs locais posteriores não equivalem a aceite operacional nem abrem B/C. Consulte `docs/STATUS.md` e o runbook VP.

Data: 2026-12-02.

## Intenção

Medir se POC, VAH e VAL da sessão anterior ajudam a explicar os resultados dos sweeps e das ideias ICT **já existentes**, sem criar entradas, alterar alvos, mudar score ou influenciar notificações. O dashboard deve tornar o andamento, a cobertura, as exclusões e a força da evidência visíveis enquanto o diagnóstico executa.

A pergunta primária é:

> Para ideias `live` com entrada `limit`, o ponto médio da zona estar dentro ou fora da value area da sessão anterior está associado a uma diferença de E[R] líquido?

A pergunta é diagnóstica, não uma promessa de edge. Uma associação negativa também pode ser útil para explicar falhas.

## Objetivos

- Calcular POC/VAH/VAL com volume proporcionalmente distribuído pelo range das velas e conservação do volume total.
- Usar somente a sessão 17:00→17:00 `America/New_York` imediatamente anterior à detecção, já fechada e congelada.
- Anotar ideias `live` e `replay` existentes sem alterar `ict_ideas`, setups, entradas, stops, alvos, score, tier ou notificações.
- Manter `limit` como braço primário e M5 como braço secundário; live e replay nunca são misturados numa mesma taxa.
- Expor no dash execução, progresso real, heartbeat, cobertura, exclusões, resultados parciais, comparação primária e conclusão honesta.
- Permitir inspeção visual do perfil histórico de uma ideia no gráfico ICT, sob uma camada opcional.
- Persistir perfis, observações e execuções para auditoria e retomada após restart.

## Não objetivos e anti-objetivos

- Não adicionar `pool_class="value"`, não criar pools e não mudar `liquidity_pools()` nesta fase.
- Não implementar `ICT_VP_POOLS` nem qualquer scaffold de geração de sinais da Fase B.
- Não treinar calibração, não adicionar features ao modelo e não ativar gates da Fase C.
- Não criar um rótulo fixo de 2R; a métrica principal continua sendo alvo de liquidez antes do stop.
- Não usar “ficou no topo” como critério de sucesso ou descarte.
- Não inferir silenciosamente tick size, calendário ou número esperado de barras por ativo.
- Não misturar fontes M15/H1 na cohort primária nem apresentar tick volume como volume real ou liquidez de book.
- Não executar MT5, abrir threads de trabalho na API ou acessar o banco operacional nos testes.

## Abordagens consideradas

1. **Diagnóstico sobre a população existente, com UI e execução resumível (escolhida).** Preserva as ideias e responde diretamente à pergunta sobre as falhas atuais. A UI publica somente artefatos persistidos pelo worker ICT.
2. **Injetar VAH/VAL como pools imediatamente.** Mede descoberta de novos setups, mas muda a população e pode mudar alvos; fica registrado como Fase B condicionada.
3. **Somente um relatório offline.** Seria menor, mas não atende ao requisito de acompanhar progresso, cobertura e inspeção visual no dashboard.
4. **Job dentro da API.** Foi rejeitado porque uma execução longa bloquearia ou concorreria com a API e quebraria o padrão de processos do projeto.

## Decisões de implementação

### Perfil e sessão

- Algoritmo versionado como `range_uniform_v1`.
- Fonte primária: barras M15 fechadas e integralmente contidas na sessão. Não há fallback automático para H1 na cohort primária.
- A sessão é convertida barra a barra para UTC usando o offset histórico já fornecido por `backfill.offset_rule()`; os limites usam `ZoneInfo("America/New_York")` e DST real.
- O preço usa bins inteiros de largura `price_step`. Em cada vela, o volume é dividido pelo comprimento da interseção `[low, high]` com cada bin; vela de range zero tem todo o volume atribuído ao bin do fechamento.
- POC é o ponto médio do bin de maior volume; empates escolhem o bin de menor preço.
- Value area contém 70% do volume e cresce contiguamente a partir do POC, escolhendo o vizinho de maior volume e, em empate, o de menor preço. VAH/VAL são as bordas externas dos bins selecionados.
- Limite de segurança: 512 bins por perfil. Exceder produz exclusão `too_many_bins`, nunca aumento implícito do passo.
- Configuração `ICT_VP_SYMBOLS` por símbolo broker ou canônico, sem curinga:

```json
{
  "ATIVO_DE_EXEMPLO": {"price_step": 0.25, "expected_m15_bars": 96}
}
```

Os valores são sintéticos e não recomendações para ativos reais. Sem configuração válida, a observação é excluída com `missing_symbol_config`. `expected_m15_bars` representa a sessão 17:00→17:00 confirmada pelo operador, incluindo eventuais pausas. A cobertura mínima padrão é 0,90.

### Observações causais

Cada observação contém `idea_id`, fonte, símbolo, timeframe, `detected_at`, hash da ideia, outcomes congelados no cutoff da execução, referência ao perfil e estes diagnósticos:

- `zone_in_value`: o ponto médio da zona está entre VAL e VAH, inclusive;
- `zone_poc_ahead_atr`: `direction_sign × (POC − zone_mid) / ATR`, com `direction_sign=1` para compra e `-1` para venda; positivo significa POC no lado do alvo;
- `sweep_nearest_value_atr`: distância absoluta do preço varrido ao nível mais próximo entre POC/VAH/VAL, dividida por ATR, com o nome do nível;
- `stop_nearest_value_atr`: a mesma medida para o stop.

Nada é escrito em `idea["features"]`. Barras posteriores à detecção não podem alterar uma observação.

### Execução e persistência

Uma migração aditiva criará:

- `ict_vp_runs`: configuração, cutoff, população congelada por IDs, estado, contadores, heartbeat, resumo e erro;
- `ict_vp_profiles`: um perfil imutável por símbolo/sessão/algoritmo/passo/fonte, incluindo bins para visualização;
- `ict_vp_observations`: uma observação por run/idea, incluindo exclusão e outcomes no cutoff.

Estados persistidos: `queued`, `running`, `completed`, `completed_with_errors`, `failed`. A API deriva `stalled` apenas para apresentação quando o heartbeat está velho; não regrava esse estado.

O POST na API apenas cria uma execução `queued`. O worker ICT existente usa um orçamento cooperativo de 2 segundos, verificado entre unidades e antes da finalização, inclusive com MT5 indisponível, e salva perfil+observação+progresso na mesma transação. Só uma execução ativa é permitida. Novas ideias não entram no total depois que a execução começa. Resultados posteriores ao cutoff não entram no resumo.

Após cada bloco, o worker publica métricas parciais sem IC bootstrap. Na conclusão, calcula os intervalos com 1.000 reamostragens e seed `20261202`. As últimas 20 execuções são preservadas; execuções ativas nunca são expurgadas.

### Estatística e conclusão

- Reutilizar `ideas.outcome_stats()` para n, acerto no alvo com IC de Wilson, E[R], E[R] líquido e custos.
- Comparação primária: `zone_in_value=true` versus `false`, `source=live`, `kind=limit`, diferença de E[R] líquido contra o complemento.
- IC da diferença por cluster bootstrap de `(canonical_symbol, detected_at[:10])`, preservando a dependência dentro de cada cluster.
- M5, replay, distância ao POC e distâncias aos níveis são secundários/exploratórios.
- Células com menos de 30 resultados decididos por lado são insuficientes para promoção; a UI já pode mostrá-las como descrição.

Conclusões permitidas:

- `candidate_for_phase_c`: pelo menos 30 resultados decididos por lado no live/limit, IC95% da diferença exclui zero e replay/limit tem pelo menos 30 por lado com diferença no mesmo sinal;
- `no_measured_effect`: live/limit atinge o mínimo e o IC95% inclui zero;
- `inconclusive`: todos os demais casos, incluindo replicação ausente ou insuficiente.

Essas conclusões não ligam automação. `no_measured_effect` significa apenas “não medido nesta execução”, não inexistência de efeito.

### API e dashboard

Novos contratos:

- `POST /api/ict/vp/diagnostic/runs` com `{"days":90,"sources":["live","replay"]}`; retorna 202 e somente enfileira;
- `GET /api/ict/vp/diagnostic?run_id=&source=live&kind=limit` retorna execução, histórico, resumo persistido, cobertura e roadmap;
- `GET /api/ict/vp/diagnostic/observations?run_id=&status=&group=&limit=50` lista amostras/exclusões;
- `GET /api/ict/vp/diagnostic/observations/{idea_id}?run_id=` retorna observação e perfil;
- `/api/ict/chart` aceita opcionalmente `vp_run_id` e acrescenta `value_profile` quando houver observação incluída.

A página ICT terá `ValueProfileDiagnostic` imediatamente após `StatusBar`:

- cabeçalho com estado, início sob demanda, população, processados, percentual, item atual e heartbeat;
- barra `<progress>` e texto equivalente;
- indicação explícita de prévia parcial, fila, ausência de worker ou heartbeat velho;
- contagens de incluídas, excluídas, pendentes e falhas, com motivos de exclusão;
- seletores de execução, fonte e braço;
- tabela acessível e gráfico SVG de E[R] líquido com IC, sem biblioteca nova;
- conclusão e roadmap B/C, sem botões de promoção;
- amostras clicáveis para abrir a ideia no detalhe ICT.

O polling será de 5 segundos em execução e 60 segundos fora dela, com cancelamento e sequência para impedir respostas atrasadas. O último relatório válido permanece visível em falhas transitórias.

`IctChart` terá a camada `valueProfile`, desligada por padrão. Quando ativada e houver perfil, desenha a value area, POC, VAH e VAL somente na sessão de validade, além de nota “tick volume proporcional · diagnóstico, não liquidez de book”. Os preços só entram no autoscale com a camada ativa.

## Revisão e aceite

A implementação precisa provar:

- conservação de volume, POC/VA determinísticos, limites de preço e sessões DST;
- invariância quando barras futuras são acrescentadas;
- exclusões explícitas para configuração/cobertura/dados inválidos;
- retomada sem duplicar observações e sem alterar tabelas ICT existentes;
- progresso transacional e resultados parciais identificados;
- comparações sem “ranking vence”, com resultados negativos preservados;
- API MT5-free e ausência de trabalho longo no request HTTP;
- UI sem corrida de requests, com estados vazio/erro/fila/parcial/concluído e layout em 390 px;
- suíte Python, testes Node, build e smoke Chromium sintético passando.

A aceitação operacional com dados reais é separada da conclusão dos testes e exige configuração revisada dos ativos.

## Continuações registradas — fora do escopo desta implementação

### Fase B — value como origem de sweep, exploratória

Só começar por decisão humana após revisar a Fase A e sua cobertura.

- Calcular o mesmo snapshot, mas usar VAH/VAL somente como pools `sweep-only`; POC não vira pool até existir regra bilateral e deduplicação.
- Criar `pool_class="value"` explicitamente, sem deixar o fallback atual classificá-lo como `session`.
- Não permitir value como alvo; provar que toda a cohort não-`value` permanece byte-equivalente.
- Flag desligado por padrão, replay puro ou banco separado, `--no-train`, sem escrita na cohort replay atual.
- Medir incremento de cobertura e E[R] líquido contra baseline no mesmo recorte. Resultado positivo ou negativo pode ser informativo; ranking bruto não decide.

### Fase C — no máximo duas features e sombra prospectiva

Só começar após efeito estável e revisão humana da Fase A ou B.

- Selecionar no máximo duas variáveis conhecidas na detecção, sem busca exaustiva de limiares.
- Incluir `zone_side_of_poc` apenas com codificação coerente com a direção do trade.
- Versionar modelo/features, validar walk-forward com purge e comparar Brier e E[R] líquido fora da amostra.
- Manter notificações inalteradas durante sombra prospectiva; qualquer gate exige evidência prospectiva e aprovação humana explícita.
