# Governança e reconciliação da documentação — desenho

**Data:** 2026-12-10  
**Branch/base:** `feature/drex-integration-and-fixes` @ `7c518b8`  
**Abordagem aprovada:** reorganização não destrutiva  
**Estado do desenho:** aprovado em 2026-12-10

## 1. Intenção

Tornar a documentação útil durante a expansão do projeto, respondendo sem ambiguidade:

- o que está vigente no HEAD;
- o que está implementado, mas ainda sem aceite operacional;
- o que está pendente de decisão ou evidência;
- o que foi tentado, rejeitado, substituído ou mantido apenas como histórico;
- quais antipadrões não devem ser reintroduzidos.

A reorganização deve reduzir o risco de executar uma árvore/plano antigo, copiar configuração insegura ou interpretar checkboxes e relatórios datados como estado atual.

## 2. Evidências que motivam o trabalho

As auditorias de 2026-12-10 confirmaram, entre outros:

- `DECISIONS.md` descreve credencial única e commit pendente, enquanto o runtime usa múltiplos provedores e está 118 commits à frente da referência antiga;
- `IMPLEMENTATION_PLAN_REVISADO.md` ainda declara `D:\Downloads\MetaTrader Dash` como árvore oficial, contradizendo a fonte canônica atual;
- `QUICK_START.md` e o README não descrevem todos os processos iniciados pelo launcher;
- a documentação de alertas ICT, budget Drex, conta flat, armazenamento, estágios de IA e catch-up diverge do código;
- `.env.example` copiado sem edição habilita comandos financeiros e ntfy, apesar dos defaults de código serem desligados;
- relatórios históricos e checkboxes não foram reconciliados com commits posteriores;
- há nove runs VP concluídos no SQLite local de 04–09/12, mas nenhuma evidência suficiente de aceite operacional formal;
- o graphify local e seu grafo estão desatualizados, mas sua atualização global não faz parte desta tarefa.

## 3. Objetivos

1. Estabelecer somente dois pontos de verdade operacional: `docs/STATUS.md` e `docs/DECISIONS.md`.
2. Criar `docs/README.md` como índice e explicar a diferença entre documento vigente, runbook, plano, spec, evidência e histórico.
3. Corrigir README, quick start, fonte oficial, runbook de IA e template `.env.example` contra o comportamento confirmado no HEAD.
4. Separar documentos vigentes de relatórios/planos históricos sem apagar arquivos.
5. Atualizar referências após as movimentações e preservar narrativas forenses por meio de addendums, não reescrita retrospectiva.
6. Registrar validações executadas e limites restantes em uma evidência datada e versionada.

## 4. Não objetivos e restrições

- Não alterar lógica de produção, contratos de API ou comportamento de runtime.
- Não corrigir nesta tarefa as lacunas de código de budget Drex, alertas removidos ou automação; documentá-las como achados/pendências quando ainda vigentes.
- Não iniciar MT5, serviços, providers de IA ou browser real; não realizar chamadas externas.
- Não declarar aceite operacional, utilidade estatística ou aprovação humana sem evidência.
- Não apagar documentos, reescrever narrativa forense original nem reconciliar checkboxes manualmente como se fossem fonte de verdade.
- Não atualizar a instalação global do graphify, não instalar hooks e não reconstruir o grafo.
- Não fazer commit, push ou outra mutação Git. Movimentações serão feitas no filesystem, sem `git mv`.
- Não ler ou expor segredos de `.env`/`.env.ai`.

## 5. Abordagens consideradas

### Escolhida — reorganização não destrutiva

Criar índice/status/decisões canônicos, mover documentos históricos para pastas explícitas, corrigir referências e acrescentar banners/addendums. Preserva evidências e melhora a navegação, ao custo de atualizar links e revisar uma quantidade maior de arquivos.

### Alternativa — somente edição no lugar

Teria menor risco de quebrar links, mas manteria documentos vigentes e obsoletos misturados na raiz de `docs/`. Foi rejeitada pelo usuário em favor da reorganização.

### Alternativa descartada — limpeza destrutiva

Excluir planos e relatórios antigos reduziria arquivos rapidamente, mas destruiria contexto de tentativas, rejeições e incidentes. Não será usada.

## 6. Estrutura resultante

