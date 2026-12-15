# Laboratório offline de reversão da abertura NY — desenho v1

**Data:** 2026-12-13. **Estado:** aprovado para G0 após rev3; não autoriza paper/live.
**Registro:** [AEI-004](../../ANALISES_ESTRATEGIAS_INDICADORES.md#aei-004).
**Base:** `feat/orb-reversal-backtest-lab`, derivada de `integration/consolidate-features` @ `c4f1161`.

**Revisão documental:** 2026-12-12, após validação do parecer independente;
**rev2 em 2026-12-13**, após contrarrevisão `NEEDS REVISION` (R01–R10);
**rev3 em 2026-12-13**, após revisão focada da rev2 (R01-A, R01-B, R04-A, R05, R08 e limpeza editorial).
O operador autorizou incorporar defaults **propostos**, não aprovou o desenho
final. As regras novas abaixo são chamadas técnicas do assistente, sujeitas ao
aceite humano de G0 e a nova revisão independente; não liberam plano G1–G3,
implementação, P&L ou paper. A rev2 substituiu as regras conflitantes de bootstrap,
E15, E0-strict e autenticação temporal; a rev3 completa a proteção contra
degeneração da estatística reamostrada, exige calibração do IC anual, formaliza
evidência temporal discriminante e reconcilia a lista E1–E8, mas não prova
validade empírica.

### Defaults propostos nesta revisão — sujeitos à aprovação de G0

| Tema | Proposta | Alternativa / custo da escolha |
|---|---|---|
| Evidência temporal | G1 distingue replay de autenticação temporal; pesquisa condicional permitida, G5 exige evidência independente por ativo | Bloquear toda pesquisa sem documentação impediria até auditoria; aceitar só declaração não autentica o relógio |
| Candidato OR15 | Exigir ambos os contrastes primários favoráveis | Um único contraste predesignado seria menos restritivo; não escolher depois dos resultados |
| E0-strict / E15 | Estados intrabar e censura explícitos, sem alterar E0 | Uma taxa única esconderia igualdade, ambiguidade e cobertura |
| Bootstrap | Uniform cluster HT com denominador original fixo; seed e blocos residuais na Seção 8; calibração obrigatória antes de inferência | PPS é apenas sensibilidade; nenhum p-valor/IC pode ser gate antes de validação sintética de erro tipo I e cobertura |
| Execução no toque exato | SL/TP usam toque inclusivo; mesma M1 com ambos permanece `sl_first` | `low < stop` versus `low <= stop` altera P&L; não é detalhe de adapter |
| Autenticação temporal | Documentação da origem **E** comparação temporal independente, por export; offset zero sem tolerância de ±1 minuto | Fonte só declaração não autentica; diferença de preço CFD/futuro não prova erro de relógio |

**Roteiro desta edição documental:**
- [x] Atualizar definições e gates preservando o estado não aprovado.
- [x] Acrescentar adendo e atualizar índice AEI-004.
- [x] Conferir coerência documental, referências e whitespace; sem testes financeiros.

## 1. Intenção, escopo e decisões

Investigar se falhas de rompimento na abertura de Nova York produzem vantagem
incremental negociável, por ativo, suficiente para **propor** paper trade futuro.
Não procurar apenas a maior taxa de acerto ou o melhor parâmetro retrospectivo.
O desenho separa evento, sinal causal, execução simulada, custos e inferência.

O operador escolheu **A — laboratório em estágios**. Pediu incluir a hipótese
rudimentar original na análise completa, formalizar variantes do relatório
forense e usar os seis exports locais sem agrupar ativos. Os parâmetros abaixo
são propostas técnicas do assistente, não escolhas já aprovadas pelo operador.

### Abordagens consideradas

| Abordagem | Vantagem | Limite / escolha |
|---|---|---|
| A. Núcleo offline, contratos versionados e gates progressivos | Compara sinais sob a mesma execução e controla a busca | Escolhida pelo operador; implantação incremental |
| B. Backtest mínimo de SFP | Mais rápido | Insuficiente sozinho para a investigação e futura comparação estrutural |
| C. Seis famílias completas imediatamente | Amplitude | Order flow não está nos dados; favorece complexidade e seleção retrospectiva |

### Objetivos e antiobjetivos

- Reproduzir o evento original sem alterar sua definição; acrescentar controles,
  incerteza, cobertura e estabilidade.
- Comparar entradas simples e confirmações estruturais com risco e saídas comuns.
- Guardar todas as tentativas, rejeições, cancelamentos e lacunas, não só trades.
- Entregar artefatos auditáveis para decidir se vale pesquisar/paper, inclusive
  quando o resultado for negativo ou inconclusivo.
- Não iniciar MT5, rede de providers, alertas, automações ou ordens; não escrever
  em bancos operacionais; não criar UI/API/migration nesta primeira iniciativa.
- Não apresentar OHLC como evidência de stops institucionais, absorção, intenção
  de participantes ou causalidade de microestrutura.
- Não inferir equivalência entre índices exportados e futuros CME/contratos MT5.
- Não prometer implementação de todas as fases antes dos gates de dados e método.

## 2. Reconciliação com o projeto

Reutilizar `services/backtest_contract.py` para envelope/classificação, mantendo
`native_stats` e `canonical_stats` distintos. Não importar `services/backtest/`
nem `services/smart_money_automation/`: trazem MT5/legado e contratos inadequados
à reprodução offline M1 desta hipótese.

O adapter para este laboratório não deve enviar registros `cancelled` como trades.
Também deve distinguir censura de fechamento planejado: `END`, interrupção do
dataset e posições ainda abertas permanecem fora de W/L/BE e das estatísticas
canônicas; `SESSION_CLOSE` é um fechamento planejado válido e entra nessas
estatísticas quando o trade foi efetivamente fechado. O plano G1--G3 deverá
mapear esses estados explicitamente e testar o comportamento de
`classify_trades()` para `END`, `SESSION_CLOSE`, `cancelled`, `open` e trades
fechados normais, sem transformar censura em loss, zero ou sucesso.

**Matriz proposta do adapter**, a detalhar tecnicamente no plano sem modificar
`classify_trades()`:

| Registro nativo | Destino / reconciliação |
|---|---|
| Fechado normal ou `SESSION_CLOSE`, R finito e risco inicial válido | `closed`, sem `END`/`forced_end`; W/L/BE pelo sinal de R |
| `END` artificial ou interrupção com posição | Censura fora de W/L/BE; manter motivo e categoria nativa, sem inventar saída |
| `open` | Aberto fora de W/L/BE, sem resultado realizado imputado |
| Cancelado / sem fill | Ledger de oportunidades/ordens, não lista de trades; o classificador bruto conta `cancelled` como forced-end |
| `invalid` | Ledger de rejeições, não lista de trades; o contrato bruto o ignora sem contador dedicado |
| Fechado sem resultado classificável (`unrated`) | Contador explícito, fora de W/L/BE; nunca BE por default |

**Validações obrigatórias do adapter (critérios de aceite de implementação):**
antes de qualquer classificação, rejeitar NaN e ±Inf no resultado (R/profit) com
falha de integridade e registro no ledger de `invalid`, nunca convertê-los em BE,
win ou loss; risco inicial inválido (ausente, zero, negativo ou não finito) também
é falha de integridade, não `unrated`. Quando a coorte contiver somente `unrated`
(nenhum fechado classificável), o adapter deve publicar `pf_state="unrated_only"`
(ou `no_rated_trades`), `profit_factor=null` e `win_rate=null`, e **não** apresentar
`all_breakeven` como resultado econômico válido; coorte vazia mantém `no_trades`.
Essas garantias são locais ao adapter ORB e não alteram o contrato global de
`classify_trades()`.

Exigir categorias nativas mutuamente exclusivas e reconciliação: tentativas de
entrada = rejeitadas + canceladas/expiradas sem fill + posições preenchidas;
posições preenchidas = fechadas classificáveis + fechadas unrated + abertas/
censuradas (cada posição em uma única categoria final). Não somar o ledger de
oportunidades à lista de trades. Em coorte completa G1–G3, posição censurada ou
unrated inesperada é falha de integridade, não zero para os contrastes.

`services/research/` já oferece identidade de fonte, hashing, intervalos de eventos,
custos e avaliação temporal. Reutilizar utilitários puros após testes de fronteira;
não criar outro framework de pesquisa genérico. Seus contratos atuais aceitam
M5/M15/H1/H4, não M1/M3, e exigem manifestos/aprovações próprios. A primeira fatia
ORB usa pacote dedicado `services/orb_research/` e CLI em `tools/`, sem alterar
esses contratos globais. Um adapter research completo fica para gate posterior.

O adapter DST/KST existente recebe campos de custos, mas isso não certifica por si
só que custos foram aplicados aos fills nativos. Não o usar como simulador ORB.
O Sharpe canônico requer equity monetária; não emitir Sharpe em R nem aplicar
annualização 252 a BTC de sete dias por semana.

Fronteiras: ADR-001/002/009/010/011 e policy econômica da integração permanecem.
Não alterar buffer TP ou parciais operacionais (ADR-012 aceito na árvore oficial,
pending na feature). Na integração há ADR-017 de economia por broker; a árvore
oficial adota governança de branches (ADR-019) e não replica a ADR-017 de
economia. Não renumerar/sobrescrever ADRs nesta proposta; reconciliação da
consolidação é pré-condição de merge, não de redação do desenho. A divergência
entre ADR-012 `accepted`/`pending` entre árvores deve ser resolvida antes de
merge; não altera o desenho.

A implementação desta iniciativa usa esta worktree/branch `feat/orb-reversal-backtest-lab`,
derivada de `integration/consolidate-features` em `c4f1161`. A árvore oficial
`C:\Users\aland\Metatrader Dash\MT5-Dash` é somente fonte read-only do oráculo
AEI-004 durante G1; não é base para editar ou executar o produto. A reconciliação
com a integração é pré-condição de merge, não motivo para mudar a base do plano
nem para importar policy econômica da árvore oficial. ADR-019 é a governança oficial;
ADR-017 (economia) pertence à integração; a divergência entre ADR-012 `accepted`/`pending`
entre árvores deve ser resolvida antes de merge; não altera o desenho.
Nenhuma alteração preexistente será descartada; o gate final da integração continua
pendente em `docs/STATUS.md`.

## 3. Fontes e limites da investigação forense

O relatório fornecido pelo operador é fonte de hipóteses. Suas chamadas [1]–[59]
vieram sem bibliografia/URLs: percentuais, PF, afirmações sobre volume e causas
não são evidência externa auditada. Criar inventário de alegações com trecho,
fonte primária, data/janela, instrumento, regra, custos e estado de verificação.
Sem correspondência confiável, marcar `unverified`, sem completar referências
por adivinhação. Pesquisa web documental não requer iniciar providers financeiros.

Double break não valida automaticamente um fade: direção, ordem intrabar, entrada,
stop, alvo e custos podem inverter a conclusão. ORB 15m e range 08:12–09:12 não
têm o mesmo denominador. SMT não prova atividade institucional e OHLC não prova
absorção/CVD. Nenhuma afirmação externa será usada como prior de rentabilidade.

## 4. Dados, relógio e elegibilidade

### Identidade e disponibilidade

Seis CSVs M1 locais, aproximadamente 2021-12-12 a 2026-12-12. Entrada de dados
por caminho explícito read-only, inclusive fora da worktree; sem copiar milhões
de barras para Git. Manifesto guarda SHA-256, tamanho, período UTC, schema,
base de preço conhecida/desconhecida, origem, timezone e mapeamento explícito.

O cabeçalho observado nos seis exports é tabulado apesar da extensão `.csv`:
`<DATE>`, `<TIME>`, `<OPEN>`, `<HIGH>`, `<LOW>`, `<CLOSE>`, `<TICKVOL>`, `<VOL>`,
`<SPREAD>`. O adapter exige esse schema/encoding explicitamente, combina
`<DATE>` + `<TIME>` sem arredondamento e preserva as colunas auxiliares. `<VOL>`
e `<SPREAD>` são valores brutos: não inferir unidade, bid/ask nem custo; `TICKVOL`
não é order flow. Os arquivos não estão versionados nesta worktree e hashes só
serão congelados no manifesto depois da abertura read-only em G1.

- `USATECHIDXUSD` → `NAS100-equivalent-export` (nunca `US100`).
- `USA500IDXUSD` → `US500-equivalent-export`.
- `USA30IDXUSD` → `US30-equivalent-export`.
- `XAUUSD`, `GBPUSD`, `BTCUSD`, cada um independente.

UTC+0 sem DST na origem é o contrato temporal declarado pelo operador; converter
por data para `America/New_York` e guardar versão/fingerprint de tzdata. Não
inferir timezone apenas pela aparência da abertura. Na v1, tratar `<DATE> <TIME>`
como abertura M1 e OHLC como observável somente depois do intervalo iniciado em
`open_time`, mas distinguir contrato declarado de prova externa do export.

O critério objetivo de G1 para fidelidade/auditoria é: (a) reprodução exata do oráculo
E0 em datas, estados, flags, contagens e agregados, com tolerância absoluta
`1e-12` nos floats; (b) auditoria dos seis arquivos confirmando timestamps UTC
alinhados ao minuto, ordem, ausência de duplicatas e conversão NY consistente; e
(c) fixtures de conversão antes/depois das transições DST e auditoria das âncoras
observacionais disponíveis por arquivo. **Default temporal proposto:** guardar
separadamente `e0_replay_status=matched|mismatch|unavailable` e
`source_clock_status=declared_only|independently_verified|contradicted`, com
`external_export_documentation=verified|unverified` e inventário de âncoras
`consistent|inconsistent|not_available|not_applicable`, fonte e cobertura.
Ausência de âncora/documentação, por si só, permite G1 e pesquisa G2–G3
**condicionais à declaração UTC+0/abertura M1**, nunca certificação independente.
Contradição observada na semântica UTC/M1, âncora independente incompatível ou
divergência E0 não explicada bloqueia G2; falta de dados é incerteza, não prova
de relógio incorreto. Replay compatível não muda `declared_only` para verificado.

**Regra única de upgrade `declared_only` → `independently_verified`:** exigir
**A e B**, por ativo/export/versão; G5 usa exatamente o mesmo predicado, nunca
“A ou B”.

**A — documentação da origem:** processo de exportação aplicável ao arquivo
concreto, com hash/versão, declarando UTC+0 sem DST, `<DATE> <TIME>` como abertura
(e não fechamento) M1, granularidade e calendário/feriados. O formato de colunas
semelhante a MT5 não prova UTC: exports MT5 frequentemente usam horário do servidor
do broker, portanto a documentação precisa identificar esse relógio.

**B — comparação temporal independente:** fonte sincronizada, independente do
mesmo export e de instrumento/base comparável, ou com equivalência temporal e de
preço previamente demonstrada. Pré-declarar janelas e denominador antes de observar
matches. Cobrir cada ano usado e pelo menos duas transições DST por ano; incluir
cash-open quando aplicável, fechamento/reabertura semanal para FX/XAUUSD e janelas
contínuas de UTC midnight/NY 09:30 para BTC. Exigir match de timestamps M1 em pelo
menos 95% das barras esperadas no universo pré-declarado **com offset zero exato**
após a conversão documentada; barras ausentes ficam no denominador. Avaliar também
offsets −1 e +1 minuto como diagnósticos obrigatórios.

**Regra de desempate entre offsets (R04-A):** séries M1 contínuas podem apresentar
correspondência perfeita em −1, 0 e +1 simultaneamente sem identificar abertura
versus fechamento. Por isso, o match de 95% no offset zero é necessário mas **não
suficiente**. Exigir adicionalmente evidência discriminante: (a) evento independente
identificável (ex.: abertura de leilão, halt de exchange, reabertura semanal) cujo
timestamp conhecido distinga os offsets; ou (b) alinhamento de conteúdo comparável
(OHLC) que produza match no offset zero e não nos alternativos. Definir melhoria
material antecipadamente como aumento absoluto de pelo menos **1 ponto percentual
e pelo menos 5 barras** na taxa de match, no mesmo denominador. Aplicar:

| Evidência | Estado |
|---|---|
| Offset zero confirmado por evento independente identificável | Elegível para verificação |
| Offset zero confirmado por alinhamento de conteúdo comparável que discrimine os offsets | Elegível para verificação |
| Empate entre offsets sem evidência discriminante | `declared_only` |
| Deslocamento sistemático sustentado por evidência independente | `contradicted` |
| Fonte independente indisponível | `declared_only` |

Se ±1 melhorar materialmente a correspondência e essa superioridade for confirmada
por discriminador independente, marcar `contradicted` e investigar abertura versus
fechamento. Melhoria material isolada em grade contínua, sem discriminador, não
escolhe offset nem promove verificação: manter `declared_only` e investigar.
Tolerância de um minuto não autentica M1.

A correspondência de OHLC é um diagnóstico **separado** da correspondência temporal.
Exigir igualdade de preços somente para mesmo instrumento/contrato/base, com
tolerância derivada da precisão documentada, nunca “quatro casas” universal. CFD
versus futuro ou feeds com bases distintas não podem ser reprovados temporalmente
só por preços diferentes; tampouco podem autenticar preço sem equivalência prévia.
Se não houver fonte temporal comparável, o ativo permanece `declared_only` e G5 fica
`blocked_time_provenance`; para BTC 24/7, não inventar sessão ou gap semanal.

Presença isolada de uma barra cash-open ou Sunday reopen não satisfaz B. Só achar
um timestamp esperado num feed quase contínuo não autentica timezone nem abertura/
fechamento. Fixtures sintéticas provam conversão, não proveniência. Ausência de A
ou B mantém `declared_only`; divergência relevante entre fontes marca `contradicted`.

**Exigência de flag em saídas G2–G3 sob `declared_only`:** todo arquivo de resultado
(manifesto, tabelas, relatórios, gráficos) deve conter campo/rodapé
`temporal_provenance: "declared_only"` e nota "Resultados condicionais à declaração
UTC+0/abertura M1 do export; não constituem validação independente do relógio de
origem." Runs com `independently_verified` omitem a nota. Sem A+B, G5 permanece
bloqueado; exceção futura exige nova decisão explícita e revisão versionada.

O relatório local inspecionado tem seis timestamps cash-open encontrados para
cada export de índices, 1/4 reaberturas GBPUSD encontradas e nenhuma âncora
BTCUSD/XAUUSD. São verificações de presença sob o relógio declarado, não prova
independente da semântica. Nenhum desses estados é promovido nesta revisão.

O estudo original e artefatos completos permanecem locais na árvore oficial:
`tools/aei004_event_study.py`, teste e diretório
`docs/forensics/evidence/aei004-event-study-2026-12-12/`.
Na implementação, portar explicitamente esses arquivos para a feature, conferir
hashes e reexecutar antes de atribuir resultados ao novo HEAD. Não substituir a
AEI-004 resumida da integração apagando AEI-005/006 ou a história da árvore oficial.

### Auditoria e calendários

Validar ordem, duplicatas, OHLC finito/positivo/coerente, alinhamento M1,
unidade temporal explícita, cobertura por minuto e por janela. Zero volume não
significa ausência de preço. Não preencher gaps nem agregar barras parciais.
Auditar separadamente âncoras observacionais inverno/verão e fixtures sintéticas
de fronteiras DST; nunca usar as últimas como autenticação dos exports.

- **Coorte de reprodução:** manter exatamente 60 minutos do range original e
  observação 15:59; gaps internos sinalizados como no estudo anterior.
- **Coorte primária negociável comum por ativo:** segunda–sexta, todas as barras
  de ambos os ranges (PRE: 08:12–09:11; OR15: 09:30–09:44) e todos os minutos de 09:30 a 15:59 NY
  observados, incluindo a barra que fecha às 16:00. Não exigir continuidade
  noturna nem lookback que o sinal primário não usa. Um minuto ausente em janela
  obrigatória exclui a sessão de todos os contrastes primários daquele ativo.
- A janela PRE 09:12–09:29 alimenta apenas a flag pré-abertura: se completa, flag
  `true`/`false`; se tiver gap, `unknown`, sem alterar elegibilidade ou consumir
  oportunidade. Sessões incompletas/censuradas são relatadas à parte, não viram
  zero, win/loss ou MTM inventado. Indicadores/lookbacks de G4 só podem invalidar
  setup daquela variante por warmup incompleto; não alteram a coorte G1–G3.
- Feriados/sessões reduzidas: manter na auditoria e na coorte primária quando
  satisfizerem as barras obrigatórias, marcando `calendar_unverified` quando não
  houver calendário versionado e fonte documentada; nunca inferir um feriado pela
  ausência de preço nem excluir silenciosamente. Uma exclusão só ocorre com
  calendário versionado. `calendar_unverified` bloqueia promoção/G5, mas não
  converte a sessão em zero nem remove a observação dos denominadores G1–G3.
  Não assumir que CFD segue CME.
- BTC: primária segunda–sexta para a hipótese NY; fins de semana e sete dias
  separados na sensibilidade e reprodução histórica, nunca misturados silenciosamente.
- Registrar sessões sem sinal, incompletas e censuradas. Sensibilidade usa todas
  as sessões com range válido, interrompendo caminho no primeiro gap inesperado;
  desfecho desconhecido não vira loss, win ou zero.
- Relatar como a coorte estrita altera anos/dias/regimes; confrontar limites de
  frequência contando censurados como sucesso/falha e cobertura da interseção.

Para G1–G3, nenhuma feature H1/H4, abertura 00:00 ou fechamento anterior é filtro
nem requisito de cobertura. Essas referências pertencem apenas a variantes/estratos
posteriores e exigem seu próprio warmup/estado `unavailable`.

M3/M5/M15 são agregações NY alinhadas à meia-noite local, intervalos fechados à
esquerda; exigem todos os M1 e só ficam disponíveis após o fechamento completo.
Contexto H1/H4 usa apenas barras fechadas, sem pivôs centralizados antecipados.

## 5. Experimentos simples obrigatórios

### Estudos de eventos (sem P&L)

`E0`: reprodução do range `[08:12,09:12)`, primeiro rompimento estrito em
`[09:30,16:00)`, extremo oposto em barra posterior até fechamento 16:00.
Preservar flags de 09:12–09:30 e ambiguidade na primeira barra atravessando ambos
os lados. Não alterar saídas/denominadores originais: a coorte histórica exige
60 minutos únicos do range e presença de 15:59, com gaps internos apenas
sinalizados; taxa direcional usa somente triggers `up`/`down` dessa coorte,
publicando `ambiguous`/`none` separadamente. Não interpretar a taxa como P&L.

**Divergência do oráculo descoberta na inspeção estática:** o script local
`DayState` (`aei004_event_study.py:109-130`) usa `high > range_high` e
`low < range_low`, inclusive para alcance posterior do extremo oposto, e retorna
sem testar desfecho na barra inicial. Já `report.json.protocol.opposite_touch`
descreve `low <= range_low` / `high >= range_high`. A discrepância não demonstra
divergência numérica nos CSVs, que não foram reprocessados, mas impede afirmar
equivalência semântica. **Default proposto:** preservar script/relatório/tabela
originais, congelar hashes e reconciliar versão executada, resultados e metadata
em artefato versionado de G1. Se a metadata estiver errada, publicar errata
separada e manter o original; se o código não for o gerador dos artefatos,
recuperar a versão correta ou manter `oracle_unreconciled`, bloqueando G2. Não
escolher silenciosamente entre descrição e código, nem permitir exceção ao replay.

**E0-strict proposto** (`same_trigger_bar_v1`): diagnóstico suplementar, não
substituto do replay e não trajetória de entrada. Mesma coorte/direção inicial
de E0, sem reentrada. Primeira barra com `high > H` e `low < L` continua
`ambiguous_first_break`. Em trigger unilateral de topo, se a própria barra tem
`low <= L` (ou, no fundo, `high >= H`), marcar `intrabar_order_unknown` e não
afirmar sucesso, mesmo se houver toque posterior. Sob trigger unilateral isso
identifica o caso de **igualdade** no extremo oposto, que o oráculo não conta
como segundo rompimento estrito; não é redefinição da barra bilateral.
Nas demais sessões direcionais, procurar apenas barras estritamente posteriores:
sucesso por `low <= L` após topo / `high >= H` após fundo; se caminho completo
sem toque, `not_reached`; primeiro gap inesperado antes do toque produz `censored`.
Se houver gap entre 09:30 e o trigger observado, prevalece
`censored_before_trigger`: a direção histórica E0 é preservada no replay, mas
não tratada como primeiro rompimento conhecido no diagnóstico strict.
Não declarar ambígua uma barra posterior só por conter os dois extremos: a
direção já existia, e não há ordem de trade inferida desse evento. Publicar
`reached`, `not_reached`, `intrabar_order_unknown`, `censored_after_trigger` e
`censored_before_trigger` em contagens separadas.

**Denominador E0-strict:** a coorte da taxa principal contém apenas sessões com
trigger unilateral E0 e caminho completo observado 09:30–15:59 sem gaps.
`ambiguous_first_break` e toda censura ficam em tabela própria, fora dessa taxa.
Na coorte completa, definir `R=reached`, `F=not_reached` e `U=intrabar_order_unknown`:

- **taxa principal sobre desfechos conhecidos** = `R/(R+F)`, `null` se `R+F=0`;
- **total identificável** = `R+F+U`;
- **limite inferior de identificação** = `R/(R+F+U)`;
- **limite superior de identificação** = `(R+U)/(R+F+U)`.

`U` não entra no denominador da taxa principal nem é convertido em sucesso/falha;
entra somente nos limites. Se `R+F+U=0`, taxa e limites são `null`. Fixture
obrigatória: R=6, F=2, U=2 publica taxa 75% e limites [60%,80%]. Trajetórias com
gaps não entram nesses três denominadores: publicar censura antes/depois do trigger,
último minuto observado e limites de frequência em tabela separada, sem misturar
censurados com `U`.

Comparar também na coorte completa comum
G1–G3; diferenças strict/E0 podem vir de igualdade e de cobertura, não de P&L.
O oráculo é o script e seus artefatos preservados na árvore oficial, disponível no
caminho local documentado em `tools/aei004_event_study.py` e
`docs/forensics/evidence/aei004-event-study-2026-12-12/`; a tabela diária e
`report.json` são os resultados canônicos a comparar, e os hashes desses arquivos
e do script entram no manifesto G1. O estudo usa UTC+0 sem ajuste de origem e
`America/New_York` com DST. G1 exige igualdade exata em datas, estados,
flags e contagens das linhas diárias; tolerância absoluta `1e-12` em floats e
agregados numéricos de E0. E0-strict é uma definição nova, validada por fixtures
próprias e comparação explícita com E0, não por igualdade com artefatos antigos
que não a contêm. Uma divergência não explicada em E0 bloqueia G2; diferenças
intencionais devem aparecer somente na saída strict versionada, nunca como
exceção silenciosa ao oráculo.

**E15 proposto:** range `[09:30,09:45)` com todos os 15 minutos únicos;
buscar primeira barra com `high > H` ou `low < L` em `[09:45,16:00)`.
Primeira violação bilateral é `ambiguous_first_break`; sem violação em caminho
completo, `no_trigger`. Trigger unilateral fixa direção; extremo oposto só em
barra posterior, com `low <= L` após topo / `high >= H` após fundo. Gap antes
de fixar a direção é `censored_before_trigger`; depois do trigger e antes do
toque é `censored_after_trigger`. Parar no primeiro gap inesperado: um toque
posterior ao gap não recupera o desfecho. Sem gap e sem toque até a M1 15:59
fechar às 16:00, `not_reached`. Igualdade oposta na barra do trigger recebe flag
de ordem desconhecida e diagnóstico `same_trigger_bar_v1` separado, como acima;
a série E15 principal mantém a busca somente em barras posteriores.

**Tabela de decisão E15 — primeira barra em [09:45,16:00):**

| Condição na barra | Estado | Consome oportunidade? | Busca posterior? |
|---|---|---|---|
| `high > H` E `low < L` (duas violações estritas) | `ambiguous_first_break` | Sim | Não |
| `high > H` E `low == L` (topo estrito, igualdade no fundo) | `trigger_up` + flag `same_trigger_bar_intrabar_order_unknown` | Sim | Sim, buscar `low <= L` em barras posteriores |
| `low < L` E `high == H` (fundo estrito, igualdade no topo) | `trigger_down` + flag `same_trigger_bar_intrabar_order_unknown` | Sim | Sim, buscar `high >= H` em barras posteriores |
| `high > H` E `low > L` (topo limpo) | `trigger_up` | Sim | Sim, buscar `low <= L` em barras posteriores |
| `low < L` E `high < H` (fundo limpo) | `trigger_down` | Sim | Sim, buscar `high >= H` em barras posteriores |
| `high <= H` E `low >= L` (sem violação estrita) | — | Não | Continuar próxima barra |

`ambiguous_first_break` é reservado a duas violações **estritas**. A igualdade no
extremo oposto na barra de um trigger unilateral não encerra a oportunidade nem
é contada como toque na série principal: apenas liga a flag de ordem intrabar
desconhecida e mantém a busca posterior. O diagnóstico `same_trigger_bar_v1`
publica esse subconjunto separadamente. Igualdade posterior do extremo oposto é
`reached`. Exemplo obrigatório: H=110, L=100, 09:45 high=111/low=100 e 09:46
high=108/low=99 produzem `trigger_up` com flag e depois `reached`, nunca
`ambiguous_first_break`.

Publicar contagens de datas observadas, ranges completos/incompletos, caminhos
completos, triggers por lado, ambíguos, sem trigger e censurados. Taxa principal
comparável = reached / (reached + not_reached), somente triggers direcionais
em sessões com range e caminho 09:45–15:59 completos; publicar cobertura e taxa
de trigger sobre essas sessões completas. Diagnóstico com caminhos parciais tem
denominador próprio e limites para censura, nunca mistura com a taxa principal.
Comparação pareada E0/E15 usa a interseção comum completa G1–G3 por ativo,
segunda–sexta; taxas históricas E0 com gaps e BTC sete dias permanecem separadas.
Não usar 50% como probabilidade nula universal: barreiras/distâncias/tempo diferem.

### Contratos negociáveis primários: seis por ativo

Dois ranges (`PRE=08:12–09:12`, `OR15=09:30–09:45`) × três sinais abaixo.
Uma oportunidade inicial por sessão/contrato; não tentar o segundo lado após
falha/expiração. Mesmas barras-fonte e motor de execução para todos.

| ID | Sinal e entrada (long/short espelhados) | Stop e alvo |
|---|---|---|
| F0 | Fade cego: primeira M1 que viola estritamente só o topo/fundo; ordem de mercado na próxima abertura M1, contra o rompimento, sem exigir retorno | Extremo adverso da barra de violação + buffer; alvo extremo oposto |
| F1 | SFP: após primeira violação, fechamento estritamente dentro do range até a terceira barra M1, incluindo a barra do sweep | Extremo mais adverso entre sweep e confirmação + buffer; alvo extremo oposto |
| C0 | Continuação: primeira M1 fechada estritamente fora do range na direção da primeira violação | Extremo oposto do range ± buffer; alvo 2R bruto |

Em F0/F1/C0, a primeira barra pós-início que excede apenas um extremo fixa a
direção. Se a primeira barra que viola o range cruza ambos os extremos, marca
`ambiguous_first_break`, consome a oportunidade única e não há reentrada naquela
sessão. Depois de uma direção unilateral fixada, uma violação subsequente do
extremo oposto de C0 é `invalidated_opposite`, conforme regra abaixo, não uma nova
escolha direcional.

Para F0, o toque exato do alvo na própria barra do sweep também invalida a
operação antes da abertura seguinte: em um sweep de topo, `low == range_low`
recebe o mesmo cancelamento da regra de alvo de F1; no espelho, `high ==
range_high`. Uma violação estrita do extremo oposto na mesma primeira barra já é
`ambiguous_first_break`.

Para PRE, gatilhos a partir de 09:30; para OR15, a partir de 09:45. A busca
começa na barra indicada e considera a primeira barra cujo high/low viola o
limite, mesmo se o movimento iniciou antes da janela; violação PRE pré-09:30
apenas registra flag, não consome a oportunidade. Último
fechamento de sinal antes de 10:30, entrada estritamente antes de 10:30 NY;
fecha posição no fechamento da M1 15:59. E0 mantém seu horizonte 16:00 mesmo
quando o contrato negociável restringe a entrada. Violação PRE pré-09:30 é flag,
não exclusão primária; exclusão entra como ablação declarada.

F1 é uma máquina de estados por fechamento: barra 1 é a barra do sweep; qualquer
primeiro close estritamente dentro do range entre barras 1–3 confirma imediatamente,
inclusive na barra 1. Closes fora, mesmo repetidos na direção do sweep, não
cancelam nem reiniciam o relógio. Sem retorno até o close da barra 3, expira.
Se o extremo oposto-alvo for tocado em qualquer barra do sweep até a confirmação,
inclusive na própria barra de confirmação, cancela-se o setup sem crédito de trade;
OHLC não permite inferir ordem intrabar. Confirmação válida agenda mercado na
abertura da M1 seguinte, nunca na barra conhecida só ao close.

C0 trava a direção no primeiro rompimento unilateral. Enquanto aguarda o primeiro
close fora do range nessa direção, um toque estrito além do extremo oposto invalida
e consome a oportunidade (`invalidated_opposite`); um close dentro do range, sem
romper o extremo oposto, não cancela por si só. A confirmação e o fill precisam
ocorrer estritamente antes de 10:30. F0/C0 sem sinal/fill válido são
`no_signal`/`expired`; entrada inválida por gap não recebe trade.
Se uma única barra pós-sweep de C0 violar estritamente o extremo oposto e também
fechar fora na direção original, prevalece `invalidated_opposite`, antes de
qualquer confirmação de continuação.

## 6. Variantes estruturais, em fase posterior

Não fazer produto cartesiano de filtros/entradas/gestões. Começar em OR15/M1,
mesmas regras de primeiro sweep, cutoff, stop e alvo de F1. Cada variante tem ID
e versão separados; o nome não afirma reprodução de autor/curso específico.

### S1 — Sweep + MSS + displacement + FVG

- Requer F1. No sweep, congelar último pivot interno oposto conhecido: pivot
  estrito com duas barras de cada lado, confirmado **antes** da barra do sweep,
  dentro das últimas 30 M1; empates não são pivôs. Sem pivot, `no_structure`.
- MSS short: fechamento posterior abaixo desse fundo; long espelhado. Não
  procurar pivot futuro nem mover retroativamente o nível de referência.
- A confirmação F1 deve ocorrer estritamente antes da MSS: `t_F1 < t_MSS`.
  A mesma barra não pode simultaneamente confirmar F1 e MSS. A formação
  estrutural começa no primeiro close F1 válido e termina no cutoff 10:30 NY
  (sem limite adicional de barras). Se MSS/FVG ainda não completaram com tempo
  de ativar ordem antes do cutoff, `expired`, sem entrada.
- Displacement: corpo >= 1,5 × ATR14 anterior, fechamento no quarto direcional
  da amplitude da barra; ATR Wilder sobre barras completas e contíguas.
- FVG baixista de três barras completas: `high[i] < low[i-2]`, middle bearish
  e atende displacement; gap >= 0,10 × ATR14 pré-middle. Alta espelhada.
- A barra middle do FVG é o displacement e fecha com/apos MSS; a terceira barra
  completa o padrão. Escolher o primeiro FVG válido após F1; sua zona só é
  conhecida no close da terceira barra. Ativar limite CE=50% na barra seguinte
  à conclusão do FVG (não esperar uma terceira barra de F1 se a confirmação F1
  ocorreu antes). O limite expira após cinco M1 ou 10:30, o que ocorrer primeiro.
- Depois da confirmação F1, tocar o extremo oposto-alvo em qualquer barra antes
  da barra de fill cancela o setup pendente. Na própria barra de fill, aplica-se
  a política de ordem limite da Seção 7: fill+SL se também tocar o stop e nenhum
  TP é creditado quando apenas o alvo for tocado sem ordem temporal demonstrável;
  a ambiguidade e os cenários alternativos permanecem publicados.
- O stop é congelado no extremo adverso bruto mais extremo entre o sweep e a
  confirmação F1, acrescido do buffer declarado, e nunca é alargado depois. Um
  novo extremo adverso pós-F1, antes do fill, compara o high/low bruto contra o
  extremo congelado **sem o buffer**; qualquer violação estrita cancela S1, sem
  mover o stop. Isso inclui a barra que completa a estrutura e torna a ordem
  conhecida no close. Alvo é o extremo oposto.

**Pendências explícitas de G4 (não bloqueiam o desenho G1–G3):** antes de
implementar S1/S2, congelar em revisão própria a inclusão das bordas da janela
de pivot/OB, seed/warmup ATR Wilder e comportamento ATR/range zero, igualdade
nos quartis/FVG/CE, contagem inclusiva das cinco barras de validade e destino
da posição após TP não creditado na barra do fill. Requerem fixtures
adversariais e aprovação da revisão G4; aprovação deste desenho não congela
essas microbordas nem autoriza escolhas silenciosas no código.

### S2 — Mesma confirmação, reteste do OB

Mesmo S1 até MSS, mas dispensa FVG. Em S2, a própria barra MSS precisa também
satisfazer displacement; um displacement posterior a uma MSS que não o satisfaça
não é aceito na v1. O primeiro MSS/displacement válido após F1 define a barra de
referência. OB é o último candle de cor oposta entre o sweep e essa barra,
estritamente anterior ao displacement e dentro do máximo de dez barras de busca;
doji não conta. Se não houver OB válido, `no_structure`. Zona = high/low completo
dessa barra; entrada limite no meio, mesma validade, regra de alvo pré-fill,
stop e alvo de S1. Não usar OB retrospectivo “mais bonito”. Comparar
separadamente com S1, sem escolher um por trade.

### I1 — iFVG + CISD

Para sweep de topo: primeiro FVG altista completo, criado no máximo dez M1 antes
do sweep; as três barras devem abrir às 09:45 ou depois e o close de conclusão
deve estar disponível até a abertura da barra do sweep. Portanto,
sweeps anteriores a 09:48 podem ser `no_prior_fvg`; não se usam barras parciais.
Congelar zona e exigir que nenhuma barra pré-sweep tenha fechado abaixo da borda
inferior. CISD: nível = abertura do primeiro candle da sequência consecutiva
altista terminando na barra do sweep; se a barra do sweep é bearish, usar a
sequência que termina na barra imediatamente anterior. Sem sequência, `no_cisd`.
Até cinco M1 contando a barra do sweep, a confirmação exige um único close que
fique abaixo da borda inferior e do nível CISD; condições em closes separados não
se combinam. Pode confirmar no close do próprio sweep. Entrada mercado na M1
seguinte; stop extremo adverso até confirmação + buffer, alvo extremo oposto.
Fundo espelhado. Reteste de iFVG fica fora da v1.

### J1 — Judas pré-abertura

Uma definição testável, não “viés diário” discricionário: range `[08:30,09:30)`;
referência midnight = abertura da M1 00:00 NY observada. Antes de 09:30, comparar
fechamento 09:29 com midnight; short só se acima, long só se abaixo, igualdade
sem viés. Sweep oposto ao viés proposto: short varre topo, long varre fundo;
retorno F1 até 3 M1; sinal/fill antes de 10:00, stop sweep, alvo extremo oposto.
London range e Silver Bullet não entram como alternativas silenciosas. Este viés
é uma hipótese operacional, não equivalência certificada ao Judas de terceiros.

### T1 — SMT causal NAS100-equivalent × US500-equivalent

Somente os dois exports, cada execução atribuída ao ativo que varreu. Aplicar
F1/OR15 se, no fechamento da barra do sweep, o outro índice ainda não tiver
violado seu próprio extremo correspondente desde 09:45. Exigir todos os M1
sincronizados de ambos até confirmação. Se o parceiro romper antes da entrada,
cancelar. Ausência de barra não é divergência. Não usar futuros NQ/ES, lead-lag
otimizado ou tolerância temporal escolhida retrospectivamente. Sem pooling de P&L.

### O1 — Absorção / footprint / delta

**Não testável com os CSVs atuais.** Formalização futura requer negócios com lado
agressor, quotes/depth, relógio sincronizado, contrato/roll de futuros e definição
prévia de delta/absorção. Tick volume ou OHLC não serão substitutos. VWAP real
também não será calculada de tick volume; midpoint e alvos em R bastam na v1.

## 7. Simulação e economia

### Sequência e causalidade

Cada barra: ativar ordens já conhecidas → avaliar fills/saídas intrabar → fechar
barra → atualizar contexto/sinais → agendar ordens futuras. Uma decisão em close
jamais usa high/low dessa mesma barra para preencher sua nova ordem.

- Mercado: próxima abertura M1 exata; barra ausente cancela entrada, não espera
  indefinidamente até aparecer preço melhor.
- Stop buffer primário = 0,01 × amplitude do range; declarar unidade de preço.
  Grade/tick de preço exige metadado verificado; sem ele é modelo contínuo
  explicitamente marcado, não simulador de ordens do broker.
- Rejeitar entrada fora do stop/alvo válido ou com risco não positivo; não
  recalcular alvo 2R usando preço futuro. C0 fixa alvo após fill usando risco inicial.
- SL/TP na mesma barra: `sl_first`, flag de ambiguidade e sensibilidade `tp_first`.
- Gap além do stop: saída na abertura adversa; gap além do alvo: no alvo, sem bônus.
  São políticas de simulação, não trajetórias comprovadas por OHLC.
- G1–G3 implementam e validam apenas entrada a mercado, SL/TP, gaps e
  `SESSION_CLOSE`; não implementar motor de ordens limite na primeira entrega.
  Contrato futuro de G4: qualquer toque do alvo antes da barra de fill cancela a
  ordem limite pendente; na barra de fill, toque permite fill no nível sem melhoria favorável;
  se barra de fill também toca SL, assumir fill+SL. Se só toca TP, não creditar
  TP naquela barra sem ordem temporal demonstrável; manter flag e cenários
  alternativos. G4 deve testar essa execução em nova versão antes de S1/S2.
- Um trade por dia/contrato, sem pirâmide, parcial, trailing, BE, martingale ou
  tentativa de recuperar loss. Limites de prop firm não são modelados na v1.

`SESSION_CLOSE` é saída planejada de estratégia no fechamento 15:59, conta no
resultado. Não confundir com `END` artificial: dataset interrompido é censurado/
open e permanece fora de W/L; gaps não recebem fill inventado. Publicar também
MTM/sensibilidade e vida do trade. Não omitir sistematicamente perdas pelo timeout.

O DD MTM primário em R é calculado nos fechamentos de cada M1 enquanto a posição
está aberta, incluindo o ponto de entrada e a saída efetiva quando conhecida;
`SESSION_CLOSE` entra como saída. A pior excursão adversa intrabar é publicada
separadamente como `dd_adverse_intrabar_r`/MAE e não substitui o DD MTM primário.
Publicar também o DD da curva de trades fechados em ordem cronológica, incluindo
`SESSION_CLOSE` e excluindo `END`, posições abertas, cancelamentos e censuras.

**Default DD proposto:** curva aditiva inicia em 0R; em cada instante, resultado
realizado acumulado mais P&L não realizado da posição sobre o risco inicial,
sem dupla contagem ao sair. A entrada acrescenta ponto de 0R incremental bruto;
no net, debitar apenas custos efetivamente atribuídos àquele instante pelo
cenário documentado. Registrar saída efetiva antes de qualquer marcação de close
da mesma barra; se saiu intrabar, não marcar posição como ainda aberta no close.
Drawdown = máximo histórico acumulado da curva menos valor corrente; máximo
drawdown é o maior desses valores não negativos, incluindo origem 0R.
Empates de timestamp seguem a sequência causal da Seção 7. O plano deve fornecer
fixtures de entrada/saída na mesma M1, gap, `SESSION_CLOSE`, curva sempre negativa
e censura sem inventar equity posterior ao último preço observado.

### Custos, unidade e preços

Primeiro calcular `gross_r = side*(exit-entry)/abs(entry-stop_initial)` e MFE/MAE
na mesma unidade. Risco inicial nominal fixo de 1R; curva aditiva em R, sem CAGR,
saldo financeiro, alavancagem, lote mínimo ou Sharpe monetário fictícios.

Todos os cenários declaram spread round-trip, slippage por lado, comissão
round-trip e financiamento, unidade e evidência por fonte/ativo/período. Zero
somente como `gross_only` diagnóstico. Comissões monetárias não são convertidas
em pontos sem contrato verificado. Base bid/ask/last/unknown vem do export,
não do nome do símbolo. Metadado atual Pepperstone não certifica Dukascopy histórico.

Sem base de preço, tick/point ou custos verificados, publicar líquido `null` com
motivo; permitir sensibilidade **hipotética** em débitos de R (0/0,05/0,10/0,20 R
por round-trip), sem apresentá-la como custo real. Calcular custo de equilíbrio.
Net de ranking exige cenário documentado por ativo e stress 2×, congelados antes
da comparação. Nenhum candidato a paper enquanto o gate econômico estiver aberto.

Não impor piso adicional de risco além de `risk > 0`; preço contínuo sem tick
verificado é limitação explícita, não autorização para paper. Publicar caudas e
E[R] bruta completa; sensibilidade descritiva adicional remove `ceil(1% × n)` dos
maiores `|gross_r|` por ativo×range×variante×janela; em empate, remove primeiro a
sessão de data mais antiga, usando data ISO ascendente como desempate determinístico.
Isso não altera resultados primários, p-valores ou gates. Além da grade fixa em R,
reportar débitos
hipotéticos round-trip de 0%, 0,05%, 0,10%, 0,25% e 0,50% da amplitude do range,
convertidos trade a trade para R por `cost_R = fraction × range_width / initial_risk`.
Publicar cenários lado a lado e custo de equilíbrio; são sensibilidades, não
estimativa de spread/comissão/slippage do feed.

Custos pós-fill são aproximação e não mudam disparo de SL/TP; quando houver quotes,
adicionar motor bid/ask como nova versão. Não afirmar fidelidade de execução net
a partir apenas de um débito. Intraday não implica custo de financiamento zero:
essa convenção também precisa ser explícita e validada por contrato.

## 8. Protocolo estatístico e busca controlada

### Separação temporal honesta

Todos os cinco anos participaram de E0 exploratório. Portanto, não existe holdout
virgem retrospectivo neste acervo. Congelar v1 antes de novos P&Ls e usar:

- desenvolvimento/commissioning do protocolo e do código (sem tuning de retorno):
  2022-01-01 a 2023-12-31 NY;
- avaliação retrospectiva fora de desenvolvimento: 2024-01-01 a 2026-12-31,
  interrompida no último dia completo disponível; reportar 2024, 2025 e 2026
  separadamente como janelas walk-forward fixas e também o conjunto pareado 2024–26;
- 2021 parcial: auditoria/warmup, fora dos resultados principais.

Nenhum ajuste de parâmetro entre essas janelas na v1. Se houver ajuste, criar v2,
registrar todo o histórico e não reutilizar 2026 como teste confirmatório.
Contexto anterior é permitido se causal; posições não atravessam sessão/partição.
Reamostragem sempre respeita fronteiras temporais. Evidência prospectiva requer
novos dados posteriores ao congelamento e aprovação humana; não agendar coleta.
2022–23 serve para estabilizar contrato, fixtures, cobertura e bugs de causalidade,
não para selecionar estratégia; resultados de trade dessa janela não sustentam
os testes confirmatórios nem os gates de candidato.

### Controles e comparação incremental

- Sem-trade = zero por sessão elegível, referência econômica explícita, não teste
  de 50% de win rate.
- F0 vs F1: mesma primeira violação e universo de oportunidade; reportar tanto
  R/trade quanto R/sessão com zero **só para sessão elegível sem trade**.
- C0 é alternativa simples de continuação, não controle de saída equiparada;
  difere em alvo/stop, logo não isola sozinho o valor da direção.
- Controle adicional pareado: para cada F1-OR15 confirmado, usar a mesma próxima
  abertura M1 como preço de entrada. Medir `d_sl = abs(open_entry - stop_F1)` e
  `d_tp = abs(target_F1 - open_entry)` usando níveis F1 já congelados; no controle
  oposto, pôr SL/TP nas mesmas distâncias absolutas a partir dessa abertura.
  Assim os tamanhos são conhecidos no instante do fill e não ancorados no close
  anterior. Se o fill F1 for rejeitado por gap/invalidez, suprimir também o controle
  para preservar o par 1:1. Mesmo custo/gap/saída, uma execução por lado; não é
  portfólio nem teste de direção não enviesado por seleção de fill.
- S1/S2/I1/T1 vs F1: ganho marginal por sessão e custo de cobertura/fills perdidos;
  datas comuns e universo total publicados. Comparar contra F1 no subconjunto
  selecionado e no universo completo para revelar seleção, sem chamar associação
  de causalidade.
- E0/E15: reportar toque, double break, continuação a uma largura de range,
  tempo até eventos e ambos os lados na mesma barra; sem inferir P&L deles.

### Incerteza e múltiplas comparações

Unidade de reamostragem = blocos não sobrepostos de semanas-calendário NY
contíguas, iniciadas na segunda-feira, dentro do mesmo ativo e partição,
preservando dias sem trade e dependência entre variantes. As semanas nas bordas
são recortadas pela partição; grupos de `k` semanas são formados em ordem
cronológica e o residual final, menor que `k`, é mantido como bloco mais curto.
Não há circularidade, padding, mistura entre partições ou descarte silencioso do
residual. A mesma sequência de índices é aplicada aos dois lados de cada contraste
pareado. **Não concatenar observações até N nem truncar blocos**: essa regra da
rev1 foi retirada porque desloca a distribuição com blocos desiguais.

**Método primário proposto (`ny_week_blocks_ht_v1`).** Para cada ano `y`, ordenar
os `B_y` blocos não vazios pela primeira data NY. No bloco `j`, `n_yj` é o número
de sessões elegíveis observadas, incluindo zero-trades; `S_yj = Σ_i d_yi` é a soma
das diferenças pareadas (ou dos R do candidato para seu IC), e `N_y = Σ_j n_yj`.
Em cada réplica, sortear **exatamente `B_y` blocos com reposição e probabilidade
uniforme `1/B_y`**. Com os índices sorteados `J_1,...,J_B`, calcular o estimador
de Horvitz–Thompson com denominador original fixo:

`T*_y = (1/N_y) × Σ_b S_y,J_b`.

Não usar o número reamostrado de sessões como denominador. Como cada bloco tem a
mesma probabilidade e há `B_y` sorteios, `E[T*_y] = (1/N_y)Σ_j S_yj = T_y`, inclusive
com residual curto. Na partição combinada 2024–26, usar geradores anuais
independentes e `T* = Σ_y (N_y/N)T*_y`, com `N = Σ_y N_y`; os pesos anuais são os
originais e a estatística continua sendo por sessão, não média simples de médias
anuais. Em 2022/23, aplicar as mesmas fronteiras anuais.

**Contraexemplo obrigatório da rev1:** blocos A=[+1,+1] e B=[−2], `B_y=2`, `N_y=3`.
O método antigo produzia média bootstrap esperada `8/27` sob dados centrados. No
método HT, as quatro sequências equiprováveis AA, AB, BA, BB produzem
`4/3, 0, 0, −4/3`; sua esperança é zero. Uma fixture exata deve enumerar esses casos
e falhar se houver concatenação, truncamento ou denominador reamostrado.

**Sensibilidade PPS (`ny_week_blocks_pps_v1`, nunca primária após resultados):**
sortear `B_y` blocos com `p_yj=n_yj/N_y` e calcular
`T*_y=(1/B_y)Σ_b(S_y,J_b/n_y,J_b)`, isto é, a média das médias dos blocos sorteados.
Também tem esperança `T_y`; não concatena nem trunca. Publicar sensibilidades de
1/8 semanas para ambos os esquemas. Nenhuma sensibilidade substitui o primário por
produzir p-valor ou IC mais favorável.

**Calibração antes de qualquer inferência.** Em G3, antes de ler contrastes de
P&L, validar em dados sintéticos, sem usar os exports: (1) a fixture exata acima;
(2) blocos iguais e desiguais, incluindo residual de uma sessão; (3) contagens de
`B_y` 5, 13, 26 e 52; (4) erros iid normais, AR(1) com φ=0,5 dentro dos blocos,
heteroscedasticidade por bloco e cauda Student-t com 3 graus de liberdade. Usar
5.000 experimentos externos e 2.000 réplicas internas por experimento, seeds
independentes registradas. Para cada cenário aplicável com pelo menos 13 blocos
por ano necessário, medir e publicar **separadamente**:
- a cobertura do IC95% da estatística **combinada**;
- a cobertura do IC95% da estatística **anual** utilizada por `ci_net_2026`.

Ambas devem permanecer em `[0,93;0,97]`. O erro tipo I bilateral do teste primário
combinado deve permanecer em `[0,03;0,07]`. Com menos de 13 blocos, reportar
`small_block_count` e não usar inferência para gate. A falha de **qualquer**
critério obrigatório produz `uncalibrated_bootstrap`, restringindo os resultados a
efeitos descritivos e impedindo promoção. Mudar o método exige nova versão e
aprovação humana. A calibração valida o procedimento nos cenários declarados, não
prova calibração nos seis ativos reais.

Bootstrap com 10.000 réplicas e blocos de 4 semanas. **RNG:** NumPy
`Generator(PCG64DXSM(seed))`. Seed-base 4004 é apenas namespace, nunca a seed
final de todas as chamadas. Gerar string ASCII exata
`4004|asset|partition|statistic_id|block_weeks|purpose`, sem espaços/newline;
`block_weeks` decimal sem zeros à esquerda. `purpose` é **um único valor da enum
fechada** `null_p`, `ci` ou `ci_net_2026`; nenhum campo contém `|` e a string tem
exatamente cinco separadores. `partition` é o ano efetivamente reamostrado;
`statistic_id` reúne contraste/candidato, cenário, política intrabar e esquema de
amostragem em quatro subcomponentes separados por `_`. Calcular SHA-256 dos bytes
ASCII e converter os primeiros 16 bytes, unsigned big-endian, em inteiro de 128
bits para `PCG64DXSM`. Criar gerador independente por chave, sem reseed entre as
réplicas 0–9999; para partição combinada, juntar a réplica de mesmo índice de cada
ano. Não usar `hash()` nem sequência dependente da ordem dos contrastes. Fixtures
golden guardam entrada ASCII, digest completo, seed final, versões Python/NumPy e
as primeiras sequências de índices para cada valor de `purpose`.

Menos de dois blocos não vazios produz `insufficient_blocks` no output daquele
ano/estatística; de dois a doze produz `small_block_count`. Ambos bloqueiam o uso
inferencial em gate: efeitos podem ser descritos, mas p calculado/IC de gate são
`null` e a hipótese recebe p conservador 1 no Holm. Um IC anual depende apenas dos
blocos daquele ano; o IC combinado exige todos os anos da partição. O combinado
herda `insufficient_blocks` se qualquer ano necessário tiver menos de dois blocos
e `small_block_count` se qualquer ano necessário tiver menos de 13, ainda que a
soma dos blocos anuais seja grande. Em particular, `ci_net_2026` falha por qualquer
desses estados em 2026, independentemente de 2024/25.

`degenerate_variance` também é avaliado **na unidade efetivamente reamostrada**,
não apenas nas observações diárias. Para a estatística anual, variância nula das
somas `S_yj` relevantes produz esse estado; para a combinada, distribuição
constante da estatística ponderada (equivalentemente, degeneração em todos os
componentes anuais independentes) produz o mesmo estado. No teste nulo, inspecionar
as somas **após o centramento global**; no IC, inspecionar as somas não centradas
e a distribuição bootstrap do intervalo. Uma distribuição bootstrap constante não
fornece IC utilizável como gate. Em qualquer caso: p calculado `null`, p de gate 1
no Holm, IC/promoção bloqueados e motivo publicado; nunca aplicar a fórmula de p
como se houvesse variabilidade estimável. Wilson é somente descritivo. Não
reamostrar trades como observações independentes.

Manifesto versionado enumera hipóteses e contrastes **antes de qualquer P&L**.
Primárias confirmatórias: F1-PRE vs F0-PRE, F1-OR15 vs F0-OR15 e F1-OR15 vs
controle espelhado, por ativo (18 no total), no conjunto retrospectivo comum
2024–2026 fora do desenvolvimento. Estatística = diferença pareada de `gross R`
por sessão elegível (`sl_first`); sessões elegíveis sem posição (`no_signal`,
expiração, cancelamento, ambiguidade ou ordem não preenchida) contribuem zero.
Long/short agrupados na família primária; resultados por direção são secundários.
Usar a mesma coorte comum de cobertura por ativo para os três contrastes; o
controle espelhado contribui zero junto com F1 nas sessões sem fill F1 válido.
Aplicar Holm global bilateral nesses 18 testes, alpha 0,05. O procedimento é
**per-contrast**: cada contraste executa sua própria reamostragem pareada e os 18
p-valores resultantes são ajustados conjuntamente por Holm. Com custos históricos
não verificados, não testar hipótese primária sobre líquido nem usar débito
hipotético no Holm: `hypothetical_net` é descritivo. Não repetir depois o mesmo
teste confirmatório nas mesmas datas com custos tardios; uma família líquida nova
exige protocolo/versionamento e dados prospectivos ou será exploratória, sem
reutilizar alpha. Gates econômicos continuam bloqueados até custos documentados.

Essa escolha é conservadora: como F1 opera menos que F0, um contraste em `gross R`
pode reprovar F1 mesmo que uma vantagem líquida posterior decorra de menor
frequência/custo. Isso não prova ausência de vantagem líquida nem autoriza repetir
post hoc o contraste em `net R` nas mesmas datas.

Publicar efeito, denominador, IC bruto e p ajustado somente após calibração. Para
H0: média da diferença pareada por sessão = 0, centrar cada observação da partição
pela média global observada antes de formar `S_yj`; não centrar por ano. Aplicar o
mesmo HT aos valores centrados e usar
`(1 + número de |T*_boot| >= |T_observado|)/(10.000 + 1)`, finalidade `null_p`.
O centramento global implica esperança zero da estatística HT sob reamostragem.
IC95% descritivo usa quantis 0,025/0,975 (`numpy.quantile`, `method="linear"`) do
HT não centrado, finalidade `ci`; não é ajustado para multiplicidade. Guardar
métricas anuais separadas; os gates por janela não são testes Holm adicionais.

Fases estruturais têm família secundária separada, declarada antecipadamente;
resultados exploratórios não herdam significância das primárias. Toda tentativa
de parâmetro/gestão, inclusive descartada, entra no inventário de busca.

Na v1, F1 é o único candidato de reversão; F0 é o baseline cego, C0 é controle
de continuação e o controle espelhado é controle direcional, não candidatos de
promoção. “Contraste favorável” significa efeito bruto pareado positivo e p de
Holm bilateral < 0,05, sem inverter o lado depois de observar os dados. O gate
econômico só pode ser avaliado quando o cenário net base e o stress 2× tiverem
custos documentados por ativo/período; sensibilidades hipotéticas nunca satisfazem
esse requisito. Variantes estruturais só podem ser candidatas após sua família
secundária e nova validação prospectiva, conforme G4/G5.

**Mapeamento proposto e fixo do gate primário:** F1-PRE exige
F1-PRE−F0-PRE favorável; F1-OR15 exige **ambos** F1-OR15−F0-OR15 e
F1-OR15−controle espelhado favoráveis, cada um com efeito positivo e p de Holm
global <0,05. Não basta o melhor dos dois, não combinar seus p-valores e não
trocar o contraste por direção/ano após observar resultados. Esse gate
conservador pode rejeitar candidato com vantagem apenas sobre um controle;
não equivale a prova de prejuízo nem autoriza relaxamento retrospectivo.

### Sensibilidade limitada (sem cruzamentos automáticos)

Somente F1-OR15 recebe ablações uma de cada vez: M3/M5, confirmação 1 vs 3 barras,
cutoff 11:00, alvo midpoint/2R, buffer 0 vs 1% do range, exclusão PRE não se aplica
a OR15 (essa ablação só em F1-PRE). Regimes de largura/ATR e contexto H1 são
primeiro estratos descritivos; qualquer filtro vencedor vira nova hipótese.
Macro 10:00, gaps, range estreito/largo e H1/H4 são investigados com features
conhecidas na decisão. Dados de notícias precisam horário histórico e fonte;
sem eles, marcar `not_evaluated`, não remover a posteriori os dias perdedores.

### Métricas e gates

Por ativo/range/variante/janela/direção: sessões elegíveis/excluídas, oportunidades,
trades, cancelamentos, fill rate, W/L/BE, frequência de alvo, E[R] bruto/líquido,
R por sessão, PF com estado, DD MTM em R, tempo de recuperação, MAE/MFE,
exposição, caudas e sequências de losses. Publicar ano/trimestre, weekdays e BTC
weekend separado. Sem média conjunta entre ativos, ranking cross-feed ou seleção
por PF apenas. Falhas e métricas indefinidas não são zeros.

Para **propor revisão de candidato**, não promover automaticamente:

1. Causalidade, cobertura/calendário e execução aprovadas; ausência de resultado
   sustentado só pelo cenário intrabar otimista.
2. Cenário net base e 2× custos documentados; E[R] líquido positivo no 2×.
3. Em cada candidato isolado `ativo × range × variante/versão` (long/short
   agrupados): ao menos 100 trades fechados retrospectivos fora de desenvolvimento,
   30 deles em 2026 e trades em pelo menos 30 semanas distintas; **bootstrap HT uniforme** com blocos de 4 semanas NY, denominador original fixo, IC95% bootstrap de R líquido por sessão em 2026 com limite inferior >0, no cenário net base documentado (`sl_first`). **Default proposto:** mesma coorte elegível de 2026, zeros somente sem posição, bootstrap uniforme (não PPS) 10.000 réplicas, 4 semanas, quantis lineares 0,025/0,975, finalidade `ci_net_2026`, ID contendo ativo/range/versão/cenário. Publicar sensibilidades 1/8 semanas e uniforme separadas; não substituir o IC principal por uma favorável. Isso é piso de evidência, não garantia de poder estatístico. **Sem custos verificados ou com `insufficient_blocks`/`degenerate_variance`, o gate não é satisfeito.** O gate `ci_net_2026` exige pelo menos 13 blocos não vaziosos em 2026; em combinação, cada ano da partição 2024–26 precisa de 13 blocos para inferência, caso contrário `small_block_count` é reportado e o gate não é satisfeito. A calibração em G3 inclui: (1) a fixture exata de blocos A=[+1,+1], B=[−2]; (2) contagens de blocos de 5, 13, 26 e 52; (3) cenários iid, AR(1) φ=0,5, heteroscedasticidade e Student-t3 com 5.000 experimentos externos e 2.000 réplicas internas por experimento, seeds independentes registradas; (4) para cenários com ≥13 blocos por ano necessário, exigir erro tipo I bilateral em `[0,03;0,07]` e cobertura do IC95% em `[0,93;0,97]` **separadamente para a estatística combinada e para a anual `ci_net_2026`**, conforme a Seção 8; com menos de 13, reportar `small_block_count` e não usar inferência para gate. Se qualquer critério obrigatório falhar, todos os p-valores/ICs ficam `uncalibrated_bootstrap`, somente efeitos descritivos são publicados e nenhum candidato passa; mudar o método exige nova versão e aprovação humana. O bootstrap uniformemente ponderado garante E[T*_y]=média original; alternativa PPS é sensibilidade somente após validação de erro tipo I e cobertura com blocos desiguais.
4. Mapeamento primário acima satisfeito: PRE exige seu contraste único; OR15
   exige ambos, cada qual com Holm global <0,05 e efeito positivo; candidatos
   estruturais exigem sua família secundária e nova validação prospectiva.
5. R líquido médio por sessão positivo em pelo menos duas das três janelas
   2024/2025/2026 e estudo de concentração por ano/direção/custos; falha não prova
   estratégia prejudicial. Nenhum limiar é satisfeito por pooling entre ativos,
   ranges ou versões.
6. Proposta de benefício incremental mínimo, risco/DD tolerável, contrato/feed,
   duração e regras de interrupção de paper aprovadas **pelo operador antes** de
   iniciar paper. Esses limites financeiros não são inferidos pelo assistente.

## 9. Arquitetura, artefatos e fases

Fluxo: CSV read-only → manifesto/auditoria → sessões/features causais → eventos
e estados de estratégia → execução única → custos/cenários → avaliação → relatório.

Pacote dedicado puro com módulos pequenos para dados, sessões, sinais, execução e
estatística. CLI offline explícita; sem registro automático no runtime. Reutilizar
hashing/envelopes/testes do projeto e utilitários research compatíveis. Streaming
por arquivo/dia, cache por hash e uma série de cada vez; SMT usa join temporal
apenas dos dois índices. Não carregar seis históricos simultaneamente por padrão.
O plano separado de G1--G3 deverá fechar os módulos/interfaces em
`services/orb_research/` e `tools/`, o mapeamento de campos/nulabilidades para
`services/backtest_contract.py` e `services/research/`, os schemas versionados
dos artefatos, a assinatura/flags/códigos de saída da CLI e a suíte de fixtures
adversariais. Essas decisões de implementação não ficam implícitas no código nem
autorizam criar produto antes da aprovação do desenho e do plano.

Artefatos por run: manifesto/protocolo com hash e versões, auditoria de cobertura,
eventos diários, log de transições com tempos de disponibilidade, trades, ordens
canceladas, curvas MTM, contrastes/ICs, inventário de tentativas e relatório legível.
Dados brutos locais não publicados: instruções de reprodução, hashes e limitação
de acesso sempre presentes. Não sobrescrever run existente com hash diferente.
`source=local_csv` não vira `fake`/`live`; sem registrar no índice operacional.

### Fases com gates explícitos

- **G0 — desenho/plano:** aprovação deste doc cobre as definições numéricas e
  metodológicas aqui registradas, incluindo defaults propostos, salvo pendências
  G4 explicitamente reservadas; autorizar a edição desta proposta não constitui
  essa aprovação. Só depois do aceite humano final redigir o plano G1–G3;
  aprovação do plano cobre sua tradução de
  implementação. Resolver pré-condições de consolidação antes de merge. G1–G3
  são gates objetivos fail-stop, sem sign-off humano entre fases quando passam.
  Após G1, gerar e commitar o manifesto específico dos dados/parâmetros com hash
  antes do primeiro P&L de G2; não há sign-off separado se ele corresponde ao
  desenho aprovado. Qualquer alteração metodológica exige nova versão e aprovação
  humana antes de P&L; G5 permanece decisão humana.
- **G1 — dados/eventos:** portar E0, reproduzir os seis resultados e comparar E15;
  cobertura/calendário/instrumento; ICs e registros de alegações externas.
  Reconciliar script/artefatos/metadata de E0 e publicar estados de replay e
  proveniência temporal separados. Contradição temporal, `oracle_unreconciled`,
  falta de acesso ao oráculo ou divergência não explicada bloqueia G2.
  `declared_only` sem contradição permite apenas pesquisa condicional G2–G3,
  nunca conclusão de relógio autenticado.
- **G2 — execução simples:** fixtures adversariais e seis contratos primários;
  controles e cenários econômicos. Implementar apenas mercado, SL/TP, gaps e
  `SESSION_CLOSE`; sem ordens limite. Sem custos verificados, apenas gross e
  sensibilidade hipotética marcada.
- **G3 — estatística:** contrastes, walk-forward sem tuning, correção de busca,
  censura, sensibilidade intrabar/coverage e relatório negativo/inconclusivo válido.
- **G4 — estrutura:** implementar S1/S2/I1/J1/T1 em sequência, com ablação; não
  condicionada a “achar vencedor”, mas só após integridade G1–G3; adicionar e
  testar motor limite versionado antes de S1/S2. Fechar e aprovar primeiro as
  microbordas G4 explicitamente pendentes na Seção 6. O1 segue bloqueada.
- **G5 — decisão:** evidência por ativo, descartes/adiamentos e proposta de paper,
  se houver; `source_clock_status=independently_verified` obrigatório por
  ativo/export, além de calendário, economia e robustez. Dados/risco pendentes
  bloqueiam recomendação operacional; declaração humana do timezone e replay E0
  não dispensam evidência independente da semântica temporal.

Primeira entrega implementável = G1–G3 com núcleo extensível, não apenas spec.
G4 é próxima etapa do mesmo programa e exige manifesto secundário congelado;
não incluir sua implementação às escondidas na primeira entrega.

### Itens decididos em G0 e registrados no manifesto G1

Os seguintes itens metodológicos foram decididos nesta especificação e devem ser
registrados no manifesto G1 como decisões aprovadas em G0, não como escolhas futuras:

- **E3 — unidade de preço:** o buffer contínuo é comparado ao OHLC na mesma unidade nativa do export (pontos/ticks/currency conforme o feed); nenhuma conversão adicional é aplicada. O modelo contínuo usa comparação direta na unidade declarada.
- **E4 — igualdade no toque SL/TP:** toque é **inclusivo** (`low <= stop` para stop de compra, `high >= target` para alvo de compra; análogo para venda). Igualdade exata conta como toque. Mesma M1 com ambos SL e TP tocados permanece `sl_first`.
- **E5 — grid de custos primário:** cenário net base documentado com spread round-trip, slippage por lado, comissão round-trip e financiamento em R fixo ou % da amplitude conforme fonte; grade hipotética em débitos de R (0/0,05/0,10/0,20 R) é suplementar e descritiva. O cenário primário é o documentado; a grade em R é sensibilidade.
- **E6 — blocos insuficientes:** `insufficient_blocks` em qualquer ano necessário (ex.: 2026) bloqueia o IC daquele ano e propaga-se ao IC combinado. O gate `ci_net_2026` falha se 2026 tiver `insufficient_blocks`, independentemente de 2024/25. Menos de 13 blocos não vaziosos gera `small_block_count` e bloqueia inferência para gate.
- **E8 — denominador E0-strict:** taxa principal = `R/(R+F)` sobre desfechos conhecidos; `intrabar_order_unknown` (U) permanece no denominador total para limites `[R/(R+F+U), (R+U)/(R+F+U)]` publicados separadamente. Censura antes/depois do trigger em tabela própria, fora da taxa.

### Itens que permanecem no plano G1

- **E1:** encoding, delimitador, formato de data/hora e presença de header dos CSVs.
- **E2:** regra de "portar E0" — reimplementar a lógica no novo stack e casar outputs com tolerância `1e-12`, ou copiar o script oráculo (hash-pinned) e comparar sua execução aos artefatos preservados.
- **E7:** fixture para entrada e saída na mesma M1 (barra de fill).

### Verificação e acompanhamento desta proposta

- [x] Escolha de abordagem A registrada na conversa.
- [x] Fronteiras e código de integração inspecionados.
- [x] Workspace isolado criado na integração.
- [x] Desenho e adendo AEI preparados como proposta.
- [x] Revisão de planejamento concluída; chamadas metodológicas registradas.
- [x] Revisão metodológica final incorporada: critérios G1, bordas F0/C0,
  estados END/SESSION_CLOSE, bootstrap determinístico e regras S1/S2 explícitas.
- [x] Parecer independente incorporado como defaults propostos: proveniência
  temporal, dois contrastes OR15, E0-strict/E15, matriz de estados e RNG/IC.
- [ ] G1 futuro: reconciliar discrepância `<`/`>` versus `<=`/`>=` do oráculo,
  congelar versões/hashes e reproduzir resultados antes de G2.
- [x] Aprovação humana do desenho.
- [ ] Plano de implementação após aprovação.

Não executar setup/install/scaffolding nem produto antes da aprovação. O oráculo
G1 está acessível read-only na árvore oficial `C:\Users\aland\Metatrader Dash\MT5-Dash`,
com script e artefatos nos caminhos acima; o script foi inspecionado, não reexecutado
para esta proposta. Na entrega implementada, executar gates vigentes, atualizar
AEI/STATUS e relatar branch/merge; nenhum merge ou conclusão de feature é afirmado.
