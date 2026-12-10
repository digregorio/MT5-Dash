# Laudo forense revisado — motores de alertas de trade e backtesting (MT5-Dash)

**Data da perícia original:** 2026-12-06  
**Revisão:** consolidação de cinco pareceres e verificações adicionais posteriores  
**Objeto:** `Metatrader Dash/MT5-Dash` — motores de alerta, backtesting e estruturas de cálculo associadas.  
**Fora de escopo:** `edgefinder-clone/`, `shared-contracts/` de origem EdgeFinder, `recovered-worktrees/` e `legacy/`.  
**Natureza:** auditoria estática com reproduções puras. Não houve sessão de mercado, conta real, rede ou execução de ordens.

> Esta versão substitui o laudo original. Ela não trata quantidade de pareceres como prova: onde houve conflito, prevalecem código e reprodução. Os 39 conteúdos distintos do documento original foram reconciliados e cinco lacunas novas foram acrescentadas, totalizando **44 entradas avaliadas**, entre defeitos confirmados, limitações, hipóteses e formulações retiradas.

---

## 0. Ficha técnica e custódia

| Item | Valor |
|---|---|
| Branch | `feature/drex-integration-and-fixes` |
| HEAD analisado | `7c518b8 feat(ui): dedicate value profile tab and simplify diagnostics` |
| Árvore original | 33 arquivos `M`, 30 `??`; o laudo original descrevia o disco, não apenas o HEAD |
| Diff relevante nesta revisão | Git blob `f42c5a3695fb43c2a719dfe3efa8b604bae9cfe4`, obtido de `git diff --binary HEAD -- services config.py api/main.py README.md src/pages/Strategies.jsx` |
| Limite da custódia | o hash acima não incorpora os 30 não rastreados; portanto não é uma custódia completa da árvore original |
| Runtime | `py -3.14`; numpy 2.5.4; pandas 3.1.0 |
| Suíte focada reexecutada | **113 passed in 69.23 s** |
| Testes de deduplicação | **2 passed**, cobrindo recorrência genérica e unicidade de lifecycle |
| Script íntegro de reprodução | `docs/forensics/2026-12-06-laudo-motores-alertas-backtest-repro.py` |
| SHA-256 do script | `1C00552F576C38F5C135645C12017E1970E5ADF31F92B80DB52048DDF027FF19` |
| Evidência no HEAD | a chamada inválida de `run_watchlist_tasks` também foi confirmada por `git show HEAD:...`, não sendo apenas efeito da árvore suja |

### Comando do pacote de reprodução

```powershell
$env:OPENCODE_TEMP = "$env:LOCALAPPDATA\Temp\opencode"
py -3.14 docs/forensics/2026-12-06-laudo-motores-alertas-backtest-repro.py
```

O script contém integralmente R1–R8 e R11–R14, usa apenas dados sintéticos e SQLite temporário, não abre sessão MT5 e não lê nem altera `data/ops.sqlite`.

### Legenda de evidência

- `[R]` — inspeção de código/documentação com referência `arquivo:linha`.
- `[X]` — execução reproduzível; comando, fixture e resultado constam deste documento ou do script anexo.
- `[O]` — observação de artefato persistido.
- `[I]` — inferência ou hipótese ainda não demonstrada.

### Situação atribuída a cada entrada

- **Confirmado:** mecanismo e alcance foram verificados.
- **Parcial:** há um núcleo real, mas a formulação original excedeu a evidência.
- **Limitação:** propriedade do modelo/contrato, não necessariamente defeito.
- **Hipótese:** falta demonstração de ocorrência ou impacto.
- **Retirado:** a formulação original foi refutada; não deve gerar correção.

### Severidade

- **P0:** pode publicar número financeiro errado sem sinal adequado ou suprimir alerta crítico.
- **P1:** viés sistemático, perda silenciosa de evento ou decisão baseada em evidência enviesada.
- **P2:** efeito limitado, observabilidade, contrato ou dívida de engenharia.
- **—:** formulação retirada ou item sem severidade atribuída enquanto hipótese.

A severidade considera alcance. Código não chamado pela API, feature desligada ou precondição não observada não deve ser apresentado como incidente operacional atual.

---