A raiz de `docs/` ficará restrita a documentos de entrada, decisões/status e referências atuais:

- `README.md` — índice e regras de governança;
- `STATUS.md` — estado vigente por feature e evidência;
- `DECISIONS.md` — índice ADR curto;
- `OFFICIAL_SOURCE_OF_TRUTH.md` — fronteiras arquiteturais;
- `AUTOMATION_STATES.md`, `AUTOMATIONS_CURRENT_STRUCTURE.md`;
- `IA.md`, `ICT_VALUE_PROFILE_DIAGNOSTIC.md`, `TIMEZONE_STANDARDS.md`, `ict-market-sessions.md`;
- `forensics/` — evidências datadas;
- `superpowers/specs/` e `superpowers/plans/` — desenhos e planos de execução;
- `history/` — planos, análises e snapshots que não devem orientar execução atual.

### Movimentações para `docs/history/`

- `AI_AGENT_LENS_ANALISE_INTEGRACAO.md`
- `AUDIT_AND_IMPLEMENTATION_PLAN.md`
- `EVOLUTION_PLAN_ICT_SMC.md`
- `FORENSIC_STATUS_2026-09-29.md`
- `IMPLEMENTATION_PLAN_REVISADO.md`
- `IMPLEMENTATION_STATUS_2026-09-29.md`
- `KRONOS_ANALISE_INTEGRACAO.md`
- `PLANO_ALERTAS_ICT_IA.md`
- `PLANO_DREX_SYSTEMONE.md`
- `ROUND2_COMPLETION.md`
- `ROUND3_FIXES.md`

### Movimentações para `docs/forensics/`

- `RELATORIO_ALERTAS_SONOROS.md` → `2026-10-22-alertas-sonoros.md`
- `relatorio-auditoria-codigo-antigo-2026-11-22.md` → `2026-11-22-auditoria-codigo-antigo.md`

Cada movido receberá um banner curto com seu estado e links para `STATUS.md`/`DECISIONS.md`. O corpo original será preservado, exceto por referências quebradas e addendums explicitamente identificados.

## 7. Conteúdo dos novos pontos de verdade

### `docs/STATUS.md`

Conterá branch, HEAD, data de verificação e quatro seções:

1. **Vigente no HEAD:** arquitetura worker/API, automações, análise, ICT, IA multi-provider, contexto e Value Profile, com links para código/evidência.
2. **Implementado offline, sem aceite operacional:** VP Fase A, ICT/Fase 4 e demais itens cuja evidência seja somente teste/smoke; incluir os nove runs locais VP como observação de ambiente, não como aceite.
3. **Pendente de decisão ou evidência:** ntfy global, lacuna de budget Drex, configurações ICT sem consumidor, gates VP, itens de market context e DST por branch.
4. **Rejeitado/fora de escopo:** Kronos agora, TradingView como segunda fonte, componentes rejeitados do AI Lens e páginas sem fonte/licença.

Cada item terá estado, evidência, commit quando confirmado e limites. Não será um changelog completo.

### `docs/DECISIONS.md`

Será reescrito como índice ADR com IDs estáveis e estados `accepted`, `rejected`, `pending` ou `superseded`. Incluirá, no mínimo:

- árvore oficial e worker MT5 único/API bridge-only;
- separação e proibição do legado;
- substituição da credencial única pela arquitetura multi-provider, esclarecendo que o EdgeFinder ainda lê `VYCEAI_API_KEY`;
- ICT desktop-only e decisão global de ntfy ainda pendente;
- integração parcial do AI Lens;
- Kronos não integrado neste momento;
- TradingView rejeitado como segunda fonte;
- DST somente sombra até evidência;
- Value Profile somente diagnóstico, sem promoção automática;
- decisões TP relevantes já documentadas.

Decisões novas não serão inventadas: o documento registrará o estado já suportado por código/evidência e manterá como pendente o que exige operador.

### `docs/README.md` e `docs/history/README.md`

Explicarão a taxonomia, os estados permitidos, o fluxo `spec → plan → evidence → verification → status/runbook`, e a regra de que checkbox não é fonte de verdade. O índice histórico listará cada movido e seu destino/decisão atual.

## 8. Correções operacionais e de segurança

### README e `QUICK_START.md`

