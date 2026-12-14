# Registro de análises de estratégias e indicadores

## Finalidade e regra obrigatória

Este é o registro canônico das avaliações de estratégias e indicadores do MT5 Dash. Preserva **o que foi considerado, o valor incremental esperado, as evidências e os motivos da decisão**, inclusive quando nada é integrado. A regra de trabalho está no [`AGENTS.md`](../AGENTS.md).

Toda análise deve ter uma entrada antes do encerramento da tarefa: integração total/parcial, experimento, adiamento, rejeição e uso apenas visual também devem ser documentados. Conversa, memória de agente e arquivos temporários não substituem este registro. A obrigação é documental e de revisão; não foi criado enforcement automático de CI ou do runtime.

### Como manter

1. Consulte o índice, as entradas relacionadas e [`DECISIONS.md`](DECISIONS.md) antes de repetir uma investigação.
2. Use o próximo ID livre `AEI-NNN`, sem renumerar os anteriores. Abra como `em_analise` e preencha o modelo abaixo ao concluir. Atualize o índice na mesma alteração.
3. **Estado da análise:** `em_analise`, `concluida` ou `substituida`. **Decisão:** `integrar`, `integrar_parcialmente`, `experimentar_em_sombra`, `adiar`, `nao_integrar` ou `somente_visual`. Estado da análise, decisão e aceite operacional são coisas distintas.
4. Fundamente conclusões com fontes/código e, quando houver medição, dados, controles, custos, período, exclusões e reprodução. Use `não testado` ou `não disponível` com justificativa quando necessário; não preencha lacunas com números presumidos.
5. Compare sempre com o que já existe e com uma alternativa mais simples. Justifique o custo de manutenção, a redundância e as dependências antes de propor complexidade.
6. Evidências extensas ficam em `forensics/` ou `forensics/evidence/`, ligadas à entrada. Não versionar credenciais nem bancos operacionais. Declare dependências de dados locais e limitações de reprodução.
7. Não apague uma conclusão antiga: acrescente adendo datado ou nova entrada que indique qual substitui. Mudanças arquiteturais/operacionais também exigem ADR; mudanças no comportamento vigente exigem atualização de status/runbook.
8. A entrega deve apontar ID, caminho, decisão e limites. Análise sem os campos obrigatórios fica pendente, não concluída.

O registro começa com o GEZEN. As avaliações anteriores de Kronos e AI Agent Lens continuam nos documentos ligados às ADR-007/008; não foram revalidadas nem migradas retroativamente nesta tarefa.

## Índice

