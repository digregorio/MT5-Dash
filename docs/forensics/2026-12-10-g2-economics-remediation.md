# Inventário histórico G2 — economia de backtests

Recorte inclusivo: runs não-USD desde **2025-12-25**.
Auditoria somente de leitura; nenhum banco ou histórico foi alterado.

## Resumo

- Runs examinados: **indisponível**.
- Runs não-USD no recorte: **indisponível**.
- Runs em `R` permanecem separados; `blocked` e `legacy_unverified` são excluídos.
- `verified_metadata` é preservado, nunca rebaixado retroativamente.

## Fontes disponíveis na raiz auditada

Nenhuma fonte de histórico disponível; isso é um limite, não universo zero.

## Classificações e exclusões

Contagens indisponíveis por ausência de fonte legível de histórico.

## Limites

- `no_sources`: 1.

## Runs no recorte

Inventário de runs indisponível; não inferir zero.

## Evidência de execução

Inventário executado somente contra a raiz desta worktree:

```text
py -3.14 scripts/audit_backtest_economics_history.py --root . --output docs/forensics/2026-12-10-g2-economics-remediation.md
```

Resultado: `sources=[]`, `total_scanned=null`, `total_in_scope=null` e
`limits={"no_sources": 1}`. A descoberta cobriu bancos `.db`, `.sqlite` e
`.sqlite3` sob `data/`, além de `data/backtest_reports/*.json`; nenhum desses
artefatos de histórico está presente. Nenhum caminho de `config.DATA_DIR`,
variável de ambiente ou banco de produção foi consultado.

Testes do classificador, formatos e confinamento do relatório:

```text
py -3.14 -m pytest tests/backtest/test_backtest_economics_policy.py -q
31 passed in 5.59s
```

Gate final G2:

```text
py -3.14 -m pytest tests/backtest tests/test_backtest_matrix.py tests/test_economics_policy.py -q
85 passed in 8.58s
```

## Interpretação e limites

- A moeda de lucro usa snapshot/campo explícito; na ausência dele, somente o
  sufixo de símbolos alfabéticos de seis letras é derivável. Índices e símbolos
  com sufixo sem snapshot ficam em `unknown_profit_currency`, nunca são
  classificados por suposição.
- SQLite é aberto por URI com `mode=ro` e `PRAGMA query_only=ON`; JSON é apenas
  lido. O teste compara os bytes das fontes antes e depois da auditoria.
- A suíte sintética cobre dinheiro legado, `R` com e sem base explícita,
  `blocked`, `verified_metadata`, corte inclusivo, exclusão de USD e
  filtros/contagens. Também cobre conflito JSON×SQLite, conflito R/money e
  duplicatas idênticas: divergência de classificação ou unidade exclui todo o
  grupo e publica `conflicts`, sem escolher a primeira cópia.
- Os testes não substituem o inventário real, que permanece indisponível nesta
  worktree.
