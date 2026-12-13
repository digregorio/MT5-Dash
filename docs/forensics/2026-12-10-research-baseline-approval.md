# Aprovação humana — manifesto research da integração

> **Adendo de 2026-12-13 — artefato no caminho e sequência de aprovação.** O registro abaixo preserva a aprovação histórica de 633 fontes e suas razões de invalidação, mas frases como “campos approved atuais” descrevem somente o estado de 2026-12-12. O manifesto assinado com SHA-256 `5e046bb367f802887c7a30d8103293aeafa51d0f3d9829eba073b6268767cabf` não foi encontrado nas 10 cópias JSON das localizações de preservação conhecidas; essa busca limitada não prova ausência universal e os bytes não serão recriados nem declarados verificados. O mesmo caminho legacy foi reutilizado por propostas não assinadas. A proposta de 699 fontes sobre `789779d22b5152d208a5648e261db3b78ab8e98d`, SHA-256 `fbf13db289dcc7a6853244c0f6aa78b0b62f2b0e728290d20680276d557a2ff2`, teve research `913 passed/2 skipped`, global `2835 passed/2 skipped/3 deselected`, Node `101/101` e build de 459 módulos, mas foi superada pela remediação exigida pela revisão independente; esses resultados não certificam outra HEAD. A sequência vigente é: proposta sobre HEAD limpa → research/global/Node/build completos com 0 failed/0 errors → aprovação humana do SHA-256 exato → commit separado de assinatura que altera somente `status` e `approval_reference` → merge separadamente autorizado. Nenhuma aprovação anterior é herdada.

> **Estado atual em 2026-12-12: BLOQUEADA/INVALIDADA PARA ENTREGA.** O gate global real registrou `42 failed, 2781 passed, 2 skipped, 3 deselected, 110 warnings, 3 errors in 1024.68s`, com exatamente 45 ocorrências de `unfingerprinted_dependency: scripts/audit_backtest_economics_history.py` correspondendo às 42F+3E. O manifesto 633 omitiu esse script importado por `tests/backtest/test_backtest_economics_policy.py:13`; research isolado não cobriu o import global. Esta aprovação histórica **não é aceite final, não fecha o gate global e não autoriza merge**. Ela precisa ser substituída por nova proposta, com contagens/hashes recalculados após commit de código limpo, e por nova aprovação humana. Os campos approved atuais e todo o histórico abaixo permanecem preservados; o manifesto não foi regenerado nem alterado nesta remediação.

**Data da aprovação:** 2026-12-12
**Decisão humana explícita:** **APROVADO**. O usuário aprovou o manifesto exato identificado abaixo e autorizou uma evidência/commit separado de assinatura na branch `fix/research-baseline-signature`, sem autorizar push ou merge.
**Manifesto:** `docs/research/baselines/2026-12-10-integration-sources.json`
**Estado do manifesto após a assinatura:** `approved`
**Referência gravada em `approval_reference`:** `docs/forensics/2026-12-10-research-baseline-approval.md`

## Identidade aprovada

| Campo | Valor |
|---|---|
| Code SHA | `c4f1161dd09037459dc0b23e0efc8fb56bc73d06` |
| `review_range` | `15bb796..c4f1161dd09037459dc0b23e0efc8fb56bc73d06` |
| SHA-256 da proposta revisada | `68e88a97fc00580e115631e08d08edddc976a730e0aeab1fb59b3960276ff0e7` |
| SHA-256 do manifesto após somente os dois metadados de aprovação | `5e046bb367f802887c7a30d8103293aeafa51d0f3d9829eba073b6268767cabf` |
| `approved_patch_hashes` | `[]` |
| Added | 46 |
| Superseded | 118 |
| Unchanged | 469 |
| **Total de fontes** | **633** |
| `hash_basis` agregado | `mixed` |
| Decomposição física | 625 CRLF, 4 LF, 4 neutros/vazios |

A aprovação cobre exatamente os bytes de código e os 633 hashes da proposta revisada. A assinatura alterou somente `status: proposed → approved` e `approval_reference: "" → docs/forensics/2026-12-10-research-baseline-approval.md`; `source_manifest`, `commit`, `review_range`, predecessor, deltas, `hash_basis` e `approved_patch_hashes=[]` permanecem semanticamente idênticos. Nenhum EOL de fonte foi normalizado.

## Evidência considerada na revisão

- Suíte research offline da proposta: `py -3.14 -m pytest -q -ra -m "not live_provider" tests/research tests/test_research_dashboard.py tests/test_research_api.py` → **904 passed, 2 skipped in 3592.81s (0:59:52)**, sem falhas/erros.
- Skip preexistente `tests/research/prophet_h4/test_evaluation.py::test_real_prophet_smoke`: `prophet` não está instalado no ambiente; o lock declara `prophet==1.5.0`. O smoke real opcional não foi executado nem contado como passe.
- Skip preexistente `tests/research/test_contracts.py::test_symlink_escape_is_resolved`: o host não tem privilégio para criar symlink; o teste de hardlink continua exercitando identidade de arquivo.
- Node: `node --test tests/*.test.mjs` → **101/101 testes aprovados**.
- Build: `npm run build` → **459 módulos transformados**, concluído com sucesso.
- O pytest global final `py -3.14 -m pytest -q -m "not live_provider"` **continua pendente neste momento** e não está marcado como verde.

## Branches e alcance

- Branch da assinatura: `fix/research-baseline-signature`, derivada de `c4f1161dd09037459dc0b23e0efc8fb56bc73d06`.
- Branch de integração: `integration/consolidate-features` @ `c4f1161dd09037459dc0b23e0efc8fb56bc73d06`.
- Pasta oficial `C:\Users\aland\Metatrader Dash\MT5-Dash`: `fix/api-zombie-consolidated` @ `9d6bcd7702cd77d94446b670942abf573fdc133b`, com alterações locais preexistentes preservadas.
- Esta feature **não está mergeada** e permanece **trabalho em andamento** até merge confirmado na integração; esta aprovação não a torna vigente na integração.
- A governança de branches na árvore oficial agora é `ADR-019`; `ADR-017`=G2/economia monetária e `ADR-018`=DST permanecem preservados nesta integração, portanto não há mais colisão de IDs. A adoção/reconciliação da `ADR-019` na integração pertence à limpeza/merge posterior. Esta assinatura não alterou `docs/DECISIONS.md` nem `AGENTS.md`.
- O usuário autorizou o controlador a criar um commit separado de assinatura após revisão. O implementer não fez commit, stage, push nem merge.

## Limites

Esta é uma aprovação humana do escopo e dos bytes do manifesto research, não um aceite operacional. Não houve aceite ou validação live de MT5, providers, browser, ordens, automações, quota, custos ou desempenho financeiro. Testes offline, Node e build não comprovam comportamento em produção. Não houve push nem merge; os gates globais e a reconciliação documental de branches continuam sujeitos aos resultados reais.
