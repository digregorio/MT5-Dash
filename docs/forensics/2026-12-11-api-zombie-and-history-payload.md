# Relatório forense — API zumbi ("Falha na API") e payload de 15 MB no `/api/history` (2026-12-11)

**Para quem revisa sem acesso ao histórico da sessão.** Este relatório descreve,
com evidência e números, o incidente do dashboard exibindo `Histórico
indisponível: Falha na API` / `Falha na API`, a causa raiz, as 5 alterações de
código aplicadas e — seção 3 — os **equívocos e limitações identificados na
própria implementação**, para chancela de revisão independente. As mudanças
desta sessão original foram commitadas em `3d58825` (branch
`review/api-zumbi-2026-12-11`); a continuação consolidada está em
`fix/api-zombie-consolidated` (pushada). Ver adendo na seção 7 para o estado
atual de cada limitação abaixo. Partes de `api/main.py` e de
`tests/test_api_contract.py` já eram mudanças pré-existentes do operador
(sessão NaN de hoje, anterior) e estão explicitamente separadas na seção 1.

Contexto mínimo: a API é `uvicorn api.main:app` na porta 8000 (processo
MT5-free, bridge-only); o frontend React (vite preview :5173) faz proxy de
todas as chamadas; o worker MT5 é um processo separado e não foi tocado.

---

## 1. Arquivos alterados nesta sessão (5)

| Arquivo | Mudança | Propósito |
|---|---|---|
| `run_dashboard.bat:47-52` | `--loop asyncio:SelectorEventLoop` no uvicorn + 5 linhas de comentário | Eliminar a morte do listener (causa raiz) |
| `start_services.bat:9-10` | Mesma flag no lançador `MT5_API` + comentário | Consistência entre lançadores |
| `stop_dashboard.bat:14-18` | `Stop-Process` por linha de comando (`py*` + `uvicorn api.main:app --port 8000`) além da busca por porta | Alcançar zumbis invisíveis ao matcher por porta |
| `api/main.py:353-374` | `history()`: remover `positions` de cada item nos dois caminhos (scoped e não-scoped), retorno unificado via `scoped` | Payload 15,2 MB → 235 KB |
| `tests/test_api_contract.py:88-104` | Teste reescrito: `positions` ausente + NaN/inf em campos mantidos → `None` | Cobrir o novo contrato |

**Separadores de responsabilidade (pré-existente ≠ sessão):**

- `api/main.py` — pré-existente (operador, antes desta sessão): `_json_safe`
  em `_worker_snapshot_resilient()` e em `/api/automation`. Sessão: apenas o
  hunk de `history()`.
- `tests/test_api_contract.py` — pré-existente: `import math`,
  `_nan_position_row()` e `test_automation_endpoint_survives_nan_sensitivity_positions`
  (regressão datada de 2026-12-11). Sessão: apenas
  `test_history_endpoint_survives_nan_and_strips_positions`.
- Os 3 `.bat` contêm somente a mudança desta sessão (diff verificado; CRLF e
  UTF-8 preservados).

## 2. Causa raiz e evidências

**Mecanismo do incidente:** o `ProactorEventLoop` (padrão do asyncio no Windows
e do uvicorn 0.54.0) fecha permanentemente o socket de escuta quando um cliente
reseta uma conexão (RST) durante o `accept` — `WinError 64`
(`ERROR_NETNAME_DELETED`) em `windows_events.py:567/807` e `sock.close()` em
`proactor_events.py:897`. O processo segue vivo mas sem listener ("zumbi"); o
proxy do Vite devolve **502 com corpo vazio**, e o frontend (`src/lib.jsx:10`),
sem `detail` na resposta, cai no texto padrão `Falha na API`. Dois pollers
escrevem no mesmo banner (`src/main.jsx:100` e `:116`), daí as duas variantes
da mensagem.

**Evidências:**

- `api.log` do incidente (preservado em `logs/api-incident-2026-12-11.log`,
  gitignored): 151 respostas 200, **nenhum 5xx** — o `/api/history` nunca falhou
  no servidor; logo antes do silêncio: `Task exception was never retrieved` +
  `Accept failed on a socket` + `WinError 64`.
- `web.log`: `ECONNREFUSED 127.0.0.1:8000` contínuo de 21:35:25 em diante.
- Estado às 21:47: processo vivo (PID 17956), **nada escutando na 8000**,
  proxy respondendo 502.

**Reprodução isolada** (porta descartável, mesmo uvicorn 0.54.0 /
FastAPI 0.162.0 / Python 3.14.10; scripts em `%TEMP%\mt5_accept_repro`):

