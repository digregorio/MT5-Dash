# Estado forense e plano de implementação — MetaTrader Dash + EdgeFinder

> **Reconciliação (2026-12-10):** `historical`. Snapshot de 29/09; fases e números não representam o HEAD atual. Consulte [STATUS](../STATUS.md) e [DECISIONS](../DECISIONS.md).

**Data:** 29/09/2026  
**Escopo:** código atual em `MetaTrader Dash/` e `edgefinder-clone/`; análise estática e execução local de testes/builds.  
**Natureza da evidência:** “confirmado” significa comportamento demonstrável pelo fluxo de código; “risco” significa falha dependente de concorrência, ambiente, rede ou MT5 real, ainda sem reprodução ponta a ponta.

## Resumo executivo

Os dois projetos compilam e suas suítes passam: Dash **91 testes**, EdgeFinder **289 testes**, `npm run build` bem-sucedido em ambos. Isto valida os contratos cobertos pelos testes, não a operação contínua com terminal MT5 e provedores externos. O EdgeFinder continua sendo produto independente de pesquisa, somente leitura, sem execução de ordens ou dependência de boot do Dash.

**Atenção à documentação anterior:** `docs/history/AUDIT_AND_IMPLEMENTATION_PLAN.md` (27/09) e `edgefinder-clone/implementation_plan.md` descrevem em grande parte um estado antigo. Atualmente o worker do Dash permanece vivo sem MT5, a UI usa `Promise.allSettled`, há filas MT5 de prioridades distintas, o histórico do EdgeFinder usa escrita atômica e cache PCR, e os contratos de contexto verificam qualidade. Não tratar aquelas correções como trabalho pendente nem assumir que seus números de testes ainda são atuais.

## Achados atuais, em ordem de prioridade

### F1 · P1 · Snapshot degradado pode perder observabilidade previamente válida (confirmado pelo fluxo)

`services/operational_runtime.py:118-152` publica um envelope de status com `journal` vazio, `alerts` e estatísticas vazios quando um erro escapa do poll (`:213-235`). Esse envelope substitui integralmente `snapshot.json` via `services/operational_bridge.py:150-158`. A API lê o `journal` diretamente do snapshot em `api/main.py:242-258`; portanto um erro do poll pode fazer o diário sumir temporariamente, mesmo com posições e conta last-good preservadas. `snapshot()` (`operational_runtime.py:372-452`) já possui construção best-effort das seções; sua publicação em falhas comuns de leitura (`:305-329`) não apresenta a mesma perda. **Reprodução sugerida:** publicar snapshot com diário e alertas, injetar exceção fora do `try` interno de `poll_once`, inspecionar `/api/trade-journal` antes/depois. **Correção:** manter último snapshot completo e atualizar apenas estado/idade/erro, ou fazer `_publish_status` preservar seções válidas e registrar idade própria por seção; testar exceção após leitura MT5 e antes da publicação.

### F2 · P1 · EdgeFinder anunciado como API read-only mas executa escrita no caminho GET (confirmado)

`edgefinder-clone/api/main.py:199-208` afirma que apenas o processo `jobs.refresh_worker` grava o store no modo padrão. Porém `GET /api/assets/{symbol}/overview` (`:506-522`) chama `_persist_score_snapshot`, e os caminhos de quote/chart (`:510-515,525-539`) fazem fetch que chama `store.save_last_good` e `store.append_raw_ingest_log` em `api/market_data_service.py:84-117,131-148`. PCR também chama `history_store.save_pcr_point` sob requisição em `api/options_service.py:367-379`. Isso torna a API um segundo escritor quando o worker está ativo: aumenta I/O/latência e invalida a promessa arquitetural de único escritor. **Reprodução sugerida:** subir API e worker com live habilitado, chamar overview/chart/PCR, observar timestamps de last-good, ingest, score e PCR com worker ocioso. **Correção:** separar fetch e persistência: requests leem cache e, em miss/stale, servem last-good/fixture rotulados e sinalizam refresh; worker único coleta e grava. Se o produto requer fetch on-demand, documentar explicitamente múltiplos escritores e proteger read-modify-write entre processos.

### F3 · P1 · Refresh lento atrasa todos os jobs de contratos (risco estrutural)

`edgefinder-clone/jobs/refresh_worker.py:129-158` executa jobs sequencialmente no mesmo loop: export de contratos, warmup, sweep diário, captura de releases, hedging. Um job demorado ou travado adia os seguintes e a próxima exportação; `Job.execute` captura exceções mas não define deadline. O arquivo de status (`:149-153`) só é atualizado **depois** de cada job, não fornece heartbeat durante um job longo. Consumidores do contexto podem observar contrato obsoleto apesar de processo vivo. **Validação:** job fake que espera > intervalo do contrato; medir idade de `context.v1.json` e `refresh_worker_status.json`. **Correção:** agendar contratos independentemente de capturas demoradas (processos/threads com ownership explícito), limites por job, heartbeat periódico e métricas `started_at`, `finished_at`, `next_run`, `age`, `last_error`; garantir somente um processo gravador por store/contrato.