## 1. Método e reconciliação dos pareceres

1. Leitura causal dos fluxos barra fechada → decisão → persistência → notificação.
2. Reexecução dos trechos puros com fixtures explícitas e bancos temporários.
3. Comparação entre esquema-base, migrações, testes e chamadores; o `CREATE TABLE` inicial não representa sozinho o esquema atual.
4. Separação entre mecanismo, frequência, alcance operacional e impacto.
5. Revisão dos laudos anteriores quando continham medições ou decisões diretamente relevantes.
6. Registro de conflitos entre pareceres somente após teste ou leitura do ramo exato.

### Reconciliação das contagens do documento original

Todos os números anteriormente citados descreviam coisas diferentes:

- **35:** linhas da tabela mestre;
- **37:** headings de achados no corpo;
- **40:** IDs distintos, incluindo IDs que mudavam de assunto ou duplicavam conteúdo;
- **39:** conteúdos distintos após descontar ICT-04/DOC-03 e ICT-05/INT-02 e incluir `alert_history`.

Nesta revisão, os 39 conteúdos originais receberam IDs estáveis. Foram acrescentados BT-11, BT-12, BT-13, CAL-02 e SIG-03, resultando em **44 entradas**.

---

## 2. Sumário executivo

1. **Permanecem confirmados os defeitos centrais de período, saída e métricas do backtest clássico**, bem como DST-01, DST-02 e a exclusão de timeouts na economia da calibração.
2. **ICT-01 foi retirado integralmente.** O cenário literal e as variantes `active`, `mitigated` e `partial` terminam corretamente em `active / invalidated / expired`. O patch original estava invertido e não deve ser aplicado.
3. **INT-01 foi retirado como ausência geral de deduplicação.** A migração 10 cria unicidade parcial para `IDEA_*`; duplicatas genéricas após cooldown são deliberadas. `UNIQUE(alert_key)` global reintroduziria defeito conhecido.
4. **ICT-02 demonstra apenas convenções diferentes de primeira barra.** Não foi demonstrada a cadeia até a promoção da IA. Forçar alvo na barra de entrada limit pode criar lookahead.
5. **ACC-01 é um defeito real de robustez, mas o timeout comum do MT5 retorna `None` e não executa o ramo que gera o `TypeError`.** A ocorrência de dicionário parcial com `profit=None` permanece sem prevalência medida.
6. **BT-03 não afeta a trilha MTF.** O `continue` pertence somente ao ramo não-MTF. Um teste MTF com posição aberta cruzando o stop encerrou em `SL`.
7. **BT-04 exige decisão por ativo e broker.** Não se deve remover a conversão genericamente. A perícia de 2026-11-17 mediu forex convertido e vários CFDs de índice em moeda do instrumento.
8. **Foram acrescentadas cinco lacunas:** erro no construtor de `BacktestResult`, END sem atualização de equity/drawdown, ausência de política de gap, timeouts excluídos no shadow e chamada inválida que impede o scanner.
9. **A Fase 0 original não é aprovada.** UNIQUE global, patch de zonas, uniformização de ICT-02 e remoção genérica da conversão cambial ficam suspensos.

---

## 3. Tabela única e reconciliada