| Teste | Proactor (padrão) | Selector (`--loop asyncio:SelectorEventLoop`) |
|---|---|---|
| Loop puro + resets durante o accept (6 execuções) | morto em 1,1–4,2 s, mesmas 2 mensagens do `api.log` | vivo; 26.314 resets suportados |
| Mini-app uvicorn real + FastAPI | morto em 7 s (`Accept failed` no log) | vivo 20 s, 87/87 `/health`, 5.781 resets |
| API real de produção | — | 818 resets: listener intacto, 0 erros no log, recuperação completa |

Correção de metodologia durante a sessão: os controles C/D do
`SelectorEventLoop` foram **inválidos na primeira rodada** (policy definida
dentro da coroutine, depois de `asyncio.run` já ter criado o loop — imprimia
`ProactorEventLoop`). Detectado, corrigido via `loop_factory=` e reexecutado;
os números acima são das rodadas válidas.

**Fator agravante (descoberto no caminho):** `/api/history?limit=500&cycle=true`
— poll a cada 5 s — devolvia **15.258.402 B em 3–7 s**. Composição medida:
`positions` ≈ 15,0 MB dos 15,2 MB (≈98,5%: 15.258.402 B → 235.661 B) — os snapshots de 5 s persistem as
posições completas (~34 KB) e a conta tinha dezenas de posições reais
simultâneas numa única tarde (detalhes operacionais omitidos nesta versão).
Respostas lentas maximizam a janela de requisições abortadas a cada reload da
página — o gatilho provável dos RSTs.

## 3. Equívocos e limitações identificados na própria implementação

1. **Falso positivo na verificação contra a API real.** O monitor da torre
   declarou `VERDICT: API DEAD` por 3 timeouts de 3 s consecutivos durante a
   inundação (818 resets + respostas de 15 MB concorrentes). Na realidade foi
   **parada transitória**: listener presente o tempo todo (`netstat`),
   `/api/history` respondendo logo em seguida, recuperação completa, nenhum
   `Accept failed` no log. O veredito definitivo veio de `netstat` + recuperação
   + log, não do monitor. Qualquer revisor deve tratar aquele `API DEAD` como
   ruído de metodologia (timeout curto sob carga), não como morte permanente.
2. **O enxugamento não ataca a causa raiz do I/O.** `list_snapshots` faz
   `SELECT payload` (`services/storage/sqlite_store.py:569`) e o `payload`
   inclui as posições: ainda são ~15 MB de JSON lidos do SQLite e parseados por
   chamada para depois descartar `positions`. Por isso restam ~1,2 s (de 3–7 s).
   A correção definitiva é na camada de storage (projeção SQL sem positions ou
   tabela/coluna dedicada à curva) — **não implementada**.
3. **Quebra de contrato de payload.** `/api/history` não devolve mais
   `positions` por item. Mitigado por: único consumidor verificado
   (`src/main.jsx:112` → `ProfitChart`, que usa só `timestamp/equity/balance/
   profit`), ausência de contrato formal (`shared-contracts/` tem apenas
   `market_context.v1` e `zones.v1`), e 14 testes verdes. Ainda assim é
   quebra retrocompatível que merece chancela explícita do revisor.
4. **Cobertura de teste reduzida.** O teste antigo cobria NaN *dentro* de
   positions no `/api/history`; como positions não são mais serializadas, esse
   caminho está morto. O teste reescrito cobre NaN em `equity`/`profit`
   (mantidos) + ausência de `positions`. Se no futuro positions voltarem à
   resposta, a proteção NaN delas precisará ser recriada.
5. **Matcher do `stop_dashboard.bat` é amplo por linha de comando.** Mata
   qualquer `py*` com `uvicorn api.main:app --port 8000`, inclusive de outro
   checkout rodando em paralelo. É a mesma técnica já usada no script para os
   workers; amplitude deliberada, mas é um risco a registrar.
6. **`start_services.bat` deixou o `EF_API` (edgefinder-clone, porta 8174) sem
   a flag.** Mesma classe de defeito pode existir lá; fora do escopo deste
   incidente, não alterado.
7. **Reinícios durante a sessão.** A API foi morta e reiniciada 2 vezes (zumbi
   → flag → enxugamento); `api.log` foi truncado a cada reinício (cópia do log
   do incidente preservada). O worker MT5 nunca foi reiniciado nem tocado.
8. **Artefatos fora do repositório.** Scripts de reprodução em
   `%TEMP%\mt5_accept_repro` (`repro.py`, `storm.py`, `mini_app.py`,
   `kill_api.cmd`, `start_api.cmd`); nada no repo os referencia; podem ser
   apagados.

