# Correções da revisão independente — CLI/manifesto ORB

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development, TDD estrito, tasks sequenciais. Não commit/push/merge; reviews sobre working tree vs BASE `c4f1161dd09037459dc0b23e0efc8fb56bc73d06`.

**Goal:** Corrigir os 3 achados Importantes da revisão independente antes de qualquer G1–G3 real, sem relaxar gates e sem executar CSV/oráculo financeiro real.

**Architecture:** Correções pontuais na fronteira CLI/manifesto e no relatório. O núcleo causal/estatístico aprovado permanece intacto; sensibilidades são descritivas e nunca alimentam Holm/gates.

**Spec:** `docs/superpowers/specs/2026-12-12-orb-reversal-backtest-lab-design.md`; plano original `docs/superpowers/plans/2026-12-13-plano-g1-g3.md`.

## Global Constraints
- Testes somente sintéticos em `tmp_path`; oráculo falso; nenhum acesso de teste à árvore MT5.
- Seis ativos separados, `ASSET_STEMS` como única tradução símbolo→export; `US100` proibido.
- Calibração `calibrated` exige protocolo completo 5000/2000, B=(5,13,26,52), quatro cenários e recomputação dual; smoke não calibrado continua descritivo.
- Nenhuma promoção sob `uncalibrated_bootstrap`, relógio não verificado ou custos não documentados.
- Sem commits automáticos; saída e contagem de testes registradas no ledger.

## Review Focus
- `source_path`: normalizar apenas `files[i].source_path`; mudança de basename ou qualquer outro campo continua divergente.
- Evidência G1: `matched`/`independently_verified` devem derivar de artefatos, nunca de strings CLI ou campos editáveis sem hash.
- Relatório `calibrated`: protocolo/métricas incompletos ou divergentes falham fechado; não reclassificar artefato inválido como aprovado.
- DD MTM: curva aditiva cronológica por M1 separada do DD de trades fechados; nenhum registro fora de ordem.
- Sensibilidades: grades e `tp_first` descritivos; trim remove os maiores `|gross_r|`, com desempate ISO antigo, não cortes por sinal.

### Task R1 — identidade de ativo e caminho no replay
**Files:** Modify `tools/orb_research.py`, `services/orb_research/replay.py`, `tests/orb_research/test_orb_cli.py`, `tests/orb_research/test_orb_replay.py`.
- [x] RED: `replay-e0 --csv USATECHIDXUSD=...` gera nova via com `asset="NAS100-equivalent-export"` e `source_file` igual ao basename; símbolo desconhecido/US100 ⇒ exit 4. `compare_reports` aceita `files[0].source_path` relativo preservado vs absoluto reexecutado com mesmo sufixo; basename diferente e `summaries.*.source_path` diferente continuam divergentes.
- [x] Implementar tradução por `ASSET_STEMS` e equivalência apenas para o caminho exato `files[i].source_path` (slash/case/normalização e sufixo relativo→absoluto); nenhuma exclusão recursiva nova.
- [x] GREEN: testes dos arquivos + suíte ORB.

### Task R2 — manifesto G1 vinculado a evidência
**Files:** Modify `tools/orb_research.py`, `services/orb_research/manifests.py`, testes CLI/replay/manifesto.
**Interfaces:** `build_candidate_manifest(..., replay_report_path=None, temporal_evidence=None)`; `G0_DECISIONS` canônico E3–E6/E8; `validate_final_manifest_for_g2` valida artefatos e decisões.
- [x] RED: `run-g1` sem `--replay-report` ⇒ exit 4; status lido do JSON de `replay-e0`, com hash no manifesto; `decisions == G0_DECISIONS`. `--temporal-evidence ASSET=PATH` instancia `TemporalEvidence` e usa `classify_temporal_status`; não existem overrides textuais de status.
- [x] RED: validador rejeita `code_files=[]`, conjunto CSV ≠ seis ativos/US100, decisões divergentes, replay report ausente/hash/status divergente, status temporal desconhecido/chaves incompletas, `independently_verified` sem evidência ou evidência cuja classificação difere do manifesto.
- [x] Implementar mínimo; `declared_only` sem bundle continua permitido. Atualizar harness sintético para gerar artefatos válidos.
- [x] GREEN: testes afetados + suíte ORB.

### Task R3 — calibração e manifesto fail-closed no G3
**Files:** Modify `services/orb_research/calibration.py`, `tools/orb_research.py`, `tests/orb_research/test_orb_calibration.py`, `tests/orb_research/test_orb_cli.py`.
**Interfaces:** `calibration_status_from_report(payload, *, ext_reps, int_reps, seed_namespace) -> CalibrationStatus`.
- [x] RED: payload `{"status":"calibrated"}` ou smoke 2/5+B13+iid declarado calibrado ⇒ `ResearchError`; protocolo completo mas métricas fora da faixa ⇒ erro; protocolo completo íntegro recomputado ⇒ calibrated; não calibrado smoke ⇒ descritivo permitido.
- [x] Implementar validação de ext/int, seed namespace, cenários, block counts e cobertura de métricas; recomputar `evaluate_calibration`.
- [x] RED CLI: `run-g3` revalida manifesto com `--repo-root` antes de G3, exige exatamente seis ativos/18 contrastes; manifesto inválido ⇒ exit 2 sem relatório; calibrado incompleto ⇒ exit 4.
- [x] GREEN: arquivos + suíte ORB.