### F4 · P1 · Ranking frio fica no request, cache serializa universos diferentes (confirmado)

`edgefinder-clone/api/scorecard_service.py:2622-2675` possui **um único slot** `_TOP_SETUPS_CACHE`, indexado por modo e seleção de símbolos. Alternar requests para subconjuntos substitui o cache do universo completo. Em miss, o próprio request percorre todo o universo e executa `_top_setup_row` para cada ativo; `api/main.py:940-944` só pagina depois de compor o ranking. `partial` e `cached` são sempre retornados como `False` e `True` respectivamente (`:2685-2687`), inclusive no primeiro cálculo, e falhas por símbolo são descartadas (`:2667-2670`) sem lista de omissões. **Impacto:** latência de cauda e impressão falsa de resultado completo/cache hit. **Correção:** materializar ranking no worker; cache por chave com limite/TTL, servir última versão com `computed_at`, `partial`, `missing_symbols`, `cache_hit` reais; reavaliar `status` por fonte/linha. Testar requisições alternadas e falha de um símbolo.

### F5 · P1 · Scanner do EdgeFinder não reflete os dados live da página do ativo (confirmado)

`edgefinder-clone/api/main.py:460-502` monta cada item do scanner somente com `build_asset_overview`, cuja cotação, fatores e `quality` são fixture (`api/catalog.py:194-252`). Já `/api/assets/{symbol}/overview` pode substituir a cotação por dados do provider (`api/main.py:506-516`). Assim usuário pode ver preço/variação diferentes para o mesmo símbolo no scanner e no detalhe, sem falha de testes: o scanner é explicitamente fixture, mas a discrepância operacional deve ficar visível. O score continua fixture mesmo quando a quote do detalhe é live (`catalog.py:236-252`). **Correção:** expor colunas separadas `quote_quality`, `score_quality`, observação e idade; compartilhar uma projeção cached-only para quote em ambos os endpoints ou rotular o scanner como demonstração e impedir comparação enganosa entre preços. Testar store last-good controlado contra scanner + detalhe.

### F6 · P2 · Indicador de freshness do provider resume um só ativo e pode induzir falsa confiança (confirmado)

`edgefinder-clone/api/main.py:242-259` consulta apenas `XAUUSD/ohlcv` e devolve `last_success_at: None`, `records: 0` mesmo com last-good presente. `/health` apresenta flags de provider baseadas em configuração (`:355-365`), não saúde por ativo/capacidade. **Correção:** calcular cobertura (`fresh/stale/missing`) por símbolo e capacidade a partir do store, divulgar timestamps observados/recuperados e distinguir “provider configurado” de “dado atual”. Testar XAUUSD fresh e outro ativo stale.

### F7 · P2 · Cache de leitura pode ocultar falha persistente do histórico (confirmado)

`edgefinder-clone/data/history.py:119-126` retorna `[]` para JSON PCR ilegível; `:155-165` devolve `None` para daily bars ilegíveis. O writer rejeita corrupção (`:75-76,198-202`), mas os leitores tornam corrupção e ausência indistinguíveis para vários consumidores. **Correção:** manter fallback somente se acompanhado de `storage_error` observável em health/log estruturado; sinalizar arquivo e motivo sem divulgar dados sensíveis. Testar JSON truncado com fixture separado e status de integridade.

### F8 · P2 · Contenção e cancelamento MT5 ainda exigem prova em carga real (risco)

`services/mt5_service.py:41-46,86-101,163-201` usa prioridade high/bulk e descarta bulk acima de 50. Isso evita fila bulk crescente, mas uma chamada nativa bulk já em execução no único owner não é preemptível; o timeout cancela a espera do caller, não garante o término da função nativa em execução. `operational_runtime.py:457-512` usa timeout de 6 s para rates e cache curto. **Correção:** medir percentis de espera/execução separadamente, snapshots stale e quedas bulk durante varreduras ICT; limitar custo por chamada e manter lógica de risco fail-closed. Não adicionar outra conexão MT5 ou executar chamadas no processo FastAPI.

### F9 · P2 · Launcher EdgeFinder tem diagnóstico de falha deslocado (confirmado)