| ID | Sev. | Evidência | Situação | Conteúdo corrigido |
|---|---:|---|---|---|
| BT-01 | P0 | `[R]` | Confirmado | `analysis_start_idx` não controla o laço; trades do warmup entram no resultado |
| BT-02 | P0 | `[R][X]` | Confirmado | helper básico escolhe TP antes de SL na mesma barra; é política otimista, não reconstrução intrabar |
| BT-03 | P0 | `[R][X]` | Confirmado | somente na trilha não-MTF, falha de SMC executa `continue` antes da saída |
| BT-04 | P1 | `[R][O][I]` | Parcial | conversão pode ser dupla ou necessária conforme ativo/broker; não remover genericamente |
| BT-05 | P1 | `[R][X]` | Confirmado | sem perdas, PF vira `gross_profit/1`; denominador de break-even é convenção a explicitar |
| BT-06 | P1 | `[R]` | Confirmado | equity fechada não mede excursão; Sharpe anualiza retornos por trade como se fossem diários |
| BT-07 | P1 | `[R]` | Confirmado | `min_confluence_score or 60` sobrescreve zero; contadores têm semânticas divergentes |
| BT-08 | P1 | `[R]` | Confirmado | cache de contexto e estados SMC podem contaminar execuções; correção deve incluir período e dados |
| BT-09 | P2 | `[R]` | Parcial | falta `volume_max`; erro binário de arredondamento é desprezível, não distorção material |
| BT-10 | P2 | `[R]` | Confirmado | nenhum teste encontrado para o motor clássico |
| BT-11 | P1 | `[R][X]` | **Novo/confirmado** | caminho de `symbol_info` inválido instancia `BacktestResult` com campos inexistentes |
| BT-12 | P1 | `[R]` | **Novo/confirmado** | trade fechado em END não atualiza equity curve nem drawdown |
| BT-13 | P1 | `[R]` | **Novo/limitação** | stops executados exatamente no nível não modelam gap/slippage |
| DST-01 | P1 | `[R][X]` | Confirmado | stop do lado errado pode produzir `stop_loss` com `+1R`; frequência real desconhecida |
| DST-02 | P2 | `[R][X]` | Confirmado | buckets não têm `expectancy_r`; ranking permanece em ordem de inserção |
| DST-03 | P2 | `[R]` | Parcial | break-even afeta contagem e denominador; win rate decidido versus total é convenção |
| DST-04 | P2 | `[R]` | Limitação | custos não são modelados, mas a UI já informa “sem slippage/custo” |
| DST-05 | P2 | `[R]` | Confirmado | `session` e `killzone` permanecem com defaults |
| DST-06 | P2 | `[R][I]` | Limitação | seed somente na última barra evita trades fictícios, mas precisa de observabilidade |
| ICT-01 | — | `[R][X]` | **Retirado** | cenário literal e variantes terminam corretamente; patch original invertido |
| ICT-02 | P2 | `[R][X][I]` | Parcial | convenções diferem; efeito na promoção não demonstrado e correção original é insegura |
| ICT-03 | P2 | `[R][I]` | Hipótese | seleção do host por ordem de inserção é determinística, mas critério ideal não foi demonstrado |
| CAL-01 | P1 | `[R]` | Confirmado | economia do gate usa somente `alvo/stop`; docstring não afirma o contrário |
| CAL-02 | P1 | `[R]` | **Novo/confirmado** | shadow também restringe a amostra rotulada a `alvo/stop` |
| ACC-01 | P1 | `[R][X][I]` | Parcial | `profit=None` gera `TypeError`; timeout comum retorna `None` e não entra nesse ramo |
| ACC-02 | P1 | `[R][I]` | Parcial | estados se perdem no restart; alerta financeiro usa desktop/som/histórico, não ntfy |
| ACC-03 | P1 | `[R]` | Confirmado | watchlist limita símbolos e baseline de cross não sobrevive ao restart |
| ACC-04 | P2 | `[R]` | Limitação | janela/frescor perde deals antigos; SL individual é log, não toast/som |
| ACC-05 | P2 | `[R][I]` | Hipótese | substring pode reconhecer saque incorretamente; falso positivo concreto não apresentado |
| PROT-01 | P1 | `[R][I]` | Parcial | parser usa offset estático; diferença de 1 h depende do offset dinâmico divergir |
| PROT-02 | P2 | `[R]` | Parcial | cooldown usa segundos de calendário; contrato de “barras de pregão” precisa ser explícito |
| REP-01 | P2 | `[R]` | Parcial | relatórios subcontam finais não negociados; `state` e `outcome` não são a mesma taxonomia |
| INT-01 | — | `[R][X]` | **Retirado** | unicidade parcial já protege `IDEA_*`; UNIQUE global é regressivo |
| INT-02 | P2 | `[R]` | Confirmado | borda exata de `_next_close_delay` espera uma barra adicional |
| INT-03 | P2 | `[R][O]` | Confirmado | escrita diária e legado sem expurgo duplica retenção JSONL |
| INT-04 | P2 | `[R][I]` | Hipótese | histórico em memória pode perder escrita multiprocesso; API atual não escreve histórico |
| SIG-01 | P1 | `[R][I]` | Parcial | dedupe limitado a 50 é real no código, mas depende de scanner habilitado e funcional |
| SIG-02 | P2 | `[R][I]` | Hipótese | TOCTOU é potencial após corrigir SIG-03; hoje a segunda chamada falha antes disso |
| SIG-03 | P1 | `[R][X]` | **Novo/confirmado** | `args=(watchlist,)` é incompatível com `run_watchlist_tasks(self)` |
| DOC-01 | P2 | `[R]` | Confirmado | README anuncia alertas que testes afirmam não emitir |
| DOC-02 | P1 | `[R]` | Parcial | `ICT_AI_GATE` é inerte; UI mostra status, não um botão que execute o gate |
| DOC-03 | P2 | `[R]` | Parcial | configuração AFTER acima de 30 é cortada pelo literal ±30; AFTER=10 não é defeito |
| DOC-04 | P2 | `[R][I]` | Parcial | `type(count) is int` falha aberto fora do produtor atual, que fornece `len(...)` inteiro |
| DOC-05 | P2 | `[R][O]` | Limitação | buffer de TP deriva de uma observação e já tinha sido questionado em perícia anterior |

