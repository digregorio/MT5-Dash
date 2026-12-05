# Pesquisa histórica offline

Ferramenta de pesquisa isolada, não um worker live. Nenhum comando usa cache
recente como substituto de histórico, importa o registry operacional ou treina
modelos. Não há garantia de retorno, qualidade do feed ou fidelidade de execução.
As evidências anteriores e seus recibos permanecem imutáveis; este manual é aditivo.

## Seis comandos

### Área do dashboard: Pesquisa histórica

Abra **Pesquisa histórica** na navegação ou use `#research`. Esta área é separada
do Backtest em Estratégias: usa arquivos históricos e datasets congelados, não o
cache operacional. Não conecta ao MT5, não envia ordens e não baixa histórico.

O administrador deve definir `RESEARCH_DASHBOARD_ROOT` no ambiente **antes de
iniciar a API** (padrão: `data/research`, relativo ao repositório) e preparar as
entradas no servidor. Não há upload nem edição de TOML pelo navegador:

```text
data/research/
  configs/             # wrappers G5 e configurações acquire/dataset/run .toml
  archives/            # arquivos históricos .sqlite
  datasets/            # datasets congelados (manifest.json + bars.sqlite)
  results/             # bundles publicados (manifest.json + run.json)
```

Os diretórios são exemplos, exceto `configs/`, obrigatório para os TOML
selecionáveis. Os arquivos de exemplo em `docs/research/examples/` são modelos:
copie e adapte **no servidor**, sem tratar seus caminhos/baselines como aprovados
para uma execução real. Caminhos relativos dentro do TOML são relativos à sua
localização; `root`, `archive`, `destination` e a referência `acquire_config` do
wrapper G5 devem permanecer dentro de `RESEARCH_DASHBOARD_ROOT`. Caminhos de
terminal/data do wrapper continuam sujeitos apenas à validação lexical G5, sem
inspeção ou conexão ao terminal. Não use symlinks, junctions ou hardlinks.
As restrições de artefatos existentes continuam valendo: dentro do repositório,
use somente `data/research`; um root customizado deve ficar fora do repositório
ou sob esse diretório permitido.

Etapas disponíveis: **Preparar G5**, **Planejar aquisição (dry-run)**,
**Auditar arquivo**, **Congelar dataset**, **Executar pesquisa offline** e
**Inspecionar relatório verificado**. Escolha o TOML próprio da etapa: wrapper G5,
acquire, dataset (audit/freeze) ou run. Baselines e demais aprovações continuam
exigindo revisão explícita fora da tela; não há autoaprovação. O recibo G5 mantém
`authorization="not_granted"`. Preparar ou concluir uma tarefa não comprova edge.

Endpoints: `GET /api/research/catalog`, `GET /api/research/jobs`,
`GET /api/research/jobs/{id}`, `POST /api/research/jobs`. O POST aceita somente
`operation` e seus IDs relativos: `config` (G5/dry-run), `config` + `archive`
(audit/freeze), `config` + `dataset` (run), ou `bundle` (report). Não aceita
comandos livres, `--allow-mt5`, aquisição real ou caminhos absolutos do cliente.
As mutações reutilizam `OPERATIONAL_REQUIRE_AUTH`/`OPERATIONAL_API_TOKEN` e o
cabeçalho existente `x-api-token` ou `Authorization: Bearer ...`; a tela não
armazena nem solicita novas credenciais. Use o acesso autenticado administrado
quando a proteção estiver ativa. Leituras seguem a política existente da API;
não exponha o console diretamente a redes não confiáveis.

Há **uma tarefa ativa por processo da API**, até 100 tarefas retidas em memória,
timeout de uma hora e limite de 4 MiB para a resposta estruturada. Use uma única
instância/worker para a exclusão local de tarefas; não existe fila distribuída.
Reiniciar a API perde a lista, não os artefatos; não encerre o servidor durante
uma pesquisa. O catálogo é limitado a 10.000 arquivos e 200 entradas por tipo,
com `truncated=true` quando limitado. Arquivos são administrados e confiáveis:
o confinamento não é sandbox contra alterações concorrentes hostis no disco.