`edgefinder-clone/run_edgefinder.bat:50,106-109` redireciona API para `logs/edgefinder_api.log`, mas no erro abre `%~dp0edgefinder_api.log` (raiz). `:36` inicia worker redirecionando para `logs/edgefinder_worker.log` sem verificar se `logs/` existe; o startup fica dependente da pasta estar criada anteriormente. A checagem de `:34-36` por título de janela não comprova que o worker correto está saudável. **Correção:** criar/verificar pasta de logs antes de `start`, corrigir caminho do Notepad, validar status/heartbeat e PID do worker em vez de apenas título; testar com pasta `logs/` ausente e porta ocupada.

## Organização e desempenho: critérios para intervenção

- `api/main.py` em ambos concentra muitos endpoints; modularizar por domínio **após** estabilizar contratos e testes para evitar refatoração cosmética de alto risco.
- O EdgeFinder já tem cache de leituras PCR/daily (`data/history.py:31-34,106-125,146-165`), escrita atômica (`:37-52`) e limiter sem sono no request para orçamento esgotado (`providers/twelvedata.py:33-63`); otimizar agora a quantidade de fetches/requests e a propriedade de escrita, não reimplementar essas soluções.
- O Dash já possui degradado/last-good (`api/main.py:83-119`, `src/main.jsx:31-47`), prioridade MT5 (`services/mt5_service.py:41-46`) e sync de histórico assíncrono (`api/main.py:329-356`); foco na preservação das seções e em métricas de carga.
- Não limpar automaticamente os numerosos arquivos não rastreados ou deletados vistos no `git status`: podem conter trabalho do usuário. Qualquer arquivamento exige inventário e confirmação separada.

## Implementation plan proposto

| Fase | Entrega concreta | Verificação/critério de aceite |
|---|---|---|
| 0 — Baseline | Registrar comandos de testes/build no CI dos dois projetos isoladamente; documentar contrato de `quality/status`, origem de cada dado, timestamps e limites do modo fixture. | `py -m pytest -q` (Dash/EdgeFinder) e `npm run build` (ambos) verdes; nenhum segredo em logs/artefatos. |
| 1 — Degradação Dash | Preservar snapshot completo em `_publish_status` e expor idade por seção; API journal/alerts deve mostrar último valor válido com `stale_data` explícito. | Falha induzida no poll não apaga diário/alertas; comandos de fechamento seguem fail-closed se snapshot de posições inválido; health diferencia worker vivo de MT5 conectado. |
| 2 — Ownership EdgeFinder | Migrar gravações de last-good, ingest, PCR e score history do GET para jobs de coleta; definir refresh on-demand via fila sem executar provider no HTTP ou documentar e bloquear consistentemente múltiplos escritores. | GETs não modificam store; worker único persiste; mesma sessão retorna dados rotulados quando provider offline; histórico não perde atualizações concorrentes. |
| 3 — Scheduler e ranking | Separar job de contratos de jobs longos; heartbeat com idade; precomputar ranking, cache por chave, sinalizar `cache_hit`/`partial`/`missing_symbols` reais. | Captura demorada não atrasa export contratual além do SLA configurado; primeira requisição paginada tem latência bounded; erro de símbolo aparece como parcial. |
| 4 — Consistência e saúde | Unificar cotação cached-only de scanner/detalhe ou indicar diferença; reportar qualidade de score separada de quote; coverage/health por ativo; mostrar corrupção do store como erro distinto de ausência. | Preços/idades coerentes no mesmo instante de cache; XAUUSD fresh não mascara outro stale; arquivo truncado dispara diagnóstico observável. |
| 5 — Operação e performance | Consertar launcher/log paths e verificar heartbeat; instrumentar MT5 high/bulk (espera/execução/drop) e testar sob carga ICT controlada. | Boot limpo com `logs/` ausente; 0 comando de trade fora do worker; poll e safety dentro de budgets acordados durante sweep, com falha degradada visível. |

**Ordem sugerida:** fases 1 e 2 primeiro, depois 3 e 4, por fim 5. Revisar o plano pré-existente em `docs/history/AUDIT_AND_IMPLEMENTATION_PLAN.md` antes de reutilizar qualquer item: vários foram implementados e o arquivo contém hipóteses históricas, não um backlog atual.

## Limitações e rastreabilidade

- Verificações executadas nesta investigação: `py -m pytest -q` na raiz (**91 passed**) e em `edgefinder-clone/` (**289 passed**); `npm run build` em ambos (**sucesso**). Nenhum teste end-to-end com terminal MT5, reinicialização real de processo, carga de provider ou navegador foi realizado.
- Os achados F1–F9 são inferidos dos caminhos e linhas citados; testes de injeção propostos são necessários para confirmar impacto observável no ambiente real onde indicado.
- O `git status` da raiz já apresenta muitas modificações, exclusões e arquivos não rastreados preexistentes; não foram removidos nem alterados. Este documento é uma fotografia do checkout atual, não comparação com um commit base limpo.
