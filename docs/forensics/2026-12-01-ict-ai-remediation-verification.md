# Verificação da remediação operacional ICT IA — 1º de dezembro de 2026

## Estado desta verificação

**Aplicação operacional realizada, sem backup.** Foram removidas **819 avaliações**
(643 StepFun e 176 Kimi), além de referências atribuíveis nos derivados IA.
Somente MiniMax e Drex permanecem ativos. O código testado foi aplicado por
manifesto de 41 arquivos no checkout operacional; schema atualizado de 11 para 15.
A revisão independente integrada encontrou três Important e um Minor, sem
Critical demonstrado. Os três Important foram corrigidos com regressões RED→GREEN;
o gate completo passou: **1419 passed, 3 skipped, zero falhas em 306,76 s**.
API, supervisor/worker ICT e revisor foram retomados; MT5/worker operacional e web
permaneceram nos processos originais. Não houve commit, push ou merge.

Verificação de runtime em **2026-12-01 às 10:33:30 UTC**: seis GETs HTTP200,
revisor no ciclo8, nenhuma avaliação dos modelos retirados e hashes do histórico
protegido conferidos nos limites descritos abaixo. **Aceite visual não comprovado
e contexto externo real indisponível**; isso não é uma declaração de recuperação
do produtor nem de vantagem financeira.

## Escopo e limites autorizados

- Retirar somente `stepfun-ai/step-5-preview` e `moonshotai/kimi-k3.1-pro` da
  configuração ativa, UI e registros operacionais atribuíveis a esses IDs.
- Exclusão definitiva, sem backup; preservar Git e documentos forenses.
- Preservar avaliações dos demais modelos, ideias, resultados, trades,
  decisões Drex e conteúdo não IA dos relatórios mistos.
- Manter `ICT_AI_GATE=false`, `ICT_AI_PAIRED_PROMPTS=false`, proteções e
  permissões operacionais existentes. Não ativar experimento pago pareado.
- Não parar o worker operacional/MT5 nem fazer commit, push ou merge.

## Evidência de testes já observada

| Verificação | Resultado observado |
| --- | --- |
| Limpeza seletiva, `tests/test_ai_retirement.py` | 13 passed; cinco regressões novas RED→GREEN |
| Correções integradas de fixtures/schema/calendário | 120 passed em 27,11 s |
| Primeira suíte offline completa | 1383 passed, 3 skipped, 4 failed |
| Suíte offline subsequente | 1392 passed, 3 skipped, 1 failed em 359,44 s |
| Falha remanescente dessa suíte | `test_migrations_are_idempotent` esperava schema13; schema14 já implementado |
| Arquivo de testes após corrigir somente essa expectativa | `tests/test_sqlite_store.py`: 12 passed em 0,67 s |
| Suíte offline de release após a correção | **1393 passed, 3 skipped, sem falhas, em 423,80 s** |
| Frontend completo | `node --test tests/*.test.mjs`: 25 passed, 0 failed |
| Build | `npm run build`: sucesso |
| Integridade do diff | `git diff --check`: exit0; apenas avisos CRLF |
| Important1: relógio/caps entre processos | 4 regressões RED→GREEN; runtime + regressões: 14 passed |
| Important2: recuperação/atomicidade/concorrência da migração13 | 13 regressões RED→GREEN; runtime + SQLite + regressões: 39 passed |
| Important3: despacho prospectivo e admissão na persistência | 9 regressões RED→GREEN; verificação integrada focada: **219 passed em 44,95 s** |
| Frontend/build/diff-check após os três fixes | 25 passed, 0 failed; build sucesso; diff-check exit0 |
| Suíte offline completa pós-fixes, `PROVIDER_SMOKE=0` | **1419 passed, 3 skipped, zero falhas em 306,76 s** |
| Encerramento Task7: limpeza + regressões de release + coortes | **58 passed em 12,50 s**, transporte offline isolado |
| Frontend repetido no encerramento | **25 passed, 0 failed** |

Schema atual no código: **15**. A migração15 é aditiva e registra
`dispatch_started_at_epoch`/`prospective_eligible`; histórico anterior permanece
NULL/false, sem inventar evidência prospectiva. Ideia resolvida na fila não é
despachada; resolução durante transporte/persistência exclui a revisão da
evidência financeira. Resolução posterior pode rotular uma observação concluída.

**Minor adiado:** `reviews_today` diagnóstico do worker usa população/data local
distinta da projeção pública UTC compartilhada. Não controla os caps de transporte;
fica fora do fix pass de bloqueios. Não houve segunda revisão independente.

A suíte offline de release executou com `PROVIDER_SMOKE=0`; seu resultado foi
recebido integralmente na notificação de término. Os testes usam base/diretórios
temporários e transporte simulado; nenhum smoke test live foi habilitado.