### Task R4 — métricas e sensibilidades descritivas
**Files:** Modify `services/orb_research/reporting.py`, `services/orb_research/evaluation.py`, `tools/orb_research.py`, testes correspondentes.
**Interfaces:** métricas adicionam `e_r_gross`, `fill_rate`, `dd_closed_trades_r`; `dd_mtm_r` usa curva M1 aditiva ordenada. Nova função pública de sensibilidades de contraste e helper de sensibilidades de records, consumidos pelo G3.
- [x] RED: fixture com dois trades fora de ordem e MTM conhecido distingue DD MTM de DD fechado; verifica E[R] por tentativa e fill rate.
- [x] RED: relatório CLI contém blocos 1/8 HT+PPS (status/IC null quando não calibrado), `tp_first` apenas alterando `same_bar_sl_tp`, grades R e `%range` convertidas por risco, custo de equilíbrio e trim pelos maiores valores absolutos. Nenhum campo entra em gate/Holm.
- [x] Implementar com `paired_differences`/`form_blocks`/HT/PPS existentes e seeds derivadas; sensibilidade inferencial só quando calibrado, sempre marcada descritiva. Trim segue spec linhas 667–676.
- [x] GREEN: testes afetados + suíte ORB completa e `tests/test_backtest_contract.py`.

### Task R5 — revisão e registro
- [x] Revisor fresh reprova os probes originais e verifica os 3 Importantes; corrigir Critical/Important com re-review.
- [x] Atualizar ledger e adendo AEI-004: revisão independente inicial `NEEDS REVISION`, correções sintéticas, limites ainda `não testado` para execução real. Não declarar aceite operacional.

### Task R6 — coorte primária e unidade de degeneração PPS (2026-12-15)
- [x] Filtrar métricas, sensibilidades de records e trim do G3 para `primary_common` 2024–2026, preservando inventário integral e publicando exclusões por ativo/motivo.
- [x] Separar `curves.json` em `primary_common` e `outside_primary_common`, sem misturar fins de semana ou sessões incompletas.
- [x] Avaliar degeneração pré-réplica por somas HT e médias PPS, mantendo a checagem pós-réplica fail-closed.
- [x] Regressões sintéticas, revisão fresh sem achados, suíte ORB 448 passed + contrato 12 passed e adendo AEI-004.

### Task R7 — reprodução remota, hashes EOL e robustez de blocos (2026-12-15)
- [x] Versionar o manifesto para `schema_version=2`: `text_lf` somente em código/configuração/oráculo e `raw_bytes` nos demais artefatos; validar a base declarada fail-closed.
- [x] RED/GREEN: CRLF, LF e CR equivalentes para entradas `text_lf`; CSVs/artefatos preservam hashes crus; conteúdo alterado continua divergente.
- [x] RED/GREEN: rejeitar blocos vazios crus em HT/PPS antes dos sorteios, inclusive com `draws_override` que não seleciona o bloco vazio.
- [x] Fechar cobertura metamórfica da coorte e fronteiras de `primary_common`; confirmar denominador HT já coberto por fixture exata.
- [x] Suíte ORB 465 passed + contrato 12 passed, revisão fresh sem achados, réplicas CRLF/LF verdes e adendo AEI-004. R7 publicada em branch própria, sem merge/PR; Linux/WSL não testado porque WSL não está instalado.

### Task R8 — fechamento dos minors da revisão pós-R7 (2026-12-15)
- [x] Restaurar a asserção exata de `outputs.*_hash_mismatch` com `hash_basis="raw_bytes"` no teste sintético.
- [x] RED/GREEN: UTF-8 inválido em entrada `text_lf` deve retornar `{label}_invalid_utf8`, sem exceção/traceback, mantendo G2/G3 fail-closed.
- [x] Cobrir `schema_version` desconhecido e manifesto v1 com `text_lf`, ambos rejeitados.
- [x] Suíte ORB 469 passed + contrato 12 passed, revisão fresh sem achados e adendo AEI-004; R8 validada antes da integração local, sem push/PR.

## Minors explicitamente adiados
Acoplamento de janelas/buffer/cutoff ao `OrbConfig` (valores congelados coincidem), rótulos pós-cutoff neutros em P&L, deduplicação E0 já sinalizada pela auditoria e seleção multi-período de custo atualmente inativa (`documented_costs=[]`). Não misturar essas mudanças aos bloqueadores. A rechecagem de réplicas PPS degeneradas deixou de ser minor adiado: a revisão final a reproduziu como Important, e ela foi corrigida com regressão TDD e reavaliação independente.
