# Aprovação humana — manifesto research consolidado da integração (2026-12-15)

**Data da aprovação:** 2026-12-15
**Decisão humana explícita:** **APROVADO**. O operador aprovou, na conversa, a proposta consolidada exata identificada abaixo (opção "Aprovar o SHA e983c8fc…"), autorizando a criação da branch de assinatura, o commit separado de assinatura e o merge `--no-ff` na integração, **sem** autorizar push.
**Manifesto:** `docs/research/baselines/2026-12-13-consolidated-sources.json` (ignorado pelo Git via `*.json`; protegido por `.gitattributes` com `-text`)
**Estado do manifesto após a assinatura:** `approved`
**Referência gravada em `approval_reference`:** `docs/forensics/2026-12-13-consolidated-baseline-approval.md`

## Identidade aprovada

| Campo | Valor |
|---|---|
| Code SHA | `f0bd599e3bcfe49470d9b004df10ac4594e5bcb4` (`merge: attest tools modules in research baseline closure`) |
| `review_range` | `15bb796..f0bd599e3bcfe49470d9b004df10ac4594e5bcb4` |
| Predecessor / commit | `docs/research/baselines/2026-12-03-integration-sources.json` / `15bb796614e10c74b12a97e7f1a5bbcef58a29df` |
| SHA-256 da proposta revisada (pré-assinatura) | `e983c8fc6cdb753ce5ecf0c7a2b81bd85d70cf2564f4038514a0eac6e2c0abcc` |
| Tamanho | 114.117 bytes |
| SHA-256 do manifesto após somente os dois metadados de aprovação | `e54061e0fce6fb8d3be780b7dd1606faf7b109e20cdcb88ab66b4c104c6a06a7` |
| `approved_patch_hashes` | `[]` |
| Added | 128 |
| Superseded | 221 |
| Unchanged | 366 |
| **Total de fontes** | **715** |
| `hash_basis` agregado | `mixed` |
| Decomposição física | 706 CRLF, 5 LF, 4 neutros/vazios; nenhum arquivo mixed within file |
| Cópia externa pré-assinatura | `C:\Users\aland\AppData\Local\Temp\mt5-dash-consolidated-presign-20261214\2026-12-13-consolidated-sources.json` (SHA confere com o worktree) |

A aprovação cobre exatamente os bytes de código e os 715 hashes da proposta revisada. A assinatura altera somente `status: proposed → approved` e `approval_reference: "" → docs/forensics/2026-12-13-consolidated-baseline-approval.md`; `source_manifest`, `commit`, `review_range`, predecessor, deltas, `hash_basis` e `approved_patch_hashes=[]` permanecem semanticamente idênticos. Nenhum EOL de fonte foi normalizado. A proposta contém `tests/backtest/test_backtest_economics_policy.py` e `scripts/audit_backtest_economics_history.py`; o loader confere igualdade exata (715 == 715) e o JSON foi armazenado em LF (`-text` no `.gitattributes`).

## Evidência considerada na revisão (toda na HEAD `f0bd599`)

- Suíte research offline: `py -3.14 -m pytest -q -ra -m "not live_provider" tests/research tests/test_research_dashboard.py tests/test_research_api.py` → **922 passed, 2 skipped in 2940.80s (0:49:00)**, exit 0.
- Gate global: `py -3.14 -m pytest -q -m "not live_provider"` → **2923 passed, 4 skipped, 3 deselected, 112 warnings in 4203.85s (1:10:03)**, exit 0.
- Skips (4): `prophet` não instalado (`tests/research/prophet_h4/test_evaluation.py`); privilégio de symlink (`tests/research/test_contracts.py::test_symlink_escape_is_resolved`); e dois testes opt-in Windows-only trazidos pelo merge do zombie em `tests/test_accept_storm.py` (`MT5_ACCEPT_STORM` e `MT5_ACCEPT_STORM_SENTINEL` não definidos). Nenhum contado como passe.
- Node: `node --test tests/*.test.mjs` → **109/109 aprovados, 0 failed**.
- Build: `npm run build` → **462 módulos transformados**, exit 0, árvore rastreada limpa depois.

## Branches e alcance

- Branch da assinatura: `fix/research-baseline-final-signature`, derivada de `integration/consolidate-features` @ `f0bd599e3bcfe49470d9b004df10ac4594e5bcb4`.
- Branch de integração: `integration/consolidate-features` @ `f0bd599e3bcfe49470d9b004df10ac4594e5bcb4` (checkout na pasta oficial `C:\Users\aland\Metatrader Dash\MT5-Dash`, árvore limpa).
- A proposta consolidada é **aditiva**: preserva o manifesto assinado de 2026-12-14 (699 fontes, artefato `5d5ba893…`, registro `docs/forensics/2026-12-14-research-baseline-approval.md`) e o histórico de 2026-12-10/13, sem sobrescrever aprovações anteriores.
- A assinatura não alterou `docs/DECISIONS.md`, `AGENTS.md` nem código de produção.
- Nota declarada: o campo `commit` dentro do JSON refere-se ao HEAD pré-assinatura (`f0bd599`); a assinatura adiciona apenas `.md` + JSON (não-`.py`, fora da clausura research), logo os hashes de fontes permanecem válidos sobre o HEAD pós-merge.

## Limites

Esta é uma aprovação humana do escopo e dos bytes do manifesto research consolidado, não um aceite operacional. Não houve aceite ou validação live de MT5, providers, browser, ordens, automações, quota, custos ou desempenho financeiro. Testes offline, Node e build não comprovam comportamento em produção. Não houve push.
