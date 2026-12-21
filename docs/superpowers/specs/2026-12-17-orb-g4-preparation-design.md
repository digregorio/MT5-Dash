# Preparação de G4 — microbordas, fixtures e manifesto secundário ORB

- **Data:** 2026-12-17
- **Protocolo candidato:** `orb-g4-preparation-v1`
- **Estado:** `pending_review`
- **Base documental/de código:** `integration/consolidate-features` @ `6f693bd9e3ff618964e791370c975f689f00ae42`
- **Registro:** AEI-004 em `docs/ANALISES_ESTRATEGIAS_INDICADORES.md`
- **Spec normativa herdada:** `2026-12-12-orb-reversal-backtest-lab-design.md`, especialmente §§6–7 e fases G4/G5

> Este documento congela uma **proposta para revisão G4**. A aprovação humana de 2026-12-17 cobriu produzir o pacote preparatório (spec, fixtures declarativas, manifesto candidato e plano), não aprovar estas microbordas nem autorizar motor limite, S1/S2/I1/J1/T1, runs reais ou inferência. O gate de implementação permanece `blocked_pending_g4_review` até revisão independente e aprovação humana explícita do protocolo.

## 1. Intenção

Eliminar escolhas silenciosas antes da implementação estrutural. O valor incremental é auditabilidade e reprodução: cada borda temporal, igualdade, warmup e ambiguidade intrabar deve ter uma regra única, um identificador e ao menos uma fixture adversarial. Nenhum resultado de rentabilidade é esperado ou produzido nesta etapa.

G1–G3 permanecem fatos históricos preservados: replay E0 `matched`, 62.839 records em G2, calibração `uncalibrated_bootstrap` com sete falhas, 18 contrastes G3 somente descritivos e `promoted=[]`. A preparação não reabre nem altera esses artefatos.

## 2. Objetivos, não objetivos e antiobjetivos

### Objetivos

1. Congelar para revisão as bordas de pivot/OB, ATR Wilder, degenerações, quartis/FVG/CE, validade das ordens e TP não creditado na barra do fill.
2. Criar fixtures JSON pequenas, sintéticas, legíveis e versionadas, com entradas e resultados esperados.
3. Validar automaticamente schema, cobertura da matriz, hashes e consistência dos exemplos, sem implementar o motor que será testado futuramente.
4. Criar manifesto secundário candidato, separado do manifesto G1, com hashes e autorização explicitamente bloqueada.
5. Planejar a sequência posterior: motor limite versionado → S1/S2 → I1 → J1 → T1, cada um com ablações e gates.

### Não objetivos

- Implementar ou executar S1/S2/I1/J1/T1, motor de ordens limite ou novos contrastes.
- Recalibrar bootstrap, criar nova família inferencial ou reutilizar os 18 contrastes/alpha primários.
- Ler exports reais, recalcular P&L, publicar líquido ou recomendar paper/live.
- Alterar a coorte, os records, os hashes ou os resultados oficiais G1–G3.

### Antiobjetivos

- Transformar fixture validada em evidência de estratégia, execução real ou ganho.
- Usar `declared_only` como verificação temporal, ou grade hipotética como custo documentado.
- Pooling entre ativos, símbolo `US100`, substituição de absorção/delta por tick volume, ou implementação de O1.

## 3. Abordagens consideradas

1. **Pacote preparatório versionado — escolhida pelo operador.** Spec normativa candidata + fixtures declarativas com testes estruturais/semânticos + manifesto `pending_review` + plano futuro. Oferece revisão concreta sem antecipar a implementação.
2. **Somente documentos.** Menos arquivos, mas deixaria erros de schema, cobertura e exemplos numéricos sem verificação executável.
3. **Implementar motor limite junto com a preparação.** Rejeitada: anteciparia código antes da revisão das microbordas e violaria a sequência de G4.

## 4. Convenções comuns candidatas

