# Aprovação humana — protocolo de preparação G4 ORB (2026-12-26)

**Data da aprovação:** 2026-12-26
**Decisão humana explícita:** **APROVADO**. O operador aprovou, na conversa, o protocolo `orb-g4-preparation-v1` **como está** ("aprovado o protocolo G4 como está"), com as nove microbordas, 54 fixtures declarativas, spec, plano e manifesto secundário congelados, após a re-revisão independente de 2026-12-26 ("Ready to merge: Yes", sem Critical/Important) e a aplicação dos cinco minors não bloqueantes antes de seguir.
**Manifesto:** `docs/forensics/evidence/orb-reversal-g4/preparation_manifest.json`
**Estado do manifesto após o registro:** `manifest_stage=secondary_approved`, `review_status=approved`, `implementation_gate=limit_engine_authorized`, `approved_by=operator`, `approved_at=2026-12-26`
**Referência gravada em `approval_reference`:** `docs/forensics/2026-12-26-orb-g4-approval.md`

## Identidade aprovada

| Campo | Valor |
|---|---|
| `protocol_id` | `orb-g4-preparation-v1` |
| `base_commit` | `6f693bd9e3ff618964e791370c975f689f00ae42` |
| Spec congelada | `docs/superpowers/specs/2026-12-17-orb-g4-preparation-design.md` |
| Plano | `docs/superpowers/plans/2026-12-17-orb-g4-preparation.md` |
| Fixtures congeladas | `tests/orb_research/fixtures/orb_g4_microedges_v1.json` (54 casos, 9 regras) |
| Manifesto secundário | `docs/forensics/evidence/orb-reversal-g4/preparation_manifest.json` |
| SHA-256 `text_lf` da spec | `276964d6fd10a1acb102210e5226043474ba1d67f5d3f68739602506d77e2bfa` |
| SHA-256 `text_lf` das fixtures | `e2f5dc980221ac1e29a2acf2aceee110cfd5f26686f643101595fe1483b68a17` |
| SHA-256 `text_lf` do manifesto G1 | `83cd0fb4bd827ad5f13fdf36bb29cda05974101970f0a43d2acd34547e750357` |

A aprovação cobre os bytes exatos da spec e das fixtures acima, preservados sem alteração nesta transição. O campo histórico `review_status=pending_review` dentro da fixture permanece intacto; o estado aprovado vive no manifesto e neste registro. Qualquer mudança semântica nas microbordas, fixtures ou hashes exige novo `protocol_id`, novas fixtures/hashes e nova revisão.

## Microbordas aprovadas

- `G4-P1`: janela de pivot em `[s-30,s-3]`, quintetos contíguos e faixa total `s-32..s-1`, sem fallback após gap.
- `G4-O1`: OB em `max(s,d-10)..d-1`, sweep inclusivo, displacement exclusivo e último candle oposto.
- `G4-A1`: ATR14 Wilder M1 iniciado em 09:30, seed pela média de 14 TRs em 09:31–09:44, uso somente de `ATR[m-1]`.
- `G4-A2`: ATR/range degenerados fail-closed.
- `G4-D1`: displacement com corpo `>=1,5 ATR` e quartil inclusivo.
- `G4-F1`: FVG com gap estrito e mínimo inclusivo, zona e CE derivados, conhecido apenas no close da terceira barra.
- `G4-C1`: ordem limite preenchida por igualdade, sem melhoria de preço e geometria stop/CE/alvo válida.
- `G4-V1`: validade inclusiva de cinco barras a partir da barra seguinte à conclusão, com cutoff 10:30.
- `G4-X1`: política primária `limit_fill_v1` — alvo antes do fill cancela; SL na barra do fill vence; violação adversa estrita cancela sem fill; igualdade no extremo não cancela; alvo tocado apenas na barra do fill não credita TP, mantém posição aberta e registra MTM no close; cenários alternativos publicados sem sobrescrever o primário.

## Evidência considerada

- Re-revisão independente em contexto novo (2026-12-26) sobre `9def049..b2ea468` e pacote completo `6f693bd..b2ea468`: **“Ready to merge: Yes”**, 0 Critical, 0 Important, 5 minors não bloqueantes. O revisor reproduziu os 10 testes de preparação de então, a suíte ORB com 517 passed, a conferência independente `Decimal` das 54 fixtures (`PASS`) e os três hashes `text_lf`.
- Cinco minors aplicados antes de seguir:
  1. hashes do manifesto vinculados aos caminhos canônicos esperados (`spec`, `fixtures`, `primary_manifest`), com mutação negativa rejeitada;
  2. instrução do plano corrigida para `created_at=2026-12-18`, data real de execução do manifesto;
  3. asserts semânticos restantes derivados das entradas, com mutações negativas para `P1-GAP-NO-FALLBACK`, `V1-GAP`, `X1-TARGET-PREFILL-CANCELS`, `X1-FILL-ADVERSE-CANCELS`, `X1-TARGET-ONLY-SESSION-CLOSE` e ramos de sensibilidade X1;
  4. igualdades de fronteira dos testes migradas para `Decimal`/`Fraction` exatos, com caso regressivo de igualdade decimal;
  5. ledger local de execução atualizado.
- Testes de preparação: **13 passed** (`py -3.14 -m pytest tests/orb_research/test_orb_g4_preparation.py -q`).
- Suíte ORB e contrato de backtest: **520 passed in 119,20 s** (`py -3.14 -m pytest tests/orb_research tests/test_backtest_contract.py -q`), registrada em `ANALISES_ESTRATEGIAS_INDICADORES.md#aei-004`.
- `git diff --check`: exit 0.

## Escopo autorizado e limites

- **Autorizado:** iniciar a implementação do motor limite `limit_fill_v1` conforme a spec aprovada, com TDD sobre as fixtures e registro AEI; depois de o motor estar implementado e verificado, seguir a sequência aprovada `S1 → S2 → I1 → J1 → T1`, cada um com ablações e gates próprios, mantendo os seis ativos separados e sem pooling.
- **Não autorizado por esta aprovação:** implementar S1/S2/I1/J1/T1 antes do motor limite; O1 (permanece `blocked_missing_data`); usar dados reais, MT5, providers de mercado, automação, paper trading ou ordens; executar runs reais ou runtime; declarar desempenho, edge, custos ou líquido (`net=null`); inferência (`uncalibrated_bootstrap`, `inference_gate=blocked`, `promoted=[]`); G5 (`declared_only`, `calendar_unverified=true`, `documented_costs=[]`); aceite operacional.
- **Flags preservadas no manifesto:** `limit_engine_implemented=false`, `variant_code_implemented=false`, `real_data_used=false`, `runtime_authorized=false`; `variant_status` de S1/S2/I1/J1/T1 permanece `blocked_pending_limit_engine` e O1 `blocked_missing_data`.
- Esta é uma aprovação humana do protocolo e dos bytes congelados, não uma execução nem um aceite operacional. O desempenho das microbordas continua **não testado**.
