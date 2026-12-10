# Relatório de incidente — ICT parado / sem progresso

**Data:** 29/11/2026. **Fuso dos horários operacionais:** local da máquina, UTC+1.
**Coleta inicial:** aproximadamente 21:20–21:23. **Conferência final:** 21:26.
**Situação:** diagnóstico validado; recuperação operacional e correção de produção não aplicadas.

## 1. Conclusão executiva

O ICT não parou porque seu processo morreu. Ele continuou executando ciclos,
mas deixou de receber dados válidos do worker operacional que acessa o MT5.
O episódio foi registrado com `stall_reason="universe_empty"`: o catálogo
retornado ao ICT estava vazio, apesar de existirem 23 instrumentos desejados.

O gatilho observado foi o encerramento e reinício do terminal MT5 por volta
das **10:08:46**. O terminal voltou a autenticar e sincronizou **1.741 símbolos**,
mas o dashboard permaneceu com leituras inválidas. A falha de recuperação no
código foi reproduzida: respostas `None` não invalidam `MT5Service.connected`;
com essa flag ainda `True`, os leitores não acionam `initialize()` novamente.

Um segundo problema mascara a origem: `GET_ASSETS` converte o retorno
`None` de `symbols_get()` em `[]`. Assim, uma falha de aquisição chega ao ICT
como catálogo vazio e pode ser auditada como comando executado com sucesso.

**Resolução recomendada:** restabelecer de forma controlada a sessão MT5 do
worker operacional e corrigir o tratamento de perda de sessão/reconexão.
Reiniciar somente o ICT ou silenciar seu watchdog não resolve a origem.

## 2. Linha do tempo

Todos os eventos abaixo ocorreram em **29/11/2026**, no fuso UTC+1.

| Horário | Evidência / evento |
|---|---|
| 10:00:24 | Último alerta de mercado informado pelo watchdog. |
| 10:08:27 | Último progresso informado pelo ICT. |
| Aproximadamente 10:08:46 | Último snapshot operacional válido, estimado pela idade do último dado bom. |
| 10:08:45.869 | Diário do terminal registra início do encerramento. |
| 10:08:47.777 | Diário registra conclusão do shutdown. |
| 10:08:49.223 | `worker.log`: `MT5 history unavailable: history_deals_get returned None`. |
| 10:08:51 | Horário de início observado do novo processo do terminal. |
| 10:08:53.981 | Diário registra inicialização do terminal. |
| 10:08:55.759 | Terminal volta a autenticar. |
| 10:08:56.085 | Terminal registra sincronização de 1.741 símbolos. |
| 10:45:14 | Alerta `SYSTEM_STALL`, id SQLite `16715`, motivo `universe_empty`. |
| 21:14:00 | Último lembrete informado pelo watchdog na coleta. |
| 21:14:01.829 | Registro correspondente de `ict_system_stall` no log de som. |
| 21:26 | Conferência final ainda mostra worker operacional e ICT em `DEGRADED`. |

O último progresso antecede o reinício; esse horário isolado não prova o
instante exato da perda de conexão. A sequência do diário e o primeiro erro
de histórico sustentam o reinício como gatilho observado. **Não foi
identificado o motivo do reinício do terminal.**

## 3. Estado encontrado

### Worker operacional

Na conferência de **21:26:34**, o snapshot mostrava:

```text
state=DEGRADED
worker_alive=True
poll_thread_alive=True
connected=True
valid=False
stale_data=True
last_ok_age=40668 segundos, aproximadamente 11h18min
error=MT5 returned an invalid account or position snapshot
```

O snapshot continuava sendo publicado. Na coleta inicial, as filas MT5
tinham profundidade `high=0` e `bulk=0`: não havia evidência de fila acumulada
ou de thread de polling morta. `connected=True` era um estado lógico
incompatível com as leituras inválidas, não uma comprovação de sessão saudável.

### ICT

Status atualizado às **21:26:20**:

```text
state=DEGRADED
mode=structural-only
pid=10688
cycles=8586
stall_watchdog.stalled=True
stall_watchdog.reason=universe_empty
stall_watchdog.last_progress_at=2026-11-29T10:08:27
universe.desired=23
universe.catalog_symbols=0
universe.mapped=23
```

`mapped=23` não demonstra recuperação: o ICT preservou o mapeamento anterior,
como indica `preserved_previous=True`. A resolução atual falhou com
`universe_resolution_empty: desired=23 catalog=0`.
Os erros incluem `No rates for XAUUSD H4` e equivalentes para os demais
instrumentos. A coleta inicial também encontrou falhas em BTCUSD e ETHUSD.

As 69 linhas de watermarks consultadas na coleta inicial tinham status
agregado `market_closed`, mas o bloco de aquisição indicava `stale`,
`ok=False` e erros. Portanto, esse rótulo não comprova aquisição saudável.
O fechamento de mercado no domingo não explica, por si só, a combinação de
catálogo vazio, conta/posições inválidas e falhas generalizadas de histórico.