- Índices temporais abaixo são minutos NY crescentes. Uma barra M1 `t` é conhecida somente no seu close; `t+1` é o minuto seguinte, não uma barra futura arbitrariamente distante.
- Toda janela declarada como contígua falha fechado se faltar um minuto obrigatório. A falha invalida somente a variante afetada, nunca altera a coorte G1–G3.
- Igualdades são avaliadas em decimal/racional nos exemplos. A implementação futura usará a unidade nativa do export, sem epsilon ad hoc ou arredondamento para tick não verificado.
- `long`/`short` descrevem o lado do trade de fade. Short usa sweep de topo, pivot de fundo, MSS/displacement/FVG baixistas e venda limite; long é o espelho exato.
- Toques de SL/TP permanecem inclusivos. Rompimentos, pivôs e gaps FVG são estritos onde assim especificado.
- Motivos propostos são campos de auditoria: `invalid` para dados/indicador degenerado, `no_structure` para estrutura válida ausente, `expired` para janela esgotada e `cancelled` para cancelamento causal. Nenhum vira win/loss/zero.

## 5. Microbordas congeladas para revisão

### G4-P1 — pivot interno oposto

Para sweep em `s`, o centro `p` do pivot deve satisfazer `s-30 <= p <= s-3`. As cinco barras `p-2..p+2` são obrigatórias e contíguas; as duas anteriores ao centro podem estar antes da janela de 30 centros. O pivot só é conhecido no close de `p+2`, que deve ser anterior ao sweep (`p+2 < s`).

- Short: `low[p] < low[j]` para cada `j∈{p-2,p-1,p+1,p+2}`.
- Long: `high[p] > high[j]` nos mesmos quatro pontos.
- Qualquer empate em uma das quatro comparações elimina o candidato.
- Escolhe-se o maior `p` válido conhecido antes de `s`; o nível fica congelado e não é substituído depois.
- Sem candidato, `no_structure/pivot_unavailable`; falta de barra obrigatória, `invalid/pivot_coverage_gap`.
- Para impedir fallback seletivo, toda a faixa `s-32..s-1`, que contém qualquer quinteto potencialmente elegível, deve ser contígua. Um gap nessa faixa invalida a variante mesmo que exista um pivot mais antigo válido; não se salta de um candidato incompleto para outro mais antigo.

**Bordas:** `p=s-30` e `p=s-3` são válidos; `p=s-31` está fora e `p=s-2` só seria confirmado no sweep, portanto é inválido.

### G4-O1 — janela do order block de S2

Este ID pertence à microborda **OB**, não à variante O1 de absorção, que continua bloqueada.

Se `d` é a barra MSS/displacement e `s` o sweep, os candidatos são `max(s,d-10) <= i <= d-1`: a barra do sweep pode ser incluída; a barra `d` nunca. Pesquisa de `d-1` para trás e escolhe o primeiro candle oposto, sem selecionar retrospectivamente outro mais favorável.

- Short/displacement bearish: OB bullish com `close > open`.
- Long/displacement bullish: OB bearish com `close < open`.
- `close == open` é doji e não conta.
- `d-10` é o decandidato mais antigo possível; `d-11` está fora.
- Zona = high/low completos; entrada = `(high+low)/2`, sem arredondamento.
- As barras da janela de busca devem ser contíguas. Ausência de candle oposto = `no_structure/ob_unavailable`; gap = `invalid/ob_coverage_gap`.

### G4-A1 — ATR14 Wilder, seed e disponibilidade

ATR é calculado somente sobre M1 da sessão OR15 começando em 09:30 NY, sem buscar barras pré-abertura ou do dia anterior.

`TR[t] = max(high-low, abs(high-close[t-1]), abs(low-close[t-1]))`.

