# Aprovação humana — manifesto research da integração (2026-12-14)

**Data da aprovação:** 2026-12-14
**Decisão humana explícita:** **APROVADO**. O operador aprovou, na conversa, a proposta exata identificada abaixo (resposta "aprovado" ao veredito que a nomeava), autorizando o commit separado de assinatura na branch `fix/research-baseline-signature`, **sem** autorizar push ou merge.
**Manifesto:** `docs/research/baselines/2026-12-10-integration-sources.json` (ignorado pelo Git via `*.json`)
**Estado do manifesto após a assinatura:** `approved`
**Referência gravada em `approval_reference`:** `docs/forensics/2026-12-14-research-baseline-approval.md`

## Identidade aprovada

| Campo | Valor |
|---|---|
| Code SHA | `4f7ad9e68d7430b0dab94aa2727fc2003c1b70e1` |
| `review_range` | `15bb796..4f7ad9e68d7430b0dab94aa2727fc2003c1b70e1` |
| Predecessor / commit | `docs/research/baselines/2026-12-03-integration-sources.json` / `15bb796614e10c74b12a97e7f1a5bbcef58a29df` |
| SHA-256 da proposta revisada | `9c454e5eaaf762f05c5db9d11fbaebbf1667444b7b41986895d8662a43c820e7` |
| Tamanho | 111.871 bytes |
| `approved_patch_hashes` | `[]` |
| Added | 112 |
| Superseded | 118 |
| Unchanged | 469 |
| **Total de fontes** | **699** |
| `hash_basis` agregado | `mixed` |
| Decomposição física | 687 CRLF, 8 LF, 4 neutros/vazios; nenhum arquivo mixed within file |

A aprovação cobre exatamente os bytes de código e os 699 hashes da proposta revisada. A assinatura altera somente `status: proposed → approved` e `approval_reference: "" → docs/forensics/2026-12-14-research-baseline-approval.md`; `source_manifest`, `commit`, `review_range`, predecessor, deltas, `hash_basis` e `approved_patch_hashes=[]` permanecem semanticamente idênticos. Nenhum EOL de fonte foi normalizado.

## Evidência considerada na revisão (toda na HEAD `4f7ad9e`)

- Suíte research offline: `py -3.14 -m pytest -q -ra -m "not live_provider" tests/research tests/test_research_dashboard.py tests/test_research_api.py` → **921 passed, 2 skipped in 8169.78s (2:16:09)**, sem falhas/erros.
- Gate global: `py -3.14 -m pytest -q -m "not live_provider"` → **2843 passed, 2 skipped, 3 deselected, 110 warnings in 11028.24s (3:03:48)**, exit 0.
- Skips ambientais: `prophet` não instalado (`test_evaluation.py::test_real_prophet_smoke`) e privilégio de symlink (`test_contracts.py::test_symlink_escape_is_resolved`); não contados como passe.
- Node: `node --test tests/*.test.mjs` → **101/101 aprovados, 0 failed**.
- Build: `npm run build` → **459 módulos transformados**, exit 0, árvore rastreada limpa depois.
- Revisão independente em contexto fresco sobre `c4f1161..4f7ad9e`: **0 Critical, 0 Important, 4 Minor** (triados: #1 aceito com decisão operacional para a Task 5; #2 não reproduzível neste host; #3/#4 adiados para commit documental posterior).

## Branches e alcance

- Branch da assinatura: `fix/research-baseline-signature`, descendente de `c4f1161dd09037459dc0b23e0efc8fb56bc73d06`.
- Branch de integração: `integration/consolidate-features` @ `c4f1161dd09037459dc0b23e0efc8fb56bc73d06` (sem checkout).
- Pasta oficial `C:\Users\aland\Metatrader Dash\MT5-Dash`: `fix/api-zombie-consolidated` @ `9d6bcd7702cd77d94446b670942abf573fdc133b`, com alterações locais preexistentes preservadas.
- Esta feature **não está mergeada** e permanece **trabalho em andamento** até merge confirmado na integração.
- A assinatura não alterou `docs/DECISIONS.md`, `AGENTS.md` nem código de produção.

## Limites

Esta é uma aprovação humana do escopo e dos bytes do manifesto research, não um aceite operacional. Não houve aceite ou validação live de MT5, providers, browser, ordens, automações, quota, custos ou desempenho financeiro. Testes offline, Node e build não comprovam comportamento em produção. Não houve push nem merge.

## Status dos gates na HEAD

| Gate | Resultado |
|---|---|
| Research | 921 passed, 2 skipped ✅ |
| Global | 2843 passed, 2 skipped, 3 deselected ✅ |
| Node | 101/101 ✅ |
| Build | 459 módulos ✅ |