## 4. Causa técnica e encadeamento

### Falha principal: conexão lógica obsoleta impede recuperação

Referências no checkout examinado:

- `services/mt5_service.py:315–359`: `initialize()` estabelece a conexão e
  atualiza `self.connected`.
- `services/mt5_service.py:376–400`: `get_account_info()` só tenta inicializar
  se `connected` for falso; se `account_info()` retorna `None`, apenas retorna
  `None`, sem invalidar a flag.
- `services/mt5_service.py:535–566`: o mesmo bloqueio existe em
  `get_positions()`; retorno `None` marca o snapshot como inválido, mas não
  força uma nova conexão.
- `services/operational_runtime.py:330–367`: `poll_once()` preserva os dados
  anteriores e publica estado degradado, mas esse caminho não reconecta.

Consequência: o processo fica vivo e repete leituras inválidas indefinidamente
enquanto `connected` permanecer `True`.

### Falha contribuinte: erro nativo convertido em catálogo vazio

Em `services/operational_runtime.py:694–700`, a expressão
`run_serialized(mt5.symbols_get, ...) or []` não distingue ausência de resposta
de uma lista realmente vazia. O ICT então falha ao resolver seu universo,
preserva os nomes anteriores e aciona o watchdog.

O alerta está em `services/ict/alert_worker.py`, nas rotinas
`maybe_stall_watchdog()` e `refresh_universe()`; ele é o detector do problema,
não sua origem. O episódio atual é `universe_empty`, não o ramo genérico
`no_progress_no_alert`.

### Limites da conclusão

- O reinício do terminal e a persistência da degradação estão documentados.
- A ausência de reconexão sob `connected=True` foi comprovada com os métodos
  reais e respostas simuladas.
- A ruptura persistente da sessão de integração após o reinício é a
  explicação sustentada pelo conjunto de evidências. O código nativo exato
  de falha IPC não foi preservado nas mensagens analisadas; não é possível
  atribuir um `mt5.last_error()` específico retroativamente.
- Não há evidência suficiente para atribuir o reinício a atualização,
  intervenção manual ou falha da corretora.

## 5. Validação executada sem MT5 real

### Reprodução isolada da falha

Foram extraídos via AST os métodos reais `get_account_info()`,
`get_positions()`, `poll_once()` e `execute_command()`. O módulo MT5 e as
dependências externas foram substituídos por mocks no processo isolado.
Resultado: **quatro verificações aprovadas, processo com exit code 0**.

1. Três ciclos com conta/posições retornando `None` mantiveram
   `connected=True` e produziram **zero chamadas a `initialize()`**.
2. `poll_once()` publicou `DEGRADED`, sem disparar reconexão.
3. `GET_ASSETS` retornou `[]` para `symbols_get() == None`, sem exceção.
4. No controle com `connected=False`, o leitor chamou `initialize()`.

A mensagem `Failed to initialize MT5: simulated unavailable` pertence ao
quarto cenário simulado; não representa uma intervenção no terminal real.

### Testes existentes selecionados

```powershell
py -3.14 -B -m pytest -q -ra tests/test_ict_alert_worker.py tests/test_automation_resilience.py tests/test_runtime_contract.py::test_failed_poll_keeps_last_published_journal_and_alerts tests/test_runtime_contract.py::test_runtime_poll_does_not_race_notification_journal_observer
```

**Resultado: 27 passed in 28.46s; exit code 0.**

A seleção cobre watchdog, preservação do universo, contratos de polling e
segurança com mocks/armazenamento temporário. Não foi executada a suíte
inteira. Esses testes aprovados não eliminam o bug reproduzido nem validam
a recuperação em produção.

## 6. Resolução operacional recomendada — ainda não executada

1. **Antes de interromper qualquer serviço**, conferir diretamente no
   terminal a conta, posições e proteções existentes. Não usar dados antigos
   do dashboard como confirmação da situação atual. Planejar a interrupção
   dos monitores locais, sobretudo se houver operação aberta.
2. Confirmar que o terminal correto está autenticado e com seu catálogo
   carregado. O diário já demonstra que isso ocorreu após o reinício;
   reiniciar novamente o terminal não é a primeira medida indicada.
3. Restabelecer a sessão pelo componente proprietário do MT5. Na versão
   examinada, não há ramo dedicado `RECONNECT` em `execute_command()`.
   Após autorização operacional, a alternativa é **reinício controlado do
   processo do worker operacional**, pelo mecanismo habitual de supervisão,
   sem criar uma segunda instância concorrente. Seu `start()` usa caminho,
   login e servidor configurados (`operational_runtime.py:229–274`).
4. Não chamar MT5 de outro processo apenas para tentar reparar a sessão
   existente. Não apagar banco, snapshots ou configurações de proteção.
5. Após confirmar aquisição válida, permitir a próxima atualização do
   universo/ciclo ICT. Reiniciar apenas o ICT não reabre a sessão MT5 do
   worker operacional. Reiniciar o ICT só deve ser considerado depois, se
   ele não retomar mesmo com a origem comprovadamente saudável.