## 4. Verificações executadas (estado final validado)

- Payload: **15.258.402 B → 235.661 B** (−98%); latência **3–7 s → ~1,2 s**;
  0/500 itens com `positions`; chaves restantes
  `account/balance/equity/profit/timestamp`; `scoped`/`cycle` preservados.
- Testes: `pytest tests/test_api_contract.py tests/test_operation_cycle_reset.py`
  → **14 passed**. A suíte completa **não** foi rodada.
- Matcher novo do `stop`: dry-run casou exatamente a árvore zumbi
  (`py.exe` + `python.exe` do uvicorn) e nada mais; o kill real matou só ela.
- API atual (PID 16504) roda com flag + enxugamento; `/health` e todos os
  endpoints do dash em 200 via proxy; último erro de proxy no `web.log` às
  21:59:32 (antes do primeiro reinício) — nenhum desde então.
- Processos: API reiniciada 2× (zumbi → flag → enxugamento); worker MT5,
  supervisor ICT, AI reviewer e jobs de calendário/forense intactos.

## 5. O que NÃO foi alterado (dívidas visíveis, fora do escopo)

- **Storage:** snapshots de 5 s persistem posições completas (~34 KB cada);
  `data/ops.sqlite` já tem **396 MB**. Relacionado ao item 3.2 acima.
- **Estado da conta:** grade de posições simultâneas numa única tarde
  (detalhes operacionais omitidos) — dado operacional, não defeito de código.
- **Frontend:** mensagem genérica `Falha na API` não distingue 502-vindo-do-proxy
  de erro real do servidor (`src/lib.jsx:10`; sugestão P3, não implementada).
- **Dívida D5** (`docs/history/AI_AGENT_LENS_ANALISE_INTEGRACAO.md`) já apontava
  o polling pesado do `/api/history`; este fix mitiga o tamanho, não fecha a
  dívida de I/O.

## 6. Como reverter

- **Os 3 `.bat`:** `git checkout -- run_dashboard.bat start_services.bat
  stop_dashboard.bat` (não há outras mudanças neles).
- **`api/main.py` / `tests/test_api_contract.py`:** mudanças **misturadas** com
  as pré-existentes do operador — **não** usar `git checkout` no arquivo
  inteiro (apagaria o trabalho NaN). Reverter manualmente apenas o hunk de
  `history()` e o teste reescrito.
- **Operacional:** reverter exige novo reinício pelo `run_dashboard.bat`; sem a
  flag, o zumbi volta a ser possível sob RST durante o accept.

## 7. Adendo 2026-12-12 — estado atual de cada limitação (branch `fix/api-zombie-consolidated`)

| Item da §3/§5 | Estado | Commit |
|---|---|---|
| 3.2 I/O do payload (`SELECT payload` ~15 MB/chamada) | **Resolvido**: `list_curve` lê só colunas; medido ao vivo 78 KB / 33 ms | `4277bec` |
| 3.3 Quebra de contrato `positions` | Mitigado: campo vira opt-in `?include=positions`; consumidores em `.py/.bat/.ps1` grepados (só frontend+testes) | `be42ddf` |
| 3.4 Cobertura NaN em positions | Coberto: payload legado passa por `_json_safe`; teste opt-in incluído | `d6a2634`, `be42ddf` |
| 3.6 EF_API (8174) sem flag | **Resolvido**: flag nos dois lançadores do EdgeFinder + `start_api.cmd` único | `1f580fa`, rodada 2 |
| 3.8 Artefatos em `%TEMP%` | **Resolvido**: `tools/repro/` versionado + teste de storm gated | rodada 2 |
| §5 Storage sem teto | Parcial: trim desligado (zero-perda), `disk_free_bytes`/`disk_alert` no health; arquivo mensal (T3.6) adiado | `5352e9c`, `f176050` |
| §5 Mensagem genérica `Falha na API` | **Resolvido**: 502 → "API reiniciando, reconectando…" + retry GET único | rodada 2 |
| §5 Dívida D5 (polling pesado) | Mitigada (payload 15 MB → 78 KB; poller sem sobreposição) | `4277bec`, `f9e6f37` |
| Fase 6 (storm/soak) | **Pendente**: prova principal mora em `tools/repro/`; soak = log do watchdog (zero restart/alert) | — |

Nota: os commits anteriores a este adendo ainda contêm os detalhes operacionais
originais (símbolos/janela) no histórico — quem já acessou a branch pública os viu;
a generalização acima vale para o tip atual.