- O primeiro TR elegível é 09:31, usando o close de 09:30.
- O seed é a média aritmética dos 14 TRs de 09:31–09:44 e o primeiro ATR fica disponível no close de 09:44.
- Depois: `ATR[t] = (13*ATR[t-1] + TR[t])/14`.
- Para uma barra middle/displacement `m`, usa-se exclusivamente `ATR[m-1]`, completo antes de `m`.
- Assim, 09:45 é a primeira barra que pode ser avaliada com ATR anterior; qualquer avaliação que exija ATR antes disso é `invalid/atr_warmup`.
- Qualquer gap em 09:30–`m-1` torna o ATR indisponível (`invalid/atr_coverage_gap`); não se costuram barras não contíguas nem se reinicia o seed silenciosamente.
- Os motivos são mutuamente exclusivos pela precedência `atr_warmup` → `atr_coverage_gap` → `nonfinite` → `atr_nonpositive`. Warmup/gap nunca são reclassificados como ATR não positivo.

Warmup incompleto não exclui a sessão dos contratos primários nem das outras variantes que não usem ATR.

### G4-A2 — ATR e amplitudes degeneradas

- Após warmup e cobertura válidos, `ATR[m-1]` calculado `<= 0` produz `invalid/atr_nonpositive`; valor não finito produz `invalid/nonfinite`. Nenhum deles transforma limiares zero em aceite automático.
- Range OR15 com `high == low` produz `invalid/range_zero`; `high < low`, `invalid/range_invalid`. Não há trade nem divisão por risco.
- Barra de displacement com `high == low` não satisfaz displacement e recebe `zero_bar_range`; não se calcula posição de quartil. O setup pode continuar até expirar se ainda não houver outra falha.
- Corpo, ATR, range, gap e risco devem ser finitos. Valores não finitos são `invalid/nonfinite`.

### G4-D1 — displacement e igualdade nos quartis

Para `R = high[m]-low[m] > 0` e `A = ATR[m-1] > 0`:

- Short: `open > close`, `open-close >= 1.5*A` e `close <= low + 0.25*R`.
- Long: `close > open`, `close-open >= 1.5*A` e `close >= low + 0.75*R`.
- Igualdade no corpo mínimo ou no quartil **qualifica**. Doji não qualifica.
- Não há epsilon nem arredondamento de ATR/quartil.

### G4-F1 — FVG e gap mínimo

Três barras contíguas são `a=m-1`, `m` e `c=m+1`, onde `m` é o middle/displacement.

- Bearish: exige `high[c] < low[a]`; gap `G = low[a]-high[c]`.
- Bullish: exige `low[c] > high[a]`; gap `G = low[c]-high[a]`.
- A desigualdade do FVG é **estrita**: igualdade nas bordas não forma FVG.
- Exige `G >= 0.10*ATR[m-1]`; igualdade no gap mínimo **qualifica**.
- `m` deve satisfazer G4-D1 e ser bearish/bullish conforme o lado; doji não conta.
- A zona e o CE só são conhecidos no close de `c`. Nenhum fill pode ocorrer em `c` por uma ordem derivada desse FVG.
- Zona bearish = `[high[c], low[a]]`; bullish = `[high[a], low[c]]`.

### G4-C1 — CE e toque da limite

`CE = (lower+upper)/2`, em unidade nativa, sem arredondamento. O intervalo FVG é positivo pela regra estrita, portanto CE não degenera.

- Sell limit: `bar.high >= CE` permite fill no CE; buy limit: `bar.low <= CE` permite fill no CE.
- Igualdade exata no CE conta como toque.
- Mesmo se a abertura ultrapassar o nível, o modelo credita somente o CE, sem melhoria favorável. Não se infere trajetória real a partir disso.
- Entrada, stop e alvo devem ter risco positivo e configuração coerente; caso contrário, `invalid/limit_geometry` e nenhum fill.

### G4-V1 — ativação e cinco M1 de validade de S1/S2