Estados reais: `queued`, `running`, `succeeded` (conclusão técnica), `partial`
(saída 3) e `failed` (inclui validação/bloqueio, saída 2). Diagnósticos JSON de
execuções bloqueadas podem continuar disponíveis **sem** marcar sucesso. Em
perda de conexão após enviar, atualize as tarefas antes de reenviar. A página
consulta a API enquanto visível, sem percentuais fictícios; relatórios são
verificados e apresentados como texto não executável, sem alterar o bundle.
Consultas e envios têm prazo de resposta de 15 segundos (não é o timeout da
pesquisa). Uma consulta travada pode ser substituída por **Reiniciar consulta**.
Um envio incerto nunca é repetido automaticamente: a página exige reconciliar
o histórico antes de liberar outra submissão.

### Uso direto pela CLI

```powershell
py -3.14 -B -m services.research --help
py -3.14 -B -m services.research acquire --config docs/research/examples/acquire.toml --dry-run
py -3.14 -B -m services.research g5-prepare --config CAMINHO_WRAPPER_G5.toml
# Somente após aprovação G5 separada, com configuração real revisada:
py -3.14 -B -m services.research acquire --config CAMINHO_APROVADO.toml --allow-mt5
py -3.14 -B -m services.research audit --archive data/research/history.sqlite --config docs/research/examples/dataset.toml
py -3.14 -B -m services.research freeze --archive data/research/history.sqlite --config docs/research/examples/dataset.toml
py -3.14 -B -m services.research run --dataset data/research/datasets/example --config docs/research/examples/run-dst.toml
py -3.14 -B -m services.research report --run data/research/results/runs/ID_VERIFICADO
```

A sequência é adquirir → auditar → congelar → rodar → comparar relatórios
verificados. Compare todos os cenários/coortes/variantes declarados, não somente
os vencedores. `report` verifica hashes e regenera Markdown determinístico sem
abrir dataset nem executar replay; não recalcula ou melhora a classificação.
`--refresh` pertence apenas a `acquire`. `freeze --allow-partial` permite manter
um dataset incompleto para diagnóstico, sem apagar seus motivos de inconclusão.

Saída de comandos operacionais é JSON em stdout; erros sanitizados em stderr.
Códigos: **0** execução completa (inclusive conclusão estatística `inconclusive`),
**2** configuração/integridade/qualidade bloqueante, **3** execução/dataset parcial,
**4** exceção inesperada. Erros do parser também retornam 2. Um run parcial usa
3 mesmo quando contém problemas bloqueantes; o relatório preserva esses problemas.
`report` retorna 0 pela regeneração bem-sucedida, não pela qualidade do run original.

`g5-prepare` lê um wrapper TOML schema 1 com `acquire_config` (relativo ao
wrapper ou absoluto), referências distintas de G4/avaliação humana, `clock_mode`,
`cost_mode`, `split_id`, `baseline_id`, `memory_budget_mb` positivo e finito, e
`workers` igual a 1 ou 2. `cost_profile_id` é obrigatório para `net_scenarios` e
omitido para `gross_only`. O arquivo referenciado é validado pelo mesmo schema
estrito de `acquire`; referências são verificadas apenas por presença/estrutura.

O comando é offline e valida caminhos de terminal/dados lexicalmente, sem testar
existência ou identidade no filesystem. O JSON determinístico contém somente
hashes de caminho/conteúdo, escopo validado, flags e verificações pendentes; não
inclui caminhos operacionais nem referências em claro. `status="prepared"` e
`authorization="not_granted"` significam somente preparação estrutural: existência/
identidade no filesystem, identidade runtime após `initialize()` e autenticidade
externa de aprovações continuam pendentes. Preparar não aprova G5 nem autoriza
`acquire`.

O entrypoint inicia um filho limpo para instalar atestação de fontes antes dos
imports locais. Imports já ocorridos não são aprovados retroativamente. Help não
inicia SDK nem cria arquivos runtime. Imports de provedor real são lazy e exclusivos
do ramo autorizado de aquisição. `-B` evita bytecode local residual.

