# Estado da implementação — 29/09/2026

> **Reconciliação (2026-12-10):** `historical`. “Entregue” e contagens abaixo pertencem à rodada de 29/09. Consulte [STATUS](../STATUS.md) para o HEAD e [DECISIONS](../DECISIONS.md) para substituições posteriores.

Complementa `FORENSIC_STATUS_2026-09-29.md`. O relatório forense documenta o checkout anterior; esta página documenta as alterações entregues nesta rodada. Planos históricos permanecem para rastreabilidade.

## Entregue

| Fase | Estado | Código / comportamento |
|---|---|---|
| 0 — baseline | Concluída localmente | Testes Python e builds Vite de ambos os projetos; documentação do modelo fixture/last-good. Não há pipeline CI implantado nesta rodada. |
| 1 — Dash degradado | Implementada | `services/operational_runtime.py` preserva diário, alertas, estatísticas, conta e posições ao publicar falha do poll; `per_section_age` identifica seções retidas. `services/mt5_service.py` expõe médias de espera/execução das filas high/bulk. |
| 2 — EdgeFinder ownership | Implementada para GET de preços, score history, PCR e ranking | GET lê last-good/fixture; `jobs/refresh_worker.py` coleta séries diárias/intraday/profundas, VIX/FRED e exporta contratos. `POST /api/releases/update` envia request atômico ao worker e `GET /api/releases/update/{job_id}` consulta o resultado; CLI de manutenção pode executar escrita intencionalmente. |
| 3 — scheduler/ranking | Implementada com ressalvas | Contratos são exportados em thread própria; heartbeat a cada 5s; ranking pré-computado no worker, persistido em `data/store/top_setups.json`, cache em memória por chave e sinalização real de `cached`, `stale`, `partial`, `missing` e `computed_at`. |
| 4 — consistência/saúde | Implementada | Scanner e detalhe leem mesma cotação cached-only; qualidade da quote separada da qualidade do score (fixture); cobertura do provider, com timestamp por ativo, e integridade dos históricos disponíveis via health/data-health. |
| 5 — operação | Parcial | Launcher cria pasta de logs, abre o log certo e verifica PID + heartbeat; MT5 registra médias de fila/execução. O ensaio real de carga com terminal MT5 e provedores não foi realizado. |

## Contratos e limites importantes

- EdgeFinder é read-only no sentido **sem execução de ordens**. A API no modo padrão não grava preços/PCR/score history em GET. Rotas e adaptadores de macro, COT, calendário, opções e cenários possuem caches próprios e podem consultar provedores ou manter caches no caminho de leitura; uma garantia abrangente de processo API sem escrita exige migração específica desses módulos. `EF_API_EMBEDDED_WORKERS=1` mantém compatibilidade legada e aceita atualização em processo.
- Ranking sem pré-cálculo ainda faz a primeira composição no request; ranking pré-computado antigo é servido como stale. Um job nativo bloqueado pode continuar sem deadline efetivo, embora não bloqueie mais o loop de exportação de contratos; exclusão mútua do refresh worker é feita com lock de arquivo.
- A cotação pode ser live/stale enquanto o score legado do scanner/overview continua fixture; nunca interpretar `quote_quality=live` como score live.
- O status do worker registra heartbeat e tarefas em andamento; o launcher usa PID + idade para evitar abrir segundo processo, mas a verificação não prova que aquele PID pertence ao aplicativo. O lock do writer é a proteção definitiva.
- As métricas `mt5_queues.queue_wait_ms`/`execution_ms` são médias acumuladas desde o boot, não percentis; os limites de safety/ICT exigem medição em ambiente real antes de fixar SLA.

## Verificação e próximos testes operacionais

No diretório pai: `py -m pytest -q` e `npm run build`. Em `edgefinder-clone/`: executar os mesmos comandos. Testes de regressão verificam preservação do snapshot, scanner/detalhe com quote igual e GET sem fetch, cache por chave e ranking parcial, além de PCR coletado pelo job antes de ser servido.

Verificado nesta rodada: Dash **92 testes aprovados**; EdgeFinder **293 testes aprovados** (incluindo fila de releases, resultado e falha consultados pela API); os dois builds Vite concluídos; `git diff --check` sem erros (somente avisos locais de LF/CRLF).

Para validação manual: (1) iniciar EdgeFinder com `logs/` removida apenas em cópia de teste; (2) observar heartbeat, ranking e contratos durante uma captura de releases lenta; (3) verificar `storage_errors` com histórico truncado em store temporário; (4) validar índices de fila MT5 sob sweep ICT com terminal disponível. Não remover dados reais para simular falhas.