| ID | Data | Objeto | Estado | Decisão | Evidência principal |
|---|---|---|---|---|---|
| [AEI-001](#aei-001) | 2026-12-12 | GEZEN MTF Candle Intelligence V1.3.3 | `concluida` | `nao_integrar` agora; leitura visual manual plausível | Código fornecido/publicação e triagem local ICT/H4 |
| [AEI-002](#aei-002) | 2026-12-12 | Under-Zero Cross — H1 EMA20/50 + M15 MACD(12,26,9) | `concluida` (revisão técnica; desempenho não testado) | `nao_integrar` agora; eventual pesquisa offline separada exige regras congeladas | Texto fornecido pelo operador e inspeção do código; adendo preserva a tentativa inicial de acesso |
| [AEI-003](#aei-003) | 2026-12-12 | Swing Breakout Gold 1H Strategy — WillyAlgoTrader v1.0.0 | `concluida` (revisão técnica; desempenho não testado) | `nao_integrar` agora; hipótese de rompimento preservada para eventual pesquisa offline autorizada | Pine fornecido, publicação e comparação estática; backtest do autor não reproduzido |
| [AEI-004](#aei-004) | 2026-12-12 | NY 09:30 Open — reversão do range 08:12–09:12 | `em_analise` | Não integrar; estudo de eventos exploratório concluído, sem backtest negociável | Seis exports M1 UTC+0, hashes e script reproduzível; resultado separado por ativo |

| [AEI-005](#aei-005) | 2026-12-12 | Backtest modular — economia por ativo/broker | `concluida` offline; aceite operacional não avaliado | `integrar` apenas policy fail-closed e direcionais verificados, sem FX aproximado | Policy aprovada, testes offline e matriz sem runs contaminados |
| [AEI-006](#aei-006) | 2026-12-12 | DST-shadow — captura no worker e intents sem timestamp | `concluida` offline; holdout não avaliado | `experimentar_em_sombra` somente opt-in; nenhum enforcement | Captura opened/closed em banco separado, sem feed/toast de fechamento e com falha fail-open |

## Modelo para novas entradas

Copie a estrutura, atribua um ID novo e não deixe campos vazios. O nível de detalhe pode acompanhar o escopo; a fundamentação não é opcional.

```markdown
<a id="aei-NNN"></a>
## AEI-NNN — Nome e versão

- Data / responsável pela análise:
- Estado da análise / decisão / escopo da decisão:
- Fontes: publicação, código/versão examinada, caminhos locais e entradas relacionadas.
- Base do projeto: branch, HEAD e alterações locais relevantes.

### Pergunta e hipótese de valor incremental
Que problema resolve e qual melhoria justificaria integrá-lo?

### Comparação com o existente e alternativas
O que o projeto já faz, o que é realmente novo e qual solução mais simples serve de controle?

### Evidência e método
Revisão técnica e/ou medição. Fonte, universo, período/cutoff e relógio,
inclusões/exclusões, regras congeladas, disponibilidade temporal do sinal,
controles, custos, métricas, comando e artefatos de reprodução.
Sem teste: declarar não testado e explicar o motivo.

### Resultados e limitações
Números com denominadores, incerteza, vieses e o que NÃO foi validado.

### Complexidade, riscos e dependências
Custo de manutenção, redundância, temporalidade/repaint, fontes externas e impacto operacional.

### Decisão fundamentada
O que adotar/rejeitar/adiar, por quê, alternativas descartadas e alcance exato.
Separar recomendação, implementação e autorização/aceite operacional.

### Critério de reabertura e próximos passos
Que evidência nova mudaria a decisão? Há algo autorizado agora?

### Histórico e referências relacionadas
Adendos datados, entradas substituídas e ADR/status/runbook, quando aplicáveis.
```

---

<a id="aei-001"></a>
## AEI-001 — GEZEN MTF Candle Intelligence V1.3.3

- **Data:** 2026-12-12.
- **Responsável:** assistente de análise do projeto, a pedido do operador; revisão humana independente não realizada nesta tarefa.
- **Estado da análise:** `concluida` — triagem retrospectiva e revisão técnica, não validação operacional.
- **Decisão:** `nao_integrar` nas condições atuais. Leitura visual manual é um uso plausível, sem feature nova.
- **Escopo:** não adicionar filtro obrigatório, pontos ao score ICT, port de Pine, dependência de TradingView ou estratégia autônoma agora.
- **Base documental:** branch `fix/api-zombie-consolidated`, HEAD `f4ecb59`; árvore com reorganização documental local ainda não commitada. Os caminhos abaixo referem-se à árvore examinada, não a uma release limpa.
- **Fontes:** Pine V1.3.3 fornecido pelo operador na conversa e [publicação original no TradingView](https://www.tradingview.com/script/nq1vAztO/). A publicação pode mudar; o Pine original não foi arquivado nesta tarefa. O script preserva a interpretação usada na triagem, não uma prova automatizada de paridade com todo o Pine.

### Pergunta e hipótese de valor incremental

O indicador poderia melhorar as ideias ICT existentes, ajudar o gráfico DEMA/Supertrend ou justificar uma estratégia nova, **sem acrescentar complexidade sem expectativa de valor real**?

A hipótese testada foi: exigir um padrão de três velas H4 confirmado e alinhado à direção da ideia seleciona oportunidades melhores do que (a) o ICT sem esse filtro e (b) simplesmente a cor da última H4 fechada. Esta última comparação procura separar a utilidade da classificação GEZEN da informação direcional mais simples.

### Comparação com o existente e alternativas

| Área | O que já existe | Incremento plausível do GEZEN |
|---|---|---|
| Contexto de mercado — [`services/context/market_context.py`](../services/context/market_context.py) | Anatomia de velas e EMAs 20/50/200 | Nomear uma sequência de três velas; não acrescenta por si só uma fonte independente de tendência. |
| ICT — [`services/ict/engine.py`](../services/ict/engine.py) e [`services/ict/ideas.py`](../services/ict/ideas.py) | Viés H4, varreduras, estrutura/MSS, zonas e confirmação M5 | A confirmação/invalidação da terceira vela é a diferença específica a investigar, não substituto do contexto estrutural. |
| DEMA/Supertrend — [`api/main.py`](../api/main.py) | Gráfico com Sweep Reversal Map | Uma anotação visual seria possível, mas seu valor adicional não foi medido. |

No Pine examinado, EMAs e pivôs diários são elementos de contexto/visualização; não participam de `f_pattern`. Portanto, não atribuir o eventual desempenho do classificador a um filtro EMA/pivô que não foi aplicado.

Alternativas consideradas: manter o ICT atual; usar somente cor H4 como controle simples; classificação visual manual; filtro GEZEN; bônus de score; estratégia autônoma. Os três últimos exigem evidência adicional e regras próprias antes de implementação.

### Evidência e método

- **Fonte local:** `data/ops.sqlite`, tabelas `ict_ideas` e `ict_bars`. Acesso `mode=ro`, `PRAGMA query_only=ON` e transação de leitura. Sem importação de serviços ou alteração de ideias.
- **Universo principal observado:** 433 ideias `source=live`, timeframes H1/M15, de 03/11 a 11/12/2026. `live` identifica a origem das ideias, **não operações realmente executadas**. O script consulta todo o histórico disponível anterior ao cutoff; não possui filtro inferior fixo de 03/11.
- **Cutoff exclusivo:** `2026-12-12T00:00:00`, no relógio de servidor armazenado nas tabelas, não uma conversão presumida para UTC. Desfechos também devem anteceder o cutoff.
- **Elegibilidade:** últimas três H4 já fechadas em `detected_at`, consecutivas em intervalos de quatro horas; última H4 com idade inferior a quatro horas. Foram excluídas 40 ideias sem H4 recente/contígua; restaram 393. O script também exclui classificações dependentes do tick exato; nenhuma exclusão desse tipo apareceu nesta execução.
- **Classificação:** parâmetros padrão examinados, todas as famílias, sem exigir gap para as estrelas; prioridade da primeira montagem elegível preservada mesmo se a terceira vela a invalidar. Só a última tripla H4 elegível é avaliada; não há persistência arbitrária de um sinal anterior.
- **Temporalidade:** seleção congelada em `detected_at`; não usa H4 futura para classificar a ideia. `POTENTIAL` pode desaparecer. O alerta confirmado do Pine espera o fechamento da primeira barra inferior do novo período; a triagem usou a informação nativa no fechamento H4, **não simulou esse atraso de alerta**.
- **Controles:** mesmas ideias originais sem filtro; cor H4 alinhada; padrão GEZEN H4 alinhado. `limit` e confirmação M5 são braços distintos e não foram somados como operações independentes.
- **Desfechos:** entrada, stop e alvo originais; resultados `alvo`, `stop` ou `tempo` com R e timestamp válidos até o cutoff. Ideias sem desfecho não entram na média por desfecho. Não foram recalculados fills de corretora ou resoluções do motor.
- **Custos:** dedução fixa simulada de `0,05R` por desfecho, não estimativa calibrada por instrumento de spread, slippage, comissão e swap.
- **Incerteza:** diferença das médias `limit` GEZEN menos cor H4, reamostrando datas de detecção com os mesmos dias para ambos os grupos, 3.000 sorteios, seed `20261212`; intervalo percentil descritivo de 95%. Não é teste confirmatório prospectivo nem correção para todas as dependências entre ativos/ideias.
- **Replay:** avaliado separadamente, sem misturá-lo à origem `live`.

**Reprodução a partir da raiz** (Python 3.11+; comando abaixo executado com Python 3.14.10):

```powershell
py -3.14 docs/forensics/evidence/2026-12-12-gezen-ict.py --db data/ops.sqlite --cutoff 2026-12-12
```

- [Consulta arquivada](forensics/evidence/2026-12-12-gezen-ict.py).
- [Saída da reexecução de 2026-12-12](forensics/evidence/2026-12-12-gezen-ict-output.txt).

**Limite de reprodução:** o banco é operacional, local, ignorado pelo Git e não foi congelado/versionado. A reprodução exige dados equivalentes; backfills, expurgos ou revisões históricas podem mudar o resultado mesmo com o mesmo cutoff. A transcrição registra o que foi observado, não substitui o dataset.

### Resultados

**Origem `live`, amostra elegível:**

| Seleção | Ideias | Desfechos `limit` | Média líquida `limit` | Desfechos M5 | Média líquida M5 |
|---|---:|---:|---:|---:|---:|
| ICT sem filtro adicional | 393 | 258 | −0,1292R | 76 | +0,4448R |
| Cor H4 alinhada | 244 | 156 | −0,0965R | 43 | +0,9290R |
| GEZEN H4 alinhado | 21 | 14 | −0,1662R | 6 | −0,3160R |

- O GEZEN reteve **21/393 = 5,3%** das ideias elegíveis. Seus 14 desfechos `limit` foram 3 alvos e 11 stops.
- Famílias nas 21 ideias: 16 `Three Outside`, 4 `Three Inside`, 1 `Doji Star`; outras famílias sem ocorrência alinhada nesta amostra.
- Diferença `limit` GEZEN menos cor H4: aproximadamente **−0,070R**, intervalo descritivo **[−0,982R; +0,975R]**. O intervalo inclui efeitos positivos e negativos relevantes: **não há ganho demonstrado nem prova de prejuízo**.
- M5 tem somente seis desfechos com padrão; não sustenta uma conclusão separada de eficácia.

**Replay, separado:** 124 ideias originais, 12 excluídas, 112 elegíveis. GEZEN selecionou quatro, com apenas um desfecho `limit` (stop, −1,05R após custo) e nenhum M5. Não serve de validação independente robusta.

### Limitações e riscos de interpretação

1. Janela curta, padrões raros e ideias possivelmente correlacionadas por data/ativo/contexto. A média por desfecho não representa ganho por oportunidade original nem resultado de carteira.
2. Diferentes proporções de desfechos maduros e oportunidades descartadas precisam entrar em uma avaliação prospectiva. Não selecionar apenas a média do subconjunto sobrevivente.
3. Trata-se de seleção retrospectiva de ideias existentes, não backtest de entradas/saídas GEZEN autônomas, alertas intrabar ou execução real. A cor H4 aparentar média melhor tampouco autoriza adotá-la.
4. Sem validação prospectiva fora da amostra, otimização de parâmetros, teste automatizado de paridade Pine/Python ou avaliação de bônus de score e interação com DEMA/Supertrend.
5. O atraso e a instabilidade do sinal Pine exigiriam tratamento explícito numa integração. Usar `POTENTIAL` como confirmação antecipada mudaria a hipótese testada.

### Complexidade, riscos e dependências

Portar o indicador exigiria manter famílias, precedências, invalidações, sincronização MTF, precisão/tick e testes de paridade. Acrescentar score pode contar informação direcional já presente; um filtro obrigatório descartaria a maior parte das oportunidades sem benefício demonstrado. Estratégia autônoma ainda demandaria regras de entrada, saída, risco e execução não avaliadas aqui.

TradingView como segunda fonte/receptor continua rejeitado pela [ADR-009](DECISIONS.md#adr-009--tradingview-não-é-segunda-fonte). A consulta da publicação é pesquisa, não autorização para criar essa dependência.

### Decisão fundamentada

**Não integrar agora:** a informação nova é estreita (classificação e confirmação/invalidação da tripla), a amostra útil é escassa e a comparação não demonstrou melhoria sobre nenhum dos controles. Não compensa assumir manutenção e restrição de oportunidades com esta evidência.

- **Filtro ICT:** não adotar; retém apenas 5,3% das ideias e não demonstrou melhoria líquida.
- **Bônus de score:** não adotar; não foi medido e pode duplicar direção/contexto já existentes.
- **Estratégia autônoma:** não criar agora; a triagem não testou sua política de execução ou risco.
- **Visualização:** leitura manual plausível como explicação; não é recomendação de operação nem autorização para adicionar uma feature.
- **Implementação/aceite:** nenhum comportamento de produção, sinal, score, alerta ou ordem alterado nesta tarefa. Consulta arquivada é evidência offline. Ver [ADR-014](DECISIONS.md#adr-014--gezen-sem-integração-nas-condições-atuais).

### Critério de reabertura

Reabrir somente com período posterior independente, regras congeladas antes de observar os resultados e amostra suficiente para uma estimativa útil de incerteza. Definir previamente tamanho de amostra, margem mínima relevante e tratamento de pendências/descartes; **esses gates numéricos ainda não foram definidos, portanto não há promoção autorizada**.

Comparar GEZEN com ICT sem filtro e cor H4, reportando melhoria líquida **por oportunidade original**, incluindo operações descartadas, custos e atraso real do sinal. Separar famílias, origens e braços sem escolher retrospectivamente o melhor recorte. Se houver valor consistente, começar por diagnóstico em sombra e revisão humana, não por filtro de produção.

### Histórico

- **2026-12-12:** análise inicial registrada e consulta temporária preservada no repositório; reexecução compatível com os números da análise. Sem commit de integração nem aceite operacional.

---

<a id="aei-002"></a>
## AEI-002 — Under-Zero Cross de @nanaT3__7717

**Estado atual:** `concluida` quanto à revisão técnica/documental; desempenho **não testado**. **Decisão:** `nao_integrar` agora. O adendo abaixo supera o bloqueio de acesso textual, sem apagar o histórico nem transformar a análise em validação quantitativa.

### Etapa inicial — tentativa de acesso (histórico preservado)

- **Data / responsável:** 2026-12-12 / assistente do projeto, a pedido do operador.
- **Estado:** `em_analise`, bloqueada pelo acesso ao conteúdo; não constitui análise técnica concluída.
- **Decisão provisória:** `adiar` avaliação de mérito, sem recomendar nem rejeitar a estratégia.
- **Fonte recebida:** https://x.com/nanaT3__7717/status/2118607027207540959 (URL normalizada, sem caracteres invisíveis finais).
- **Base:** árvore local `fix/api-zombie-consolidated`, com alterações de código/documentação preexistentes não commitadas; nesta etapa somente o registro foi atualizado. Não houve inspeção técnica da estratégia ou validação do runtime.

### Pergunta e hipótese de valor incremental

Avaliar no mesmo critério da AEI-001: regras da estratégia, utilidade adicional ao que o projeto já oferece, alternativas mais simples e expectativa de valor que justifique manutenção. A hipótese específica ainda não pode ser formulada: o conteúdo não foi obtido.

### Comparação com o existente e alternativas

Pendente de identificação das regras. Não atribuir ao autor uso de ICT, médias, padrões de velas ou qualquer outro mecanismo sem ler a fonte. Consultados o registro, `STATUS.md` e `OFFICIAL_SOURCE_OF_TRUTH.md` para preservar as fronteiras existentes; a comparação técnica com o código ocorrerá depois do acesso ao material.

### Evidência e método desta etapa

- Consulta via `webfetch` à URL de status em 2026-12-12: retorno com links para `/nanaT3__7717/article/2118607027207540959`, tela de login e perfil; sem corpo, regras ou gráficos do artigo.
- Consulta direta à URL de artigo: sem conteúdo retornado pela ferramenta.
- Busca pelo ID: indisponível, HTTP 402 da ferramenta de busca; não é evidência sobre a estratégia.
- Ferramenta de navegador: estado `connected=false`, `pairingState=paired-offline`; nenhum acesso autenticado realizado, nenhuma credencial solicitada.
- **Não testado:** sem regras verificáveis de sinal, entrada, saída, stop, alvo, ativos, timeframes e risco. Nenhuma consulta ao banco, backtest ou medição de desempenho foi feita para esta entrada.
- **Período, amostra, custos e métricas:** não aplicáveis nesta etapa de tentativa de acesso; não há resultados quantitativos.

### Resultados e limitações

Só foi possível identificar a referência ao artigo e ao perfil. Não foi possível verificar título, conteúdo, imagens, regras ou alegações de desempenho. O perfil e eventuais números promocionais não substituem evidência da estratégia. A inacessibilidade nesta consulta não prova que o artigo inexista ou que a estratégia seja inválida.

### Complexidade, riscos e dependências

Ainda não avaliáveis. O risco imediato é inventar uma interpretação a partir do autor/link ou testar uma aproximação não autorizada como se fosse a estratégia original. A pesquisa no X não autoriza criar dependência de produção ou receptor externo.

### Decisão fundamentada

Manter pendente e obter o material antes de concluir. Nenhuma recomendação de integração, filtro, score, estratégia nova ou operação. Sem alteração de comportamento vigente, nova ADR ou aceite operacional nesta etapa.

### Critério de retomada e próximos passos

Receber o texto integral e imagens/gráficos relevantes, PDF ou capturas legíveis do artigo; alternativamente, restabelecer o navegador com acesso à publicação. Depois: extrair regras explícitas e lacunas, comparar com o projeto, definir se há teste reproduzível viável e registrar resultados e decisão nesta entrada. Regras ausentes não serão preenchidas silenciosamente.

### Histórico

- **2026-12-12:** entrada aberta como `em_analise`; bloqueio de acesso documentado. Avaliação de mérito ainda não realizada.

### Adendo 2026-12-12 — fonte textual recebida e revisão técnica concluída

- **Objeto/versão:** `アンダーゼロ・クロス手法` (Under-Zero Cross), sem versão numérica; texto japonês fornecido integralmente pelo operador nesta conversa, atribuído à URL acima. Não foi possível autenticar a equivalência com a publicação original. Imagens indicadas por `【画像】` não foram fornecidas.
- **Responsável e alcance:** assistente do projeto; revisão das regras, matemática das saídas e comparação estática com o código. Não é revisão humana independente, backtest, recomendação de operação ou aceite operacional.
- **Base examinada:** árvore local `fix/api-zombie-consolidated`; HEAD inicialmente `f4ecb59`, observado como `be42ddf` ao fim da exploração. Há alterações locais preexistentes, inclusive staged, preservadas; as referências são ao conteúdo de trabalho lido, não prova de checkout limpo nem do processo em execução.
- **Fontes adicionais:** [`STATUS.md`](STATUS.md), [`OFFICIAL_SOURCE_OF_TRUTH.md`](OFFICIAL_SOURCE_OF_TRUTH.md), ADR-002/009/010/011/012/014 em [`DECISIONS.md`](DECISIONS.md). A fonte operacional canônica prevalece sobre implementações antigas encontradas por busca.

#### Hipótese de valor incremental e regras recebidas

A hipótese plausível é que um recuo do momentum M15, seguido de recuperação, ofereça entradas de continuação na direção H1. A questão incremental é se o filtro de zero melhora uma estratégia EMA/MACD mais simples, após custos, e se acrescenta algo ao portfólio existente; não basta mostrar lucro em um recorte.

| Etapa | Compra segundo o texto | Limite da especificação |
|---|---|---|
| Ambiente H1 | EMA20 > EMA50; ambas ascendentes; preço acima da EMA50 | Não define janela/limiar de inclinação, entrelaçamento ou preço intrabar versus fechamento. |
| Pullback M15 | Linha MACD e signal abaixo de zero | Não define duração mínima, validade do episódio nem quantidade de entradas por recuo. |
| Gatilho M15 | MACD cruza signal de baixo para cima; aguardar fechamento | É cruzamento das linhas, não apenas histograma crescente; ambas devem estar abaixo de zero no sinal na leitura conservadora do texto. |
| Entrada | Abertura da próxima M15 | Preço executável/spread e gaps não estão modelados no artigo. |
| Stop | Pouco abaixo do menor preço/pavio do pullback | Faltam delimitação do pullback e buffer quantitativo. |
| Saídas | 50% em +1R; stop restante no preço de entrada; restante em +2R | Não define sequenciamento intrabar, custos, rejeição de alteração do stop ou arredondamento de lote. |
| Obstáculos | Evitar resistência importante D1/H4 antes de TP2 | Faltam definição de importância, distância e disponibilidade temporal do nível. |

Vendas são o espelho, com ambiente descendente e cruzamento baixista acima de zero. Ativos sugeridos: ouro, USDJPY, EURUSD, GBPUSD e GBPJPY; começar por 1–2. Variante iniciante: USDJPY com stop de 20 pips, TP1 de 20 e TP2 de 40; ouro com stop maior/lote menor, sem distância definida. O tamanho do pip deve vir do contrato do instrumento, não ser confundido com point/tick.

Para qualquer teste causal, a proposta conservadora seria usar somente H1 já fechada no instante do sinal M15 e indicadores calculados por prefixo. Isso é uma escolha de operacionalização, não detalhe explicitado pelo autor. Também deve ser fixada a média da signal MACD: o código local usa EMA9; rótulo (12,26,9) sem plataforma não garante a mesma implementação em todos os terminais.

#### Comparação com o existente e alternativas mais simples

| Componente examinado | O que já oferece | O que não equivale à estratégia |
|---|---|---|
| [`market_context.py`](../services/context/market_context.py), `ema_stack`, `macd_hist`, materialização `trend`/`momentum` | EMA20/50/200 e MACD baseado em EMA12−EMA26 com signal EMA9 | `stack` exige ordenação de três médias; `slow_slope` é da EMA200, não inclinação das duas EMAs do artigo. Payload expõe histograma e se cresceu, não as duas linhas/série necessárias ao filtro de zero e cruzamento. |
| [`engine.py`](../services/ict/engine.py), `build_setups`; [`ideas.py`](../services/ict/ideas.py), `_confirmation_level`/`evaluate` | Viés HTF, sweep, MSS, zona, níveis, retração e confirmação M5 | É confirmação estrutural, não MACD. Há sobreposição na intenção de esperar retomada, mas os sinais não são equivalentes e não se demonstrou redundância empírica. |
| [`dema_supertrend_indicators.py`](../services/dema_supertrend_indicators.py), `signal_series`/`run_backtest` | Comparador de tendência já presente: DEMA e flip Supertrend; replay puro | Entrada ao fechamento, stop na banda e saída por stop/flip. Não reproduz H1/M15, próxima abertura ou as duas parciais. Existência de código não significa aceite operacional (ADR-010). |
| [`exit_experiments.py`](../services/exit_experiments.py), `run_experiments`; `ideas._run_trade` | Pesquisa de breakeven a +1R sobre entradas replay congeladas | Breakeven só na barra seguinte, `stop_first`, resultado em R bruto e sem saída de 50%. Chamada sem adaptação não reproduz a gestão do artigo; não foi executada nesta análise. |
| [`services/backtest/engine.py`](../services/backtest/engine.py) | Motor histórico encontrado na árvore | Importa MT5 e `smart_money_automation`; não é caminho autorizado para esta pesquisa nem evidência de integração vigente. Foi apenas lido estaticamente, não importado/executado (ADR-002). |

O incremento específico é uma **política de entrada de pullback por momentum MTF**, não um indicador novo. É uma candidata mais natural a comparador simples e isolado do que a bônus no score ICT: EMA e MACD são transformações do mesmo preço, não votos independentes de confirmação. Isso não prova que sejam inúteis; exige medir o efeito marginal.

Alternativas consideradas: (1) não mudar nada e conservar a hipótese documentada; (2) pesquisa offline isolada, com controles simples e regras pré-fixadas; (3) integrar filtro/score/alertas ou criar estratégia de produção agora. Recomenda-se (1) neste escopo; (2) é caminho condicional se houver interesse posterior; (3) não se justifica sem evidência. Não há implementação de experimento autorizada por esta conclusão.

#### Evidência, matemática e limites das alegações

**Não testado:** não houve consulta ao banco, geração de sinais, backtest, medição de MAE/MFE, comparação de retornos ou operação real para AEI-002. Universo/período/cutoff de mercado, amostra, custo calibrado e métricas observadas: **não disponíveis**. O texto e a inspeção estática sustentam a análise conceitual, não uma expectativa de lucro. Os números GEZEN da AEI-001 não se aplicam a esta estratégia.

Com R definido como o risco inicial da posição inteira, as saídas ideais descritas são:

- Stop antes de TP1: **−1R bruto**.
- TP1 e restante no preço de entrada: `0,5 × 1R + 0,5 × 0R` = **+0,5R bruto**.
- TP1 e TP2: `0,5 × 1R + 0,5 × 2R` = **+1,5R bruto**, não +2R.

Se só houver esses três desfechos, com probabilidades `p_stop + p_be + p_2 = 1`, então `E[R] = −p_stop + 0,5 p_be + 1,5 p_2 − E[custo_R]`. Sem o desfecho intermediário, o equilíbrio bruto seria 40% de sucessos completos; com mistura de parciais, uma taxa de acerto isolada não determina expectativa. Isto é identidade aritmética, **não resultado observado**. Gaps, expiração/fechamento antecipado, restrições de lote e custos mudam os valores realizados.

A parcial troca parte do ganho nas trajetórias até TP2 por realização antecipada; o breakeven pode eliminar operações que retornariam à entrada e depois atingiriam o alvo. Não há superioridade universal sobre 100% em 2R ou saída por tendência. Stop no preço de entrada não garante ausência de perda líquida no restante: spread, comissão, slippage, gaps e swap continuam possíveis.

MACD abaixo de zero significa EMA12 abaixo da EMA26; não mede sobrevenda nem prova pullback seguro. O cruzamento sinaliza recuperação relativa do momentum, mas pode ocorrer dentro de reversão ou congestão enquanto as EMAs H1 ainda atrasam. Exigir recuo abaixo de zero também pode perder tendências com correções rasas. Esperar fechamento evita um cruzamento intrabar transitório, não todos os falsos sinais. “Fim do pullback”, menor perda flutuante imediata e capital multiplicado por sete são alegações **não demonstradas** no material: faltam histórico completo, tamanho de risco, custos, drawdown e comparação. A chamada promocional para LINE não foi seguida e não constitui evidência.

#### Complexidade, riscos e dependências

O cálculo é barato e reutiliza primitivas locais. O custo relevante está em definir e testar: alinhamento H1/M15, aquecimento/seed das médias, definição causal do stop, filtros discricionários, duplicidade de sinais, posição por ativo, risco agregado, parciais/lote mínimo e sequência intrabar. Correlação entre pares e ouro exige limite agregado; escolher retroativamente ativos/janelas favoráveis cria viés.

OHLC M15 não revela se TP1, retorno à entrada e TP2 ocorreram nessa ordem. Uma simulação não deve usar o toque futuro de TP1 para aplicar breakeven retroativamente. M1/ticks podem melhorar a resolução, mas precisam de proveniência/cobertura e ainda de política explícita para ambiguidades. A ADR-012 rejeitou parcial **por grupo** sob outro contrato: não prova que esta parcial por operação seja ruim, mas também não autoriza implementá-la. Manter ADR-009: nenhuma dependência X/TradingView/LINE em produção.

#### Decisão fundamentada e critério de reabertura

**Não integrar agora** como filtro ICT, bônus de score, nova aba/alerta ou estratégia autônoma em produção. A hipótese tem coerência, mas não há evidência de ganho incremental; regras essenciais para reprodução permanecem abertas e a gestão proposta não está pronta no simulador examinado. Isso é insuficiência de validação, **não prova de prejuízo ou inferioridade ao ICT/DEMA**. A revisão técnica está concluída; a validação quantitativa não foi iniciada. Ver [ADR-015](DECISIONS.md#adr-015--under-zero-cross-sem-integração-agora).

Se houver autorização posterior para pesquisa, primeiro congelar num documento: inclinação/flatness H1, média da signal, igualdade no cruzamento/zero, janela de pullback/stop ou variante fixa USDJPY, buffer, filtro D1/H4, validade/reentradas, exposição, timeout e tratamento intrabar. Não apresentar a variante fixa como reprodução do stop estrutural nem omitir resistência discricionária e chamar o resultado de teste fiel do artigo.

Proposta de avaliação, **não executada nem aprovada**:

1. Escolher 1–2 ativos antes dos resultados; auditar H1/M15 e resolução de saída, com timestamps de fechamento no relógio documentado, sessões, gaps, warmup e hashes do dataset. Fixar período/cutoff e separar desenvolvimento de holdout temporal sem ajuste posterior. O cache local não foi auditado nesta tarefa; não se presume cobertura suficiente.
2. Comparar estratégia completa com o mesmo gatilho sem restrição de zero e com recuo/retomada mais simples, mantendo stop/gestão/custos iguais. Variar a saída separadamente (parcial+BE versus 100% em 2R e 100% com BE) para não atribuir efeito de gestão à entrada. Separar compras/vendas e não escolher o melhor recorte depois.
3. Para pergunta de portfólio, comparar com ICT e DEMA/Supertrend no mesmo universo/período/orçamento de risco, respeitando suas regras; retornos por operação de amostras distintas não bastam. Medir correlação e retorno incremental, sem pressupor diversificação por nomes diferentes.
4. Reportar E[R] líquido por trade e por oportunidade/tempo de exposição, frequência, drawdown, MAE/MFE, tempo até TP1/saída, proporção TP1→BE/TP2, perdas e pendências. Para a alegação de menor perda imediata, definir antecipadamente janela e controle e medir excursão adversa, não apenas taxa de acerto. Usar spread/slippage/comissão/swap por ativo, cenários de estresse e incerteza agrupada por data/ativo.
5. Definir antes do teste margem mínima de benefício, tolerância de drawdown e amostra necessária para a precisão desejada; 50–100 trades sugeridos no artigo servem à exploração, não comprovam robustez por si. Somente resultado estável fora da amostra justificaria propor sombra e nova revisão humana. Nenhum gate numérico ou promoção automática foi criado aqui.

#### Histórico complementar

- **2026-12-12:** recebimento do texto supera o bloqueio textual inicial; imagens e autenticação da publicação seguem indisponíveis. Comparação estática e matemática registradas; `concluida` para revisão técnica, `não testado` para desempenho. Apenas registro/ADR nesta entrega, sem mudança de runtime, commit/push ou aceite operacional por esta tarefa.

---

<a id="aei-003"></a>
## AEI-003 — Swing Breakout Gold 1H Strategy — WillyAlgoTrader v1.0.0

- **Data / responsável:** 2026-12-12 / assistente do projeto, a pedido do operador.
- **Estado:** `concluida` para revisão técnica; desempenho **não testado** pelo projeto.
- **Decisão / escopo:** `nao_integrar` agora como filtro/score ICT, aba, alertas, port ou estratégia de produção. Preservar a hipótese para eventual pesquisa offline separada, ainda não autorizada nem implementada.
- **Fonte:** Pine v6 v1.0.0 fornecido pelo operador (duas cópias concatenadas na mensagem; considerar uma para a lógica) e https://www.tradingview.com/script/yIE4lxVI-Swing-Breakout-Gold-1H-Strategy-WillyAlgoTrader/.
- **Escopo:** revisão documental/estática, comparação incremental e riscos de reprodução; sem autorização de implementação, MT5, ordens ou providers.
- **Base examinada:** branch `fix/api-zombie-consolidated`, HEAD observado `40ce6e2`; árvore com alterações locais preexistentes, inclusive documentação das AEI anteriores. Não representa release limpa nem reconciliação do HEAD descrito em `STATUS.md`.
- **Proveniência:** publicação consultada em 2026-12-12. O Pine integral recebido não foi arquivado em arquivo Git nesta tarefa; a conversa e a página mutável são fontes externas, não um snapshot imutável. Esta entrada preserva as regras interpretadas, não certifica paridade Pine/Python.

### Pergunta e hipótese de valor incremental

Há valor em capturar **continuação após rompimento de swing H1 ainda não rompido**, em vez de esperar sweep, MSS e retração ICT? O incremento plausível é outra lógica de entrada e exposição a movimentos direcionais do ouro. Não é automaticamente um filtro ICT: condicionar a entrada ICT à confirmação de um breakout mudaria o contrato de uma estratégia que pode explorar a falha desse mesmo rompimento. Diversificação, redução de drawdown e retorno adicional são hipóteses, não resultados.

### Comparação com o existente e alternativas

| Elemento | O que já existe | Incremento / limite |
|---|---|---|
| Swings e estrutura | `services/ict/engine.py::find_swings`, com índice de confirmação; pools/sweeps e estrutura ICT | Primitiva reutilizável, mas pivôs 3/3 do padrão ICT não equivalem ao seletor 2/2, janela/recência, igualdade e filtro de nível não rompido deste Pine. |
| Entrada | `engine.py::build_setups`: sweep → MSS → zona; `services/ict/ideas.py`: retração e confirmação M5 | Buy/sell stop além do swing H1 é uma hipótese diferente, não duplicação integral do ICT. Não enxertar como bônus genérico de score. |
| Continuação/tendência | `services/dema_supertrend_indicators.py::signal_series/run_backtest`: flip Supertrend filtrado por DEMA, saída por banda/flip | Há sobreposição econômica plausível com seguir tendência. Diferença de gatilho não prova baixa correlação nem ganho de portfólio. |
| ATR e contexto | ATR em ICT/DEMA; EMA stack e MACD em `services/context/market_context.py` | Volatilidade não é novidade; o contrato específico é ATR D1 anterior congelado por ordem e distâncias H1 escaladas. EMA D1 é opcional e desligada. |
| Gestão/replay | `ideas.py::_run_trade` e pesquisa em `services/exit_experiments.py` | Não reproduzem este conjunto de pendentes, validade, reversão netting, sizing, fills e trailing por fechamento. O replay DEMA não serve como simulador fiel por simples troca de sinal. |

Alternativas mais simples para uma pesquisa futura, **não implementadas**: breakout de máxima/mínima de uma janela fixa (tipo Donchian) e o mesmo breakout de swing com SL/TP fixos em ATR, sem trailing. Manter custos, timing, orçamento de risco e saídas equivalentes onde se pretende isolar a entrada; variar o trailing separadamente. Reutilizar apenas ATR ou adicionar EMA200 ao ICT não testa a hipótese específica de rompimento.

### Evidência e método

**Revisão estática/documental**, sem dados de mercado locais, backtest, compilação Pine, providers, MT5, automação ou ordens. Consultados índice/AEI-001/002, ADRs e referências vigentes. Foram confrontados Pine recebido, descrição pública e funções locais acima. As verificações numéricas abaixo são identidades dos parâmetros, não medições de performance.

Fontes externas:

- [Publicação Swing Breakout](https://www.tradingview.com/script/yIE4lxVI-Swing-Breakout-Gold-1H-Strategy-WillyAlgoTrader/): regras, parâmetros e alegações do autor.
- [Pine v6 — Strategies](https://www.tradingview.com/pine-script-docs/concepts/strategies/): broker emulator, execução de ordens, reversões, custos e Bar Magnifier.

#### Contrato examinado — defaults da v1.0.0

1. **Sinal:** H1, lookback 21, pivôs 2/2. A busca percorre candidatos por recência e retorna o primeiro elegível; “nearest” não significa necessariamente menor distância em preço. `findSwing` exige `sh >= swingRightInput + 1` (mínimo 3 no default), não simplesmente qualquer pivô com duas barras posteriores. Preservar o detalhe de indexação numa reprodução. Igualdades, confirmação e varredura de rompimento devem seguir o Pine, não assumir paridade com pivôs ICT.
2. **Níveis:** swing high acima do fechamento + distância mínima 89 pips; low abaixo do fechamento − mínimo. Buy stop com offset 20, sell stop com offset 40. Uma pendente por lado; máximo padrão de um trade por lado. Expiração 205 horas (aproximadamente 8,54 dias de relógio), muito maior que a janela de busca de 21 barras H1. Uma pendente não deve ser confundida com um swing recalculado continuamente; auditar renovação/cancelamento numa reprodução.
3. **Escala:** default `ATR D1(14)[1] / 15`, pip XAU padrão 0,01. Distância = pips × pip × escala; escala armazenada com a ordem. ATR/close/EMA D1 com offset de um dia e `lookahead_on` usam o dia anterior fechado; esse padrão não implica vazamento do dia futuro. Modos alternativos fixo e proporcional ao preço não são o mesmo experimento.
4. **Gestão:** SL 1150, TP 1300; trailing inicia acima de 250 de lucro, distância 750, passo mínimo 0,4, ajustado pelo **fechamento**, não pelo máximo favorável intrabar. BE desligado; trailing target 2500/350 não é alcançado pelo percurso normal até o TP padrão 1300. Não atribuir os resultados publicados a BE ou ao filtro EMA200, ambos desligados.
5. **Timing:** `calc_on_every_tick=false`, `process_orders_on_close=false`, Bar Magnifier ligado. Ordens são calculadas no fechamento; pendentes podem preencher intrabar posteriormente. Saídas inicialmente associadas à entrada são reancoradas ao preço efetivo no fechamento da barra de fill. Não presumir reancoragem instantânea no tick do fill nem trailing intrabar. O Magnifier refina fills quando há cobertura, mas não converte o cálculo do script em gestão a cada tick.
6. **Exposição:** `pyramiding=2`, máximo padrão um por lado; a pendente contrária pode permanecer e reverter a posição **netting**. Não são duas posições hedge independentes. Tamanho da transação de reversão inclui fechar a posição antiga e abrir a nova; quantidade de posição-alvo e quantidade transacionada não são intercambiáveis.
7. **Sizing:** saldo fechado/1000 × 0,01 lote, 100 unidades/lote no ouro, piso 0,01, limite nominal de risco 5%, max lots 100. O teto usa distância do stop e valor do ponto; custos/gaps não estão nesse risco nominal. Saldo fechado não é patrimônio marcado a mercado, e o piso pode ultrapassar o teto: há aviso, não bloqueio obrigatório. Não confundir com trava agregada de carteira.
8. **Filtros e apresentação:** sessão e D1 EMA200 desligados; filtro de sessão cancela pendentes fora da janela e preserva trades abertos quando ativado. Painéis/desenhos/templates de webhook não constituem evidência de vantagem estatística nem execução real.

#### Alegações de desempenho do autor — não reproduzidas

A página declara XAUUSD **OANDA H1**, candles regulares, Deep Backtesting **2006-03-20 a 2026-12-11**, capital USD 10.000, lote proporcional ao saldo, cap 5%, comissão **USD 0,125/onça/lado**, slippage **20 ticks** (USD 0,02 no tick 0,001), margem 5% e Bar Magnifier. Declara cerca de **2.200 trades, PF 1,37 e drawdown máximo 26%**; outros dois feeds com histórico menor teriam PF 1,27–1,33.

Esses são **números reportados**, não resultados do MT5 Dash. Não recebemos lista auditável de trades, série de patrimônio, relógio/timezone do recorte, cobertura intrabar, hashes de dados, versões dos testes ou separação desenvolvimento/holdout. A página reconhece anos fracos, perda em 2022, concentração de lucro em anos direcionais e contribuição importante de 2024–2026. Não existe controle comum com ICT, DEMA ou breakout simples que permita atribuir valor incremental.

O autor informa ausência de **swap, spreads variáveis e gaps de execução** no modelo publicado; comissão e slippage fixos não corrigem automaticamente essas lacunas. Feed diferente, precisão e cobertura do Magnifier alteram o teste. As tabelas customizadas são de trades carregados no gráfico, não necessariamente do intervalo Deep Backtesting; seu drawdown de trades fechados não é intercambiável com drawdown intratrade/mark-to-market. O DD de 26% reportado não foi reclassificado nem auditado nesta análise.

### Resultados e limitações

**Desempenho: não testado.** Sem universo local, período/cutoff empírico, inclusões/exclusões, custos reais, significância, amostra fora da seleção ou métricas próprias. O cache local não foi auditado; não foi reutilizada a amostra GEZEN como evidência desta estratégia. Nenhuma compilação ou paridade do Pine foi validada.

Sanidade algébrica dos defaults, sem custos e com escala congelada:

| Cálculo | Resultado / significado |
|---|---|
| TP/SL = 1300/1150 | **1,1304R**, não 2R. |
| Taxa de equilíbrio binária SL/TP = 1150/(1150+1300) | **46,94%**; só para dois desfechos fixos. Não é taxa mínima válida para a estratégia com trailing/reversões. |
| Stop candidato no início do trailing: +250 − 750 | Aproximadamente **−500 pips = −0,4348R**. Ativar trailing não significa BE ou lucro travado. O gatilho é estrito; o valor é o limite aproximado. |
| Distâncias em ATR D1: pips/1500 | SL **0,7667 ATR**, TP **0,8667**, início trailing **0,1667**, distância trailing **0,5**. |
| Risco bruto do lote proporcional, antes do cap e arredondamento | **1,15% × escala**: com ATR diário 60, escala 4 → **4,6%**. É exemplo hipotético, não volatilidade observada. |
| Piso em conta hipotética USD 1000, ATR D1=90 | Escala 6; SL USD 69/onça, 0,01 lote=1 onça → risco USD 69 (**6,9%**), acima do teto USD 50 (5%). O piso inviabiliza o cap; aviso não equivale a proteção fail-closed. |
| Slippage 20 ticks | Tick 0,001 → USD 0,02 por fill; tick 0,01 → USD 0,20. Mesmo número de ticks não significa mesmo custo. |

Comando reproduzível de sanidade (Python padrão; não importa runtime nem lê mercado):

```powershell
@'
sl, tp, trigger, distance = 1150, 1300, 250, 750
print('RR', round(tp/sl, 6), 'binary_win_pct', round(100*sl/(sl+tp), 6))
print('trail_initial_R', round((trigger-distance)/sl, 6))
print('ATR_units', [round(x/1500, 6) for x in (sl, tp, trigger, distance)])
print('risk_pct_ATR60', 1.15*(60/15))
print('min_lot_risk_ATR90', 0.01*100*(sl*0.01)*(90/15))
print('slippage_USD', [20*tick for tick in (0.001, 0.01)])
'@ | python -
```

### Complexidade, riscos e dependências

- **Cálculo pequeno, contrato grande:** detectar pivôs/ATR é barato; manter estado de pendentes, vencimentos, escala congelada, gaps, reversões, IDs, fills e saídas por fechamento exige simulador e testes próprios. As primitivas atuais não eliminam esse trabalho.
- **Temporalidade:** pivôs confirmados e D1 anterior são escolhas causalmente plausíveis; “no repaint” não prova ausência de todos os vieses nem fidelidade de execução. OHLC H1 não determina a ordem de dois rompimentos e das proteções na mesma barra. M1/ticks e política conservadora de ambiguidades precisam de cobertura/proveniência.
- **Risco:** default proporcional ao saldo aumenta o risco percentual quando a distância ATR cresce, até o cap; não é risco constante de 1%. Piso, gaps, comissões, variação patrimonial e posições simultâneas impedem tratar 5% como perda máxima garantida. Em eventual integração, um bloqueio por lote mínimo seria uma variante de segurança, não reprodução silenciosa do original.
- **Webhooks:** mensagem é enviada no fill do **emulador**, não prova fill do broker. `{{price}}` representa nível da ordem, não necessariamente execução; reversão pode emitir só a nova entrada. Idempotência, tamanho da reversão, reconciliação e proteção nativa no broker seriam indispensáveis. Copiar templates não integra a estratégia ao worker nem autoriza TradingView como dependência operacional (ADR-009).
- **Mercados/conta:** 100 unidades/lote, pip e valor do ponto precisam ser mapeados ao contrato real. Não transportar defaults XAU para forex/índices. Uma conta MT5 hedge não replica netting automaticamente. Preservar o worker como único dono MT5 e as fronteiras ADR-001/002/010/011.
- **Sobreajuste:** vários parâmetros e assimetria buy/sell (20/40), mínimo 89 e validade 205 podem ser justificáveis, mas não têm sensibilidade/seleção documentadas aqui. Precisão numérica não prova sobreajuste; exige análise fora da amostra. Evitar importar painéis, renderização e templates sem benefício operacional demonstrado.

### Decisão fundamentada

**Não integrar agora**, conforme [ADR-016](DECISIONS.md#adr-016--swing-breakout-gold-h1-sem-integração-agora). Não usar como filtro ICT, novo bônus de score, alerta/aba nem estratégia de produção. Há hipótese incremental identificável e regras mais explícitas que as da AEI-002; isso reduz ambiguidade de especificação, **não estabelece superioridade econômica ou prioridade quantitativa**.

Não descartar como mera repetição do ICT: rompe em continuação, enquanto o setup ICT examinado exige outra sequência. Entretanto, a família seguidora de tendência já tem representação no DEMA/Supertrend, e não há comparação líquida comum que justifique outro ciclo operacional. A evidência externa é interessante para formular pesquisa, mas incompleta para custear integração. Rejeitar agora a integração não prova prejuízo, fragilidade universal ou inferioridade ao ICT/DEMA. Não há autorização de experimento/sombra ou aceite humano por esta decisão técnica.

### Critério de reabertura e próximos passos

Somente com autorização posterior para pesquisa isolada e evidência nova:

1. Arquivar Pine/licença/hash e parâmetros; congelar a reprodução (inclusive `sh`, igualdades, sessão, timestamp de expiração, ordens, gaps e trailing por fechamento). Separar original e variantes de segurança/sizing. Reconciliar trades Pine versus simulador antes de comparar performance.
2. Auditar XAUUSD H1/D1 e intrabar do feed escolhido, timezone/sessões, warmup, gaps, cutoff, hashes e cobertura. Fixar período de desenvolvimento e holdout temporal antes dos resultados; nenhum dado/cobertura suficiente foi presumido nesta tarefa.
3. Controlar contra rompimento simples e swing sem trailing com saídas/custos/risco equiparados para a pergunta específica. Fazer ablação da entrada e da gestão separadamente; depois comparar com ICT e DEMA no mesmo período e orçamento de risco. Não comparar PF de amostras/feed/gestões diferentes como ranking.
4. Incluir spread bid/ask, comissão, slippage, gaps e swap, mais estresse de custos e cenários intrabar. Medir E[R] e retorno líquido por tempo/exposição, número de trades/oportunidades, DD marcado a mercado, MAE/MFE, reversões, correlação e incremento de portfólio; separar long/short e regimes/anos, com incerteza e sensibilidade sem escolher apenas recortes vencedores.
5. Definir tolerância de risco/drawdown e benefício mínimo antes do teste. Evidência robusta fora da amostra justificaria **propor** revisão humana de sombra, nunca promoção automática. Testes exploratórios ou origem `live` não são execução real.

### Histórico e referências relacionadas

- **2026-12-12:** aberta como `em_analise`; concluída a revisão estática e a sanidade matemática, mantendo desempenho `não testado`. Relacionadas AEI-001/002 e ADR-001/002/009/010/011/016. Sem alteração de runtime, status operacional, runbook, commit/push, início de processos financeiros ou aceite operacional.

---

<a id="aei-004"></a>
## AEI-004 — NY 09:30 Open — reversão do range 08:12–09:12

- **Data / responsável:** 2026-12-12 / assistente de análise do projeto, a pedido do operador.
- **Estado da análise:** `em_analise` — revisão técnica, auditoria dos exports e estudo de eventos exploratório concluídos; validação de robustez temporal, baseline e rentabilidade permanecem pendentes.
- **Decisão provisória / escopo:** não integrar ao runtime antes de medir a hipótese. Isso não refuta a estratégia; taxa de reação e rentabilidade permanecem não testadas.
- **Fontes:** texto “Simplifying the 9:30 open” fornecido pelo operador na conversa; autoria, URL e versão não informadas. Código consultado: `services/smart_money_automation/strategy_orb_institutional.py`, `strategy_smc_liquidity.py`, `services/ict/engine.py`, `services/operational_runtime.py` e `services/instrument_identity.py`.
- **Base do projeto:** branch `fix/api-zombie-consolidated`, HEAD observado `40ce6e2`; alterações locais preexistentes preservadas.
- **Universo dos dados:** seis exports M1 foram encontrados em `1M Data/`: `USATECHIDXUSD` (tratado como `NAS100-equivalent-export`), `USA500IDXUSD` (`US500-equivalent-export`), `USA30IDXUSD` (`US30-equivalent-export`), `XAUUSD`, `GBPUSD` e `BTCUSD`. A consulta read-only `GET_ASSETS` anterior confirmou os símbolos atuais da corretora `NAS100`, `US500` e `US30`; o operador corrigiu explicitamente Nasdaq para `NAS100`, não `US100`. Os três nomes de export de índices são equivalências de rótulo para o estudo e não prova de identidade de feed/contrato com os símbolos MT5 atuais. Ouro, câmbio e cripto permanecem séries separadas; nenhum resultado foi agrupado entre ativos.

### Pergunta e hipótese de valor incremental

Após formar, em cada dia, o range dos extremos M1 de 08:12 até antes de 09:12 `America/New_York`, o primeiro rompimento de um dos lados após 09:30 aumenta a probabilidade de alcançar o extremo oposto antes do fim da sessão cash? A afirmação fornecida é uma hipótese de comportamento de preço, não evidência de uma estratégia rentável.

### Comparação com o existente e alternativas

| Componente | Comportamento existente | Diferença da hipótese |
|---|---|---|
| ORB legado — `services/smart_money_automation/strategy_orb_institutional.py` e `strategy_smc_liquidity.py` | Range da primeira vela M15 das 09:30–09:45 NY; observa rompimento posterior e aplica RVOL, veto de amplitude ATR, estrutura/MSS e FVG. | Janela, direção e contrato diferentes: a hipótese usa range pré-abertura e espera movimento ao extremo oposto, enquanto o ORB é de continuação do rompimento. O caminho é legado e não alimenta a aba ICT canônica (ADR-002 / `OFFICIAL_SOURCE_OF_TRUTH.md`). |
| ICT — `services/ict/engine.py` | Calcula extremos de killzones, pools de liquidez e sweeps; usa referência de sessão/estrutura. | Pode representar conceitos relacionados de liquidez, mas não define especificamente o range diário 08:12–09:12 nem a regra de alvo no extremo oposto após 09:30. |
| Alternativa mínima | Estudo de eventos sem abrir posições: condicionar o toque do extremo oposto ao primeiro rompimento e reportar também continuação, falhas e dias ambíguos. | Isola a afirmação observável sem inventar entrada, stop, alvo negociado ou gestão. Não estima lucro líquido nem prova valor incremental para portfólio. |

### Evidência e método

- **Revisão estática:** comparação dos caminhos e regras acima; padrão de timezone do projeto define `America/New_York` para lógica de sessão (`docs/TIMEZONE_STANDARDS.md`). O DST deve ser aplicado por data; não usar offset fixo do servidor.
- **Verificação do ativo e do relógio:** `GET_ASSETS` retornou sucesso pelo bridge oficial para os símbolos atuais. Os seis CSVs foram tratados como UTC+0 sem DST, conforme metadado do export Dukascopy/FreeTickDataMT5 informado pelo operador, e convertidos para `America/New_York` somente na aplicação da regra. Não foi usada conexão MetaTrader direta, não foram iniciados processos e nenhum comando de negociação foi enviado.
- **Auditoria dos seis arquivos:** todos têm `duplicate_timestamps=0`, `backwards_timestamps=0`, `non_minute_timestamps=0` e `invalid_price_rows=0`. As seis âncoras amostrais de 09:30 NY (inverno/verão, 2022/2025/2026) aparecem nos três exports de índices. No GBPUSD, o primeiro tick de alguns reopens dominicais começa às 22:01 em vez de haver barra 22:00; isso é uma lacuna de tick e não foi preenchida. A auditoria não prova o timezone por si só: a premissa UTC+0 continua baseada no metadado fornecido pelo operador.
- **Regra aplicada:** range M1 `[08:12, 09:12)` NY; primeiro rompimento estrito de `high > range_high` ou `low < range_low` em `[09:30, 16:00)`; alvo observacional é o extremo oposto; violações entre 09:12 e 09:30 são marcadas separadamente; a primeira barra que ultrapassa ambos os extremos é `ambiguous` e não entra em taxa direcional. O dia precisa de 60 minutos únicos no range e de barra observada em 15:59 para ser `evaluation_eligible`; gaps internos não foram preenchidos. A regra mede toque, não entrada ou rentabilidade.
- **Custos e retorno:** não aplicáveis à frequência de toque do estudo de eventos; para chamar algo de sistema rentável será necessário outro teste com entrada, ordem, stop, alvo, expiração, ambos os lados rompidos, spread, comissão, slippage, gaps e resolução intrabar previamente definidos. Nenhum desses parâmetros é inferido do texto.

### Resultados e limitações

Resultado observado antes dos exports: disponibilidade dos três símbolos no catálogo MT5, sem prova de cobertura histórica, equivalência de CFD/futuro ou desempenho. A medição abaixo atualiza esse estado provisório; não transforma o estudo de eventos em backtest negociável.

**Adendo de medição — 2026-12-12:** o script processou os seis arquivos completos, separados por ativo, sem agrupar as taxas. A coluna “taxa oposto” é `opposite_reached_days / triggered_days` apenas entre dias `evaluation_eligible`; não é win rate de uma operação.

| Série do export | Dias elegíveis | Romp. alta | Romp. baixa | Ambíguos | Sem romp. | Oposto alcançado | Taxa oposto |
|---|---:|---:|---:|---:|---:|---:|---:|
| `NAS100-equivalent-export` | 1.234 | 609 | 605 | 15 | 5 | 749 / 1.214 | 61,70% |
| `US500-equivalent-export` | 1.212 | 618 | 580 | 7 | 7 | 729 / 1.198 | 60,85% |
| `US30-equivalent-export` | 1.234 | 643 | 559 | 31 | 1 | 746 / 1.202 | 62,06% |
| `XAUUSD` | 1.248 | 594 | 617 | 0 | 37 | 424 / 1.211 | 35,01% |
| `GBPUSD` | 1.296 | 651 | 619 | 0 | 26 | 475 / 1.270 | 37,40% |
| `BTCUSD` | 1.560 | 701 | 847 | 0 | 12 | 831 / 1.548 | 53,68% |

Por direção, a taxa do extremo oposto foi: `NAS100-equivalent-export` 59,61% alta / 63,80% baixa; `US500-equivalent-export` 58,58% / 63,28%; `US30-equivalent-export` 61,28% / 62,97%; `XAUUSD` 34,18% / 35,82%; `GBPUSD` 39,02% / 35,70%; `BTCUSD` 54,21% / 53,25%. Dias com range completo mas sem barra em 15:59 foram censurados da coluna principal: 44, 27, 44, 42, 1 e 8, respectivamente.

Os arquivos cobrem aproximadamente 2021-12-12 a 2026-12-12, mas o último dia está incompleto para parte do universo; a elegibilidade exige observação até 15:59 NY e não transforma esse dia em resultado completo. A reprodução e os hashes estão em `docs/forensics/evidence/aei004-event-study-2026-12-12/report.json`; as linhas diárias estão em `daily_event_rows.csv`.

### Complexidade, riscos e dependências

- O bloqueio anterior de acesso histórico foi resolvido para este estudo pelos exports locais; não foi contornado criando outro dono do MT5. Uma futura extensão de paginação deve continuar read-only, usar o worker único e ser limitada/testada para não pressionar a fila operacional.
- `NAS100`, `US500` e `US30` são símbolos da corretora. Não presumir equivalência de preços/sessões com NQ/ES/YM futuros, nem mesclar variantes `-F`/`-PERP`; tampouco presumir que `USATECHIDXUSD`, `USA500IDXUSD` e `USA30IDXUSD` sejam o mesmo feed dos símbolos MT5 atuais. `XAUUSD`, `GBPUSD` e `BTCUSD` ampliam classes de ativo, mas não autorizam pooling nem generalização causal.
- A janela usa horário civil de Nova York e requer tratamento de DST, feriados, sessões reduzidas, gaps e timestamps/barras do servidor. OHLC M1 não ordena dois extremos atravessados na mesma barra; esses casos não podem ser convertidos em sucesso sem ticks ou política conservadora.
- A regra original omite ponto de entrada e gerenciamento de risco. Uma taxa de toque do extremo oposto, mesmo que alta, não inclui risco/retorno e não pode ser apresentada como lucro ou sistema rentável.

### Decisão fundamentada

**Não integrar agora; manter a análise em andamento.** O estudo exploratório mostra comportamento heterogêneo entre as seis séries: índices exportados ficaram perto de 61–62% de toque do extremo oposto entre os dias elegíveis com rompimento; BTCUSD ficou perto de 54%; GBPUSD e XAUUSD perto de 37% e 35%. Isso não é uma comparação de rentabilidade, não contém baseline de acaso, intervalo de confiança, custos ou controle temporal, e não autoriza concluir que a hipótese seja robusta. A distinção técnica em relação ao ORB permanece. Esta entrada não altera runtime nem representa autorização para execução de ordens.

### Critério de reabertura e próximos passos

1. Revalidar cobertura por dia e construir holdout temporal sem ajustar a regra aos resultados; manter as seis séries separadas e documentar feriados, sessões curtas, gaps e a data de corte incompleta.
2. Acrescentar baseline simples e intervalos de incerteza agrupados por data/ano; não tratar a taxa de toque observada como edge ou significância sem esse controle.
3. Se a pergunta passar a ser rentabilidade, solicitar/fixar um contrato separado de trade e custos antes de qualquer backtest; comparar com baseline simples e ORB/ICT somente em universo, datas e orçamento de risco comuns.
4. Só discutir extensão read-only do worker se forem necessários dados adicionais; os exports atuais já permitem a medição exploratória sem iniciar MT5 ou criar segundo dono do terminal.

**Escopo executado:** consulta read-only `GET_ASSETS`, auditoria e estudo dos seis exports M1 foram executados sem processo MT5 adicional, alteração de runtime ou ordem. Os índices de export foram mantidos como equivalências de rótulo (`NAS100`/`US500`/`US30`), não como prova de identidade contratual.

### Histórico e referências relacionadas

- AEI-004 aberta em 2026-12-12 após consulta do índice e das análises/ADRs vigentes; adendo de 2026-12-12 incorporou seis exports M1, auditoria e estudo de eventos exploratório.
- Relacionadas: AEI-003 / ADR-016 apenas como exemplo de hipótese não testada; ADR-002 (legado fora do runtime); `docs/TIMEZONE_STANDARDS.md` e `docs/OFFICIAL_SOURCE_OF_TRUTH.md`.
- Artefatos: `tools/aei004_event_study.py`, `tests/test_aei004_event_study.py`, `docs/forensics/evidence/aei004-event-study-2026-12-12/report.json` e `daily_event_rows.csv`. Sem mudança de runtime, sem alteração de `STATUS.md` ou runbook, sem commit/push e sem aceite operacional. A conclusão de robustez permanece pendente de baseline, holdout e incerteza.

---

<a id="aei-005"></a>

## AEI-005 — Backtest modular: economia verificada e direcionais

- **Data / responsável:** 2026-12-12, assistente do projeto com revisões independentes por tarefa.
- **Estado da análise:** `concluida` para implementação offline; aceite operacional não avaliado.
- **Decisão:** `integrar` somente o contrato fail-closed aprovado, sem novas features e sem autorizar merge antes dos gates finais.
- **Escopo:** engine modular, policy por servidor/moeda/símbolo, direcionais, resultado/relatório e matriz. Não inclui nova coleta MT5, alteração de buffer ou ampliação da policy.
- **Base:** `integration/consolidate-features` @ `6b6f1f70e618e4beba17555a7a08e230641c8635`, com correções ainda não commitadas nesta análise.
- **Fontes:** `shared-contracts/mt5_economics.v1.json`, `services/economics_policy.py`, `services/backtest/{engine,profit,models,metrics,reporting,facade}.py`, `services/backtest_matrix.py`, specs das Trilhas A/C e `docs/forensics/2026-12-10-g2-economics-remediation.md`.

### Pergunta e hipótese de valor incremental

O backtest pode deixar de produzir lucro plausível porém incorreto por conta fixa em USD, FX atual, taxas inventadas ou conversão dupla? A hipótese de valor é **bloquear P&L não verificado** e, nos símbolos cobertos pela evidência aprovada, calcular com o metadado direcional correto na moeda real da conta. Para universo não verificado, o valor é uma recusa explícita, não uma aproximação melhor.

### Comparação com o existente e alternativas

- O engine assumia USD, consultava `USD<ccy>`/`<ccy>USD` no instante atual e usava fallback JPY/EUR/etc. Isso era anacronismo, possível dupla conversão e ausência de base verificada.
- A Trilha C aprovada resolve por `server + account_currency + broker_symbol`, mas não estava ligada ao motor modular.
- A alternativa mais simples e segura é **falhar fechado**, não inventar taxa nem esconder o defeito com nova conversão.
- Não houve substituição wholesale do motor modular nem reintrodução de engine legado/cola de compatibilidade. Apenas a policy aprovada foi propagada para todos os caminhos monetários.

### Evidência e método

- **Policy:** `PepperstoneBS-MT5-Live01`, conta USD, 20 símbolos classificados como `verified_metadata` no contrato existente, com escopos específicos para USDJPY/BTCUSD/ETHUSD. Não se ampliou o escopo nem se presumiu outro servidor/moeda.
- **Cálculo:** `mt5.account_info()` para moeda/servidor reais; `symbol_info` para tick size/value, direcionais, contrato, volume e moeda de lucro. `tick_value_profit/loss` foi propagado para fechamento normal/END, MTM e adverse excursion.
- **Falha:** símbolo desconhecido, servidor/moeda divergente, tick size/value inválido ou direcional ausente produz `BacktestResult(status="failed", economics_basis="blocked", error_code=..., error=...)`, não envelope dict nem zero plausível.
- **Matriz:** `failed`, `error`, `blocked` e `legacy_unverified` são excluídos antes de agregados/`best`. Runs em R continuam elegíveis sem economia; runs monetários sem base tornam-se `legacy_unverified`.
- **Controles:** fakes de `account_info`, `symbol_info` e policy, sem MT5/providers reais. Testes provam ausência de consulta FX e bloqueio de símbolo/moeda/servidor divergente.
- **Comandos:** `py -3.14 -m pytest tests/backtest tests/test_backtest_matrix.py tests/test_economics_policy.py -q` → **85 passed** no gate G2 final. O inventário foi revisado novamente após os achados de legacy/conflito.
- **Inventário:** `scripts/audit_backtest_economics_history.py`, read-only (`mode=ro`, `query_only`). Não havia fonte histórica disponível na worktree: `sources=[]`, totais `null`, `limits={"no_sources":1}`, nunca “universo zero”.

### Resultados e limitações

- O gate G2 cobre policy, direcionais assimétricos, tipos de falha, relatório e matriz. As duas últimas revisões confirmaram também exclusão de R explicitamente `legacy_unverified` e conflitos por `run_id`, sem escolher a cópia mais favorável.
- Não houve validação live nem nova coleta. O contrato de evidência aprovado não foi revalidado por esta análise, apenas consumido dentro de seu escopo.
- O snapshot é metadado do início da simulação, não câmbio histórico. Não resolve séries temporais de FX, spread, slippage, swap ou comissão.
- Não foi produzido o inventário histórico real de runs não-USD porque a fonte está ausente na worktree. Isso é limite de cobertura, não prova de que não existam runs afetados em outros ambientes.
- Não se avalia edge de estratégia. A correção é de fidelidade econômica e fail-closed, não evidência de rentabilidade.

### Complexidade, riscos e dependências

A mudança toca engine, métricas, modelos, relatório e matriz, mas mantém o contrato dos adapters DST/KST e `failed_run`. O risco principal era eliminar conversões legadas sem reintroduzir outra, propagar direcionais em todos os caminhos e não esconder dados históricos na matriz. A ausência de base em R foi deliberadamente separada da ausência de base monetária para não eliminar estratégias R indevidamente.

### Decisão fundamentada

**Integrar a correção com policy estrita:** metadado aprovado é usado diretamente; tudo fora dele é bloqueado. A alternativa de manter aproximações foi rejeitada porque torna um resultado plausível mais perigoso que `N/D` ou falha explícita. Isso não autoriza merge, aceite operacional, nova coleta, outro servidor/moeda ou ampliação do universo.

### Critério de reabertura e próximos passos

- Só ampliar símbolos/servidores/moedas por evidência aditiva revisada e aprovada, com escopo explícito.
- Executar inventário em banco real autorizado, se disponível, para classificar resultados históricos não-USD e avaliar contaminação prévia.
- Se direcionais ou novos formatos de contrato surgirem, validar primeiro com regressões assimétricas e teste de `N/D`/bloqueio.
- A aprovação final do hardening permanece subordinada a `pytest -m "not live_provider"` com 0 failed/0 errors e revisão independente.

### Histórico e referências relacionadas

- ADR-017 em [`DECISIONS.md`](DECISIONS.md), specs `2026-12-08-forensic-g2-economy-decision.md`, `2026-12-09-forensic-g2-track-c-design.md` e `2026-12-10-g2-economics-remediation-design.md`.
- Evidência G2: `docs/forensics/2026-12-10-g2-economics-remediation.md`.
- 2026-12-12: registro inicial após seis tarefas aprovadas e gate de 85 testes; nenhum commit ou aceite operacional atribuído ao registro.

---

<a id="aei-006"></a>
## AEI-006 — DST-shadow: captura operacional e intents

- **Data / responsável:** 2026-12-12, assistente do projeto com revisões independentes por tarefa.
- **Estado da análise:** `concluida` para implementação offline; holdout e utilidade dos filtros não avaliados.
- **Decisão:** `experimentar_em_sombra` somente opt-in, mantendo `DST_SHADOW_FILTERS_ENABLED=false` por default e nenhum enforcement.
- **Escopo:** checkpoint/captura no worker, abertura/fechamento, falha/disabled, intents sem timestamp e teste Drex hermético. Não inclui ativação do experimento em produção, reintrodução de feed/toast de fechamento ou alteração da estratégia.
- **Base:** `integration/consolidate-features` @ `6b6f1f70e618e4beba17555a7a08e230641c8635`, com alterações ainda não commitadas nesta análise.
- **Fontes:** `services/ict/alert_worker.py`, `services/dema_supertrend_tracker.py`, `services/dst_shadow_capture.py`, `services/storage/dst_shadow_store.py`, `tests/test_dst_shadow_worker_capture.py`, `tests/test_dst_intent_inputs.py` e `docs/forensics/2026-12-10-dst-shadow-remediation.md`.

### Pergunta e hipótese de valor incremental

É possível avaliar filtros DST em sombra sem alterar alertas reais nem o banco operacional? A hipótese é que capturar o checkpoint antes do ledger e todos os eventos antes do retry permite medir o experimento com contexto causal, inclusive fechamentos cujas notificações foram desligadas pelo operador. O valor é evidência offline reproduzível, não um novo sinal de produção.

### Comparação com o existente e alternativas

- O hook existia apenas em fluxo legado descartado; o worker atual descartava `process_bars` retornado e não alimentava shadow.
- A alternativa mais simples é reutilizar `checkpoint()` e `capture_from_worker()` existentes, sem duplicar a captura nem criar outro processo/banco.
- O alerta de abertura permanece inalterado; o fechamento continua `suppressed/dst_closed_alerts_disabled`, sem feed/toast, mas é preservado no shadow para análise.

### Evidência e método

- **Ordem:** checkpoint → `process_bars` → `capture_from_worker` → `_retry_dst_intents`, com `before` pré-ledger e identidade dos eventos preservada.
- **Banco:** arquivo separado, criado somente quando a flag é habilitada; disabled não faz I/O e manifesto inválido é fail-open.
- **Fechamento:** o SQLite contém `opened` e `closed`; não há feed/toast de fechamento nem duplicação em poll posterior. Alerta de abertura permanece presente.
- **Falha:** exceção injetada fora da fronteira de captura não altera ledger, alertas nem retry. Disabled e manifesto inválido não interrompem o ciclo.
- **Intents:** `open_sig` sem `time` retorna inactionable, não chama provider, expira no retry e não impede outros símbolos.
- **Drex:** `METATRADER_DASH_AI4_API_KEY=sk-test` via monkeypatch, com `review_idea` mockado e nenhuma rede; produção não foi alterada para o teste.
- **Comando final:** gate DST → **83 passed** em `tests/test_dst_shadow_capture.py`, `test_dst_shadow_worker_capture.py`, `test_dst_intent_inputs.py`, `test_dema_supertrend_board.py`, `test_dst_shadow_filters.py` e `test_ict_ai_cohorts.py`.

### Resultados e limitações

- A captura, a falha fail-open, disabled e intents sem timestamp foram comprovados por testes com SQLite temporário e workers fakes.
- Não há banco de shadow em produção, holdout avaliado, evidência de eficácia do filtro ou aceite de ganho incremental. Não se declara que o experimento está pronto para enforcement.
- O teste Drex verifica seleção/propagação real de `drex-ict-battery-v1`, não chamada live nem eficácia do modelo.
- Não houve smoke MT5, browser ou providers reais. Captura concluída não é execução real nem prova de edge.

### Complexidade, riscos e dependências

A implementação adiciona poucas linhas ao hook existente, reutilizando a captura e o store separado. Os riscos principais são duplicação por poll/retry, captura fora do banco correto, perda do estado pré-ledger, captura falhar alterando alertas reais e sinais sem timestamp virarem alertas indevidos. Todos têm regressões explícitas. Um segundo símbolo de continuação após falha foi registrado como reforço futuro de cobertura, não como defeito remanescente.

### Decisão fundamentada

**Manter apenas experimento em sombra, opt-in:** o hook pode instrumentar sem alterar o comportamento live, mas não há evidência para ativar filtros/enforcement. A decisão de suprimir feed/toast de fechamento foi preservada e o ramo morto correspondente foi removido sem reativar mensagens.

### Critério de reabertura e próximos passos

- Avaliar holdout antes de qualquer enforcement, com a nova exigência: ledger e shadow íntegros, fechamento sem feed/toast, abertura preservada e falha de captura sem interferência.
- Manter banco separado e flag desligada até revisar os dados reais coletados.
- Manter os testes já existentes de stub/time e `open_sig` inválido como regressões permanentes; reforçar continuação de um segundo símbolo após falha de captura.
- Revisar somente com evidência nova e aprovação humana; nenhuma promoção automática.

### Histórico e referências relacionadas

- ADR-010 e ADR-018 em [`DECISIONS.md`](DECISIONS.md), specs `2026-11-20-dst-shadow-filter-design.md` e `2026-12-10-dst-shadow-remediation-design.md`.
- Evidência DST: `docs/forensics/2026-12-10-dst-shadow-remediation.md`.
- 2026-12-12: registro inicial após quatro tarefas aprovadas e gate de 83 testes; nenhum commit ou aceite operacional atribuído ao registro.