Se a estrutura que torna a ordem conhecida fecha em `c`, a primeira barra elegível é `c+1`. As únicas cinco barras elegíveis são `c+1`, `c+2`, `c+3`, `c+4` e `c+5`, inclusive.

- Fill na quinta barra é válido; na sexta, não.
- Sem fill até o close da quinta, `expired/limit_validity`.
- O cutoff é mais restritivo quando aplicável: somente aberturas de minuto `< 10:30` podem preencher. 10:29 é elegível; 10:30 não, mesmo dentro das cinco barras.
- As barras de ativação/validade devem ser contíguas na coorte primária; gap = `invalid/limit_coverage_gap`, nunca fill postergado para uma sexta barra útil.
- A ordem é ativada somente depois de todas as invalidações conhecidas no close de `c`, incluindo alvo prévio e extremo adverso pós-F1.

Para I1, a regra já distinta permanece: o sweep conta como a primeira das cinco barras de confirmação; confirmação na quinta agenda mercado na abertura seguinte, ainda sujeita ao cutoff de I1. Não se reutiliza a contagem de S1/S2.

### G4-X1 — TP não creditado na barra do fill

Política primária `limit_fill_v1`:

1. Toque do alvo em barra estritamente anterior ao fill cancela a ordem.
2. Se a barra de fill tocar SL, assume-se `fill+SL`, inclusive se também tocar TP ou violar o extremo adverso bruto; registra `sl_first` e `same_bar_sl_tp` quando ambos SL/TP.
3. Sem toque de SL, uma violação estrita do extremo adverso bruto congelado na barra de fill produz `cancelled/fill_bar_adverse_extreme_ambiguous`, sem fill. Como OHLC não prova se o CE foi tocado antes da violação, não se escolhe a trajetória favorável; a regra de cancelamento pós-F1 prevalece sobre um fill incerto. Isso não se aplica à igualdade no extremo bruto, que não é violação estrita.
4. Sem SL nem violação do extremo bruto, se a barra de fill tocar somente TP, **não credita TP nessa barra**. Marca `fill_bar_target_not_credited=true`, mantém a posição aberta e registra MTM no close.
5. A partir da próxima M1, aplicam-se normalmente gaps, SL/TP inclusivos, `sl_first` e `SESSION_CLOSE`. Um novo toque do alvo em barra posterior pode sair por TP; se não houver saída até 15:59, sai em `session_close`.
6. O alvo não é removido, o trade não vira BE/zero e o close da barra de fill não reescreve retroativamente a ordem intrabar.

A precedência primária completa na barra de fill é, portanto: `SL → extremo adverso bruto → TP não creditado/continuação`. As sensibilidades abaixo só alteram o tratamento do alvo e não removem SL ou invalidação estrutural.

Sensibilidades separadas, nunca misturadas ao resultado primário:

- `fill_bar_tp_first`: credita TP na barra de fill quando SL não tem precedência no cenário;
- `fill_bar_target_first`: cancela a ordem ao toque do alvo na barra de fill, representando a trajetória alvo-antes-do-fill.

A publicação futura deve reconciliar contagens `filled`, `cancelled`, abertos/censurados e flags entre os três cenários. Nenhuma sensibilidade altera a coorte nem é usada para escolher o melhor resultado post hoc.

## 6. Pacote de fixtures

Arquivo: `tests/orb_research/fixtures/orb_g4_microedges_v1.json`.

Cada caso contém `id`, `rule`, `description`, `input` e `expected`. Os dados são sintéticos e autocontidos; não há caminho de CSV, provider, MT5 ou P&L real. A matriz mínima cobre:

- pivot nos limites `s-30/s-3`, fora/tarde, empate, seleção do mais recente e gap recente sem fallback para pivot antigo;
- OB nos limites `d-10/d-1`, sweep incluído, displacement excluído, doji, janela máxima e escolha do último oposto;
- seed Wilder com golden numérico, primeira disponibilidade, warmup/gap, ATR zero e range zero;
- displacement com corpo e quartis exatos, do lado aceito e rejeitado;
- FVG com borda estrita, gap mínimo exato/insuficiente e disponibilidade somente no terceiro close;
- CE exato, toque inclusivo, ausência de melhoria e geometria inválida;
- validade nas barras 1/5/6 e em 10:29/10:30, além de gap;
- alvo antes do fill, fill+SL(+TP), extremo adverso com/sem SL na barra de fill, somente TP no fill com continuação posterior por TP/SL/session close, e as duas sensibilidades.

Os testes da preparação verificam apenas: JSON/schema, IDs/regras obrigatórias, hashes do manifesto, fórmulas dos goldens, intervalos e flags esperados. Eles não importam um motor G4 nem executam as variantes.

## 7. Manifesto secundário candidato

Arquivo: `docs/forensics/evidence/orb-reversal-g4/preparation_manifest.json`.

Campos essenciais:

- `schema_version=1`, `protocol_id=orb-g4-preparation-v1`, `manifest_stage=secondary_candidate`;
- `review_status=pending_review`, `implementation_gate=blocked_pending_g4_review`, `approved_by=null`;
- base commit, caminhos e SHA-256 `text_lf` desta spec e das fixtures; hash do manifesto G1 preservado;
- seis ativos existentes, sem pooling/US100; variantes futuras `S1,S2,I1,J1,T1`; O1 `blocked_missing_data`;
- motor futuro `limit_fill_v1` e sequência `limit_engine,S1,S2,I1,J1,T1`;
- `temporal_provenance=declared_only`, `calendar_unverified=true`, `documented_costs=[]`, `net=null`;
- `bootstrap_status=uncalibrated_bootstrap`, `inference_gate=blocked`, `promoted=[]`;
- `real_data_used=false`, `variant_code_implemented=false`, `runtime_authorized=false`.

Qualquer mudança semântica exige novo `protocol_id`, novas fixtures/hashes e nova revisão. A transição para aprovado exige evidência de revisão e aprovação humana, não apenas testes verdes.

## 8. Sequência posterior planejada, ainda bloqueada

1. **Revisão G4:** independente + aprovação humana das microbordas, fixtures e manifesto.
2. **Motor limite `limit_fill_v1`:** TDD sobre as fixtures, ledger e reconciliação de cenários; nenhum S1/S2.
3. **S1/S2:** implementação separada, ablações de pivot/MSS/displacement/FVG/OB e comparação com F1/F0, sem pooling.
4. **I1:** sua própria disponibilidade de FVG/CISD e contagem de cinco barras.
5. **J1:** midnight observado, viés estrito e cutoff 10:00.
6. **T1:** somente USATECHIDXUSD/USA500IDXUSD, sincronização estrita e atribuição ao ativo que varreu.
7. Relatório negativo/inconclusivo é válido. Inferência continua bloqueada no protocolo vigente enquanto `uncalibrated_bootstrap`; custos/calendário/tempo independente continuam obrigatórios para G5.

## 9. Verificação e limites

Comandos previstos da preparação:

```powershell
py -3.14 -m pytest tests/orb_research/test_orb_g4_preparation.py -q
py -3.14 -m pytest tests/orb_research tests/test_backtest_contract.py -q
git diff --check
```

Sucesso prova integridade do pacote e não regressão da suíte, não comportamento de motor/variantes inexistentes. Desempenho das regras: **não testado**. Não haverá execução de MT5, providers de mercado, automações, paper trading ou ordens.

## 10. Critérios de reabertura

Reabrir antes de código se houver ambiguidade remanescente, fixture que contradiga a spec, divergência de hash, mudança de igualdade/warmup/janela/cenário, nova fonte temporal ou de custos, proposta inferencial, ou intenção de alterar coorte/G1–G3. A revisão deve preservar adendos e razões anteriores, nunca reescrever a reprovação da calibração.