---

## 4. Análise por subsistema

### 4.1 Backtest clássico

#### BT-01 — período solicitado

`engine.py:154-161` calcula `analysis_start_idx`, mas `engine.py:405` inicia em 50. A etiqueta `[X]` original foi corrigida para `[R]`: o grep prova a ausência de uso, não executa um backtest completo.

Antes da correção é necessário fixar o contrato para trade aberto antes e fechado dentro do período. A alternativa preferida é aquecer indicadores no prefixo e começar contabilidade em `loop_start`; filtrar trades depois produz outra semântica e exige recomputar equity e drawdown. O motor não é exposto pela API, o que deve acompanhar qualquer decisão de severidade operacional.

#### BT-02 — desempate

R11 executa uma barra BUY com `high=106`, `low=97`, SL=98 e TP=105 e obtém `('TP', 105)`. Isso confirma a política otimista do helper (`engine.py:914-922`), não a ordem real dos toques. Stop-first, split ou marcação como ambíguo são políticas possíveis; nenhuma recupera a sequência intrabar sem dados menores.

#### BT-03 — falha SMC somente na trilha não-MTF

Em `engine.py:422-429`, o ramo MTF atribui `{}` e segue; o teste de falsidade e o `continue` estão exclusivamente no `else` não-MTF. R14 executou uma estratégia MTF sintética, abriu na barra 50 e cruzou o stop na 51:

```text
R14 BT-03 MTF: [('SL', 95.0)]
```

Portanto, a interpretação de que `{}` bloquearia a saída MTF é falsa. O defeito de `continue` permanece na trilha não-MTF. Não foi encontrado mecanismo que ligue lentidão a exceções; a afirmação de dependência de velocidade foi removida. A saída também pode terminar melhor ou pior depois da falha — direção do viés não é universal.

#### BT-04 — moeda por instrumento

`trade_tick_value` é documentado pelo MT5 como valor na moeda de depósito, mas a perícia empírica `docs/forensics/2026-11-17-tp-asset-specificity.md:37-50` mediu comportamento diferente em CFDs de índice. Exemplos: JP225 159,36; HK50 7,85; GER40 0,909; forex testado próximo de 1.

A consequência é dupla:

- remover a conversão pode corrigir USDJPY e quebrar índices;
- multiplicar por `1,08` aumenta o valor, contrariando a afirmação original de subestimação universal.

A correção deve validar `trade_tick_value_profit/loss`, moeda real da conta e `order_calc_profit` por ativo/broker. Não se deve usar USD fixo nem fallback silencioso.

#### BT-05/BT-06/BT-07/BT-08

- R1 confirma `wins=1`, `losses=0`, `win_rate=50`, `pf=10` para trades +10 e 0. O defeito inequívoco é PF como lucro bruto/1; incluir break-even no denominador do win rate é uma convenção que precisa ser nomeada.
- Equity é atualizada no fechamento e amostras de abertura/fechamento não medem excursão. `sqrt(252)` sobre retornos por trade não produz Sharpe diário.
- Zero deve ser tratado com `if min_confluence_score is None`; contadores precisam de definição única.
- Cache deve incluir estratégia, parâmetros, símbolo/TF, período e versão/conteúdo dos dados. Limpar somente `_backtest_states` não resolve cache de período.

