# Etapas 7–9: bloqueio de isolamento em 7B

**Data:** 2 de dezembro de 2026. **Estado:** bloqueado, implementação não concluída.

Pedido: “implemente as etapas 7, 8 e 9”. Base preservada: `0f714ffc116eff9c8a96d950e52b510565bb5fa0`, worktree `research/historical-offline-g1`.

## Bloqueador reproduzido

O replay nativo não tem uma fronteira de importação estritamente offline:

1. `services/ict/backfill.py:28` importa `config`.
2. `config.py:350–351`, quando não há chave de IA no ambiente, importa `services.ai.settings` e chama `api_key()`.
3. `services/ai/settings.py:123,94` tenta abrir `.env.ai` do repositório.

O teste de isolamento bloqueia a importação operacional de IA. Uma segunda sonda em subprocesso, permitindo as definições de settings mas bloqueando aberturas de `.env*`, confirmou a tentativa efetiva de acesso a `.env.ai`. A sentinela bloqueou a leitura antes do conteúdo; não se deve ler, copiar, registrar ou usar uma credencial para fazer pesquisa offline passar no teste.

A tarefa 7B, passo 3, determina **parar e pedir proposta separada de extração**, sem monkeypatch de config/motor, se o módulo não importar com segurança. Esse gate foi aplicado; não foi contornado.

## Trabalho provisório e evidência

- Índice de execução: `docs/superpowers/plans/2026-12-02-historical-offline-7-9.md`; o plano original e o spec permanecem autoridades.
- Candidato **não concluído/não commitado**: `services/research/adapters/ict.py`.
- Novos testes: `tests/research/test_ict_adapter.py`; teste adicional em `tests/research/test_import_boundary.py`, sem alterar os testes originais.
- RED inicial: **10 failed, 11 passed**, por ausência explícita do adaptador.
- Verificação candidata: **1 failed, 23 passed**. Falha: `tests/research/test_import_boundary.py::test_ict_import_has_no_operational_effects`.
- A comparação nativa não vazia campo a campo passou, mas **não** satisfaz o gate de isolamento nem conclui 7B. Não é comprovação de fidelidade histórica/live.
- Evidências locais: `.superpowers/sdd/2026-12-02-historical-offline-7-9/`: `progress.md`, `task-1-red.log`, `task-1-green.log`, `native-import-file-sentinel.log`, `preservation-before.json` e recibo posterior.

Nenhuma unidade deste lote foi declarada completa. 7A não foi reaberta. 7C, 8A–8B e 9A–9C não foram iniciadas. Não houve revisão final, campanha, MT5 real, instalação, download, alteração live, commit, push, merge ou limpeza. Não se executou novamente a suíte geral herdada nesta tentativa bloqueada; seus resultados anteriores não são evidência de conclusão deste lote.

## Próximo passo proposto — exige autorização separada

Extrair o replay puro para um módulo sem imports de config/store/IA, com entradas explícitas. Manter `services.ict.backfill.replay_symbol` como fronteira compatível com os consumidores atuais. Provar igualdade não vazia e ausência de acesso operacional antes de retomar 7B–9C. Isso altera a fronteira nativa e, portanto, **não foi implementado** sob a autorização aditiva atual.

Alternativamente, o usuário pode redefinir o escopo para implementar apenas custos independentes; isso também não é presumido nesta parada.

## Decisões de execução registradas

1. Locais de verificação de fingerprint ficam fora de sua serialização para não contaminar a identidade com paths absolutos; custo se inadequado: transferência entre processos pode não verificar os mesmos arquivos. Ainda não implementado.
2. Fronteira multiprocessing usa payloads JSON e reconstrução, com factories importáveis; custo se inadequado: adaptadores com factories locais precisam de uma política explícita, nunca fallback silencioso. Ainda não implementado.
3. Criar índice/ledger próprios, sem reutilizar ledger encerrado; custo: manter referências entre dois planos.
4. Interpretar o pedido como autorização técnica para as unidades restantes 7–9, não aceite humano G2; custo: integração continua dependente desse aceite.
5. Preservar evidências em vez da limpeza sugerida pela skill; custo: armazenamento local retido.

Não houve revisão de minors novos. Os dois minors herdados permanecem fora do escopo.
