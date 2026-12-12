# Índice histórico

Documentos nesta pasta preservam contexto de tentativas, planos e estados antigos. **Não devem ser executados como backlog atual.** Consulte primeiro [`../STATUS.md`](../STATUS.md) e [`../DECISIONS.md`](../DECISIONS.md).

## Documentos arquivados na reconciliação de 2026-12-10

| Caminho anterior | Documento atual | Estado |
|---|---|---|
| `docs/AI_AGENT_LENS_ANALISE_INTEGRACAO.md` | [`AI_AGENT_LENS_ANALISE_INTEGRACAO.md`](AI_AGENT_LENS_ANALISE_INTEGRACAO.md) | `partially_integrated`; contrato/contexto aproveitados, demais componentes rejeitados por ADR-007. |
| `docs/AUDIT_AND_IMPLEMENTATION_PLAN.md` | [`AUDIT_AND_IMPLEMENTATION_PLAN.md`](AUDIT_AND_IMPLEMENTATION_PLAN.md) | `historical`; já era arquivado e não descreve a arquitetura atual. |
| `docs/EVOLUTION_PLAN_ICT_SMC.md` | [`EVOLUTION_PLAN_ICT_SMC.md`](EVOLUTION_PLAN_ICT_SMC.md) | `historical`; fotografia de 19/09 com pendências já superadas. |
| `docs/FORENSIC_STATUS_2026-09-29.md` | [`FORENSIC_STATUS_2026-09-29.md`](FORENSIC_STATUS_2026-09-29.md) | `historical`; snapshot forense, não backlog atual. |
| `docs/IMPLEMENTATION_PLAN_REVISADO.md` | [`IMPLEMENTATION_PLAN_REVISADO.md`](IMPLEMENTATION_PLAN_REVISADO.md) | `superseded`; a árvore `D:` foi substituída por ADR-001 e a fonte oficial atual. |
| `docs/IMPLEMENTATION_STATUS_2026-09-29.md` | [`IMPLEMENTATION_STATUS_2026-09-29.md`](IMPLEMENTATION_STATUS_2026-09-29.md) | `historical`; contagens e conclusões pertencem à rodada de 29/09. |
| `docs/KRONOS_ANALISE_INTEGRACAO.md` | [`KRONOS_ANALISE_INTEGRACAO.md`](KRONOS_ANALISE_INTEGRACAO.md) | `rejected` nas condições atuais por ADR-008; não é plano de implementação ativo. |
| `docs/PLANO_ALERTAS_ICT_IA.md` | [`PLANO_ALERTAS_ICT_IA.md`](PLANO_ALERTAS_ICT_IA.md) | `historical/partially_integrated`; IA e fluxo ICT atuais estão no README, `IA.md` e `STATUS.md`. |
| `docs/PLANO_DREX_SYSTEMONE.md` | [`PLANO_DREX_SYSTEMONE.md`](PLANO_DREX_SYSTEMONE.md) | `partially_integrated`; D1–D4 têm implementação, D5/D6 e aceite não devem ser presumidos concluídos. |
| `docs/ROUND2_COMPLETION.md` | [`ROUND2_COMPLETION.md`](ROUND2_COMPLETION.md) | `integrated/historical`; conclusões e contagens de 27/09. |
| `docs/ROUND3_FIXES.md` | [`ROUND3_FIXES.md`](ROUND3_FIXES.md) | `integrated/historical`; “Sem commit” era o estado da execução original. |

## Relatórios movidos para `forensics/`

| Caminho anterior | Destino | Uso atual |
|---|---|---|
| `docs/RELATORIO_ALERTAS_SONOROS.md` | [`../forensics/2026-10-22-alertas-sonoros.md`](../forensics/2026-10-22-alertas-sonoros.md) | Evidência datada de 22/10; não é catálogo canônico permanente. |
| `docs/relatorio-auditoria-codigo-antigo-2026-11-22.md` | [`../forensics/2026-11-22-auditoria-codigo-antigo.md`](../forensics/2026-11-22-auditoria-codigo-antigo.md) | Evidência datada; banners e addendums reconciliam correções posteriores e diferenças por branch. |

## Inventário histórico fora desta pasta

`docs/AUTOMATIONS_CURRENT_STRUCTURE.md` também é **histórico**, mas permanece na raiz de `docs/` como inventário da implementação substituída. Ele não é um guia atual; o runbook vigente é `docs/AUTOMATION_STATES.md`.

## Regra de leitura

- `integrated` descreve código, não aceite operacional.
- `partially_integrated` exige consultar a seção correspondente de `STATUS.md`.
- `rejected` não significa “fazer depois” sem nova decisão.
- `superseded` indica o documento/ADR que deve ser usado no lugar.
- Resultados e checkboxes originais permanecem como transcrição; banners e addendums fornecem a reconciliação posterior.