6. Só declarar recuperação após os critérios abaixo. Se a nova conexão
   falhar, interromper novas tentativas manuais cegas e coletar o erro nativo.

O reinício é uma medida de recuperação proposta, **não testada neste
incidente**. Ele não substitui a correção definitiva.

## 7. Correção definitiva proposta — não implementada

- Detectar perda de sessão por falhas autoritativas de conta/posições e
  diagnóstico da conexão; não tratar ausência de novas velas como perda de
  sessão. Invalidar o estado lógico quando a falha de sessão for confirmada.
- Centralizar a reconexão, serializada na thread proprietária do MT5, com
  backoff limitado, sem tempestade de tentativas ou chamadas concorrentes.
  Preservar caminho, conta e servidor configurados: os retries atuais dos
  leitores chamam `initialize()` sem esses argumentos explícitos.
- Considerar a sessão restaurada somente após leituras válidas de conta e
  posições; lista de posições vazia válida deve continuar distinta de `None`.
- Preservar o último snapshot bom e os gates de segurança durante a falha.
  Não interpretar snapshot inválido como conta sem posições nem desarmar
  proteção com base nessa leitura.
- Em `GET_ASSETS`, tratar `None` como falha de aquisição, em vez de sucesso
  com lista vazia. Capturar `mt5.last_error()` junto da chamada, na thread
  proprietária, antes que outra operação possa sobrescrever o diagnóstico.
- Publicar estado real da conexão, tentativas e último erro, distinguindo
  processo ativo, sessão válida, aquisição e fechamento de mercado.

### Regressões necessárias para a implementação

- Conexão antes válida, terminal reiniciado, leituras `None`: ocorre
  reconexão controlada e o polling volta a publicar dados válidos.
- Reconexão falha repetidamente: backoff respeitado, sem deadlock nem
  duplicação da thread proprietária; diagnóstico preservado.
- `symbols_get() == None` gera erro explícito; não é sucesso de catálogo.
- Conta/posições inválidas preservam last-good e intenção de proteção.
- Retorno de posições vazio, mas válido, continua aceito como conta flat.
- Mercado fechado com histórico disponível não gera reconexão desnecessária.
- Sessão recuperada: ICT resolve o catálogo e o watchdog deixa de indicar
  `universe_empty` sem depender de apagar seus registros.

## 8. Critérios verificáveis de recuperação

- [ ] Snapshot operacional com `valid=True`, `stale_data=False` e idade do
  último dado bom compatível com o polling; conta e posições autoritativas.
- [ ] `GET_ASSETS` retorna catálogo não vazio e os instrumentos esperados
  são resolvidos; não basta `mapped=23` herdado do mapeamento anterior.
- [ ] `GET_RATES` retorna histórico válido para uma amostra dos instrumentos
  configurados, considerando sessão e disponibilidade na corretora.
- [ ] ICT volta a adquirir/processar dados; aquisição deixa de falhar e o
  motivo `universe_empty` desaparece. Progresso temporal deve ser avaliado
  de acordo com os fechamentos de barras esperados, não por novos sinais.
- [ ] Monitores e proteções locais reconciliados com o estado real, sem
  duplicação de workers ou alteração indevida do plano operacional.
- [ ] Simulação de nova perda de sessão passa nos testes de regressão antes
  de qualquer validação controlada no ambiente real.

Não é necessário surgir um novo alerta de mercado para comprovar saúde:
aquisição válida e mercado sem sinais são compatíveis.

## 9. Fontes e escopo da intervenção

- `data/ops.sqlite`, aberto com URI SQLite `mode=ro`: `kv` /
  `ict_worker_status`, `alerts` / id `16715`, `commands_audit` e
  `ict_watermarks`. A auditoria de comandos não contém o resultado completo;
  `success=True` isoladamente não prova catálogo não vazio.
- `data/operational_bridge/snapshot.json`.
- `worker.log`, `logs/sound_log.jsonl` e
  `data/ict/alerts-2026-11-29.v1.jsonl`.
- Diário UTF-16 do terminal:
  `C:\Users\aland\AppData\Roaming\MetaQuotes\Terminal\D0E8209F77C8CF37AD8BF550E51FF075\logs\20261129.log`,
  especialmente linhas 114–119 e 133–157 do arquivo examinado.
- Código e testes referenciados acima. O grafo existente foi usado como
  orientação inicial; os fatos foram conferidos no checkout e nos registros,
  sem tomar cópias em `recovered-worktrees` como código operacional.

O checkout estava limpo antes da criação deste relatório. Nenhum código de
produção foi alterado, nenhum serviço foi reiniciado, nenhuma ordem foi
enviada e nenhuma recuperação real foi tentada nesta investigação.
O único arquivo criado no repositório é este relatório; não houve commit
ou push. **O incidente permanece sem aceite operacional de resolução.**