## Inventário inicial e baseline definitivo

Diretório efetivo: `C:/Users/aland/Metatrader Dash/MT5-Dash`.
Base: `data/ops.sqlite`, schema11 antes da aplicação. HEAD de origem e destino:
`15bb796614e10c74b12a97e7f1a5bbcef58a29df`.

| População inventariada | Quantidade |
| --- | ---: |
| Todas as avaliações IA | 3479 |
| StepFun autorizado para exclusão | 640 |
| Kimi autorizado para exclusão | 173 |
| Avaliações dos demais modelos a preservar | 2666 |
| Ideias | 504 |
| Decisões Drex | 839 |
| Trades | 5258 |
| Auditorias de comandos | 11797 |

Essas quantidades são o inventário inicial, **não as contagens de exclusão**.
Os escritores antigos continuaram sua atividade autorizada até a drenagem.
O baseline definitivo foi capturado depois de confirmar a saída desses processos:

| Baseline definitivo pós-drenagem | Quantidade |
| --- | ---: |
| Todas as avaliações IA antes da limpeza | 3489 |
| StepFun excluídas | 643 |
| Kimi excluídas | 176 |
| Avaliações dos demais modelos preservadas | 2670 |
| Ideias | 504 |
| Decisões Drex | 840 |
| Trades | 5258 |
| Auditorias de comandos | 11798 |

O artefato scratch `inventory-readonly.json` contém apenas contagens e hashes,
não cópias dos dados. A comparação de preservação considera as colunas originais
das avaliações e o conteúdo não IA dos relatórios.

Configuração observada: `ICT_AI_GATE=false`, `ENABLE_SIGNALS=false`,
`OPERATIONAL_ALLOW_COMMANDS=true`; `.env` e `.env.ai` sem overrides de modelo.
Credenciais não foram impressas nem alteradas.

PIDs antigos reconfirmados por comando e encerrados graciosamente: revisor428/
launcher27536/cmd4856; API25164/launcher5676/cmd21716; supervisor ICT2488/
launcher16552/cmd16136/worker1648. A drenagem esperou a saída dos escritores antes
de capturar o baseline e limpar registros. Não houve parada ampla de Python.

Os seis GETs do runtime antigo responderam HTTP200: `/health`, `/api/ict/health`,
`/api/ict/ai/status`, `/api/ict/ai/command`, `/api/context`, `/api/ict/drift`.
Isso é baseline, não prova de implantação nova. `/health` confirmou
`bridge_only=true`.

## Aplicação e exclusões efetivas

- Manifesto41 aplicado com HEAD, preimages e SHA256 conferidos; nenhuma base,
  credencial ou cópia de backup criada. Documentação final é sincronizada
  separadamente, preservando os hashes originais no manifesto.
- Migrações12–15 instaladas. A simulação manteve todas as3489 avaliações e o
  digest protegido idêntico. Aplicação real:819 exclusões, `normalized_guardar=0`,
  `unhandled=[]`; nenhuma aposentadoria ampla de outros modelos executada.
- Seções IA dos relatórios W46/W48/W49 e de `kv:ict_weekly_report` recalculadas
  no schema legado conhecido e na janela original. Conteúdo não IA idêntico.
  Snapshot antigo do revisor invalidado e regenerado pelo serviço retomado.
- `logs/ict_ai.log`: apenas um registro explicitamente atribuível removido;
  demais510 registros preservados. Registros anônimos não foram atribuídos por
  suposição. Git e documentos forenses foram mantidos; não se afirma apagamento
  físico de bytes em disco/WAL.
- Tombstones dos dois IDs e triggers INSERT/UPDATE confirmados. Ausência dos
  IDs nas avaliações, respostas públicas IA, relatórios tratados e log dedicado
  reconfirmada depois de vários ciclos; testes cobrem bloqueio de escritor antigo.

## Preservação e limite da comparação pós-retomada

**Imediatamente após a limpeza, antes do restart**, os digests foram idênticos
para todas as colunas originais das2670 avaliações dos demais modelos, todas
as504 ideias,840 decisões Drex,5258 trades e11798 auditorias; também para
`.env`, `.env.ai`, documento forense preexistente e conteúdo não IA dos relatórios.
Evidência: `preservation-before.json` versus `preservation-after-cleanup.json`.

Após a retomada, o primeiro comparador falhou com `AssertionError`: tentou
comparar a tabela Drex inteira, já com851 linhas, ao baseline840. O artefato
`preservation-post-cycle.json` foi mantido, não substituído por um falso sucesso.
A verificação corrigida selecionou as840 primeiras linhas por `rowid` e comparou
o hash agregado completo ao original: **idêntico**. A igualdade é demonstrada
pelo hash, não presumida pela ordem ou quantidade. No ciclo8, havia859 decisões
Drex, com as840 originais intactas;2693 avaliações, com as2670 legadas intactas;
5258 trades idênticos e11799 auditorias, com as11798 originais intactas.