## Configuração e caminhos

TOML schema 1 estrito: envelope `schema_version`, `root`, `spec`, mais `archive`
em acquire ou `destination` em dataset. `spec` segue os contratos imutáveis em
`services/research/contracts.py`. Chaves desconhecidas e coerções (bool/string
como inteiro, datas ingênuas, schema futuro) são recusadas. Instantes aceitam
epochs inteiros UTC ou ISO-8601 com timezone explícito e precisão de segundos.
TOML não tem null: omita campos nullable como `cost_profile` em gross_only.

Paths relativos são relativos ao arquivo TOML; argumentos CLI são relativos ao
diretório atual. Dentro do repositório, somente `data/research` admite dados;
roots externos explicitamente escolhidos são permitidos. Destinos de arquivo
devem ficar sob o root e aliases symlink/junction/hardlink são rejeitados.
`ops.sqlite`, suas famílias protegidas e `.env` não são destinos de pesquisa.
Auditar/congelar exige arquivo de archive existente; não cria um archive vazio
por erro de digitação. Abertura de archive usa o lock/SQLite herdado e pode criar
sidecars SQLite/lock; não é um modo de inspeção forense sem escrita.

Os quatro exemplos são **ilustrativos e não aprovados**, não configurações de uma
campanha real. Dataset ID, CodeBaseline, manifesto transitivo completo de fontes,
hashes de patches e referência de aprovação devem ser revisados antes do run.
Não existe modo de autoaprovar fontes nem fallback para HEAD apenas. Timestamps,
custos e calendários sintéticos dos exemplos não são afirmações sobre um broker.

## Qualidade, custos e relógios

- Congele fonte/feed e identidades físicas, aliases e mapa explícito de classe por
  instrumento. Não inferir forex/metais pelo nome do símbolo.
- Evidencie epoch UTC, grade de abertura, barras fechadas e calendário histórico
  (sessões, timezone, fechamentos datados). Metadados atuais usados historicamente
  precisam declarar a hipótese. Audite cobertura recebida, revisão, quarentena,
  tentativas e segmentos efetivos; pedido bem-sucedido não prova cobertura total.
- `cost_mode` é obrigatório. `net_scenarios` exige perfil com regras baseline/stress
  por série/regime e evidência. `gross_only` é diagnóstico bruto: custo/net ausentes
  e classificação histórica vedada. Regras usam autoridade do `InstrumentSpec`
  congelado (point/tick/price_basis), não tamanho atual presumido do símbolo.
  Custos são travados na entrada (`entry_locked`); não há troca de regime na saída.
  Falta de regra/preço conhecido deixa motivo e net ausente, nunca custo zero fictício.
- Coortes explícitas e QualityIndex preservam jobs falhos/vazios e denominadores.
  Contexto/warmup/cauda, censura e carry-in não viram trades independentes de avaliação.
  Bootstrap semanal usa semana de **entrada UTC** (`entry_utc`), purga/embargo e
  holdout temporal. Defaults: seed 20261201, 2000 resamples, fração válida ≥0,95
  (1900), 100 fechados e 20 semanas não vazias. Não reduzir mínimos para obter sinal.
- ICT exige `clock_mode` explícito por variante. `native_input_parity` reproduz
  entradas/rotulagem nativas para diagnóstico e continua histórico `unverified`.
  `historical_verified` só suporta epochs e calendário UTC e offset zero evidenciado
  em contexto, avaliação e cauda. Fora disso é unsupported, sem ajuste silencioso.
  `native_parity`, `operational_parity=not_claimed` e `historical_fidelity` são três
  alegações diferentes. Paridade de inputs não prova paridade live/cache.
- Métricas e drawdown são em **R**, não equity monetária de portfólio financiado.
  Fills nativos não validam triggers bid/ask, slippage, gaps ou ordem intrabar.
  Paths/feeds/cenários são alternativas, não amostras adicionais independentes.
  Permanecem viés de sobrevivência/listagem, seleção humana e dependência entre semanas.

## Campanhas, retomada e integridade