#### BT-09/BT-10

Falta limitar por `volume_max` e validar `volume_step > 0`. A representação `0.030000000000000002` não gera distorção financeira material e não deve ser usada para inflar severidade. A busca por testes do motor não encontrou referências.

#### BT-11 — erro no caminho de erro

`engine.py:361-384` usa campos incompatíveis com `models.py:25-44`. R13 obtém:

```text
TypeError: BacktestResult.__init__() got an unexpected keyword argument 'initial_balance'
```

#### BT-12/BT-13

- O fechamento END ocorre depois do laço (`engine.py:771-798`) e não repete atualização de equity/drawdown.
- O preenchimento exato de SL/TP não representa gaps. Stop-first trata ambiguidade de sequência, não preço de execução.

### 4.2 DEMA Supertrend

#### DST-01

R2/R3 usam 120 séries de 400 barras por multiplicador. Foram encontrados dois casos em 0,5, ambos `stop_loss` e `+1R`: seeds 25 e 29. Totais:

| Multiplicador | Stops do lado errado / trades |
|---|---:|
| 0,5 | 2 / 4389 |
| 1,0 | 0 / 3730 |
| 1,5 | 0 / 3119 |
| 2,0 | 0 / 2495 |
| 3,0 | 0 / 1672 |

O texto original dizia 200 séries, mas o código usa `range(120)`. Zero ocorrências no default sintético não prova raridade real. A guarda deve validar o lado do stop antes da abertura e manter invariante adequada à política de stop.

#### DST-02/DST-03

R4 cria dois buckets com `total_r=-0,16` e `+0,13`; o ranking devolve `X|long` antes de `X|short`, porque `expectancy_r` não existe. O cálculo deve reutilizar agregação coerente e excluir posições abertas quando apropriado.

Break-even também quebra a identidade esperada por `test_backtest_stats_are_consistent` se aparecer. A taxa `wins/decididos` versus `wins/fechados` deve ser um contrato explícito, não apresentada como única definição universal.

#### DST-04/DST-05/DST-06

- A ausência de spread/comissão/slippage é limitação real, mas `src/pages/Strategies.jsx:323` já a divulga. Um valor bruto de +0,03R não prova resultado líquido negativo sem custo medido.
- `session` e `killzone` não são preenchidos.
- Processar apenas a última barra na primeira visão evita fabricar histórico; recomenda-se registrar quantas barras foram ignoradas, não alterar essa proteção sem contrato de recuperação.

### 4.3 ICT, calibração e proteções

#### ICT-01 — formulação retirada

No exemplo original:

```text
current_ids={z1}; retired_ids={z2}; active/mitigated/partial={z1,z2,z3}
invalidated_ids={z2}
keep_ids={z1,z3}
```

R6 executou três variantes da terceira zona. Todas produziram:

```text
z1=active; z2=invalidated; z3=expired
```

A hipótese residual sobre `mitigated/partial` também foi fechada: `list_zones(status="active")` inclui os três estados em `sqlite_store.py:695-697`. O patch original coloca zonas rompidas em `keep_ids` e está invertido. Nenhuma correção desse item deve ser aplicada.

#### ICT-02 — convenção, não impacto demonstrado

R5 mostra `False -> stop` e `True -> alvo` para a mesma chamada sintética. Isso prova somente o efeito do parâmetro.

O braço limit entra intrabarra e o M5 após confirmação; suas barras não têm o mesmo significado causal. `shadow.py:72-110` compara vereditos de IA sobre resultados efetivos, não limit contra M5. A correção original pode contar alvo anterior à entrada limit e foi suspensa. O estudo correto exige dados intrabar e rastreio explícito até a decisão de promoção.

#### ICT-03

`next(...)` escolhe a primeira ideia sobreposta por inserção, não um host aleatório. Live e replay usam a mesma primitiva de sobreposição, embora o replay mantenha também o limite temporal da ideia já resolvida. Não foi demonstrado que “mais recente” ou “maior score” melhore o contrato. Permanece como questão de desenho.

