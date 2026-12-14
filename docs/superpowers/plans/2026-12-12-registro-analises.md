# Registro obrigatório de análises — plano de execução

> **For agentic workers:** usar `executing-plans` para execução inline; acompanhar os itens abaixo.

**Goal:** preservar análises de estratégias e indicadores, inclusive rejeições, com motivos e evidência reproduzível.

**Architecture:** registro canônico em Markdown, instrução persistente no `AGENTS.md` da raiz e referência no Cursor. Consulta GEZEN arquivada fora do runtime, sem dependências novas.

**Tech Stack:** Markdown e Python 3.11+ / SQLite da biblioteca padrão.

**Spec:** solicitação do operador de 2026-12-12 e continuação autorizada com “proceed”: documento central, registro obrigatório e primeira entrada GEZEN MTF Candle Intelligence V1.3.3.

## Restrições e revisão

- Preservar todas as alterações locais anteriores; não fazer commit/push nesta tarefa.
- Não iniciar serviços, MT5, providers nem executar ordens; banco somente leitura.
- Distinguir evidência insuficiente de prova de prejuízo e origem `live` de execução real.
- Não apresentar instrução documental como enforcement automático de CI.
- Não retroclassificar análises antigas como se tivessem sido revalidadas.

## Tarefa única — registro, instruções e evidência

**Arquivos:** criar `AGENTS.md`, `docs/ANALISES_ESTRATEGIAS_INDICADORES.md`, `docs/forensics/evidence/2026-12-12-gezen-ict.py` e transcrição `.txt`; acrescentar referências em `.cursorrules`, `README.md`, `docs/README.md` e `docs/DECISIONS.md`.

- [x] Arquivar sem mudar a lógica da consulta já usada; executar com `--db data/ops.sqlite --cutoff 2026-12-12` e preservar a saída.
- [x] Criar política, modelo e entrada GEZEN com hipóteses, controles, custos, amostra, limitações, decisão e reabertura.
- [x] Configurar regra de encerramento no `AGENTS.md`, referenciar no Cursor e nos índices/ADR.
- [x] Verificar reprodução, sintaxe do script, links locais, rastreabilidade Git e diff restrito aos arquivos desta tarefa.

**Aceite:** saída reproduzida compatível com a entrada; links válidos; nenhuma alteração de runtime. A validação não equivale a backtest de estratégia autônoma nem a aceite operacional.

## Evidência de execução — 2026-12-12

- Consulta reexecutada com Python 3.14.10, saída 0; comparação automática da saída com a transcrição passou.
- Consulta arquivada textualmente idêntica à temporária original; `ast.parse` passou.
- 33 links/âncoras locais verificados; `git diff --check` passou (apenas avisos Git de conversão LF/CRLF).
- Revisão independente somente leitura por subagente `general`: nenhum problema Critical/Important/Minor no escopo. Sessão `ses_d98303506ffeHDO4E5SQ0SoXX2`.
- Suite de aplicação/build não executados: somente documentação/instruções e preservação da consulta offline, sem alteração de produção.
- Sem commit/push; preservado o trabalho documental preexistente.