- Inventariar os oito papéis do launcher: worker, API, supervisor ICT, filho ICT, AI reviewer, reconciliação, calendário e frontend; incluir logs e parada.
- Documentar Python 3.14, instalação, configuração e IA opcional.
- Corrigir contrato atual de alertas/idea events e remover promessas de eventos de proximidade não emitidos.
- Explicitar configurações legadas sem consumidor, sem apagar configuração de produção.
- Corrigir budget Drex, candidatos `armada,na_zona`, catch-up com piso de dois timeframes, `trade_history.v1.json`, armazenamento JSON residual, páginas/endpoints e overlay VP com `idea_id`.
- Ligar `docs/README.md`, `STATUS.md` e `DECISIONS.md`.

### `OFFICIAL_SOURCE_OF_TRUTH.md`

- Usar `py -3.14` e incluir validações Node pertinentes.
- Corrigir conta flat como ciclo/preconfiguração, não desarme universal.
- Atualizar `alert_key`, comandos read-only (`GET_ASSETS` incluso) e caminho/papel residual do `RealtimeScanner`.
- Completar fontes canônicas da aba VP e referenciar status vigente.

### `docs/IA.md`

- Registrar v3 como implementado e selecionável, não futuro.
- Manter credenciais multi-provider coerentes e documentar a lacuna real de budget no caminho Drex.

### `.env.example`

É um template documental e será alinhado ao comportamento seguro/atual, sem alterar `config.py`:

- `OPERATIONAL_ALLOW_COMMANDS=false`;
- `NTFY_ENABLED=false` e tópico vazio;
- comentário correto para `OPERATIONAL_AUTO_DISABLE_WHEN_FLAT`;
- remover a opção deprecada `OPERATIONAL_API_OWNS_RUNTIME`;
- cadência de calendário coerente com o default de 168 h;
- incluir variáveis já apresentadas no README e opções de segurança/custo relevantes, sem afirmar que a lacuna Drex esteja resolvida.

## 9. Reconciliação histórica

- Aplicar banners `superseded`, `integrated`, `partially_integrated`, `implemented_offline` ou `rejected` nos documentos movidos e nos planos já identificados: Drex, protections, market context, forense de 16/11, Kronos, DST shadow e Value Profile.
- Manter checkboxes como transcrição original; o banner indicará o estado atual e o link canônico.
- Acrescentar addendum ao relatório de 22/11 para correções integradas em `f6b1be0`, preservando a observação por branch quando aplicável.
- Esclarecer no relatório ICT de 27/11 quais seções são históricas e qual é o resultado final daquele relatório.
- Registrar a divergência VP 1403×1406 e self-review×revisão independente como evidência histórica não reconciliada; os novos resultados desta tarefa serão gravados separadamente, sem alterar o passado.
- Acrescentar ao runbook VP a reconciliação de 10/12: runs locais existem, configuração default continua `{}`, aceite formal continua pendente e Fases B/C não estão implementadas.

## 10. Evidência e verificação

Criar `docs/forensics/2026-12-10-documentation-reconciliation.md` com:

- arquivos movidos e referências atualizadas;
- consultas read-only usadas para os runs VP, sem segredos;
- comandos e resultados de `git diff --check`, verificação de links/paths e testes/build executados;
- contagens atuais separadas das contagens históricas;
- itens não verificáveis sem runtime/aceite humano.

A implementação será considerada concluída quando:

1. todos os movimentos planejados existirem no destino e não no caminho antigo;
2. não houver links Markdown quebrados introduzidos pela reorganização;
3. README/quick start/fonte oficial/template estiverem coerentes com as evidências auditadas;
4. `STATUS.md`, `DECISIONS.md` e os índices existirem e referenciarem os históricos;
5. `git diff --check` passar;
6. os testes/build forem executados e seus resultados reais forem registrados, inclusive falhas preexistentes, sem alterar código para corrigi-las nesta tarefa.

## 11. Decisões de implementação deixadas ao executor

- Ordem dos blocos de edição para minimizar conflitos.
- Formatação das tabelas, desde que curta e navegável.
- Script temporário ou inline para validar links, sem adicionar dependências.
- Se uma falha de teste sem relação com a documentação ocorrer, reproduzir e registrá-la, sem expandir a tarefa para correção de produção.