#### CAL-01/CAL-02

`calibration.py:164` exclui `tempo` de `labelled`; `train` deriva os R econômicos dessas linhas. O docstring diz que timeouts ficam fora da classificação e contam na expectativa ao lado — não há contradição literal. O problema é a população econômica usada para autorizar o gate.

`shadow.py:78-80` repete a restrição a `alvo/stop`. A correção deve separar classificação, população econômica, folds e elegibilidade. Incluir timeouts apenas em um relatório não corrige o `exp_r` binário de `predict()` nem demonstra efeito ponta a ponta.

#### PROT-01/PROT-02

`protections.py:51-53` aplica o offset estático a timestamps naive; `alert_worker.py:492-493` possui offset derivado de tick. O erro de 1 h é condicional à divergência real e ao DST, não uma medição de produção.

O cooldown multiplica barras por segundos e, portanto, é consumido por fins de semana. Isso é defeito somente se “barras” significar barras de pregão; o contrato deve ser fixado antes da mudança.

#### REP-01

`reports.RESOLVED_STATES` contém `cancelada`, estado não produzido pelo lifecycle atual, e exclui `expirada`, `invalidada`, `descartada` e `sem_m5`. Isso reduz os contadores de “resolvidas” nos relatórios.

`state` não deve ser confundido com `outcome`: as estatísticas de R já filtram os resultados negociáveis por outra via. `breakeven` é um resultado experimental de `_run_trade`, inalcançável na avaliação de produção porque `breakeven_r` não é passado; não é um segundo membro impossível de `RESOLVED_STATES` ou `FINAL_STATES`. `protections.py` apenas menciona a tupla no docstring.

### 4.4 Conta, preço e histórico

#### ACC-01

R8 usa alerta `profit_pct` e obtém `TypeError` entre `NoneType` e `float`; outra fixture pode imprimir `int`. A mensagem exata depende dos valores, portanto o invariante probado é apenas o `TypeError`.

O timeout de `get_account_info` retorna `None` (`mt5_service.py:394-400`), e o chamador só executa alertas financeiros dentro de `if account_info` (`notification_service.py:222,298`). A ocorrência precisa de dicionário parcial e alerta habilitado. O erro é registrado com stack trace. A guarda de `None` e o isolamento por etapa continuam recomendados por defesa em profundidade, sem afirmar prevalência P0.

Também se deve evitar converter `equity` desconhecida para zero, pois isso cria limiares percentuais falsos.

#### ACC-02/ACC-03

Há perda de estado em restart, mas o alerta financeiro não chama ntfy (`alert_service.py:1252-1269`). A repetição por restart deve ser distinguida de perda de sequência de perdas e de cross.

A baseline deliberada evita replay histórico; detectar cross durante downtime é outro contrato. Persistir preço e disparar “detectado após reinício” não pode ser apresentado como equivalente a observar a transição em processo.

#### ACC-04/ACC-05

A janela de cinco minutos e frescor de 120 segundos sacrificam recuperação para evitar replay. SL individual é deliberadamente apenas log (`notification_service.py:887-895`). Recomenda-se medir deals ignorados e persistir cursor de varredura.

A substring `wd` é configurável e pode ser trocada por casamento de token inteiro. Nenhum comentário real de corretora que produza falso positivo foi apresentado.

### 4.5 Persistência, sinais e contratos

#### INT-01 — formulação retirada

A migração 10 (`sqlite_store.py:224-232`) cria índice único parcial para `IDEA_*`. R7:

```text
IDEA_TARGET:   [True, False, False], 1 linha
PRICE_IN_ZONE: [True, True, True], 3 linhas
```

Os testes `test_generic_alert_key_can_recur_after_cooldown` e `test_existing_v9_database_gets_lifecycle_alert_dedup_migration` passam. A perícia de 2026-11-27 já documentava que índice global bloqueava alertas legítimos. Resta apenas investigar atomicidade entre consulta de cooldown e insert para não-`IDEA_*`, sem presumir unicidade permanente.

#### INT-02/INT-03/INT-04