O hash da tabela de ideias mudou após a retomada, permanecendo504 linhas.
O fluxo existente `alert_worker.py:1001` chama `IdeaTracker.evaluate_symbol()`;
`idea_tracker.py:198–250` recalcula ciclo de vida/métricas e persiste alterações;
`sqlite_store.py:720–785` atualiza o payload e `updated_at`. Foram observadas
atualizações posteriores ao restart. **Não se afirma igualdade das ideias após
a retomada nem atribuição individual de cada alteração**: o baseline guarda
somente hash agregado, não preimages por linha. A preservação exata durante a
limpeza já havia sido comprovada antes de reativar esses escritores normais.

## Serviços, build servido e ciclos observados

| Serviço | Processo Python/Node atual | Launcher/cmd |
| --- | ---: | --- |
| API, listener127.0.0.1:8000 | 24092 | 16844 /8860 |
| Supervisor ICT /worker ICT | 8140 /17948 | 25440 /24468 |
| Revisor IA | 16780 | 1620 /24084 |
| Worker operacional/MT5, preservado | 8000 | 18828 /29384 |
| Web, listener127.0.0.1:5173, preservado | 16512 | ancestrais19512 /9228 /21984 |

Os três serviços necessários foram iniciados no checkout operacional com
Python3.14 e logs em append. Não houve restart do worker operacional, web ou
navegador. PID8000 é o worker operacional; porta8000 é o listener da API24092.

O build operacional foi concluído e servido pelo processo web original.
HTML e assets obtidos por HTTP conferem byte a byte com `dist`:
`/assets/index-x35PEQCi.js`, `/assets/index-dsRuGdQ6.css`.
SHA256 do HTML: `214642d0bddc7bd6c81cc505d53b1156b2c04bb6a3291d51427e2c6ebae17b64`.
Isso prova a versão servida, **não substitui QA visual**.

Os seis GETs listados acima responderam200 inicialmente, no ciclo3 e na captura
final do ciclo8, no mesmo PID do revisor. Na captura de10:33:30 UTC:23 revisões,
zero failed, lista de erros vazia; uma chamada MiniMax em voo e nenhuma Drex.
As observações respeitaram no máximo duas chamadas simultâneas, uma por braço;
os testes verificam essa restrição além das capturas pontuais.

Ledger compartilhado UTC: cobertura inicial em **2026-12-01T10:24:56Z**
(epoch1796120696),28 tentativas na captura final (Drex19, MiniMax9, incluindo uma
iniciada), soma por braço consistente com o total publicado. Caps preservados:
15000/dia global,1000/h,2500/dia por braço. Atividade normal continua, portanto
essas contagens são uma fotografia, não um total permanente. Não se inventou
consumo anterior à cobertura nem foram feitas chamadas pagas manuais de teste.

Flags reconfirmadas: `ICT_AI_GATE=false`, `ICT_AI_PAIRED_PROMPTS=false`,
`ENABLE_SIGNALS=false`, `OPERATIONAL_ALLOW_COMMANDS=true`. `leader=null`;
nenhum gate, coleta pareada ou promoção automática ativado. Histórico legado
permanece sem evidência prospectiva inventada. Contexto: `unavailable/missing`,
não um estado saudável sintético.

## Bloqueios externos comprovados

### Contexto real

Não foi encontrado produtor EdgeFinder em execução, `refresh_worker_status.json`,
`refresh_worker.lock` ou `shared-contracts/context.v1.json`.
O `build_context_contract()` existente usa `build_asset_overview()`, cujos fatores
de score são `development_fixture`. Exportar novamente ou iniciar o job de 15
minutos não transformaria esses fatores em observações reais. Portanto, não foi
iniciado produtor/scanner adicional nem exportada uma publicação sintética como
recuperação. O consumidor deve manter o motivo explícito de indisponibilidade.

### Validação visual

O diagnóstico Tabbit retornou `CLI_REGISTRATION_UNAVAILABLE`. Nenhum navegador
foi reiniciado e nenhum registro foi reparado. Os testes automatizados de
renderização/polling e o build passaram, mas **aceite visual não foi comprovado**.

## Registro de execução

Detalhes dos testes, decisões, manifesto e resultados operacionais são
mantidos em `.superpowers/sdd/2026-12-01-ict-ai-operational-remediation/`.
O ledger `progress.md` é preservado porque não há commits autorizados.
`operational-final-verification.json` registra as verificações read-only;
`operational-final-processes.json` registra identidades e listeners;
`maintenance-applied.json` registra exclusões reais. As evidências contêm hashes,
contagens e diagnóstico operacional, não backup dos registros excluídos.