O registro de campanha congela protocolo e variantes antes do replay e registra
cada tentativa, inclusive falhas; memory/workers são controles operacionais.
Checkpoints completos têm envelope/hash e são reutilizados somente após checagem.
Bundles são publicados com staging irmão e rename sem sobrescrever. O vencedor
concorrente é verificado antes do reuso. Locks têm espera limitada; não constituem
sandbox contra troca hostil de filesystem. Checksums detectam corrupção, não um
publicador malicioso que pode re-assinar tudo.

Resultados completos ficam em `runs/<id>`, parciais imutáveis em
`partials/<id>/<tentativa>`; siga o path JSON retornado. Parciais não publicam
trades/métricas completos. Regeneração não precisa de archive/dataset; cada bundle
retém protocolo, qualidade, audit agregado e manifesto de fontes, não barras brutas
ou credenciais. Campanhas anteriores com período sobreposto são divulgadas;
registro não impede seleção humana não declarada.

## Barreira G5: antes da primeira conexão real

Implementar e testar a ferramenta não autoriza aquisição ou campanha real.
O exemplo começa com `exclusive_research_ack=false` e referências vazias;
`--allow-mt5` sozinho não substitui aprovações e dry-run não conecta.

Antes de qualquer initialize/download, obter e registrar: exceção arquitetural
formal à política do worker; provisionamento humano do terminal exclusivo e data
directory, com exclusões operacionais verificadas **antes** do initialize; aprovação
de universo, séries, intervalo, fonte, perfis históricos, custos, splits, baseline
de código e orçamento. A conferência de paths/account após initialize é defesa
adicional, não pode desfazer uma conexão errada; por isso não substitui o preflight.
Não inserir login/password/tokens no TOML. Sem G5, encerrar offline.

## Benchmark sintético reproduzível

```powershell
py -3.14 -B scripts/benchmark_research.py --strategy dst --bars 10000 --workers 1 --memory-budget-mb 512 --output data/research/benchmarks/dst-10000.json
py -3.14 -B scripts/benchmark_research.py --strategy ict --bars 2000 --workers 1 --memory-budget-mb 512 --output data/research/benchmarks/ict-2000.json
```

Repetir em 2× e 4× barras sem mudar seed/configuração. O script instala atestação
em filho limpo e usa aquisição fake → archive → freeze → runner/adaptador real →
custos baseline/stress → métricas/avaliação → publicação. A origem é sempre
`fixture`: motivos de preço repetidos com timestamps crescentes, sem reiniciar o
replay, sem trades fabricados e sem conexão MT5. O mínimo de 576 barras contém
reversões DST e um motivo ICT não vazio; sucesso exige registros e replay real.

O JSON inclui contagens, hashes semânticos repetíveis, bytes de bundle/árvore,
`perf_counter` por fase e orçamento. `acquisition` inclui construção sintética,
archive e freeze; `execution` inclui o fluxo de publicação. Leitura/replay vêm da
telemetria do runner. Custos/relatório são observados por `sys.setprofile` nos
código-objetos originais, sem substituí-los; há overhead de instrumentação e as
fases se sobrepõem a `execution`, portanto não se somam como fases exclusivas.
Somente `workers=1` é aceito para atribuir esses tempos no mesmo processo.

A reserva de memória é **estimada/cooperativa**, não limite RSS imposto pelo SO.
O pico RSS medido é de todo o processo e inclui construção de fixture/imports,
não um delta isolado de job; fica identificado separadamente. Orçamento excedido
ou execução vazia/parcial não produz medição de sucesso. Não há truncamento nem
divisão de cronologia para fazê-la caber. Output e árvore irmã `*-fixture` devem
ser novos e permanecem para auditoria; não se sobrescrevem medições anteriores.
Tempos sintéticos não prometem desempenho de anos de histórico ou vantagem de
workers paralelos, nem validam custo, feed, fills ou independência estatística.

Medições 1×/2×/4× e limites observados: `2026-12-03-historical-integration.md`.
Esse handoff submete G4 à revisão humana, sem autorizar G5.