- Na borda modular exata, `_next_close_delay` espera `seconds+10`; a correção deve preservar o atraso mínimo de 30 s.
- Foram observados 11.846.917 bytes no legado e 11.891.412 bytes nos diários. O legado não possui expurgo efetivo.
- `alert_history` é reescrito a partir da memória. A API atual apenas lê histórico e altera configurações; perda multiprocesso é risco estrutural, não incidente demonstrado.

#### SIG-01/SIG-02/SIG-03

O dedupe de sinais consulta apenas 50 registros (`realtime_scanner.py:512`). O ID com preço não é a causa dessa janela; ele pode criar outros problemas de atualização. O cooldown de uma hora já usa registros persistidos.

SIG-03 é o defeito atual mais imediato: `notification_service.py:956-959` passa `watchlist` para `realtime_scanner.py:82`, que aceita somente `self`. R12 obtém `TypeError`. Como a thread morre antes de verificar preços, a concorrência de SIG-02 não ocorre nesse caminho. A prioridade é corrigir a assinatura e testar execução; somente depois avaliar lock e dedupe. `ENABLE_SIGNALS` tem default `false` (`config.py:77`).

#### DOC-01/DOC-02/DOC-03

- O README lista alertas cuja ausência é afirmada por teste.
- O grep integral encontra `ICT_AI_GATE` em configuração e publicação de status, sem aplicação no caminho de elegibilidade. A UI exibe `Gate IA`; não foi encontrado botão que o execute. O texto deve descrever flag inerte e expectativa do operador, não “botão morto”.
- `ICT_NEWS_BLACKOUT_AFTER_MIN=10` reduz deliberadamente o período posterior. O defeito aparece quando AFTER excede 30, pois o motor mantém o literal `-30 <= minutos <= 30`. Antes e depois devem ser separados.

#### DOC-04/DOC-05

`pre_trade_risk` deve usar `_num(count)` com rejeição de bool/não finito. `isinstance(count, (int,float))` sozinho não cobriria todos os numpy escalares citados. O produtor atual usa `len(positions)`, portanto a falha aberto é defensiva.

O buffer de TP já era relacionado à causa raiz de sensibilidade em 2026-11-17. Deve ser revalidado e preferencialmente removido após a correção econômica, não apenas transformado em mais uma configuração permanente.

---

## 5. Registro de reproduções e observações

| ID | Resultado | Limite da prova |
|---|---|---|
| R1 | +10 e 0 → `wins=1`, `losses=0`, `win_rate=50`, `pf=10` | BT-05/PF |
| R2 | Seeds 25 e 29, mult=0,5 → `stop_loss`, `profit_r=1.0` | DST-01; não mede produção |
| R3 | 2/4389 em 0,5; zero nos demais multiplicadores | **120 séries**, não 200; não mede frequência real |
| R4 | ranking `['X|long','X|short']` apesar de total R maior no short | DST-02 |
| R5 | `target_on_first_bar=False -> stop`; `True -> alvo` | somente mecanismo ICT-02 |
| R6 | `active`, `mitigated`, `partial` → `active/invalidated/expired` | refuta ICT-01 e sua hipótese residual |
| R7 | `IDEA_TARGET` → 1 linha; `PRICE_IN_ZONE` → 3 | refuta INT-01 como escrito |
| R8 | `profit_pct`, `profit=None` → `TypeError` com `float` | helper isolado, não timeout ponta a ponta |
| R9 | 113 testes focados passam em 69,23 s | “os testes executados não detectaram”, não “nenhum teste detecta” |
| R10 | 11.846.917 bytes legado; 11.891.412 diários | observação `[O]`, não reprodução de defeito |
| R11 | barra SL+TP → `('TP',105)` | helper BT-02 |
| R12 | chamada scanner → `TypeError` de argumentos | SIG-03; não executa o loop inteiro |
| R13 | `BacktestResult(initial_balance=...)` → `TypeError` | BT-11 |
| R14 | estratégia MTF, stop na barra seguinte → `SL 95,0` | delimita BT-03 a não-MTF |
| R15 | dois testes de deduplicação → 2 passed | confirma contrato da migração 10 |

As saídas R1–R8 e R11–R14 foram produzidas pelo script anexo cujo hash consta na ficha. R9 e R15 foram executados separadamente com pytest. R10 foi medido em PowerShell. O quinto parecer também relatou uma série independente para DST-01; isso é corroboração externa, não uma execução atribuída a este script.

