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
| [AEI-004](#aei-004) | 2026-12-26 | NY 09:30 Open / laboratório ORB Fade — proposta rev3, preparação G4 e motor limite | `em_analise` | **G1/G2/G3 preservados; G3 somente descritivo; preparação G4 aprovada (`limit_engine_authorized`); motor `limit_fill_v1` implementado offline.** Calibração reprovada (`uncalibrated_bootstrap`), 18 contrastes sem p/IC de gate e `promoted=[]`. Pacote `orb-g4-preparation-v1` (nove microbordas, 54 fixtures declarativas, manifesto secundário) aprovado pelo operador em 2026-12-26 após re-revisão independente **“Ready to merge: Yes”**; cinco minors aplicados; hashes preservados. Motor limite `limit_fill_v1` (regras P1/O1/A1/A2/D1/F1/C1/V1, política X1, três cenários, ledger e reconciliação) implementado por TDD sobre as 54 fixtures: 57 testes de microbordas + 23 do motor/ledger, 13 de preparação e suíte ORB **600 passed** (99,89 s). Manifesto G4/spec/fixtures preservados; variantes S1/S2/I1/J1/T1 seguem bloqueadas e O1 `blocked_missing_data`. Sem desempenho testado, dados reais, custos, edge, inferência, G5 ou aceite. | Manifestos [G1](forensics/evidence/orb-reversal-g1/final_manifest.json) e [G4 aprovado](forensics/evidence/orb-reversal-g4/preparation_manifest.json), [registro de aprovação G4](forensics/2026-12-26-orb-g4-approval.md), adendos AEI-004 de 2026-12-16/17/18/26, [spec G4](superpowers/specs/2026-12-17-orb-g4-preparation-design.md), [plano G4](superpowers/plans/2026-12-17-orb-g4-preparation.md) e [plano do motor](superpowers/plans/2026-12-26-orb-g4-limit-fill-engine.md) |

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

### Acompanhamento do laboratório ORB

- [x] Consultar índice, análises relacionadas, ADRs e fronteiras vigentes.
- [x] Concluir comparação, ambiguidades, alternativas, riscos e decisão fundamentada.
- [x] Verificar registro, referências e diff documental antes da entrega.

### Adendo de 2026-12-12 — laboratório de reversão ORB (proposta)

- **Estado / decisão / escopo:** `em_analise`; não integrar ao runtime. O operador
  escolheu laboratório offline em estágios (abordagem A). O [desenho v1](superpowers/specs/2026-12-12-orb-reversal-backtest-lab-design.md)
  aguarda revisão e aprovação; a escolha de abordagem não aprova todos os parâmetros.
- **Fontes novas:** relatório forense ORB Fade/SFP/SMC/iFVG/Judas/SMT/order flow
  fornecido na conversa; referências [1]–[59] sem bibliografia/URLs, não auditadas.
  Contrato puro `services/backtest_contract.py`, adapters e `services/research/`
  consultados em `integration/consolidate-features` @ `c4f1161`.
- **Base / preservação:** proposta em `feat/orb-reversal-backtest-lab` derivada da
  integração. A árvore oficial permanece `fix/api-zombie-consolidated`, com trabalho
  preexistente. Seu registro AEI-004 completo, script, testes e artefatos do estudo
  original ainda não estão nesta integração; não foram apagados nem substituídos.
  Portabilidade/reprodução será gate explícito da implementação. A colisão de
  ADR-017 entre árvores foi identificada e não reconciliada automaticamente.

**Hipótese de valor incremental:** testar se confirmação de retorno/estrutura
melhora expectativa líquida por oportunidade sobre fade cego, depois de custos,
falta de fills e risco; não maximizar só a taxa de toque do extremo oposto.

**Existente e alternativa simples:** já há contrato/envelope, persistência e
infraestrutura de pesquisa; reutilizar partes puras, sem ligar a engine MT5 ou
legado SMC. O estudo de eventos original permanece controle obrigatório. Fade
cego/SFP/continuação são controles mais simples para justificar MSS/FVG/iFVG/SMT.

**Método proposto:** seis exports M1 UTC+0 por metadado do operador, convertidos
para NY com DST; índices rotulados como equivalências NAS100/US500/US30, sem
prova de contrato. XAUUSD, GBPUSD e BTCUSD separados. Período aproximadamente
2021-12-12–2026-12-12, último dia possivelmente incompleto. Manifesto/cutoff e
coortes ainda serão congelados; não houve novo processamento nesta proposta.
Comparar range PRE e OR15, causalidade no fechamento, execução próxima M1,
stop/target/cutoff explícitos, ambiguidades conservadoras e custos documentados;
sem metadados econômicos, líquido fica indisponível ou sensibilidade hipotética.
Incerteza por semanas, contrastes pareados e correção de múltiplos testes; todos
os anos já vistos são retrospectivos, não holdout virgem.

**Evidências e limites:** estudo anterior na árvore oficial observou taxas de
extremo oposto heterogêneas (não win rate negociável); esta proposta não reexecutou
nem incorporou seus números como evidência no HEAD. Backtest de trades e ganho
incremental **não testados**. A baseline de infraestrutura focada teve 26 passed
em 1,22 s (`py -3.14 -m pytest tests/test_backtest_contract.py
tests/test_backtest_adapters.py tests/test_backtest_matrix.py -q`), sem terminal/
provider real; não é evidência financeira nem suíte global verde.

**Complexidade / riscos:** múltiplas definições SMC, lookahead de pivôs, ordem
intrabar desconhecida, qualidade/calendário e busca de parâmetros. Dados OHLC
não medem DOM/CVD/absorção; O1 não testável. Fonte/base bid/ask e custos históricos
não verificados impedem recomendar paper. Não importar custos atuais do broker
para outro feed. O pacote research atual não suporta M1/M3 no contrato global.

**Decisão fundamentada / reabertura:** manter pesquisa pendente, preservar E0 e
construir primeiro controles simples sob contrato único, sujeito à aprovação do
desenho. Estrutura só após gates de integridade; não simular order flow por volume
de ticks. Candidato a paper exige economia, robustez, benefício incremental,
limites de risco aprovados e futura validação prospectiva. Nenhum runtime,
alerta, ordem, alteração operacional ou aceite autorizado por este adendo.

#### Adendo complementar de 2026-12-12 — respostas à revisão de planejamento

**Estado:** `em_analise`; desenho consolidado para aprovação, não aprovado. Os
defaults abaixo são propostas técnicas explicitadas após as perguntas do operador;
não representam aceitação de parâmetros, execução de testes financeiros ou P&L novo.

- **Amostra / inferência:** 2022–23 para commissioning sem tuning de retorno;
  2024–26 até a última sessão completa como conjunto retrospectivo primário.
  Dezoito contrastes globais: F1-PRE−F0-PRE, F1-OR15−F0-OR15 e F1-OR15−controle
  espelhado por ativo. Testar diferença pareada de R bruto por sessão elegível,
  `sl_first`, long/short agrupados; zero somente na sessão elegível sem trade.
  Bootstrap centrado sob H0, bilateral, 10.000 réplicas, seed 4004, blocos de quatro
  semanas e Holm global α=0,05; blocos 1/8 semanas como sensibilidade.
  Líquido hipotético é descritivo e não satisfaz gates econômicos. Todos esses
  anos continuam retrospectivos; a nova família não cria holdout virgem.
- **Denominadores:** coorte comum por ativo com todos os M1 dos dois ranges
  PRE/OR15 e 09:30–15:59 NY, segunda–sexta; sem exigir continuidade noturna.
  PRE 09:12–09:29 incompleto gera flag `unknown`, não exclusão. H1/H4, ATR,
  midnight e fechamento anterior não são requisitos primários G1–G3.
  Cobertura futura é seleção ex post declarada, nunca informação para o sinal.
- **Causalidade / controles:** controle F1-OR15 espelha distâncias a partir da
  abertura efetiva de entrada, não do close anterior; rejeição do fill F1 também
  suprime o controle. C0 invalida ao violar o extremo oposto antes da confirmação;
  primeira barra bilateral consome oportunidade sem trade em F0/F1/C0. F1 aceita
  primeiro retorno no close das barras 1–3, sem reiniciar relógio; toque do alvo
  antes/na confirmação cancela por ordem intrabar desconhecida.
- **Economia / caudas:** sem piso adicional além de risco positivo; publicar
  caudas e remoção descritiva do 1% de maior |R|. Manter grade de débito fixo
  0/0,05/0,10/0,20 R e acrescentar 0/0,05/0,10/0,25/0,50% da largura do range,
  convertido por risco inicial de cada trade. Não são custos verificados e não
  alteram p-valores primários. Gates de candidato usam líquido documentado base/2×,
  amostra mínima por candidato e robustez anual, sem pooling entre ativos/versões.
- **G1 / evidência acessível:** leitura do script e listagem dos artefatos foram
  verificadas em `C:\Users\aland\Metatrader Dash\MT5-Dash`; o script usa UTC+0
  convertido por `America/New_York` com DST. Cabeçalhos tabulados dos seis exports
  contêm DATE/TIME/OHLC/TICKVOL/VOL/SPREAD; unidades auxiliares não foram inferidas.
  G1 usa tabela diária e `report.json` como resultados canônicos, exige E0 exato
  em datas/estados/flags/contagens e tolerância absoluta `1e-12` nos números;
  E0-strict novo exige fixtures próprias. Hashes do script/artefatos e semântica
  de abertura M1 ainda serão congelados no manifesto G1; falha temporal ou
  divergência não explicada bloqueia G2. Script e CSVs não foram reexecutados/
  processados nesta revisão.
- **Escopo / aprovação:** aprovação futura do desenho cobre os defaults; plano
  separado vem depois. Após G1, manifesto específico commitado com hash antes de
  qualquer P&L G2; G1–G3 objetivos fail-stop, sem sign-off intermediário se passam,
  mas mudança metodológica exige nova versão/aprovação. Isso não dispensa os gates
  independentes da consolidação/research. Primeira entrega só mercado, SL/TP, gaps e
  `SESSION_CLOSE`; motor limite e variantes estruturais em G4. S1 ativa limite na
  M1 após FVG completo com F1 prévio e MSS posterior, até cutoff; I1 exige as três
  barras pós-início de OR15 e um único close satisfazendo FVG+CISD. G5 e eventual
  paper continuam decisões humanas, com economia e limites de risco verificados.

- **Resoluções de planejamento:** a implementação toma esta branch/worktree como
  base; a árvore oficial é apenas oráculo read-only e a colisão ADR-017 só é
  resolvida antes de merge. Sessões sem calendário versionado permanecem na coorte
  se tiverem cobertura, com `calendar_unverified`; isso bloqueia G5, não altera
  denominadores por uma exclusão silenciosa. F1 é o único candidato v1; F0/C0 e
  controle espelhado são controles. Contraste favorável = efeito bruto positivo
  e Holm bilateral <0,05; gate líquido exige custos documentados base/2×.

**Decisão / razão / próximo passo:** manter pesquisa pendente de aprovação, pois
as escolhas acima mudam amostra, frequência, risco e inferência e precisam ser
congeladas antes de resultados. Alternativas mais simples continuam E0/E15 e
F0/F1/C0; complexidade estrutural só após integridade G1–G3. Nenhuma evidência nova
de rentabilidade foi produzida; benefício incremental **não testado**. Aprovação
explícita do desenho permite elaborar o plano, não iniciar paper ou runtime.
Fronteiras relacionadas: ADR-001/002/009/010/011/017 de `DECISIONS.md`; nenhuma
decisão arquitetural/operacional vigente foi alterada por esta proposta.

#### Adendo complementar de 2026-12-12 — fechamento da revisão metodológica

**Estado:** `em_analise`; desenho atualizado, ainda aguardando aprovação humana;
desempenho e P&L continuam **não testados**.

O desenho foi atualizado para incorporar os fechamentos solicitados na revisão:
G1 agora usa reprodução exata do oráculo E0, auditoria M1/DST e fixtures como
critério objetivo, sem transformar a ausência de documentação externa do export
em bloqueio impossível; contradições temporais e divergências não explicadas
continuam fail-stop. F0 explicita o toque exato do alvo na barra de sweep, C0
explicita a precedência de `invalidated_opposite`, e o adapter separa
`SESSION_CLOSE` fechado de `END`/censura/cancelamento antes de
`classify_trades()`.

S1/S2 agora cancelam por alvo tocado antes da barra de fill, aplicam a política de
ordem limite da Seção 7 na própria barra de fill, comparam novo extremo adverso
pós-F1 ao extremo bruto congelado sem buffer, exigem `t_F1 < t_MSS` e exigem que
a própria barra MSS de S2 também seja displacement. O DD MTM primário, MAE
intrabar, DD de trades fechados, desempate da remoção de 1% e bootstrap com
residual, blocos não sobrepostos e seed independente por contraste também foram
determinados no desenho. A consequência conservadora de testar `gross R` na
família primária foi registrada sem autorizar reteste líquido post hoc.

Não houve processamento dos CSVs, execução do oráculo, implementação de G1--G3,
P&L, runtime ou recomendação de paper. O próximo passo autorizado, após aprovação
do desenho, é redigir o plano técnico separado de G1--G3 com módulos, schemas,
CLI, nulabilidades e fixtures; nenhuma decisão desta revisão promove a hipótese.

#### Adendo complementar de 2026-12-12 — validação do parecer independente

**Estado deste adendo:** `concluida` a validação documental do parecer do subagente
solicitada pelo operador; a investigação AEI-004 permanece `em_analise`.
Achados confrontados com o desenho, contrato canônico e oráculo oficial read-only;
sem alterar a spec, executar P&L ou autorizar implementação. **Decisão:** `adiar`
o aceite final do desenho até resolver as ressalvas e obter aprovação humana.

- [x] Consultar índice/AEI-004, ADRs e referências vigentes.
- [x] Confrontar achados e separar falhas metodológicas de detalhes do plano/G4.
- [x] Registrar julgamento fundamentado, limites e verificar o diff documental.

**Veredito desta validação:** o parecer `APROVAR COM RESSALVAS` é tecnicamente
sustentável como avaliação do desenho, não como autorização para criar o plano
técnico G1–G3, executar P&L ou implementar. O desenho não está congelado.
O parecer está majoritariamente correto e as duas ressalvas
Altas são reais. Como G0 reserva ao desenho as decisões metodológicas e ao plano
apenas sua tradução técnica, A1/A2 devem ser decididas no desenho antes da sua
aprovação final; não basta transferi-las ao plano depois de aprovar o desenho.

**Achados confirmados e julgamento:**

1. **Alto — condição temporal de G1/G5 ainda incompleta** (`spec:121-150`,
   `spec:621-623`). A reprodução de E0 valida conformidade com script/artefatos,
   não certifica independentemente o relógio de origem nem a semântica de
   `<DATE> <TIME>` como abertura M1. O `report.json` oficial atribui UTC+0 à
   metadata informada pelo operador; contém seis âncoras cash-open encontradas
   para cada export de índices, somente 1/4 âncoras de reabertura GBPUSD
   encontradas, e nenhuma âncora para BTCUSD/XAUUSD. Fixtures sintéticas
   verificam a conversão implementada, mas não substituem âncoras independentes
   dos dados. O desenho deve dizer como falta de âncora/documentação termina
   (sem cobertura, condição explícita para G5 ou aceitação humana), sem declarar
   incompatibilidade por ausência. Isso não contradiz a tolerância numérica
   `1e-12`: são evidências diferentes. Falha em replay e incerteza sobre a
   semântica de origem devem continuar estados distintos.

2. **Alto — gate OR15 não identifica os contrastes exigidos** (`spec:503-518`,
   `spec:539-546`, `spec:567-585`). A família contém F1-OR15 vs F0-OR15 e
   F1-OR15 vs controle espelhado; o gate diz apenas “contraste primário
   correspondente favorável”. É preciso congelar antes de P&L se OR15 requer
   ambos ou um contraste previamente designado; exigir ambos, como sugeriu o
   revisor, é uma alternativa coerente e conservadora, mas não decorre
   automaticamente do texto atual. PRE tem apenas F1-PRE vs F0-PRE.

3. **Médio — E0-strict precisa de uma definição operacional não-vacuosa**
   (`spec:191-208`; oráculo `aei004_event_study.py:109-130`). No oráculo, a
   primeira barra que ultrapassa ambos os extremos já vira `ambiguous`; o
   código retorna sem classificá-la como trigger direcional. Portanto a frase
   “M1 do gatilho contém o alvo” pode deixar E0-strict sem diferença nessa
   primeira barra. Definir se a sensibilidade se refere à barra posterior que
   toca o extremo oposto, às igualdades (`<`/`<=`, `>`/`>=`) ou a outro evento;
   E15 também precisa explicitar seu denominador e tratamento de sessões
   incompletas. O parecer apontou a necessidade de fechar E0/E15, mas não esta
   interação específica com a máquina real do oráculo.

4. **Médio — matriz de estados do adapter/classificador** (`spec:49-56`;
   `services/backtest_contract.py:158-205`). `END`/forced-end, `open`,
   `invalid`, `cancelled` e `unrated` não são categorias equivalentes:
   `cancelled` é contado pelo contrato como `forced_end`; `invalid` é ignorado
   sem contador próprio; `unrated` tem contador próprio; `SESSION_CLOSE` normal
   entra em W/L/BE se fechado e classificado. A spec já exige não enviar
   cancelados como trades e o plano deve completar a matriz, os totais de
   reconciliação e o teste dos casos invalid/unrated, sem mudar
   `classify_trades()` por presunção.

5. **Médio — bootstrap ainda tem pontos que afetam reprodutibilidade/ponderação**
   (`spec:483-501`, `spec:526-533`, `spec:573-576`). O desenho especifica
   centramento sob H0 e IC não centrado corretamente em conceito, mas não fixa
   algoritmo/bytes/endian para converter SHA-256, gerador pseudoaleatório, ou
   deixa inequívoco se `seed 4004` no cálculo de p-value é seed-base ou seed
   final derivada por contraste. Além disso, blocos finais menores são
   sorteados “com reposição até N observações” sem dizer se a seleção é
   ponderada pelo comprimento: amostragem uniforme de blocos curtos e longos
   pode sobrerrepresentar a semana residual. O plano não deve escolher isso
   silenciosamente; congelar o esquema de blocos/amostragem antes de resultados.
   O IC de R líquido em 2026 do gate também deve apontar para o mesmo método e
   versão/semente de bootstrap.

6. **Médio — microbordas S1/S2 são de G4, não bloqueiam plano G1–G3**
   (`spec:275-315`). O revisor identificou corretamente que pivot inclusivo,
   ATR/quartil degenerado, bordas FVG/CE, contagem dos cinco M1, janela OB e
   estado após TP não creditado na barra do fill ainda pedem fixtures/regras
   antes de congelar G4. Não constituem bloqueio metodológico adicional ao plano
   G1–G3, que continua condicionado à aprovação humana do desenho; tampouco
   autorizam implementar S1/S2 agora.

7. **Baixo — DD MTM** (`spec:393-398`). A separação de DD MTM, excursão adversa
   intrabar e curva de trades fechados é adequada; o plano deve tornar
   reproduzíveis a ordem de construção da curva, marcação da barra de entrada e
   cálculo peak-to-trough, com fixtures.

**Pontos confirmados como corretos pelo parecer:** separação spec/plano; limites
de timeframe e contratos research; bordas já escritas de F0/F1/C0; `SESSION_CLOSE`
versus censura; núcleo S1/S2 e sua separação de G1–G3; família Holm em `gross R`
e ressalva de não reciclar alpha; gates sem promoção automática e decisão humana
de G5. A1/A2 bloqueiam declarar o desenho fechado. A criação do plano técnico
continua subordinada à aprovação humana do desenho revisado, conforme o ciclo
documental; o plano não pode resolver decisões metodológicas sem nova
versão/aprovação da spec.

**Limites:** revisão somente documental/estática do texto, contrato e script/
artefatos já preservados. Nenhum CSV processado, hash refeito, oráculo reexecutado,
teste ou P&L executado; não há evidência de rentabilidade nova. A spec permanece
sem alterações nesta validação e aguarda correções/decisões e aprovação humana.

#### Adendo complementar de 2026-12-12 — spec revisada após parecer independente

**Estado:** edição documental solicitada e autorizada pelo operador; investigação
AEI-004 permanece `em_analise`. **Decisão:** `adiar` aceite final do desenho e
qualquer integração; registrar defaults técnicos propostos para revisão humana,
não tratá-los como parâmetros já aprovados. O operador escolheu propor defaults
diretamente na spec em vez de só listar perguntas e autorizou a edição inline.

**Objeto/fontes:** [desenho v1 revisado](superpowers/specs/2026-12-12-orb-reversal-backtest-lab-design.md),
parecer validado no adendo anterior, inspeção read-only de
`C:\Users\aland\Metatrader Dash\MT5-Dash\tools\aei004_event_study.py`
(`DayState`, linhas 109–130) e
`C:\Users\aland\Metatrader Dash\MT5-Dash\docs\forensics\evidence\aei004-event-study-2026-12-12\report.json`
(`protocol.opposite_touch`), além de `services/backtest_contract.py:158-235`.
São referências locais rastreáveis para portabilidade/reprodução G1, ainda sem
hashes recalculados nesta edição. Fronteiras ADR-001/002/009/010/011/017 mantidas;
nenhuma decisão operacional vigente alterada.

**Hipótese de valor incremental / comparação / alternativa simples:** eliminar
escolhas silenciosas sobre aceitação temporal, contrastes, igualdade/censura e
bootstrap antes de observar novos resultados. O ganho aqui é auditabilidade,
não evidência de maior expectativa. E0 preservado e controles F0/F1/C0 seguem
mais simples que variantes estruturais. Listar só decisões abertas seria menor
esforço, mas deixaria o revisor sem regra concreta para aprovar/rejeitar.

**Defaults propostos incorporados:**
- Separar `e0_replay_status` de `source_clock_status`; falta de documentação/
  âncora permite pesquisa condicional à declaração UTC+0/abertura M1, não prova
  relógio incorreto nem verificação independente. G5 exige evidência temporal
  independente por ativo/export. Presença de timestamp em feed contínuo e
  fixtures sintéticas não satisfazem essa autenticação.
- OR15 exige ambos os contrastes primários favoráveis; PRE, seu contraste único.
  Alternativa de um contraste previamente escolhido foi preservada como tradeoff;
  não haverá seleção post hoc do melhor dos dois.
- E0-strict suplementar `same_trigger_bar_v1` explicita igualdade na barra
  unilateral, `intrabar_order_unknown`, toque inclusivo posterior e censura no
  primeiro gap. E15 ganha completude/denominadores e diagnóstico parcial separado;
  não substitui o replay original nem converte desconhecidos em fracasso.
- Matriz de adapter distingue fechados, END, open, cancelled, invalid e unrated,
  com reconciliação nativa e falha de integridade para censura inesperada na
  coorte completa. DD MTM tem origem, ordem de saída/marcação e peak-to-trough
  explícitos. Microbordas S1/S2 são pendências de revisão G4, não código autorizado.
- Bootstrap proposto fixa PCG64DXSM, chave ASCII/SHA-256 e seed unsigned
  big-endian dos primeiros 16 bytes; reamostragem anual separada, residual com
  probabilidade proporcional a sessões e sensibilidade uniforme. Essa escolha
  é size-biased e não certifica pesos diários uniformes nem ausência de viés.
  IC líquido 2026 usa o mesmo protocolo não centrado, net base documentado e
  finalidade própria. Estados degenerados/não avaliáveis não passam gates e
  não reduzem silenciosamente a família Holm de 18 hipóteses.

**Evidência nova documental / correção de precisão:** o script local inspecionado
usa violação **estrita** também para o extremo oposto posterior; a metadata do
`report.json` descreve toque **inclusivo**. Logo a descrição resumida anterior
de toque não resolve a semântica efetiva. Preservar ambos os originais e exigir
reconciliação de versão executada/hashes/artefatos em G1; metadata equivocada
exige errata separada, código divergente exige recuperar gerador ou manter
`oracle_unreconciled`, bloqueando G2. Não se afirma diferença numérica nos CSVs:
essa diferença de condição pode ou não afetar as observações reais.

**Custos/riscos:** proposta mais conservadora pode bloquear candidato com
vantagem só contra um controle, limitar G5 por proveniência e alterar incerteza
com a regra de blocos. Tais custos estão explícitos e precisam de aprovação;
não autorizam afrouxar regra após resultados. Mais estados/fixtures aumentam
trabalho de validação, mas evitam escolher método implicitamente no código.

**Validação / limites / reabertura:** revisão documental e whitespace, sem
processamento de CSV, oráculo, teste de produto, medição ou P&L novo; desempenho
**não testado**. Seis ativos continuam separados, UTC+0 → America/New_York;
nenhum MT5/provider/automação/ordem iniciado. Reabrir decisões mediante correção
documental fundamentada ou evidência temporal/oráculo nova, versionando antes
de resultados. O desenho final ainda precisa de aprovação humana explícita;
só depois será elaborado o plano de implementação G1–G3. O pequeno
[plano desta edição documental](superpowers/plans/2026-12-12-orb-spec-review-clarifications.md)
não é esse plano nem autoriza implementação financeira.

#### Adendo complementar de 2026-12-13 — revisão independente pós-revisão da spec

**Estado:** revisão independente executada por subagente fresh-context sobre a spec
revisada. **Decisão:** `APROVAR COM RESSALVAS` — a spec está metodologicamente
sólida, mas 7 itens Críticos foram resolvidos no texto e 8 itens Importantes ficam
explicitamente marcados como "a congelar no manifesto G1".

**Achados Críticos resolvidos:**
- C1 (temporal upgrade): adicionada regra explícita `declared_only` →
  `independently_verified` com checklist de documentação + comparação independente.
- C3 (E0-strict denominador): definido como sessões com trigger unilateral E0 e
  caminho completo sem gaps; `ambiguous_first_break` e `censored_before_trigger`
  excluídos do denominador; `intrabar_order_unknown` permanece como categoria própria.
- C4 (E15 decisão): tabela de decisão explícita para bilateral vs unilateral com
  igualdade, consumo de oportunidade e busca posterior.
- C5 (bootstrap delimiter): regra de parsing da string de seed com 6 campos
  separados por `|`; `statistic_id` construído com `_` interno, sem `|`;
  `purpose` é o último campo e pode conter `|` internamente.
- C6 (declared_only flagging): todo output G2–G3 sob `declared_only` deve
  conter campo `temporal_provenance: "declared_only"` e nota de rodapé.
- C7 (Holm bootstrap): procedimento per-contrast explicitado — cada contraste
  executa sua própria reamostragem pareada com seed derivada; 18 p-valores
  ajustados conjuntamente por Holm.

**Itens Importantes a congelar no manifesto G1** (seção "Itens a congelar no
manifesto G1" adicionada à spec): encoding/CSV schema, regra de "portar E0",
unidade de preço, igualdade vs estrita no modelo contínuo, grid de custos primário,
comportamento `insufficient_blocks` por ano, fixture entrada/saída mesma M1,
denominador E0-strict com cobertura parcial.

**Limites:** revisão somente documental/estática. Nenhum CSV processado, hash
refeito, oráculo reexecutado, teste de produto, P&L ou medição executada.
Desempenho **não testado**. A spec permanece sem aprovação humana de G0.
O plano G1–G3 continua bloqueado até aprovação explícita.

<a id="aei-004-contrarrevisao"></a>

#### Adendo de 2026-12-13 — contrarrevisão independente da proposta v1 e do parecer forense

**Decisão recomendada: revisar antes de G0 (`NEEDS REVISION`).** A questão continua sendo se F1 acrescenta R por sessão sobre F0 e, em OR15, sobre a direção espelhada. A diferença entre evento e operação, o isolamento offline, a comparação por ativo, o reconhecimento da exploração prévia e a exigência dos dois contrastes OR15 devem ser preservados. O parecer anterior não resolve os conflitos abaixo. Rentabilidade e custos reais **não testados**.

**Versões consultadas em 13/12:** [spec v1](superpowers/specs/2026-12-12-orb-reversal-backtest-lab-design.md) local, SHA-256 `EC46C09F625876336377EFA1EFD29B31A1AE3D7591FCF5408BC8A288AAD1D6DC`, em `feat/orb-reversal-backtest-lab` @ `c4f1161`, mesma base observada de `integration/consolidate-features`. Pasta oficial em `fix/api-zombie-consolidated` @ `9d6bcd7`: `docs/forensics/2026-12-13-orb-reversal-backtest-lab-forensic-review.md` local, SHA-256 `4A64DF8B32C48F7762813461BD7DEC4DC205E30DF6C5EF4A4E0C109BCE552DBD`. Estes documentos não estavam rastreados pelos respectivos HEADs. O parecer (linhas 7, 293–304, 447) consolida avaliação anterior; não prova que C1–C7 estejam encerrados.

**Pontos para reabrir antes do aceite:**

1. **Inferência por sessão (spec 650–672, 735–745, 794–803).** Sortear proporcionalmente a `n_j`, incluir o bloco inteiro e truncar pode deslocar a média mesmo após centrar as diferenças. Contraexemplo sintético exato, um ano, dois blocos não vazios A=[1,1], B=[−2], N=3, média por sessão zero, P(A)=2/3. Enumerar até chegar a três observações e cortar o excesso: AA, AB, BA, BBA, BBB têm probabilidades (12,6,6,2,1)/27 e médias (1,0,0,−1,−2). Logo E[média bootstrap]=8/27. Isto demonstra o risco, sem estimar seu tamanho nos exports. Holm não corrige a distribuição nula de entrada. Exigir reamostragem coerente com a média por sessão, validação de centramento, erro tipo I e cobertura com blocos desiguais antes de usar p/IC como gate; alternativa simples enquanto isso: limitar a análise a efeitos descritivos.
2. **E15 (324–349; parecer 46, 301).** H=110, L=100, primeira M1 high=111 e low=100, seguida de low=99: a prosa dá `trigger_up` com flag e depois `reached`; a tabela encerra como `ambiguous_first_break`. A condição de igualdade é inalcançável no ramo limpo. Formalizar uma única transição e o espelho; sugestão: reservar ambiguidade bilateral a duas violações estritas e manter igualdade como flag na série principal.
3. **E0-strict (295–307; parecer 42, 300).** Com 6 sucessos, 2 falhas e 2 ordens desconhecidas em caminhos completos, a taxa sobre conhecidos é 75%; com desconhecidos no denominador vira 60%, o limite inferior. Publicar 75% e limites [60%,80%] separadamente; tratar trajetórias com gaps em outra tabela. Definir o caso sem desfechos conhecidos.
4. **Relógio (181–196; parecer 40, 351–362).** A regra exige documentação E comparação; G5 permite documentação OU comparação. Escolher um predicado único por versão/export. Um deslocamento sistemático de uma M1 pode passar na tolerância de um minuto e confundir abertura com fechamento. Exigir teste que distinga 0 de ±1 minuto e fonte de mesmo instrumento/base ou equivalência demonstrada; não inferir erro de relógio de diferenças de preço entre CFD e futuro.
5. **Congelamento (523–533, 700–704, 802–803, 841–856, 879–888).** E4 pode mudar um trade (mínima exatamente no SL de um long antes de subir ao TP); E6 já tem regra no corpo e E8 afeta G1 antes do manifesto final. Resolver decisões metodológicas antes do aceite ou exigir aprovação versionada prévia ao seu uso. Deixar no manifesto os fatos dos arquivos e as escolhas técnicas que preservem os resultados. Para a seed (679–690, 739–743, 799), usar uma finalidade por chamada, de enum fechado, e exemplos de bytes/digest em vez de admitir também a lista literal com separadores internos.

**Errata do parecer, sem alterar o original:** nas linhas 349–350, a única âncora GBPUSD encontrada foi 2022-07-03 às 21:00 UTC, não 2022-01-02; 17:00 NY é 22:00/21:00 UTC e 09:30 NY é 14:30/13:30 UTC (inverno/verão). Não foram definidas âncoras dominicais para os índices. Ver `docs/forensics/evidence/aei004-event-study-2026-12-12/report.json:49–60,78–93,111–126,144–159` na árvore oficial. A divergência estrita/inclusiva aparece no próprio `tools/aei004_event_study.py:109–130,381`; o retorno na barra inicial é compatível com a busca posterior de E0. Reconciliar em G1 com `daily_event_rows.csv` e agregados, preservando os originais; sem confirmação numérica nesta revisão. As ressalvas do parecer sobre finitude e `unrated` são procedentes (`services/backtest_contract.py:141–155,193–211` na feature). ADR-012 consta `accepted` na oficial e `pending` na feature; a governança oficial é ADR-019, não uma segunda ADR-017. Reconciliar antes do merge.

**Limites e reabertura:** inspeção documental, código e JSON locais, hashes dos dois documentos e enumeração sintética acima. Sem leitura dos CSVs de preços, replay, teste de produto, P&L ou runtime. Reavaliar G0 quando os casos acima tiverem resultados únicos, com método inferencial validado ou explicitamente descritivo. O bloqueio de G2 por oráculo não reconciliado continua vigente. Sem aceite operacional ou merge.

#### Adendo de 2026-12-13 — correções R01–R09 aplicadas à spec rev2

**Estado:** `em_analise`. **Decisão:** `adiar` — correções documentais incorporadas à spec rev2; aguarda nova revisão independente e aprovação humana explícita (G0). Não constitui autoaprovação.

**Correções aplicadas:**

- **R01 (bootstrap):** substituído o método PPS com truncamento por **HT uniforme** com denominador original fixo `N_y`, blocos de 4 semanas NY, `B_y` sorteios uniformes com reposição, `T*_y = (1/N_y)Σ_b S_y,J_b`. Esperança exata `E[T*_y]=T_y` demonstrada com fixture A=[+1,+1], B=[−2]. Sensibilidade PPS documentada como alternativa não primária. Calibração obrigatória antes de inferência: 5.000 experimentos × 2.000 réplicas, cenários iid/AR(1)/heteroscedástico/Student-t3, erro tipo I `[0,03;0,07]`, cobertura `[0,93;0,97]` para ≥13 blocos. Falha → `uncalibrated_bootstrap`, somente descritivo.
- **R02 (E15):** tabela corrigida — `ambiguous_first_break` reservado a duas violações estritas (`high > H` E `low < L`). Igualdade no extremo oposto (`low == L` ou `high == H`) na barra do trigger unilateral produz `trigger_up`/`trigger_down` com flag `same_trigger_bar_intrabar_order_unknown` e busca posterior mantida. Fixture H=110, L=100, 09:45 high=111/low=100, 09:46 low=99 → `trigger_up` + flag → `reached`.
- **R03 (E0-strict):** denominador único — taxa principal = `R/(R+F)`, `null` se `R+F=0`. Limites de identificação `[R/(R+F+U), (R+U)/(R+F+U)]` publicados separadamente. Censura antes/depois do trigger em tabela própria, fora da taxa. Fixture R=6, F=2, U=2 → 75% com limites [60%,80%].
- **R04 (autenticação temporal):** predicado único **A E B** (documentação da origem **E** comparação temporal independente). Offset zero exato; −1/+1 minuto apenas diagnósticos, nunca escolha do melhor. OHLC match separado de match temporal; CFD vs futuro sem equivalência prévia não autentica preço nem reprova relógio. ≥95% das barras esperadas no universo pré-declarado, ≥2 transições DST/ano, hash/versão registrados. BTC 24/7 sem sessão NY → `declared_only` permanente sem fonte externa.
- **R05 (congelamento):** E3–E6 e E8 decididos em G0 (não adiados para G1). E1, E2, E7 permanecem no plano G1.
- **R06 (seeds):** `purpose` restrito a enum fechada `null_p`/`ci`/`ci_net_2026`, um valor por seed, sem `|` interno. Exatamente 5 separadores `|` na string. Fixtures golden com entrada ASCII, digest, seed final e primeiras sequências de índices.
- **R07 (oráculo):** divergência estrita/inclusiva confirmada no próprio script (linha 381) e no `return` antecipado (linha 124). Procedimento G1: reexecutar hash-pinned, diff linha-a-linha, tolerância `1e-12` apenas em floats, `oracle_unreconciled` bloqueia G2.
- **R08 (classificador):** validação de finitude e rótulo `pf_state` documentados como responsabilidade do adapter ORB; contrato global não alterado.
- **R09 (errata forense):** âncoras GBPUSD corrigidas (2022-07-03 21:00 UTC, não 2022-01-02); conversões UTC publicadas com distinção inverno/verão; índices sem âncoras Sunday reopen; ADR-019 é governança oficial, não segunda ADR-017.

**Limites:** correções documentais apenas; nenhum CSV processado, oráculo reexecutado, teste de produto, P&L ou runtime. A validade empírica do bootstrap HT uniforme **não foi testada** — a calibração é exigência de G3 antes de qualquer inferência. A spec rev2 **não está aprovada**; G0 requer nova revisão independente e aceite humano explícito.

---

<a id="aei-004-rev2"></a>

#### Adendo de 2026-12-13 — revisão focada da rev2 após as correções R01–R10

**Decisão recomendada: adiar G0 (`NEEDS REVISION` pontual).** Estado `em_analise`. Mantida a hipótese de ganho incremental de F1 sobre F0 e, em OR15, também sobre o controle espelhado. O risco residual é aprovar um contraste sem variabilidade estimável ou certificar um relógio sem distinguir abertura de fechamento. Até resolver as regras, limitar a interpretação a efeitos descritivos condicionais.

**Fontes locais (SHA-256):** [spec rev2](superpowers/specs/2026-12-12-orb-reversal-backtest-lab-design.md) `934DEF5127D24EBF2286F5380FE88BC94D2A502A4B15D848C6725F8ACCBB8BFB` na feature `feat/orb-reversal-backtest-lab` @ `c4f1161`, mesma base de `integration/consolidate-features`; `docs/forensics/2026-12-13-orb-reversal-backtest-lab-forensic-review.md` `79F9854E56B06F42C3E1246325DE5E7CBDCFCFDAE3C5E1781CF42131C30D4EF0` na pasta oficial `fix/api-zombie-consolidated` @ `9d6bcd7`.

**Conferido:** R01, o HT uniforme elimina o desvio do exemplo anterior: AA/AB/BA/BB dão (4/3, 0, 0, −4/3), média zero. R02, nas 9 combinações de high em {109,110,111} e low em {99,100,101} com H=110 e L=100, cada barra satisfaz uma única linha da tabela E15 (374–392). R03, E0-strict dá 75%, limites [60%,80%] para (6,2,2), censuras separadas (330–345). R06, uma finalidade e cinco separadores na spec (749–763). R09, errata das âncoras no parecer (459–468). O texto antigo de seed e relógio no parecer (432, 472) não deve prevalecer sobre a rev2.

**Critérios para reconsiderar G0:**

1. **R01 — unidade de variância e calibração (733–747, 765–772, 797–805, 854).** Em cada ano sintético 2024–26, usar 13 blocos, cada um com `[2,0]` repetido 5 vezes. Média global 1, diferenças diárias variáveis, mas `Σ(d−1)=0` em todos os blocos. Toda réplica nula vale zero. Sem proteção adicional, a fórmula dá `p=1/10001` e, na primeira posição de Holm, `18/10001`. Exigir `degenerate_variance` quando a estatística reamostrada tiver variância nula, considerando as somas centradas para o teste e as não centradas para o IC. Sem inferência nesse resultado; p calculado `null` e p de gate 1 em Holm. Especificar também a cobertura exigida para o IC anual `ci_net_2026` além da estatística combinada e como aplicar o mínimo de 13 blocos por ano/estatística, inclusive no combinado.
2. **R04 — identificação do relógio (189–222).** A exigência A e B corrige o conflito. Porém, para minutos 0…59 comparados com −1…60, os offsets −1/0/+1 dão todos 60/60. A advertência sobre timestamps isolados não define o desempate. Exigir evidência independente que discrimine os offsets (evento identificável ou conteúdo comparável), com critério pré-declarado de melhoria material. Empate sem outra evidência discriminante → `declared_only`, G5 bloqueado. Isso não demonstra erro nos exports.
3. **R05 — autoridade do manifesto (23, 330–345, 628–638, 765–772, 892–902, 930–939).** A lista final mantém E3–E6 e E8 como escolhas em G1, ao contrário do adendo de correções. Tornar explícitas as definições de G0 e registrar sua aplicação em G1, sem reabrir toque inclusivo, custos, elegibilidade do IC ou denominador. E1/E2/E7 podem permanecer no plano.

**Acompanhamento:** R07, reconciliar o oráculo em G1 antes de G2. R08, a spec (87–99) exige R finito e separa `unrated`, mas falta especificar no adapter a rejeição de não finitos antes de classificar e o `pf_state` sem classificados (`services/backtest_contract.py:141–211`). R10, corrigir a menção residual à colisão ADR-017 (125–126 versus 114–120) e reconciliar ADR-012 antes do merge. Revisão documental e enumerações sintéticas somente. Calibração de G3, replay, custos, rentabilidade e produto **não testados**. Sem aceite humano ou merge.

---

<a id="aei-004-rev3"></a>

#### Adendo de 2026-12-13 — revisão pontual da rev3 após a contrarrevisão R01–R10

**Estado:** `em_analise`. **Decisão:** `adiar` G0 até aplicação das correções pontuais abaixo. Esta rev3 é limitada a ajustes metodológicos e editoriais; não redesenha a estratégia nem altera a arquitetura offline, os controles experimentais ou a família Holm.

**Correções aplicadas na rev3:**

- **R01-A (degeneração da unidade reamostrada):** a spec agora detecta `degenerate_variance` quando a variância das somas de bloco relevantes é nula, mesmo com diferenças diárias variáveis. O teste nulo usa somas centradas; o IC usa somas não centradas. Distribuição bootstrap constante não gera IC utilizável para gate; p calculado `null`, p de gate conservador 1 em Holm. Contraexemplo: 13 blocos por ano contendo `[2,0,2,0,2,0,2,0,2,0]` têm soma centrada zero em todos os blocos, produzindo estatística nula constante e p bruto `1/10001` sem proteção — agora bloqueado.
- **R01-B (calibração anual e mínimo de blocos):** o gate `ci_net_2026` exige calibração específica do IC anual, não apenas do combinado. Mínimo de 13 blocos não vaziosos por ano/estatística; menos de 13 gera `small_block_count` e bloqueia inferência para gate, permitindo apenas efeitos descritivos. Combinado exige todos os anos da partição; `insufficient_blocks` em qualquer ano necessário propaga-se ao combinado. Calibração em G3 inclui cenários com blocos de 5, 13, 26 e 52, com exigência de erro tipo I `[0,03;0,07]` e cobertura `[0,93;0,97]` para cenários ≥13 blocos.
- **R04-A (evidência temporal discriminante):** a spec agora formaliza desempate entre offsets: empate entre −1/0/+1 sem evento identificável ou conteúdo comparável que discrimine abertura versus fechamento → `declared_only`. Melhoria material é pré-definida como aumento absoluto de pelo menos 1 ponto percentual e pelo menos 5 barras no mesmo denominador. Offset zero confirmado por evento independente identificável ou por alinhamento de conteúdo comparável (OHLC) elegível para verificação; deslocamento sistemático sustentado por evidência independente → `contradicted`; fonte independente indisponível → `declared_only`. Particularmente relevante para BTCUSD e feeds praticamente contínuos.
- **R05 (reconciliação E1–E8):** a seção final "Itens a congelar no manifesto G1" foi reconciliada com o corpo da spec. E3–E6 e E8 são decididos em G0 (não adiados para G1); E1 (encoding CSV), E2 (reprodução do oráculo) e E7 (fixture de mesma barra) permanecem no plano G1. Toque inclusivo de SL/TP (E4), denominador E0-strict (E8), grid de custos (E5), blocos insuficientes (E6) e unidade de preço (E3) estão definidos no corpo e devem ser registrados no manifesto G1 como decisões aprovadas, não como escolhas futuras.
- **R08 (contrato adapter ORB):** a spec agora especifica explicitamente no adapter: rejeição de NaN e ±Inf antes da classificação; risco inicial inválido produz falha de integridade; somente `unrated` não pode apresentar `pf_state="all_breakeven"` como resultado econômico válido; `invalid` deve ter registro explícito no ledger de rejeições. Proteção localizada no adapter ORB, sem alteração do contrato global.
- **R06/R09/R10 (limpeza editorial):** referências antigas de seed e relógio no relatório forense atualizadas; menção residual à colisão ADR-017 corrigida (governança oficial é ADR-019; ADR-017 econômica pertence à integração; divergência ADR-012 permanece pré-condição de merge).

**Limites:** correções documentais apenas. Nenhum CSV processado, oráculo reexecutado, teste de produto, P&L ou runtime MT5 executado. Calibração empírica do bootstrap, cobertura anual, replay do oráculo e desempenho continuam **não testados**. G2 permanece condicionado à reconciliação futura do oráculo em G1; G5 exige autenticação temporal independente por ativo/export. A spec rev3 **não está aprovada**; G0 requer nova revisão independente e aceite humano explícito.

---

<a id="aei-004-parecer-rev3"></a>

#### Adendo de 2026-12-13 — parecer independente localizado da rev3

**Decisão:** `em_analise`; recomendar G0 após uma precisão em R01-B. Aceite humano pendente. A hipótese permanece F1 contra F0 e, em OR15, também contra o controle espelhado. Um intervalo combinado bem calibrado pode ocultar cobertura insuficiente no único ano usado pelo gate econômico. Enquanto faltar validação, manter efeitos descritivos sem promoção.

**Fontes locais:** [spec rev3](superpowers/specs/2026-12-12-orb-reversal-backtest-lab-design.md) SHA-256 `8116D1759CF194F2073F6584525B11E93B70E2A1F7A09A7332A63F918F4CEF33` na feature `feat/orb-reversal-backtest-lab` @ `c4f1161`, mesma base de `integration/consolidate-features`. Relatório `docs/forensics/2026-12-13-orb-reversal-backtest-lab-forensic-review.md` na oficial `fix/api-zombie-consolidated` @ `9d6bcd7`, SHA-256 `79F9854E56B06F42C3E1246325DE5E7CBDCFCFDAE3C5E1781CF42131C30D4EF0`, idêntico ao da revisão anterior.

- **R01-A resolvido (803–813).** Repetindo os dados sintéticos da rev2 (2024–26, 13 blocos/ano de `[2,0]` × 5), as 390 observações têm média 1; somas brutas 10 e centradas 0 em todos os blocos. A regra agora exige `degenerate_variance`, p calculado `null`, p de gate 1 em Holm e bloqueio do IC/promoção.
- **R01-B (15, 761–775, 793–801, 895, 979).** O mínimo de 13 blocos por ano necessário ficou explícito. Preservar a distinção de 793–794: 0–1 `insufficient_blocks`, 2–12 `small_block_count`. A introdução exige calibração anual, mas o procedimento nomeia apenas a estatística combinada e a linha 895 repete o protocolo sem exigir dois resultados separados. Para encerrar: por cenário aplicável com `B_y ≥ 13`, medir e publicar separadamente a cobertura do IC95% combinado e a do IC95% anual `ci_net_2026`, ambas em `[0,93;0,97]`; falha em qualquer uma aciona `uncalibrated_bootstrap`. Exemplo de aceite: 95% combinado e 92% anual deve reprovar. O erro tipo I continua ligado ao teste do contraste. Uniformizar “contagens de blocos” em 895 conforme 764.
- **R04-A resolvido (195–245).** Minutos 0…59 contra −1…60 devolvem 60/60 nos três offsets. Sem discriminador, `declared_only` e G5 bloqueado. No mesmo denominador a melhoria precisa de ≥5 barras e ≥1 ponto percentual: 4/400 e 5/501 falham, 5/500 satisfaz apenas o limiar quantitativo.
- **R05 resolvido quanto ao congelamento (971–986).** E3–E6 e E8 constam como definições do desenho; E1/E2/E7 permanecem no plano G1. A distinção ADR-017/019 foi corrigida (118–133); ADR-012 segue para reconciliação antes do merge.
- **Ressalvas de rastreabilidade:** o adendo anterior descreve R08, mas a matriz da spec (77–103) não explicita rejeitar NaN/±Inf antes de classificar nem suprimir `all_breakeven` econômico quando só houver `unrated`. Registrar no contrato/testes do adapter. A limpeza do relatório oficial não foi confirmada: ainda há texto antigo de seed (432) e relógio (472); prevalecem as regras da rev3.

**Limites:** leitura documental e recálculo dos casos sintéticos, sem testes do produto. Custos, desempenho, replay do oráculo (G1) e calibração empírica (G3) não testados. Sem aceite operacional ou merge.

---

**Fechamento da condição R01-B (2026-12-13)**
A precisão de calibração dual (IC combinado + IC anual `ci_net_2026`) foi incorporada ao design (lines 761‑801, Seção 8). Ambas coberturas em `[0,93;0,97]` são obrigatórias; falha em qualquer uma aciona `uncalibrated_bootstrap`. Essa alteração fecha R01-B metodologicamente.

---
<font color="gray"><i>Estado: <b>em_analise</b>. Decisão: <b>APPROVE WITH CONDITION</b> após essa precisão. G0 aguarda aceite humano explícito; oráculo em G1. Nenhum CSV processado, oráculo reexecutado, teste de produto, P&L ou runtime MT5 executado.</i></font>

---

**Fechamento da revisão do plano G1–G3 (2026-12-13)**

Duas revisões independentes identificaram bloqueadores no plano original. O plano foi reescrito (`docs/superpowers/plans/2026-12-13-plano-g1-g3.md`) endereçando todos os pontos:

1. **Bootstrap HT / calibração**: mantido `ny_week_blocks_ht_v1` com denominador original fixo `T*_y = (1/N_y) Σ S_{y,J_b}`; cobertura dual (combinado + anual `ci_net_2026`) obrigatória em `[0,93;0,97]` separadamente; falha em qualquer uma → `uncalibrated_bootstrap` (sem promoção); 13 blocos em 2026 pode reprovar — aceita-se o resultado descritivo, não se afrouxam critérios.

2. **Replay E0**: `replay-e0` valida tanto o script oráculo (hash-pinned) quanto o novo `E0StateMachine` nos mesmos dados; detecção de `oracle_unreconciled` (estrito vs inclusivo); tolerância `1e-12` com tratamento de ULP.

3. **Manifesto G1**: dois estágios — (a) `audit-csv` + `replay-e0` escrevem manifesto **sem commit**; (b) `run-g2` recusa rodar sem manifesto válido (hashes CSVs, oracle script, preserved artifacts, code SHA, tzdata version, parâmetros congelados: buffer, cutoff, janelas, 18 contrastes, seeds, limiares `insufficient_blocks`/`small_block_count`). "Nenhum trade/P&L antes do pré-registro" em vez de "nenhum CSV processado".

4. **Interfaces/contratos**: `ORB_TIMEFRAME_SECONDS` próprio em `services/orb_research/contracts.py` (não muta `services/research`); `zoneinfo` com fallback `pytz` (fingerprint tzdata registrado); timestamps corrigidos via `datetime(..., tzinfo=timezone.utc)`.

5. **Requisitos da spec**: C0, controle espelhado, diagnóstico temporal −1/0/+1 (A+E B), `configuration.py`, `registry.py`, custos `net=null` com grade hipotética, `unrated_only` no adapter, `classify_trades` integration (censored/END não entram em W/L, `SESSION_CLOSE` válido), todos com testes TDD nas tasks correspondentes.

6. **Checklist G2/G3**: G2 aceita `net=null` com motivos + sensibilidades; G3 `ci_net_2026` gate consulta status da calibração (`calibrated=True/False`).

O plano passa nas 5 Review Focus (seed, cobertura dual, degeneração, autenticação temporal, adapter validações). 11 tasks TDD sequenciais; execução recomendada via sub‑agente. Nenhum CSV processado, oráculo reexecutado, P&L calculado ou MT5 iniciado. Aguarda escolha de abordagem de execução antes da Task 1.

#### Retificação de 2026-12-13 — fechamento do plano ainda não validado

O fechamento acima foi registrado prematuramente e **não constitui aceite do plano nem conclusão de G1–G3**. A inspeção de pré-flight posterior confirmou que a reescrita ainda continha imports e fixtures inválidos, exemplos incorretos de relógio/DST, testes vazios ou tautológicos, replay/manifesto incompletos e requisitos sem owner ou teste suficiente. O histórico foi preservado, mas sua afirmação de que todos os pontos estavam endereçados fica retificada por este adendo.

**Estado vigente desta etapa:** plano `em_analise`; Task 1 não despachada; duas novas auditorias independentes somente leitura foram solicitadas contra a spec e as interfaces reais. A implementação só pode começar depois da correção, nova varredura de pré-flight e revisão independente sem bloqueadores. AEI-004 permanece `em_analise`, sem aceite operacional.

**Limites:** trabalho documental; nenhum CSV financeiro processado, oráculo reexecutado, P&L calculado, teste de produto, MT5/provider/automação/ordem/paper trading iniciado. O ledger reproduzível do pré-flight está em `.superpowers/sdd/2026-12-13-plano-g1-g3/progress.md` (artefato local Git-ignored); o plano rastreável permanece em `docs/superpowers/plans/2026-12-13-plano-g1-g3.md`.

#### Adendo de 2026-12-14 — implementação G1–G3 concluída (só sintética)

**Decisão:** implementação offline do laboratório conforme spec rev3 e plano executável (`docs/superpowers/plans/2026-12-13-plano-g1-g3.md`), executada task a task (T1–T10) com implementer fresh, TDD e reviewer fresh por task; T11 = verificação integral + revisão whole-branch. AEI-004 permanece **`em_analise`**, sem aceite operacional. **Não foram executados G1–G3 sobre dados financeiros reais.**

**Entregue (working tree não commitada, branch `feat/orb-reversal-backtest-lab`, BASE `c4f1161`):** pacote isolado `services/orb_research/` (contratos/config/registry, relógio NY/`zoneinfo`, auditoria CSV com header `<>`, eventos E0/E0-strict/E15, replay E0 em três vias + manifesto candidato/final fail-closed, execução F0/F1/C0 + espelhado, adapter para o `classify_trades` real sem mutar contratos globais, bootstrap HT `ny_week_blocks_ht_v1` com seeds PCG64DXSM de 6 campos, calibração dual B≥13 `[0,93;0,97]`, 18 contrastes + Holm + `candidate_gate`, reporting com proveniência temporal A+B e CLI única `tools/orb_research.py`), `config/orb_research_v1.toml`, `tzdata>=2024.1` em `requirements.txt`.

**Evidência (reproduzível):** `py -3.14 -m pytest tests/orb_research -q` → **386 passed** (só fixtures sintéticas/`tmp_path`, oráculo falso, repo git temporário); `py -3.14 -m pytest tests/test_backtest_contract.py -q` → **12 passed**; `git diff <BASE> -- services/research/contracts.py services/backtest_contract.py` vazio; nenhum import de `services/backtest/`/`smart_money_automation`; revisão whole-branch fresh vs BASE: **APPROVED** (0 Critical/Important). `py -3.14 -m pytest tests/research -q` → 44 failed/3 errors **pré-existentes e não relacionados**: `unfingerprinted_dependency: services/dst_shadow_dashboard.py`, arquivo e suite inalterados vs BASE (diff vazio) e sem referência a `orb_research`.

**Limites — `não testado`:** qualquer CSV financeiro real, replay do oráculo real, calibração completa (5000×2000), P&L, cobertura empírica B=13 e proveniência temporal real. Falha de calibração ⇒ `uncalibrated_bootstrap` descritivo sem promovidos, sem afrouxar B=13 nem `[0,93;0,97]`. `net=null` sem custos documentados.

**Próximo passo do operador (manual, fora dos testes):** (1) `tools/orb_research.py audit-csv`/`replay-e0`/`run-g1` sobre exports reais e commitar **manualmente** o manifesto final em `docs/forensics/evidence/orb-reversal-g1/`; (2) `calibrate` completo (protocolo congelado) — se `uncalibrated_bootstrap`, G3 segue só descritivo; (3) só então `run-g2` (recusa sem manifesto final válido) e `run-g3`. Nenhum commit/push/merge foi feito nesta fase.

#### Adendo de 2026-12-14 — correções da revisão independente da CLI/G1–G3

**Revisão e decisão:** a revisão whole-branch posterior classificou o núcleo offline como aprovado com ressalvas, mas marcou a camada CLI/orquestração como **`NEEDS REVISION`** por três achados Important. As correções R1–R4 foram executadas conforme `docs/superpowers/plans/2026-12-14-revisao-independente-orb-cli.md`, sem alterar os gates nem autorizar execução financeira. AEI-004 permanece **`em_analise`**; a conclusão limita-se ao laboratório offline e às fixtures sintéticas.

**Correções e valor incremental:**

1. **Replay E0:** `replay-e0` traduz os seis símbolos por `ASSET_STEMS` para os identificadores de export e preserva o basename; `US100`/símbolo desconhecido são recusados. A equivalência relativo/absoluto fica restrita a `files[i].source_path`; demais campos e basenames divergentes continuam bloqueando. Isso remove falso `oracle_unreconciled` sem reabrir exclusões recursivas.
2. **Manifesto G1:** decisões E3–E6/E8 são registradas em `G0_DECISIONS`; replay e proveniência temporal derivam de artefatos com hash e de `TemporalEvidence`/`classify_temporal_status`, não de overrides textuais. G2 revalida os seis CSVs, código, decisões, hashes e evidências; `declared_only` sem bundle continua permitido, sem promoção indevida.
3. **Calibração/G3:** uma alegação `calibrated` exige protocolo 5000×2000, quatro cenários, blocos `(5,13,26,52)`, namespace e recomputação da cobertura dual. Smoke `uncalibrated_bootstrap` permanece descritivo. G3 revalida o manifesto e exige os seis ativos/18 contrastes antes do relatório.
4. **Métricas e sensibilidades:** o relatório separa DD MTM cronológico do DD de trades fechados, publica `e_r_gross`/`fill_rate`, sensibilidades HT/PPS de 1/8 semanas, `tp_first`, grades hipotéticas, custo de equilíbrio e trim pelos maiores `|gross_r|`. Esses blocos são descritivos e não alimentam Holm, gates ou custos documentados.

**Achado da revisão final e fechamento:** o revisor fresh reproduziu um Important adicional no PPS: médias de blocos constantes podiam gerar réplicas constantes com IC calibrado de largura zero, embora as somas HT variassem. Houve também um Minor: o PPS reutilizava `statistic_id` com sufixo `_ht`. Com TDD, o caso de 13 blocos desiguais e diferenças constantes falhou antes da correção; agora réplicas PPS constantes produzem `degenerate_variance=True`, `ci95=None` e `status="not_evaluable"`, enquanto o HT não degenerado permanece avaliável. Os identificadores/seeds são separados por `_ht` e `_pps`, como exige a spec. A reavaliação independente confirmou ambos resolvidos e retornou **SPEC COMPLIANCE PASS / CODE QUALITY APPROVED**.

**Evidência reproduzível:** `py -3.14 -m pytest tests/orb_research -q` → **445 passed in 209.86s**, exit 0; `py -3.14 -m pytest tests/test_backtest_contract.py -q` → **12 passed in 4.13s**, exit 0. O log final está em `.superpowers/sdd/2026-12-14-revisao-independente-orb-cli/final-full-suite.log` (artefato local Git-ignored); briefs, relatórios e decisões da rodada estão no mesmo diretório local. Revisões R1–R3 não tiveram achados; a revisão final R1–R4 teve o Important/Minor acima, ambos corrigidos e reavaliados.

**Custos, riscos e alternativas:** foram mantidas alterações pontuais na fronteira CLI/manifesto/relatório, sem pooling, sem `US100`, sem mutar contratos globais e sem reabrir o núcleo causal aprovado. A alternativa de confiar em metadados ou aceitar IC degenerado foi rejeitada por afrouxar o fail-closed. Minors documentados como não bloqueantes no plano permanecem adiados; a checagem PPS foi exceção necessária por ter se tornado Important com reprodução.

**Limites — `não testado`:** CSVs financeiros reais, replay do oráculo real, proveniência temporal real, calibração empírica completa 5000×2000, cobertura real com B=13, custos documentados reais, P&L real, MT5/providers/ordens/automação e aceite operacional. Nenhum commit, push ou merge foi realizado. Falha de calibração continua implicando `uncalibrated_bootstrap`, G3 descritivo e nenhum promovido; B=13 e cobertura dual `[0,93;0,97]` permanecem inegociáveis.

**Critério de reabertura:** executar a sequência real somente por decisão manual do operador, com manifesto final validado/commitado, evidência temporal e calibração completa; qualquer divergência de replay, hash, relógio, protocolo, cobertura ou degeneração reabre a análise e bloqueia inferência/promoção.

#### Adendo de 2026-12-15 — coorte primária nos blocos descritivos e degeneração PPS

**Nova revisão independente:** após o fechamento R1–R5, outro revisor confirmou todos aqueles achados corrigidos, mas reproduziu um **Important** novo e um **Minor**. O Important não contaminava Holm ou promoções, mas misturava sessões fora de `primary_common` nas métricas e sensibilidades descritivas; portanto bloqueava a interpretação desses blocos sobre exports reais de sete dias.

**Causa e correção da coorte:** `run_contrasts` já filtrava `OrbSession.primary_common`, porém `run-g3` enviava todos os records de `trades.json` a métricas, `record_sensitivities` e `trim_1pct`, e `curves.json` agregava o mesmo fluxo. Com TDD, uma fixture de seis ativos na terça, sábado completo em BTCUSD e domingo parcial em XAUUSD reproduziu o defeito. Agora:

- métricas, sensibilidades de records e trim usam somente `primary_common` em 2024–2026;
- `attempt_inventory` preserva o universo integral, enquanto `reporting_cohort` publica totais, incluídos/excluídos e exclusões por ativo/motivo (`weekend`, `incomplete_or_censored`, `outside_2024_2026`, `missing_session`);
- `curves.json` separa explicitamente `primary_common` e `outside_primary_common`, sem apagar fins de semana ou sessões incompletas e sem misturá-los silenciosamente.

**Causa e correção PPS:** a flag pré-réplica usava somas de bloco HT também para PPS. Uma fixture com somas constantes `[2]*12+[1,1]` e médias PPS variáveis bloqueava o esquema errado. A degeneração agora é avaliada em somas para HT e médias para PPS. O caso inverso permanece fail-closed: réplicas PPS constantes geram `degenerate_variance=True`, `ci95=None` e `status="not_evaluable"`. Nenhum gate ou critério de calibração foi afrouxado.

**Evidência:** os três arquivos afetados tiveram **130 passed**; o revisor fresh executou quatro regressões e um probe G2→G3 com 55 records = 42 primários/13 excluídos, retornando **SPEC PASS / CODE QUALITY APPROVED**, sem Critical/Important/Minor. Verificação final: `py -3.14 -m pytest tests/orb_research -q` → **448 passed in 134.32s**, exit 0; `py -3.14 -m pytest tests/test_backtest_contract.py -q` → **12 passed in 2.74s**, exit 0. Relatório e log locais: `.superpowers/sdd/2026-12-14-revisao-independente-orb-cli/task-R6-report.md` e `task-R6-full-suite.log`.

**Decisão e limites:** correções R6 concluídas apenas no laboratório offline/sintético. AEI-004 permanece **`em_analise`**, sem aceite operacional, commit, push ou merge. Continua **não testado**: CSVs/oráculo real, proveniência temporal real, calibração 5000×2000, cobertura empírica B=13, custos/P&L reais, MT5/providers/ordens/automação. Falha de calibração continua implicando G3 descritivo e nenhum promovido.

#### Adendo de 2026-12-15 — reprodução remota, manifesto v2 EOL-independent e blocos vazios

**Verificação do commit publicado:** `git ls-remote` confirmou `origin/feat/orb-reversal-backtest-lab` em `2c268b127d9b28b4a2c669ff540f89b2d5fc0dd7`. Dois clones novos Windows, com venvs isoladas e `core.autocrlf=true/false`, passaram **448 testes ORB + 12 de contrato** cada e `git diff --check c4f1161 2c268b1` exit 0. Isso reproduz o commit `2c268b1`, não as correções R7 posteriores. A ancestralidade publicada contém **276 commits** ausentes de `origin/main`, e `c4f1161` só aparece nessa branch remota; não houve reescrita. A auditoria também confirmou caminhos absolutos `C:\Users\aland` em documentos publicados. Nenhum `.env`, SQLite, log ou `.superpowers` foi introduzido pelo commit ORB; CSVs no tree são históricos de outras áreas.

**Achado EOL e alternativa:** embora os testes passassem nos clones, os 19 arquivos de código/configuração ORB tinham bytes e SHA-256 físicos diferentes entre CRLF e LF. Como o manifesto recomputava bytes crus para todas as seções, um manifesto podia ser bloqueado apenas pela convenção de checkout. Canonicalizar todos os arquivos foi rejeitado porque esconderia mudanças reais de bytes em CSVs/artefatos. Manter hashes crus de código também foi rejeitado pela falsa divergência comprovada.

**Correção R7:** o manifesto passa a `schema_version=2`, com `hash_basis` explícito em cada entrada. Somente código, configuração e oráculo usam `text_lf`: texto UTF-8 com universal newlines canonicalizado antes do SHA-256. CSVs, replay, evidências e artefatos preservam `raw_bytes`. A validação exige a base correta em v2 e bloqueia base ausente, trocada ou inválida. Manifestos v1 sem marca permanecem exclusivamente em bytes crus e nunca são reinterpretados; v1 com `text_lf` é rejeitado. LF, CRLF e CR produzem o mesmo hash de texto, enquanto alteração semântica e EOL de CSV continuam detectadas. Manifestos finais novos para G1 devem ser gerados em v2.

**Blocos vazios:** entradas crus como `[[2.0], []]` eram aceitas; HT calculava e PPS podia produzir NaN conforme o sorteio. HT/PPS agora rejeitam qualquer bloco vazio antes dos draws, inclusive quando `draws_override` nunca o seleciona. Uma lista anual sem blocos permanece B=0/`insufficient_blocks`, sem NaN. O denominador HT já estava coberto pelas sequências exatas AA/AB/BA/BB, pesos anuais, seed golden e quantis conhecidos; não foi alterado.

**Cobertura adicional:** o teste metamórfico G2→G3 prova que acrescentar sábado BTC e domingo parcial XAU não altera métricas, sensibilidades, contrastes, promoções ou curvas primárias, embora inventário/exclusões aumentem. Foram acrescentadas fronteiras exatas de minutos PRE/preopen/OR15/post e anos 2023/2024/2026/2027. A pendência 444→445 foi esclarecida como um teste novo mais um teste existente reforçado, não dois testes novos.

**Evidência R7:** revisor fresh retornou **SPEC PASS / CODE QUALITY APPROVED**, sem Critical/Important/Minor, com 21 testes direcionados e probes v1/v2/EOL/blocos. Worktree: **465 ORB passed in 84.96s** e **12 contrato passed in 1.73s**, ambos exit 0; `git diff --check` exit 0. Réplicas locais dos clones, atualizadas com os seis arquivos código/testes R7 e serializadas em CRLF/LF, passaram **465 ORB + 12 contrato** em cada modo. Essas réplicas não são um novo commit remoto. Relatório/logs locais: `.superpowers/sdd/2026-12-14-revisao-independente-orb-cli/task-R7-report.md`, `task-R7-full-suite.log` e `clone-autocrlf-*-R7-*.log`.

**Decisão, custos e limites:** R7 foi concluída no laboratório offline/sintético e publicada na branch própria `feat/orb-reversal-backtest-lab`, em commit posterior a `2c268b1`, sem merge ou PR. O custo da decisão é que manifestos v1 continuam sensíveis a EOL e precisam ser regenerados em v2 para obter equivalência. AEI-004 permanece **`em_analise`**, sem aceite operacional. Continua **não testado**: CSVs/oráculo real, proveniência temporal real, calibração 5000×2000, cobertura empírica B=13, custos/P&L reais, MT5/providers/ordens/automação e Linux/WSL (`wsl.exe --status`: não instalado). Falha de calibração continua implicando G3 descritivo e nenhum promovido.

#### Adendo de 2026-12-15 — fechamento dos minors da revisão pós-R7

**Objeto, fontes e hipótese de valor:** duas revisões independentes foram confrontadas com o HEAD/remoto vigente `d848d9e3cf2636836e85a65981ee790c201d76de`, 277 commits sobre `origin/main`. A segunda era histórica e seus pontos principais já estavam cobertos por R7. Na primeira, embora citasse `2c268b1`, dois minors continuaram reproduzíveis: o teste de `outputs` não exercitava divergência de hash sob v2 e UTF-8 inválido em entrada `text_lf` escapava como exceção. O valor incremental é preservar a prova do gate de hash e transformar entrada inválida em bloqueio estruturado, sem traceback.

**Causa, comparação e alternativas:** a fixture de `outputs` omitia `hash_basis`, logo passava por `missing_hash_basis` antes de comparar o SHA-256. O validador chamava a leitura UTF-8 sem tratar `UnicodeDecodeError`. A fixture agora declara `raw_bytes` e exige `outputs.daily_event_rows.csv_hash_mismatch:`. O validador captura somente `UnicodeDecodeError`, retorna `{label}_invalid_utf8:{path}` e segue fail-closed. Aceitar bytes com fallback/replacement ou ampliar a captura para outros erros de I/O foi rejeitado por poder esconder corrupção ou falhas distintas. Foram adicionadas asserções para schema 3 e v1 com `text_lf`, sem alterar suas decisões já existentes.

**Evidência e método:** somente fixtures sintéticas, oráculo falso e repositórios Git temporários. O RED de UTF-8 falhou por exceção antes da correção; depois, 4 testes replay e 1 CLI passaram. O teste end-to-end de `run-g2` confirmou exit 2, stderr `config_invalid_utf8` e nenhum artefato. Revisor fresh retornou **SPEC PASS / QUALITY APPROVED**, sem Critical/Important/Minor, com 10 testes em duas seleções direcionadas. Verificação final: `py -3.14 -m pytest tests/orb_research -q` → **469 passed in 100.15s**, exit 0; `py -3.14 -m pytest tests/test_backtest_contract.py -q` → **12 passed in 0.63s**, exit 0; `git diff --check` exit 0. Registros locais: `.superpowers/sdd/2026-12-14-revisao-independente-orb-cli/task-R8-review-brief.md` e `task-R8-report.md`.

**Decisão, custos e limites:** R8 foi validada somente no escopo offline/sintético, na working tree sobre `d848d9e`, antes da integração local autorizada; nenhum push ou PR faz parte da evidência. O escopo não alterou construção de manifestos, outras falhas de I/O, bases de hash ou gates; portanto não amplia a validação para esses caminhos. AEI-004 permanece **`em_analise`**, sem aceite operacional. Continua **não testado**: CSVs/oráculo real, proveniência temporal real, calibração 5000×2000, cobertura empírica B=13, custos/P&L reais, MT5/providers/ordens/automação e Linux/WSL. Nenhum teste sintético comprova edge ou rentabilidade.

**Critério de reabertura:** reabrir se UTF-8 inválido voltar a escapar ou for aceito, se `outputs` deixar de distinguir hash incorreto de base ausente, se schema desconhecido/v1 `text_lf` for admitido, ou se houver mudança em `raw_bytes`/`text_lf`, gates, calibração ou comportamento de publicação.

#### Adendo de 2026-12-16 — G1/G2 executados nos seis exports reais

**Objeto, versão e estado:** execução real das fases G1 e G2 do laboratório ORB-fade, na branch `feat/orb-reversal-backtest-lab`, com hardening R9 e correções encontradas durante a primeira execução (`d6cc074`, `bcd4c49`, `1f14e0e`, `f5afa01`, `18fdd79`). O manifesto final v2 está rastreado em `docs/forensics/evidence/orb-reversal-g1/final_manifest.json` (commit `bad4f3d`). AEI-004 permanece **`em_analise`**: esta é evidência de engenharia/reprodução e inventário descritivo `gross`, não aceite da estratégia.

**Hipótese de valor incremental e comparação:** o valor era demonstrar que os gates sintéticos também funcionam sobre os exports reais e que o replay, os hashes, a auditoria, as âncoras, a proveniência e a exclusão de dados inválidos permanecem reconciliáveis de ponta a ponta. A alternativa de apenas ampliar fixtures foi rejeitada porque não exercitaria os 11,3 milhões de linhas, os rótulos reais do oráculo nem as sessões fora da janela. Não houve pooling, `US100`, reparo de preços, preenchimento de gaps ou alteração dos gates para obter passagem.

**Universo, período, relógio e fontes:** seis arquivos locais em `C:\Users\aland\Metatrader Dash\MT5-Dash\1M Data\`, cobrindo aproximadamente 2021-12-12 a 2026-12-12: BTCUSD (2.561.020 linhas), GBPUSD (1.862.190), USA30IDXUSD (1.710.682), USA500IDXUSD (1.691.396), USATECHIDXUSD (1.710.501) e XAUUSD (1.773.915). Todos têm header válido, epochs monotônicos, zero duplicatas e zero segundos desalinhados. O relógio de entrada permanece **declarado** como UTC+0/abertura M1; a conversão para America/New_York usa `zoneinfo`. Sem evidência temporal independente, todos os artefatos publicam `temporal_provenance=declared_only` e a nota correspondente. O oráculo e os artefatos preservados são os mesmos do estudo AEI-004; os hashes exatos dos CSVs, código, configuração, oráculo e preservados estão no manifesto.

**Correções exigidas pelos dados reais:** quatro casos não cobertos pela execução inicial foram reproduzidos e corrigidos com TDD: (1) o replay E0 passou a preservar HIGH/LOW brutos, inclusive `low > high`, porque o oráculo não valida essa coerência; (2) a via nova passou a emitir somente sessões com barra em [08:12,16:00) NY, o universo efetivamente observado pelo oráculo — domingos à noite e dias sem barra nessa janela não criam linha; (3) stems do oráculo (`NAS100/US30/US500-equivalent-export`) passaram a ser mapeados aos seis IDs internos, sem duplicar ativos no inventário de âncoras; (4) o ledger G2 passou a consumir o gerador antes de reconciliar o sink de OHLC inválido. Nenhuma dessas correções altera preços nem transforma linhas inválidas em trades.

**Comandos e evidência reproduzível:** com `$base='C:\Users\aland\Metatrader Dash\MT5-Dash'`, `$data=Join-Path $base '1M Data'` e os seis argumentos `--csv <SIMBOLO>=$data\<SIMBOLO>_M1_2021-12-12_2026-12-12_MT5.csv`:

```powershell
py -3.14 tools/orb_research.py replay-e0 --oracle "$base\tools\aei004_event_study.py" --preserved-dir "$base\docs\forensics\evidence\aei004-event-study-2026-12-12" --data-dir $data --csv <seis_exports> --out-dir artifacts/orb_research/replay-e0-reexec-run5 --output artifacts/orb_research/replay-e0-reexec.json
py -3.14 tools/orb_research.py run-g1 --run-id g1-2026-12-16-ledger-fix --artifacts-root artifacts/orb_research/g1 --config config/orb_research_v1.toml --csv <seis_exports> --oracle "$base\tools\aei004_event_study.py" --preserved-dir "$base\docs\forensics\evidence\aei004-event-study-2026-12-12" --replay-report artifacts/orb_research/replay-e0-reexec.json
py -3.14 tools/orb_research.py run-g2 --manifest docs/forensics/evidence/orb-reversal-g1/final_manifest.json --repo-root . --run-id g2-2026-12-16-final --artifacts-root artifacts/orb_research/g2
py -3.14 -m pytest tests/orb_research tests/test_backtest_contract.py -q
```

O replay terminou com `status=matched` e **zero diferenças** nas três comparações (`preserved_vs_reexec`, `preserved_vs_new`, `new_vs_reexec`), sobre 8.287 linhas de evento. O inventário de âncoras contém exatamente os seis ativos: BTCUSD `not_applicable`; GBPUSD e os três índices `consistent` com cobertura publicada (GBPUSD 1/4 âncoras exatas; índices 6/6); XAUUSD `not_available`. Presença de âncora é diagnóstico observacional e **não** promove o relógio para verificado.

**Resultado G2 e controles:** `artifacts/orb_research/g2/g2-2026-12-16-final/` contém `trades.json`, `opportunities.json`, `curves.json` e `invalid_sessions.json`. Foram produzidos **62.839 records** em 9.617 sessões e **19.469 opportunities**, separados por ativo: BTCUSD 11.994, GBPUSD 10.218, USA30IDXUSD 10.139, USA500IDXUSD 10.167, USATECHIDXUSD 10.163 e XAUUSD 10.158 records. Há 43.370 records `filled`; os demais estados permanecem no inventário (`invalid`, `expired`, `cancelled`, `rejected_gap`, `no_signal`, `ambiguous_first_break`, `invalidated_opposite`). As 84 curvas (2 coortes × 6 ativos × 7 contratos) separam `primary_common` de `outside_primary_common` e usam `dd_closed_trades_r`, sem o nome legado `dd_mtm_r` na curva.

GBPUSD tem 495 linhas OHLC incoerentes, concentradas em 2024-10-09 (71) e 2024-10-10 (424). As duas sessões NY inteiras foram declaradas no manifesto, excluídas da execução e registradas no ledger; a verificação encontrou zero records nessas datas e `observed_invalid_rows=495`. Não houve reparo, preenchimento ou exclusão silenciosa. Como `documented_costs=[]`, o resultado é somente `gross`: `net=null`, `net_reason` explícito, e todos os records têm `net_r=null` e `cost_scenario_id=null`. Nenhum custo foi estimado ou inventado.

A verificação local `py -3.14 artifacts/orb_research/tmp/verify_g2.py` terminou em `CORE_ASSERTIONS_OK`; o script e os artefatos brutos são locais/Git-ignored, portanto a reprodução depende dos mesmos exports locais. A suíte rastreada final registrou **507 passed** (`tests/orb_research` + `tests/test_backtest_contract.py`), exit 0. O manifesto final estava commitado e limpo quando o gate G2 foi executado.

**Decisão, custos, riscos e limites:** G1 e G2 ficam concluídos **como execução de laboratório e inventário descritivo**. Isso não mede edge, expectativa, rentabilidade ou robustez; não houve G3, calibração empírica completa 5000×2000, intervalos inferenciais, custos documentados, P&L líquido, aceite operacional, MT5, providers, automação, paper trading ou ordens. Os números não devem ser usados para promover contratos. A complexidade adicional ficou restrita a replay/manifesto/auditoria/ledger e foi coberta por regressões; a alternativa de contornar as divergências reais foi rejeitada por quebrar a fail-closed.

**Critério de reabertura:** reabrir se houver divergência de replay/hash, nova linha OHLC fora das sessões declaradas, âncora `inconsistent`, mudança de código/configuração sem regenerar o manifesto, evidência temporal independente que contradiga o relógio, ou antes de qualquer G3/calibração, cenário de custos, inferência ou aceite operacional.

#### Adendo de 2026-12-16 — integração ADR-019 e regeneração na pasta oficial

**Revisão e decisão:** parecer independente aprovou a execução offline na worktree e condicionou o encerramento à integração, à reconciliação do STATUS e à portabilidade do manifesto. Os achados foram verificados no código: `_entry()` resolve caminhos absolutos e o gate exige existência/hash literais. A alternativa escolhida foi **regenerar o manifesto na árvore de destino**, sem mudar o schema nem introduzir resolução relativa nesta etapa. Se a raiz do checkout mudar novamente, o manifesto deverá ser regenerado outra vez.

**Integração e gates:** o merge local `be45d09` incorporou `feat/orb-reversal-backtest-lab` (`d9173b2`) em `integration/consolidate-features`. Não houve conflitos; o cabeçalho e o corpo consolidado de `docs/STATUS.md` foram preservados e o diff adicionou somente a linha do laboratório ORB. Gate na integração: `py -3.14 -m pytest tests/orb_research tests/test_backtest_contract.py -q` → **507 passed**, exit 0; `git diff --check` → exit 0. Não se atribui uma nova execução da suíte global fora desse escopo. Não houve pull, push, remoção de branch ou remoção da worktree.

**Regeneração oficial:** `replay-e0` foi reexecutado na pasta oficial com saída `artifacts/orb_research/replay-e0-official-2026-12-16.json`, novamente `matched` e com zero diferenças nas três vias. `run-g1 --run-id g1-2026-12-16-official` gerou o manifesto com todos os caminhos em `C:\Users\aland\Metatrader Dash\MT5-Dash`, sem referências à worktree; a evidência rastreada foi atualizada no commit `6dd807a`. `run-g2 --run-id g2-2026-12-16-official` terminou exit 0. A verificação local `artifacts/orb_research/tmp/verify_g2_official.py` terminou em `OFFICIAL_G2_ASSERTIONS_OK`: 62.839 records, 19.469 opportunities, 43.370 filled, seis ativos, 84 curvas, `net=null`, 495 linhas inválidas no ledger e zero records nas duas sessões GBPUSD excluídas.

**Pendência menor e limites:** a CLI confirma fail-closed que toda linha OHLC inválida pertence a uma sessão declarada, mas ainda não exige a igualdade aritmética entre o total observado e `bad_rows`; essa igualdade (495) foi verificada pelo script local, e os hashes/auditorias continuam impedindo alteração silenciosa dos CSVs. O hardening adicional fica adiado para não invalidar novamente os hashes sem necessidade funcional. Permanecem todos os limites anteriores: `declared_only`, sem G3/calibração, custos, inferência de edge ou aceite operacional; artefatos brutos locais/Git-ignored; nenhum MT5/provider/automação/ordem iniciado.

#### Adendo de 2026-12-16 — calibração completa e G3 oficial, somente descritivo

**Objeto, estado e decisão:** foi executada a fase G3 autorizada sobre `g2-2026-12-16-official`, depois da calibração sintética completa exigida pelo protocolo. A calibração **reprovou sete critérios obrigatórios**; portanto o veredito é `uncalibrated_bootstrap`, G3 é exclusivamente descritivo e `promoted=[]`. AEI-004 permanece **`em_analise`**. Não se alterou o bootstrap, os cenários, as seeds, os limites de aceitação ou os contrastes para obter passagem, e não se inferiu edge, rentabilidade ou aceite operacional.

**Protocolo e reprodução da calibração:** `config/orb_research_v1.toml` manteve `ext=5000`, `int=2000`, namespace 4004, blocos `(5,13,26,52)` e cenários `iid`, `ar1_0.5`, `heteroskedastic`, `student_t3`. Para reduzir o tempo de parede, cada cenário independente foi executado em um processo com o protocolo completo, sem reduzir repetições:

```powershell
py -3.14 tools/orb_research.py calibrate --config config/orb_research_v1.toml --scenarios <cenario> --output artifacts/orb_research/calibration-2026-12-16-official-<cenario>.json
$env:PYTHONPATH='.'; py -3.14 artifacts/orb_research/tmp/merge_calibration_official.py
```

O merge local conferiu cenários/blocos exatos, 5000×2000 em todas as entradas, denominadores completos nos casos B≥13, 60.000 chaves externas (4 cenários × 3 finalidades × 5000), hashes dos quatro insumos e recomputou `evaluate_calibration`; terminou em `OFFICIAL_CALIBRATION_MERGE_OK`. O relatório reconciliado é `artifacts/orb_research/calibration-2026-12-16-official.json`. B=5 permaneceu `small_block_count`, com métricas nulas e zero denominadores válidos, fora da aceitação. A coleta de códigos de saída do wrapper PowerShell falhou por valores nulos, mas os quatro JSONs foram lidos integralmente, os logs de erro estavam vazios e o merge estrutural/recomputado terminou exit 0; não se presumiu sucesso a partir do wrapper.

**Métricas empíricas (5000 experimentos por ponto):**

| Cenário | B | Tipo I combinado | Cobertura combinada | Cobertura anual |
|---|---:|---:|---:|---:|
| iid | 13 | 0,0652 | 0,9336 | **0,9142** |
| iid | 26 | 0,0576 | 0,9396 | **0,9260** |
| iid | 52 | 0,0552 | 0,9418 | 0,9412 |
| AR(1) 0,5 | 13 | 0,0658 | 0,9338 | **0,9158** |
| AR(1) 0,5 | 26 | 0,0552 | 0,9448 | 0,9372 |
| AR(1) 0,5 | 52 | 0,0530 | 0,9468 | 0,9380 |
| heteroskedastic | 13 | 0,0630 | 0,9318 | **0,9024** |
| heteroskedastic | 26 | 0,0614 | 0,9368 | **0,9292** |
| heteroskedastic | 52 | 0,0516 | 0,9448 | 0,9364 |
| Student-t3 | 13 | 0,0692 | **0,9248** | **0,9126** |
| Student-t3 | 26 | 0,0536 | 0,9442 | 0,9310 |
| Student-t3 | 52 | 0,0544 | 0,9434 | 0,9410 |

Negrito marca as sete violações de `[0,93;0,97]`; todos os erros tipo I ficaram dentro de `[0,03;0,07]`. Essa calibração avalia somente o procedimento nos DGPs sintéticos congelados, não prova calibração ou descalibração dos seis ativos reais. A falha não autoriza afrouxar B=13, trocar o IC anual pelo combinado nem escolher cenários favoráveis.

**Correção de integridade encontrada no preflight:** a primeira leitura real de G3 falhou em `invalid_csv_row` na linha 1.055.164 de GBPUSD (2024-10-10 00:11 UTC, sessão NY 2024-10-09 já declarada). A causa foi o helper `_sessions_by_asset`, que relia os CSVs sem `skip_invalid_ohlc` e sem o ledger do manifesto. A correção aplica a mesma exclusão integral das sessões declaradas e continua fail-closed para qualquer linha fora delas. O teste de regressão falhou antes da correção e passou depois, verificando também que a sessão excluída não retorna como zero nos denominadores. Suíte posterior: **507 passed in 535,74 s**, exit 0. Commit de código/teste/manifesto: `315ebf8`. A mudança ficou restrita à reconstrução G3; os records G2 existentes não foram alterados.

**Execução e resultado G3:**

```powershell
py -3.14 tools/orb_research.py run-g3 --run-id g2-2026-12-16-official --artifacts-root artifacts/orb_research/g2 --calibration artifacts/orb_research/calibration-2026-12-16-official.json --manifest docs/forensics/evidence/orb-reversal-g1/final_manifest.json --repo-root .
$env:PYTHONPATH='.'; py -3.14 artifacts/orb_research/tmp/verify_g3_official.py
```

O relatório `artifacts/orb_research/g2/g2-2026-12-16-official/report.json` contém 18 contrastes, 72 sensibilidades de contraste e 309 grupos de métricas. O verificador terminou em `OFFICIAL_G3_ASSERTIONS_OK`: três contrastes por ativo, todos `uncalibrated_bootstrap`, `p_calc=null`, `ci95=null` e `gate_p=1`; `promoted=[]`; replay `matched`; seis auditorias; `declared_only` com a nota literal; e `documented_costs=[]`. A coorte descritiva `primary_common` contém 28.269 records e exclui 34.570 do inventário total de 62.839, sem apagar o inventário de tentativas.

Os efeitos brutos pareados por sessão (PRE/F0, OR15/F0 e OR15/espelho, respectivamente) são apenas descritivos: USATECHIDXUSD −0,087406/+0,152073/−0,046392 (n=693); USA500IDXUSD −0,187425/−0,053538/+0,141694 (n=682); USA30IDXUSD −0,183054/+0,089386/−0,099101 (n=691); XAUUSD +0,127579/+0,003338/+0,083332 (n=733); GBPUSD −0,626345/−0,470375/+0,021856 (n=709); BTCUSD −0,693388/−0,397379/+0,210763 (n=749). Eles não receberam inferência e não demonstram vantagem ou prejuízo líquido. As grades hipotéticas de custo permanecem sensibilidades descritivas, nunca cenário documentado, `ci_net_2026` ou gate econômico.

**Custos, complexidade, limites e reabertura:** o custo computacional foi reduzido por paralelização entre cenários já independentes, sem alterar sequências, seeds ou métricas; a reconciliação adicionou verificação estrutural, não nova inferência. Artefatos brutos, scripts locais, calibração e relatório são Git-ignored e dependem dos exports locais; comandos e métricas essenciais ficam neste registro rastreado. Duas tentativas iniciais de revisão independente falharam por indisponibilidade do provedor (rede/429); a terceira foi concluída em 2026-12-17 e está registrada no adendo seguinte. Não houve MT5, providers de mercado, automação, paper trading ou ordens. G5 continua bloqueado; não houve custos documentados, líquido verificado, evidência temporal independente ou aceite operacional. Reabrir antes de qualquer mudança de bootstrap/calibração, nova família inferencial, cenário de custos, evidência temporal, reexecução com código/configuração diferentes ou proposta de candidato. Uma revisão futura exige evidência nova e não deve apagar estas razões de reprovação.

#### Adendo de 2026-12-17 — revisão independente G3 e correções de reprodução

**Parecer independente:** a terceira tentativa de revisão foi concluída sobre o range `b37964d..5645639`, sem Critical, com veredito **“Ready to merge: With fixes”**. O revisor confirmou a exclusão da coorte, a equivalência do particionamento por cenário em smoke sintético próprio, os hashes parciais, 60.000 seeds, denominadores e razões da calibração, as sete falhas recomputadas, os 18 contrastes descritivos, `promoted=[]`, `declared_only` e o fechamento `28.269+34.570=62.839`. Também conferiu o hash `text_lf` da CLI no manifesto e reconciliou GBPUSD: 495 linhas inválidas, igualdade das datas G2/G3, 1.563 sessões G2 e 709 primárias. Não houve alteração da decisão: G3 continua somente descritivo, sem edge, líquido verificado, promoção ou G5.

**Important 1 — STATUS e HEAD, corrigido:** o cabeçalho ainda apresentava `d7371b2` como atual e podia misturar gates históricos com a HEAD ORB. `docs/STATUS.md` agora identifica `f0bd599` e seus gates globais como **históricos**, registra explicitamente código/artefatos ORB G3 revisados em `564563994707ba9a395930447cc15d52480eccbc`, atualiza a reconciliação para 2026-12-17 e não atribui os gates globais antigos às HEADs ORB posteriores. A suíte específica de 507 testes permanece separada dessa evidência global.

**Important 2 — comandos reproduzíveis, corrigido:** o revisor reproduziu `ModuleNotFoundError: No module named 'services'` ao executar os scripts pela forma antes documentada. Os comandos do adendo G3 agora declaram `$env:PYTHONPATH='.';`. Em shell sem essa variável preexistente, o comando exato do merge terminou exit 0 com `OFFICIAL_CALIBRATION_MERGE_OK` e `CALIBRATION_UNCHANGED=True` (SHA-256 antes=depois); o comando exato do verificador terminou exit 0 com `OFFICIAL_G3_ASSERTIONS_OK`. Não houve mudança de código, calibração, relatório ou resultado estatístico.

**Minor, diferidos sem impacto evidenciado:** (1) o merge local pode endurecer o conjunto exato de finalidades, regeneração das chaves e recomputação de hits/razões; o revisor fez essas verificações adicionais independentemente e elas passaram; (2) o verificador local pode asseverar todos os totais impressos e comparar os sete motivos como conjunto, pois a serialização ordena suas chaves. Esses pontos limitam o quanto o marcador local cobre por si só, não indicam divergência nos artefatos atuais. A sugestão de tornar permanente o smoke de equivalência por cenário também fica como hardening opcional, sem relaxar nenhum gate.

**Limites da revisão:** o revisor não repetiu a suíte pytest, a calibração completa ou `run-g3`; seus resultados independentes foram `INDEPENDENT_JSON_CONSISTENCY_OK`, `CALIBRATION_SCENARIO_PARTITION_EQUIVALENCE_OK` e `GBPUSD_G2_G3_COHORT_AND_INVALID_LEDGER_OK`. A reconstrução conjunta dos seis CSVs excedeu 300 segundos e só a via GBPUSD foi concluída. Um follow-up para reconfirmar os dois Important não iniciou por limite da fila do provedor; portanto este registro afirma **correções locais verificadas**, não uma segunda aprovação do revisor. O parecer original “with fixes” e seus minors permanecem preservados.

#### Adendo de 2026-12-18 — preparação de G4, microbordas e manifesto candidato

**Objeto, estado e decisão:** foi produzido o pacote preparatório `orb-g4-preparation-v1`, sobre a base documental `6f693bd9e3ff618964e791370c975f689f00ae42`. A decisão é **`pending_review`**, com `implementation_gate=blocked_pending_g4_review`: a etapa não aprova as microbordas nem libera motor limite, S1/S2/I1/J1/T1, runs reais ou inferência. A especificação e o plano foram autorizados pelo operador em 2026-12-17; fixtures, manifesto e este registro foram executados em 2026-12-18. AEI-004 permanece `em_analise`.

**Hipótese de valor incremental e alternativas:** o valor é eliminar escolhas silenciosas de causalidade, igualdade, warmup e ambiguidade antes do código, não obter retorno. G1–G3 e F0/F1/C0 continuam a alternativa mais simples e seus resultados não foram alterados. A alternativa somente documental foi rejeitada porque deixaria schema, cobertura e exemplos sem verificação; implementar o motor junto foi rejeitada por antecipar a trava metodológica. O desenho passou por builder check independente, que levou ao fechamento explícito de três interações: precedência na barra de fill, ausência de fallback para pivot com gap e precedência dos motivos de ATR.

**Fontes e universo:** [spec G4](superpowers/specs/2026-12-17-orb-g4-preparation-design.md), [plano de preparação](superpowers/plans/2026-12-17-orb-g4-preparation.md), spec rev3 §§6–7 e [manifesto secundário candidato](forensics/evidence/orb-reversal-g4/preparation_manifest.json). **Universo de dados reais: nenhum.** Foram usadas somente 54 fixtures JSON sintéticas, autocontidas, distribuídas pelas regras G4-P1/O1/A1/A2/D1/F1/C1/V1/X1. Não houve período/cutoff de mercado, P&L, inclusão/exclusão de sessões, custos ou métricas de estratégia. Os seis ativos permanecem apenas identificadores do protocolo, sem pooling ou `US100`; O1 de absorção permanece `blocked_missing_data`.

**Microbordas propostas para revisão:** centros de pivot em `[s-30,s-3]`, quintetos contíguos e faixa total `s-32..s-1` sem fallback após gap; OB em `max(s,d-10)..d-1`, sweep inclusivo, displacement exclusivo e último oposto; ATR14 Wilder M1 iniciado em 09:30, seed pela média de 14 TRs em 09:31–09:44 e uso somente de `ATR[m-1]`; ATR/range degenerados fail-closed; corpo `>=1,5 ATR`, quartis e gap mínimo FVG inclusivos, mas gap FVG estrito e doji rejeitado; CE aritmético sem arredondamento e toque limite inclusivo sem melhoria; cinco M1 de S1/S2 de `c+1` a `c+5`, com cutoff estrito antes de 10:30; e TP-only na barra de fill sem crédito, mantendo posição para barras posteriores. A precedência primária de fill é `SL → violação estrita do extremo adverso bruto → TP não creditado/continuação`. As sensibilidades `fill_bar_tp_first` e `fill_bar_target_first` são separadas e não substituem a primária.

**Manifesto e congelamento:** o candidato registra `limit_fill_v1` apenas como versão futura, sequência `limit_engine,S1,S2,I1,J1,T1`, `variant_code_implemented=false`, `real_data_used=false`, `runtime_authorized=false`, `declared_only`, `calendar_unverified=true`, `documented_costs=[]`, `net=null`, `uncalibrated_bootstrap`, `inference_gate=blocked` e `promoted=[]`. Hashes `text_lf` registrados: spec `276964d6fd10a1acb102210e5226043474ba1d67f5d3f68739602506d77e2bfa`; fixtures `e2f5dc980221ac1e29a2acf2aceee110cfd5f26686f643101595fe1483b68a17`; manifesto G1 `83cd0fb4bd827ad5f13fdf36bb29cda05974101970f0a43d2acd34547e750357`. O manifesto não contém hash de si próprio nem campos voláteis de máquina. As exceções de `.gitignore` ficam limitadas à fixture e à evidência G4; nenhum export/artefato bruto foi incluído.

**Verificação executada:** a baseline antes das alterações foi `507 passed in 243,91 s`. Os dois testes iniciais falharam por fixture ausente; depois passaram. Uma falha de empacotamento foi detectada porque `*.json` ignorava a fixture: `61a2ae4` conteve somente o teste, e `7627ba8` adicionou fixture, exceção específica e regressão anti-ignore, sem amend. Na Task 2, três testes falharam por manifesto ausente/ignorado antes da criação; depois, os seis testes de preparação passaram. O gate pré-documental foi:

```powershell
py -3.14 -m pytest tests/orb_research tests/test_backtest_contract.py -q
# 513 passed in 239,73 s; exit 0
git diff --check
# exit 0
```

Os testes verificam IDs/cobertura, finitude/ausência de referências reais, goldens Wilder/quartis/FVG/CE, intervalos, precedências/flags, flags de autorização e hashes. Eles **não executam motor ou variantes**. Desempenho das regras: **não testado**. Commits locais da preparação até este ponto: `61a2ae4`, `7627ba8` e `9def049`; spec/plano/registro documental permanecem para integração após revisão. Não houve push.

**Revisão independente e correções finais:** o revisor concluiu **“Ready to merge: With fixes”**, sem Critical, e verificou independentemente as 54 fixtures com `Decimal` (`PASS`, zero erros), os três hashes, o manifesto e a ausência de alterações G1–G3/runtime. Quatro Important foram corrigidos: (1) o teste semântico agora deriva P1/O1/FVG/C1/V1/X1 das entradas e comprova sete mutações antes indetectadas; (2) o gate exige `limit_engine_implemented=false` e o mapa exato de status de todas as variantes, incluindo rejeição de chaves extras; (3) `O1-LAST-OPPOSITE` agora é um aceite positivo em `d-1`, com hash da fixture atualizado; (4) os guards usam `check-ignore --no-index` e `ls-files --error-unmatch`, incluindo um caso negativo para JSON não rastreado. As seis execuções RED dessas lacunas foram observadas antes das correções; depois, os dez testes de preparação passaram sem warnings do pytest.

**Verificação final pós-revisão:** `py -3.14 -m pytest tests/orb_research/test_orb_g4_preparation.py -q` → **10 passed in 1,87 s**, exit 0; `py -3.14 -m pytest tests/orb_research tests/test_backtest_contract.py -q` → **517 passed in 131,49 s**, exit 0; `git diff --check` → exit 0. O log final foi preservado localmente em `.superpowers/sdd/2026-12-17-orb-g4-preparation/task-3-final-suite.log`, Git-ignored. O hash `text_lf` final da fixture é `e2f5dc980221ac1e29a2acf2aceee110cfd5f26686f643101595fe1483b68a17`; spec e manifesto G1 permanecem com os hashes acima. Não houve segunda revisão após as correções: o registro afirma correções locais verificadas, não reaprovação independente nem aprovação humana das microbordas.

**Minor preservados:** ficam diferidos o vínculo adicional dos hashes aos três caminhos canônicos e a atualização da instrução isolada de `created_at` no plano (a data real 2026-12-18 já consta no manifesto e neste adendo). A preservação do log específico do gate final foi atendida localmente. Esses pontos não alteram os artefatos atuais nem liberam implementação.

**Custos, complexidade, revisão e limites:** o acréscimo é um catálogo, um manifesto e um módulo de testes; não há API de produção nem dependência nova. Testes verdes e a revisão “with fixes” não substituem aprovação humana. G3 continua somente descritivo; `declared_only` não vira verificação temporal e grade hipotética não satisfaz economia. Não houve MT5, providers de mercado, automação, paper trading ou ordens. G5 segue bloqueado.

**Critério de reabertura:** reabrir se fixture/spec/manifesto divergirem, se algum hash mudar, se revisão encontrar ambiguidade material, antes de qualquer motor/variante, mudança de igualdade/warmup/janela/cenário, nova inferência/custos/tempo, ou intenção de alterar G1–G3. A transição para aprovado exige revisão independente e aprovação humana explícita; mudança semântica exige novo `protocol_id` e novas fixtures/hashes.

#### Adendo de 2026-12-26 — re-revisão independente pós-correções e estado do gate G4

**Parecer independente:** uma segunda revisão, em contexto novo, cobriu o range `9def049..b2ea468` e o pacote completo `6f693bd..b2ea468` (oito arquivos: `.gitignore`, AEI, STATUS, manifesto G4, spec, plano, fixture e testes). Veredito **“Ready to merge: Yes”**, **sem Critical e sem Important**. O revisor confirmou que os quatro Important da primeira revisão foram resolvidos na substância: validadores semânticos derivados das entradas com sete mutações negativas; gate do manifesto exigindo `limit_engine_implemented=false` e o mapa exato de `variant_status`; aceite positivo `O1-LAST-OPPOSITE` em `d-1`; guards com `check-ignore --no-index` e `ls-files --error-unmatch` mais caso negativo. Recomputou independentemente as 54 fixtures com `Decimal` (`PASS`, zero erros), os três hashes `text_lf` (spec `276964d6…`, fixtures `e2f5dc98…`, manifesto G1 `83cd0fb4…`), a rastreabilidade e a ausência de motor/variantes. Reproduziu **10 passed** nos testes de preparação e **517 passed** na suíte ORB (`tests/orb_research tests/test_backtest_contract.py`, 209,47 s), além de `git diff --check` exit 0.

**Minors diferidos (não bloqueantes):** (1) o teste de hashes não vincula cada chave ao caminho canônico esperado; (2) a instrução isolada de `created_at=2026-12-17` no plano está desatualizada frente ao manifesto real (`2026-12-18`); (3) alguns campos esperados sem verificação semântica derivada (ex.: `gross_r="mark_to_session_close"`, `fill_minute=null` em `V1-GAP`, `selected_p=null` em `P1-GAP-NO-FALLBACK`, ramos de sensibilidade X1); (4) os testes usam `float` em igualdades de fronteira, embora os valores atuais passem em conferência `Decimal`; (5) o ledger local `.superpowers/sdd/.../progress.md` está desatualizado. Nenhum altera fixture, spec, manifesto, hashes ou o gate; podem ser tratados em endurecimento posterior se o operador quiser.

**Estado do gate:** o pacote permanece `pending_review` e `implementation_gate=blocked_pending_g4_review`, com `approved_by=null` e `approved_at=null`. Esta re-revisão é evidência de integridade, **não** aprovação das microbordas nem autorização de motor `limit_fill_v1`, S1/S2/I1/J1/T1, runs reais, inferência ou G5. A transição para aprovado exige aprovação humana explícita do operador; o desempenho das regras continua **não testado**. Nenhum MT5, provider, automação, paper trading, ordem ou push foi executado.

#### Adendo de 2026-12-26 — aprovação humana do protocolo G4, cinco minors aplicados e abertura do gate do motor limite

**Decisão humana:** o operador aprovou explicitamente o protocolo `orb-g4-preparation-v1` **como está** ("aprovado o protocolo G4 como está") e autorizou a aplicação dos cinco minors antes de seguir, o commit e o push da branch atual. O registro dedicado é [aprovação G4](forensics/2026-12-26-orb-g4-approval.md). O manifesto passou a `manifest_stage=secondary_approved`, `review_status=approved`, `implementation_gate=limit_engine_authorized`, `approved_by=operator`, `approved_at=2026-12-26` e `approval_reference=docs/forensics/2026-12-26-orb-g4-approval.md`. Os bytes da spec e das fixtures foram preservados: hashes `text_lf` confirmados em `276964d6fd10a1acb102210e5226043474ba1d67f5d3f68739602506d77e2bfa` (spec), `e2f5dc980221ac1e29a2acf2aceee110cfd5f26686f643101595fe1483b68a17` (fixtures) e `83cd0fb4bd827ad5f13fdf36bb29cda05974101970f0a43d2acd34547e750357` (manifesto G1). O `review_status=pending_review` interno da fixture permanece como estado histórico congelado.

**Cinco minors aplicados (TDD, com RED observado antes da correção):**
1. **Vínculo canônico dos hashes:** `_assert_manifest_hashes` exige exatamente as chaves `spec`, `fixtures` e `primary_manifest`, com `path` igual ao caminho relativo canônico de cada arquivo, `hash_basis=text_lf` e SHA-256 recomputado; mutação que troca o caminho/hash das fixtures pelo manifesto G1 é rejeitada.
2. **`created_at` no plano:** a instrução isolada do plano foi corrigida para `created_at=2026-12-18`, com nota de que a data real de execução difere da data nominal da spec/plano (2026-12-17).
3. **Asserts semânticos restantes:** validadores agora derivam e exigem `selected_p=null` em `P1-GAP-NO-FALLBACK`, `fill_minute=null` em `V1-GAP`, `gross_r=null` em `X1-TARGET-PREFILL-CANCELS` e `X1-FILL-ADVERSE-CANCELS`, `gross_r="mark_to_session_close"` em `X1-TARGET-ONLY-SESSION-CLOSE`, `fill_bar_target_not_credited=false` na continuação sem alvo, e os ramos de sensibilidade X1 (`fill_bar_tp_first`: `filled`, `exit_reason=tp`, `exit_on_fill_bar=true`; `fill_bar_target_first`: `cancelled/target_before_fill`, `filled=false`), sempre com `primary_overwritten=false`. Sete novas mutações negativas correspondentes falham como esperado.
4. **Igualdades decimais exatas:** `_displacement_ok`, FVG (gap, zona, CE), OB (zona, midpoint), C1 (geometria, toque, fill) e goldens D1/F1 passaram a usar `Decimal`; o golden ATR usa `Fraction`. Um teste regressivo cobre `0.15 >= 1.5×0.1`, quartil `0.4` e FVG `105.3−105.0 = 0.3`, casos em que aritmética binária de `float` falharia.
5. **Ledger local:** `.superpowers/sdd/2026-12-17-orb-g4-preparation/progress.md` (Git-ignored) atualizado com a re-revisão, os minors, os testes, os commits e o push.

**Gate e testes após a transição:** o teste de manifesto agora exige o estado aprovado, rejeita mutações para `pending_review`, `approved_by=null` e `implementation_gate=blocked_pending_g4_review`, e verifica que `approval_reference` existe e está rastreado/não ignorado. Resultados reais: `py -3.14 -m pytest tests/orb_research/test_orb_g4_preparation.py -q` → **13 passed**; `py -3.14 -m pytest tests/orb_research tests/test_backtest_contract.py -q` → **520 passed in 119,20 s**, exit 0; `git diff --check` → exit 0.

**Escopo e limites:** a aprovação autoriza o próximo passo, o motor limite `limit_fill_v1` conforme a spec congelada, e depois a sequência `S1 → S2 → I1 → J1 → T1`; variantes permanecem `blocked_pending_limit_engine`, O1 `blocked_missing_data`, `limit_engine_implemented=false`, `variant_code_implemented=false`, `real_data_used=false` e `runtime_authorized=false`. Não houve implementação de motor ou variante, dados reais, MT5, providers, automação, paper trading, ordens, inferência, custos, líquido, runtime, G5 ou aceite. Desempenho das microbordas: **não testado**. Reabrir antes do motor se algum hash divergir, se houver ambiguidade material ou se a spec/fixtures forem alteradas; qualquer mudança semântica exige novo `protocol_id` e novas fixtures/hashes.

#### Adendo de 2026-12-26 — implementação offline do motor limite `limit_fill_v1`, ledger e reconciliação de cenários

**Objeto, versão e estado:** implementação offline do motor limite `limit_fill_v1` sobre o protocolo congelado `orb-g4-preparation-v1` (spec `2026-12-17-orb-g4-preparation-design.md`, fixtures `orb_g4_microedges_v1.json`, 54 casos) e plano `docs/superpowers/plans/2026-12-26-orb-g4-limit-fill-engine.md`, na base `integration/consolidate-features` @ `35a776508f2c86ab5357091b7159fea19635879f`. AEI-004 permanece `em_analise`. O manifesto G4 aprovado, a spec e as fixtures congeladas **não foram alterados** nesta etapa: o gate de aprovação permanece evidência histórica e o manifesto continua com `limit_engine_implemented=false` e `variant_status` inalterado; a implementação fica registrada em AEI-004/STATUS.

**Hipótese de valor incremental e comparação com o existente:** o valor é engenharia e auditabilidade, não retorno: provar que as regras G4 congeladas são executáveis com precedências explícitas (na barra de fill, `SL → violação estrita do extremo adverso bruto → tratamento do alvo`), sem escolhas silenciosas de igualdade, gap, cutoff ou TP não creditado, antes de qualquer S1/S2. O laboratório F0/F1/C0 existente e os resultados G1–G3 não foram alterados nem reutilizados para escolher cenários; o motor é uma camada pura nova, sem integração com `execution.py` ou CLI. Nenhum resultado de rentabilidade é esperado ou produzido.

**Alternativas mais simples:** (1) implementar S1/S2 diretamente sem motor separado — rejeitada porque misturaria regras G4 ainda não exercitadas com variantes e impediria reconciliar o cenário primário e as sensibilidades X1 isoladamente; (2) manter apenas as fixtures declarativas — rejeitada porque não comprova executabilidade nem fixa as precedências; (3) motor mínimo sem ledger/reconciliação — rejeitada porque o protocolo exige contagem reconciliada por cenário e proteção contra sobrescrita do primário. A opção escolhida usa apenas biblioteca padrão (`dataclasses`, `decimal`, `collections.abc`, `types`), `OrbBar` e `ResearchError` existentes, sem dependência nova.

**Fontes e universo:** [spec G4](superpowers/specs/2026-12-17-orb-g4-preparation-design.md) §§4–5 e 8, [fixtures congeladas](tests/orb_research/fixtures/orb_g4_microedges_v1.json), [plano do motor](superpowers/plans/2026-12-26-orb-g4-limit-fill-engine.md), [registro de aprovação G4](forensics/2026-12-26-orb-g4-approval.md), `services/orb_research/contracts.py` e, apenas como referência de convenções de gap/SL/TP/MTM/`session_close`, `services/orb_research/execution.py`. **Universo de dados reais: nenhum.** Foram usados somente barras sintéticas em memória e as 54 fixtures JSON autocontidas; não há período/cutoff de mercado, sessões reais, P&L, custos ou métricas de estratégia. Os seis ativos permanecem identificadores do protocolo, sem pooling ou `US100`; O1 de absorção segue `blocked_missing_data`.

**Regras e arquivos implementados:**
- `services/orb_research/g4_microedges.py` (regras P1/O1/A1/A2/D1/F1/C1/V1): pivot oposto em `[s-30,s-3]` com faixa obrigatória `s-32..s-1` contígua sem fallback, empate elimina o candidato; OB em `max(s,d-10)..d-1`, sweep inclusivo, barra `d` excluída, doji pulado e último candle oposto; ATR14 Wilder com seed dos 14 TRs de 09:31–09:44, uso exclusivo de `ATR[m-1]` e precedência `warmup → gap → nonfinite → nonpositive`; degenerações de ATR/range/barra fail-closed; displacement com corpo `>= 1,5×ATR`, quartis inclusivos e `Decimal(str(valor))` sem epsilon; FVG estrito com gap `>= 0,10×ATR`, zona/CE e conhecimento somente no close de `c`; CE aritmético sem arredondamento, toque inclusivo, fill no CE sem melhoria e geometria validada; validade em `c+1..c+5`, cutoff estrito `< 10:30` e gap invalidando sem postergar.
- `services/orb_research/limit_fill.py` (motor `limit_fill_v1`): `LimitFillRecord` imutável (`flags` em `MappingProxyType`, `mtm_points` em tupla); `simulate_limit_order` com validação de cenário/direção/finitude/geometria (`invalid/...` sem fill), monitor pré-fill padrão incluindo a barra de conclusão `c`, cancelamento por alvo ou violação adversa estrita pré-fill, precedência X1 na barra de fill, TP não creditado no primário com MTM no close e continuação, e sensibilidades `fill_bar_tp_first`/`fill_bar_target_first` que nunca removem SL ou invalidação estrutural nem sobrescrevem o primário; pós-fill com gaps `gap_sl`/`gap_tp`, SL/TP inclusivos, `session_close` em 15:59 e `end` censurado se os dados terminarem antes. Minutos ausentes posteriores a um fill já ocorrido não invalidam a ordem (dados podem terminar antes de 15:59); lacuna antes do fill ou na janela sem toque retorna `invalid/limit_coverage_gap`.
- `run_limit_scenarios` executa `SCENARIOS` na ordem primário → `fill_bar_tp_first` → `fill_bar_target_first`; `LimitFillLedger` opera apenas em memória, rejeita duplicata `(order_id, scenario)` com `ResearchError("duplicate_limit_ledger_record")` e expõe `records`, `for_order`, `primary_records` e `reconcile`; `reconcile_scenarios`/`ScenarioCounts`/`ScenarioReconciliation` contam `orders`, `filled`, `cancelled`, `expired`, `invalid`, `open_or_censored`, flags verdadeiras e `status_counts`, além de `order_sets_match`, `primary_present_for_all_orders`, `primary_overwritten` e `totals_reconcile`.
- **Fora do escopo:** nenhum S1/S2/I1/J1/T1, nenhum O1 de absorção, nenhum CLI/runtime, nenhuma integração com `execution.py`, nenhum MT5/provider/ordem/dado real.

**Evidências TDD e testes:** `tests/orb_research/test_orb_g4_microedges.py` (57 testes: 43 fixtures não-X1 parametrizadas + contraexemplos/constantes/gaps/precedências) e `tests/orb_research/test_orb_limit_fill.py` (23 testes: 11 fixtures X1 parametrizadas + regressões de gap/cutoff/pré-fill/sensibilidades/espelho long/`end` censurado/entradas inválidas/imutabilidade + ledger e reconciliação de 5 ordens sintéticas). O RED foi observado antes de cada implementação: Task 1 `ModuleNotFoundError: services.orb_research.g4_microedges`; Task 2 `ModuleNotFoundError: services.orb_research.limit_fill`; Task 3 `ImportError: cannot import name 'LimitFillLedger'`. Na Task 2, o GREEN expôs que a cobertura não deve invalidar minutos ausentes posteriores ao fill já ocorrido, permitindo a saída `end` censurada; a regra foi ajustada e coberta. As 54 fixtures congeladas (43 não-X1 + 11 X1) são executadas integralmente, sem alterar fixture/spec/manifesto.

**Comandos e resultados reais:**
```powershell
py -3.14 -m pytest tests/orb_research/test_orb_g4_preparation.py -q
# 13 passed in 1.98s; exit 0
py -3.14 -m pytest tests/orb_research/test_orb_g4_microedges.py tests/orb_research/test_orb_limit_fill.py -q
# 80 passed in 1.54s; exit 0
py -3.14 -m pytest tests/orb_research tests/test_backtest_contract.py -q
# 600 passed in 99.89s (0:01:39); exit 0
git diff --check
# exit 0
```
Hashes `text_lf` reconferidos e inalterados: spec `276964d6fd10a1acb102210e5226043474ba1d67f5d3f68739602506d77e2bfa`; fixtures `e2f5dc980221ac1e29a2acf2aceee110cfd5f26686f643101595fe1483b68a17`; manifesto G1 `83cd0fb4bd827ad5f13fdf36bb29cda05974101970f0a43d2acd34547e750357`. O manifesto G4 aprovado não aparece modificado no `git status`. A suíte completa subiu de 520 para 600 testes (80 novos), sem falha. Verificação final pós-documentação com os mesmos comandos: **13 passed**, **80 passed**, **600 passed in 119.37s (0:01:59)** e `git diff --check` exit 0.

**Custos, riscos de complexidade e limites:** o acréscimo são dois módulos puros e dois arquivos de teste, sem dependência, CLI, persistência JSON ou custo de runtime; o custo principal é manter paridade estrita com a spec congelada e a semântica `Decimal` ao evoluir para S1/S2. Não há ganho comprovado, desempenho testado, edge, custo documentado, líquido, inferência, G5 ou aceite operacional. Inferência permanece bloqueada (`uncalibrated_bootstrap`), G5 bloqueado (`declared_only`, calendário não verificado, custos ausentes, `net=null`), `promoted=[]` e `real_data_used=false`/`runtime_authorized=false`; nenhum MT5, provider, automação, paper trading ou ordem foi iniciado.

**Decisão fundamentada:** aceitar a implementação offline do motor `limit_fill_v1`, das regras G4, do ledger e da reconciliação como concluída no escopo de engenharia coberto pelas 54 fixtures, mantendo AEI-004 `em_analise` e o manifesto G4 como evidência histórica preservada. As variantes S1/S2/I1/J1/T1 permanecem bloqueadas (`blocked_pending_limit_engine` no manifesto, nenhuma implementada) e O1 `blocked_missing_data`. Commits/push desta etapa dependem de autorização explícita do operador; este registro não implica autorização nem promoção.

**Critério para reabrir:** reabrir se algum hash de spec/fixtures/manifesto divergir, se a implementação divergir da spec congelada ou de uma fixture, se houver ambiguidade material em precedências X1/gaps/`end`/cutoff, antes de iniciar S1/S2/I1/J1/T1 ou de integrar o motor a `execution.py`/CLI/runtime, ou se houver intenção de usar dados reais, custos, inferência ou G5. Qualquer mudança semântica exige novo `protocol_id`, novas fixtures/hashes e nova revisão; marcar `limit_engine_implemented=true` no manifesto exige revisão/integração própria.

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