---

## 6. Plano corrigido

### Fase 0 — correções pequenas e seguras

1. **ACC-01:** ignorar leituras desconhecidas de profit/equity e isolar etapas independentes do ciclo.
2. **DST-01:** rejeitar stop do lado errado na abertura; adicionar teste de invariante para backtest e ledger.
3. **BT-03:** verificar saída antes de qualquer dependência SMC na trilha não-MTF; manter teste MTF como contrato de não regressão.
4. **SIG-03:** corrigir a assinatura/chamada e adicionar teste que prove execução de `run_watchlist_tasks`, não apenas criação da thread.
5. **BT-11:** alinhar o caminho de erro ao dataclass real e testar `symbol_info=None`.
6. **BT-01:** somente após registrar o contrato de período e de posições que cruzam sua fronteira.

### Fase 1 — honestidade estatística

1. Corrigir PF sem perdas e definir explicitamente win rate com break-even.
2. Atualizar equity/drawdown inclusive em END e medir excursão flutuante; usar retornos diários para Sharpe.
3. Recalcular cache por estratégia, parâmetros, período e dados; limpar estado entre runs.
4. Calcular `expectancy_r` nos buckets DST e validar stop/gap/custos por instrumento.
5. Separar classificação e população econômica em CAL-01/CAL-02, com teste ponta a ponta até elegibilidade/promoção.
6. Documentar a política de desempate e de gaps, sem chamá-la de reconstrução intrabar.

### Fase 2 — durabilidade e observabilidade

1. Definir quais estados de alerta devem sobreviver a restart sem transformar baseline em replay.
2. Persistir cursor de deals e medir eventos ignorados pela janela de frescor.
3. Aplicar retenção ao JSONL legado sem apagar histórico ainda consumido.
4. Após SIG-03, testar dedupe além de 50 e a possível corrida de SIG-02.

### Suspenso até nova evidência

- UNIQUE global de `alert_key`;
- qualquer patch baseado em ICT-01;
- uniformização de `target_on_first_bar`;
- remoção genérica da conversão em BT-04;
- alteração de host em ICT-03 sem critério de sucesso;
- mudança de PROT-02 antes de definir barras de pregão versus calendário.

---

## 7. Pontos fortes preservados

- Regra de saída DST compartilhada entre backtest e ledger.
- Stop-first no motor ICT como política conservadora declarada.
- Outbox transacional do ICT e proteção contra replay.
- Unicidade parcial da migração 10, que separa lifecycle permanente de alertas recorrentes.
- Baseline de primeira leitura para evitar replay de deals e posições após restart.
- Replay com corte temporal e distinção entre tempo de pregão e horizonte de calendário.
- Aviso explícito de ausência de custo/slippage na UI de estratégias.

---

## 8. Limitações desta revisão

1. Não houve nova sessão MT5. BT-04 permanece dependente de ativo, conta e broker.
2. A árvore original era suja e os 30 não rastreados não estão cobertos pelo hash do diff.
3. Não foram reavaliados todos os achados dos laudos anteriores.
4. Não foi medida frequência em produção para DST-01, dicionários parciais de conta ou duplicatas não-`IDEA_*`.
5. ICT-03, ACC-05, PROT-01/02 e partes de SIG-01 continuam com impacto não medido e foram classificados de forma correspondente.
6. O script de reprodução valida mecanismos puros; não substitui teste de integração, sessão de mercado nem reconciliação com a corretora.

---

## 9. Conclusão

O documento original identificou problemas reais, mas transformou vários mecanismos em impactos operacionais sem fechar a cadeia causal e ignorou migrações, contratos e evidências anteriores. As formulações de ICT-01 e INT-01 foram retiradas; ICT-02, ACC-01, BT-04, REP-01 e SIG-02 foram delimitadas; BT-03 foi confirmado apenas para não-MTF.

A prioridade segura é corrigir guardas de dados, saída não-MTF, validação do stop, chamada do scanner e o construtor de erro do backtest. Nenhuma ação deve ser tomada com base apenas no número de pareceres concordantes: cada correção precisa conservar o contrato existente e possuir reprodução que cubra seu ramo real.
