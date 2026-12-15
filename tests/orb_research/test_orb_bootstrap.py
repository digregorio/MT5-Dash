"""Task 7 (plano G1-G3): bootstrap HT uniforme NY, seeds/goldens, PPS.

Sintetico apenas: nenhum CSV/export real, nenhum calculo de P&L real.
Cobre Review Focus itens 1 (parser de seed) e 3 (degeneracao/insuficiencia
de blocos), a fixture exata A/B do plano, os goldens congelados, o
centering global do nulo e a formacao de blocos por semanas NY.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import numpy as np
import pytest

from services.orb_research.bootstrap import (
    Block,
    BootstrapOutcome,
    build_seed_key,
    ci95,
    derive_seed,
    form_blocks,
    ht_replicates,
    make_generator,
    null_test,
    pps_replicates,
)
from services.research.contracts import ResearchError

STATISTIC_ID = "F1OR15-F0OR15_gross_sl-first_ht"  # 4 subcomponentes por "_"
ASSET = "NAS100-equivalent-export"


def _key(
    partition: str = "2026",
    purpose: str = "null_p",
    *,
    statistic_id: str = STATISTIC_ID,
    block_weeks: object = 4,
    asset: str = ASSET,
    namespace: str = "4004",
) -> str:
    return f"{namespace}|{asset}|{partition}|{statistic_id}|{block_weeks}|{purpose}"


def _single_obs_blocks(year: int, values: list[float]) -> dict[int, list[list[float]]]:
    return {year: [[float(v)] for v in values]}


def _assert_blocked(outcome: BootstrapOutcome, *, insufficient=False, small=False, degenerate=False):
    assert outcome.p_calc is None
    assert outcome.gate_p == 1.0
    assert outcome.ci is None
    assert dict(outcome.flags) == {
        "insufficient_blocks": insufficient,
        "small_block_count": small,
        "degenerate_variance": degenerate,
    }


# ---------------------------------------------------------------------------
# Fixture exata do plano: A=[+1,+1], B=[-2] => N=3, B_y=2
# sequencias AA/AB/BA/BB => 4/3, 0, 0, -4/3 ; esperanca 0
# ---------------------------------------------------------------------------

def test_exact_fixture_ht_replicates_aa_ab_ba_bb():
    blocks = {2026: [[1.0, 1.0], [-2.0]]}  # soma A=2, soma B=-2, N=3
    draws = {2026: [[0, 0], [0, 1], [1, 0], [1, 1]]}
    reps = ht_replicates(blocks, reps=4, seed_keys=None, draws_override=draws)
    assert reps.shape == (4,)
    assert reps.tolist() == pytest.approx([4.0 / 3.0, 0.0, 0.0, -4.0 / 3.0])
    # Esperanca exata sobre as 4 sequencias equiprovaveis: 0.
    # (Falha se concatenar blocos, truncar, ou usar denominador reamostrado.)
    assert float(reps.mean()) == pytest.approx(0.0)


def test_ht_replicates_combined_weighting_by_replica_index():
    # 2024: N=2, somas [2, 0]; 2025: N=3, somas [10, 0, 0]; N total = 5.
    blocks = {2024: [[2.0], [0.0]], 2025: [[10.0], [0.0], [0.0]]}
    draws = {
        2024: [[0, 0], [1, 1]],
        2025: [[0, 0, 0], [1, 1, 1]],
    }
    reps = ht_replicates(blocks, reps=2, seed_keys=None, draws_override=draws)
    # rep0: (2/5)*(4/2) + (3/5)*(30/3) = 0.8 + 6.0 = 6.8 ; rep1: 0
    # Junta replica de mesmo indice entre anos (nao concatena), denominador
    # original fixo por ano.
    assert reps.tolist() == pytest.approx([6.8, 0.0])


def test_ht_replicates_seeded_deterministic_and_generator_independent():
    blocks = _single_obs_blocks(2026, list(range(13)))
    keys = {2026: _key(purpose="ci")}
    a = ht_replicates(blocks, reps=5, seed_keys=keys)
    b = ht_replicates(blocks, reps=5, seed_keys=keys)
    assert a.shape == (5,)
    assert a.tolist() == b.tolist()  # sem reseed: mesma chave => mesma sequencia
    other = ht_replicates(blocks, reps=5, seed_keys={2026: _key(purpose="null_p")})
    assert other.tolist() != a.tolist()


def test_ht_replicates_rejects_bad_draws_override():
    blocks = {2026: [[1.0], [2.0]]}
    with pytest.raises(ResearchError):
        ht_replicates(blocks, reps=1, seed_keys=None, draws_override={2026: [[0, 2]]})
    with pytest.raises(ResearchError):
        ht_replicates(blocks, reps=2, seed_keys=None, draws_override={2026: [[0, 1]]})
    with pytest.raises(ResearchError):
        ht_replicates(blocks, reps=1, seed_keys=None, draws_override={2025: [[0, 1]]})


def test_ht_replicates_requires_seed_keys_without_override():
    blocks = _single_obs_blocks(2026, [1.0, 2.0])
    with pytest.raises(ResearchError):
        ht_replicates(blocks, reps=2, seed_keys=None)
    # Multi-ano com uma unica string nao define a chave por ano.
    multi = {2024: [[1.0]], 2025: [[1.0]]}
    with pytest.raises(ResearchError):
        ht_replicates(multi, reps=2, seed_keys=_key())


# ---------------------------------------------------------------------------
# Goldens exatos do plano (Python 3.14.10 / NumPy 2.5.4)
# chave 4004|NAS100-equivalent-export|2026|F1OR15-F0OR15_gross_sl-first_ht|4|<purpose>
# primeiros 13 indices em [0,13) da primeira sequencia do Generator(PCG64DXSM(seed))
# ---------------------------------------------------------------------------

GOLDENS = [
    (
        "null_p",
        "d8051cea1f23869fa7ab5e3014909a5c0c37b20821db406783b68726b6f7ad82",
        287139795030330416720362920304329136732,
        [5, 6, 11, 6, 3, 9, 10, 3, 0, 11, 7, 7, 12],
    ),
    (
        "ci",
        "0d293f701564c4c14718c14f2cbbb76731e47adf46564a83e9c3baf4baf4030b",
        17494134788384072870746776445923342183,
        [1, 6, 5, 7, 0, 1, 0, 10, 3, 2, 5, 9, 0],
    ),
    (
        "ci_net_2026",
        "2b82c0bd5c341984f240bcb58d0c996bd165c7948f808a356511db3c69ebecfc",
        57835711635663132001026027321092249963,
        [2, 2, 6, 4, 6, 1, 0, 11, 12, 9, 5, 4, 3],
    ),
]


@pytest.mark.parametrize("purpose,digest_hex,seed,seq", GOLDENS)
def test_seed_goldens_exact(purpose, digest_hex, seed, seq):
    key = _key(purpose=purpose)
    got_seed, digest, ascii_key = derive_seed(key)
    assert ascii_key == key
    assert digest.hex() == digest_hex
    assert len(digest) == 32
    assert got_seed == seed
    gen = make_generator(key)
    assert gen.integers(0, 13, size=13).tolist() == seq


def test_golden_sequence_flows_into_ht_replicates_first_row():
    # Blocos de 1 obs com somas 0..12: a 1a replica semeada (null_p) sorteia
    # exatamente a sequencia golden de indices => T* = sum(seq)/13.
    seq = GOLDENS[0][3]
    blocks = _single_obs_blocks(2026, list(range(13)))
    reps = ht_replicates(blocks, reps=1, seed_keys={2026: _key(purpose="null_p")})
    assert reps.tolist() == pytest.approx([sum(seq) / 13.0])


def test_build_seed_key_roundtrip():
    key = build_seed_key("4004", ASSET, "2026", STATISTIC_ID, 4, "ci")
    assert key == _key(purpose="ci")
    assert derive_seed(key)[2] == key


# ---------------------------------------------------------------------------
# Parser de seed: negativos (Review Focus item 1)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "bad_key",
    [
        # != 6 campos
        "4004|NAS100-equivalent-export|2026|F1OR15-F0OR15_gross_sl-first_ht|4",
        "4004|NAS100-equivalent-export|2026|F1OR15-F0OR15_gross_sl-first_ht|4|null_p|extra",
        "",
        # purpose fora do enum
        "4004|NAS100-equivalent-export|2026|F1OR15-F0OR15_gross_sl-first_ht|4|bogus",
        "4004|NAS100-equivalent-export|2026|F1OR15-F0OR15_gross_sl-first_ht|4|NULL_P",
        "4004|NAS100-equivalent-export|2026|F1OR15-F0OR15_gross_sl-first_ht|4|",
        # "|" interno num campo (asset/partition/statistic_id com pipe)
        "4004|NAS|100-equivalent-export|2026|F1OR15-F0OR15_gross_sl-first_ht|4|null_p",
        "4004|NAS100-equivalent-export|20|26|F1OR15-F0OR15_gross_sl-first_ht|4|null_p",
        # block_weeks: leading zero / nao decimal / nao positivo
        "4004|NAS100-equivalent-export|2026|F1OR15-F0OR15_gross_sl-first_ht|04|null_p",
        "4004|NAS100-equivalent-export|2026|F1OR15-F0OR15_gross_sl-first_ht|004|null_p",
        "4004|NAS100-equivalent-export|2026|F1OR15-F0OR15_gross_sl-first_ht|0|null_p",
        "4004|NAS100-equivalent-export|2026|F1OR15-F0OR15_gross_sl-first_ht|4.0|null_p",
        "4004|NAS100-equivalent-export|2026|F1OR15-F0OR15_gross_sl-first_ht|+4|null_p",
        "4004|NAS100-equivalent-export|2026|F1OR15-F0OR15_gross_sl-first_ht| 4|null_p",
        # statistic_id != 4 subcomponentes por "_"
        "4004|NAS100-equivalent-export|2026|a_b_c|4|null_p",
        "4004|NAS100-equivalent-export|2026|a_b_c_d_e|4|null_p",
        "4004|NAS100-equivalent-export|2026|a__c_d|4|null_p",
        "4004|NAS100-equivalent-export|2026|_b_c_d|4|null_p",
        "4004|NAS100-equivalent-export|2026|a_b_c_|4|null_p",
        # campo vazio / nao-ASCII
        "4004||2026|F1OR15-F0OR15_gross_sl-first_ht|4|null_p",
        "4004|NAS100-equivalent-export||F1OR15-F0OR15_gross_sl-first_ht|4|null_p",
        "4004|NAS100-equivalent-expört|2026|F1OR15-F0OR15_gross_sl-first_ht|4|null_p",
    ],
)
def test_seed_parser_rejects_invalid_keys(bad_key):
    with pytest.raises(ResearchError) as excinfo:
        derive_seed(bad_key)
    assert excinfo.value.code == "invalid_bootstrap_seed"


def test_seed_parser_rejects_non_string():
    with pytest.raises(ResearchError):
        derive_seed(None)  # type: ignore[arg-type]
    with pytest.raises(ResearchError):
        derive_seed(4004)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# form_blocks: semanas NY (segundas), grupos cronologicos de k, residual
# curto mantido, nunca cruza anos
# ---------------------------------------------------------------------------

def test_form_blocks_monday_weeks_groups_and_residual():
    # 2024: semanas seg 01/01, 01/08, 01/15 (dom 01/07 pertence a semana de
    # 01/01; sab 01/13 a de 01/08). k=2 => [01/01,01/08] + residual [01/15].
    # 2025: residual de 2024 NAO cruza ano: comeca grupo novo em 2025.
    obs = [
        (date(2024, 1, 15), 30.0),
        (date(2024, 1, 1), 10.0),   # seg
        (date(2024, 1, 7), 11.0),   # dom -> semana 01/01
        (date(2024, 1, 9), 20.0),   # ter -> semana 01/08
        (date(2024, 1, 13), 21.0),  # sab -> semana 01/08
        (date(2024, 1, 3), 12.0),   # qua -> semana 01/01 (entrada fora de ordem)
        (date(2025, 1, 6), 40.0),   # seg 2025
        (date(2025, 1, 8), 41.0),
        (date(2025, 1, 13), 50.0),  # seg 2025
    ]
    blocks = form_blocks(obs, block_weeks=2)
    assert sorted(blocks) == [2024, 2025]
    b2024 = blocks[2024]
    assert len(b2024) == 2
    assert b2024[0].week_mondays == (date(2024, 1, 1), date(2024, 1, 8))
    assert b2024[0].values == (10.0, 12.0, 11.0, 20.0, 21.0)  # cronologico
    assert b2024[1].week_mondays == (date(2024, 1, 15),)  # residual curto mantido
    assert b2024[1].values == (30.0,)
    b2025 = blocks[2025]
    # O agrupamento reinicia em 2025: o residual de 2024 (semana 01/15) nao
    # se junta a semana de 01/06/2025; as duas segundas de 2025 formam o
    # primeiro bloco proprio do ano.
    assert len(b2025) == 1
    assert b2025[0].week_mondays == (date(2025, 1, 6), date(2025, 1, 13))
    assert b2025[0].values == (40.0, 41.0, 50.0)


def test_form_blocks_default_k4_and_tz_aware_datetime_uses_ny_date():
    # 5 semanas seguidas em 2024 com k default=4 => grupo de 4 + residual de 1.
    mondays = [date(2024, 1, 1), date(2024, 1, 8), date(2024, 1, 15),
               date(2024, 1, 22), date(2024, 1, 29)]
    obs = [(d, float(i)) for i, d in enumerate(mondays)]
    # Datetime ciente: 2024-01-02 02:00 UTC = 2024-01-01 21:00 EST (NY) =>
    # entra na semana de 01/01, nao na de 01/08.
    obs.append((datetime(2024, 1, 2, 2, 0, tzinfo=timezone.utc), 99.0))
    blocks = form_blocks(obs)
    b = blocks[2024]
    assert len(b) == 2
    assert b[0].week_mondays == tuple(mondays[:4])
    assert b[0].values == (0.0, 99.0, 1.0, 2.0, 3.0)
    assert b[1].week_mondays == (mondays[4],)
    assert b[1].values == (4.0,)


def test_form_blocks_empty_and_invalid():
    assert form_blocks([]) == {}
    with pytest.raises(ResearchError):
        form_blocks([(date(2024, 1, 1), 1.0)], block_weeks=0)
    with pytest.raises(ResearchError):
        form_blocks([(date(2024, 1, 1), float("nan"))])
    with pytest.raises(ResearchError):
        form_blocks([(date(2024, 1, 1), float("inf"))])


# ---------------------------------------------------------------------------
# Flags (Review Focus item 3): insufficient / small / degenerate
# ---------------------------------------------------------------------------

def test_flag_insufficient_blocks_b1_null_and_ci():
    blocks = {2026: [[1.0, 2.0]]}  # B=1
    out_null = null_test(blocks, {2026: _key(purpose="null_p")}, reps=10)
    _assert_blocked(out_null, insufficient=True)
    out_ci = ci95(blocks, {2026: _key(purpose="ci")}, reps=10)
    _assert_blocked(out_ci, insufficient=True)


def test_flag_insufficient_blocks_b0():
    out = null_test({2026: []}, {2026: _key(purpose="null_p")}, reps=10)
    _assert_blocked(out, insufficient=True)


@pytest.mark.parametrize("b", [2, 5, 12])
def test_flag_small_block_count_b2_b5_b12(b):
    blocks = _single_obs_blocks(2026, [float(i - b // 2) for i in range(b)])
    out_null = null_test(blocks, {2026: _key(purpose="null_p")}, reps=10)
    _assert_blocked(out_null, small=True)
    out_ci = ci95(blocks, {2026: _key(purpose="ci")}, reps=10)
    _assert_blocked(out_ci, small=True)


def test_flag_degenerate_variance_all_obs_equal():
    # B=13 (sem small), todas as obs iguais => apos o centering global do
    # nulo todas as somas sao 0; no IC todas as somas nao-centradas sao iguais.
    blocks = {2026: [[2.0, 2.0] for _ in range(13)]}
    out_null = null_test(blocks, {2026: _key(purpose="null_p")}, reps=10)
    _assert_blocked(out_null, degenerate=True)
    out_ci = ci95(blocks, {2026: _key(purpose="ci")}, reps=10)
    _assert_blocked(out_ci, degenerate=True)


def test_flag_inheritance_worst_year_insufficient_and_small():
    good13 = [[float(i)] for i in range(13)]
    # Um ano com B=1 domina (insufficient), mesmo com outro ano B=13.
    out = null_test({2024: [[1.0]], 2025: good13},
                    {2024: _key("2024"), 2025: _key("2025")}, reps=10)
    _assert_blocked(out, insufficient=True)
    # Sem insufficient, um ano com B=5 propaga small_block_count ao combinado.
    out = null_test({2024: [[1.0], [2.0], [3.0], [4.0], [5.0]], 2025: good13},
                    {2024: _key("2024"), 2025: _key("2025")}, reps=10)
    _assert_blocked(out, small=True)


def test_degenerate_inheritance_only_when_all_years_degenerate():
    # So 2024 degenerado (somas iguais), 2025 variado => combinado NAO e
    # degenerado: a inferencia prossegue.
    blocks = {2024: [[1.0] for _ in range(13)], 2025: [[float(i)] for i in range(13)]}
    draws = {2024: [[0] * 13, [0] * 13], 2025: [[0] * 13, [1] * 13]}
    out_ci = ci95(blocks, None, reps=2, draws_override=draws)
    assert out_ci.ci is not None
    assert dict(out_ci.flags)["degenerate_variance"] is False
    out_null = null_test(blocks, None, reps=2, draws_override=draws)
    assert out_null.p_calc is not None
    assert dict(out_null.flags)["degenerate_variance"] is False

    # Todos os anos degenerados => degeneracao combinada.
    blocks_all = {2024: [[1.0] for _ in range(13)], 2025: [[5.0] for _ in range(13)]}
    out_null_all = null_test(blocks_all, {2024: _key("2024"), 2025: _key("2025")}, reps=10)
    _assert_blocked(out_null_all, degenerate=True)


# ---------------------------------------------------------------------------
# Nulo: centering GLOBAL (nunca por ano)
# ---------------------------------------------------------------------------

def test_null_test_global_centering_not_per_year():
    # 2024: bloco0 [27,0] (soma 27, tam 2), blocos1-12 [0] => N=14, soma 27
    # 2025: bloco0 [81] (soma 81),   blocos1-12 [0] => N=13, soma 81
    # Media global = 108/27 = 4 (Tobs=4). Medias por ano: 27/14 e 81/13.
    blocks = {
        2024: [[27.0, 0.0]] + [[0.0] for _ in range(12)],
        2025: [[81.0]] + [[0.0] for _ in range(12)],
    }
    # Rep0: 2024 sorteia 9x bloco0 + 4x bloco1; 2025 sorteia 13x bloco1.
    # Rep1: ambos sorteiam so o bloco0.
    draws = {
        2024: [[0] * 9 + [1] * 4, [0] * 13],
        2025: [[1] * 13, [0] * 13],
    }
    outcome = null_test(blocks, None, reps=2, draws_override=draws)
    # Centering GLOBAL (g=4) na rep0:
    #   somas centradas 2024: bloco0 27-2*4=19, demais -4
    #   T*_2024 = (9*19 + 4*(-4))/14 = 155/14
    #   somas centradas 2025: bloco0 77, demais -4 => T*_2025 = -4
    #   T* = (14/27)(155/14) + (13/27)(-4) = 103/27 ~= 3.815 < |Tobs|=4
    # Centering POR ANO daria T* ~= 4.43 >= 4 (contaria as duas reps => p=1).
    # Rep1 (so bloco0 nos dois anos) conta nos dois cenarios.
    # Logo p_global = (1+1)/(2+1) = 2/3.
    assert outcome.p_calc == pytest.approx(2.0 / 3.0)
    assert outcome.gate_p == pytest.approx(2.0 / 3.0)
    assert outcome.ci is None
    assert dict(outcome.flags) == {
        "insufficient_blocks": False,
        "small_block_count": False,
        "degenerate_variance": False,
    }


def test_null_test_seeded_p_uses_plus_one_over_reps_plus_one():
    blocks = _single_obs_blocks(2026, [float(i) for i in range(-6, 7)])  # B=13, media 0
    outcome = null_test(blocks, {2026: _key(purpose="null_p")})  # reps default 10000
    assert outcome.p_calc is not None
    assert outcome.gate_p == outcome.p_calc
    scaled = outcome.p_calc * 10001
    assert scaled == pytest.approx(round(scaled))
    assert 1 <= round(scaled) <= 10001


# ---------------------------------------------------------------------------
# IC95: quantis lineares do HT nao-centrado
# ---------------------------------------------------------------------------

def test_ci95_linear_quantiles_from_known_replicates():
    blocks = _single_obs_blocks(2026, list(range(13)))  # somas 0..12, N=13
    draws = {2026: [[0] * 13, [1] * 13, [12] * 13, [0, 12] * 6 + [0]]}
    outcome = ci95(blocks, None, reps=4, draws_override=draws)
    # Replicas: 0, 1, 12, (7*0 + 6*12)/13 = 72/13
    expected_reps = np.array([0.0, 1.0, 12.0, 72.0 / 13.0])
    expected = np.quantile(expected_reps, [0.025, 0.975], method="linear")
    assert outcome.ci is not None
    assert outcome.ci[0] == pytest.approx(float(expected[0]))
    assert outcome.ci[1] == pytest.approx(float(expected[1]))
    assert outcome.ci[0] == pytest.approx(0.075)
    assert outcome.p_calc is None
    assert outcome.gate_p is None  # IC nao produz p; sucesso nao e bloqueio
    assert dict(outcome.flags) == {
        "insufficient_blocks": False,
        "small_block_count": False,
        "degenerate_variance": False,
    }


def test_ci95_seeded_bounds_ordered_and_deterministic():
    blocks = _single_obs_blocks(2026, [float(i) for i in range(-6, 7)])
    keys = {2026: _key(purpose="ci")}
    a = ci95(blocks, keys, reps=2000)
    b = ci95(blocks, keys, reps=2000)
    assert a.ci is not None and b.ci is not None
    assert a.ci == b.ci
    assert a.ci[0] <= 0.0 <= a.ci[1]


# ---------------------------------------------------------------------------
# PPS: apenas sensibilidade (nunca gate)
# ---------------------------------------------------------------------------

def test_pps_replicates_draws_override_estimator():
    # A=[1,1] (soma 2, media 1, tam 2), B=[-2] (soma -2, media -2, tam 1), N=3.
    # PPS: p_b proporcional ao tamanho; estimador por sorteio = media do bloco
    # sorteado (inverso de p_b), media sobre os B_y sorteios.
    blocks = {2026: [[1.0, 1.0], [-2.0]]}
    draws = {2026: [[0, 0], [0, 1], [1, 0], [1, 1]]}
    reps = pps_replicates(blocks, reps=4, seed_keys=None, draws_override=draws)
    assert reps.tolist() == pytest.approx([1.0, -0.5, -0.5, -2.0])


@pytest.mark.parametrize("replicate", [ht_replicates, pps_replicates])
def test_replicates_reject_empty_raw_block_before_draws(replicate):
    blocks = {2026: [[2.0], []]}
    # O sorteio nunca seleciona o bloco vazio: a validacao nao pode depender
    # de NaN/inf no caminho executado nem de qual indice foi sorteado.
    draws = {2026: [[0, 0]]}
    with pytest.raises(ResearchError) as excinfo:
        replicate(blocks, reps=1, seed_keys=None, draws_override=draws)
    assert excinfo.value.code == "invalid_bootstrap_blocks"
    assert "empty" in excinfo.value.message or "at least one" in excinfo.value.message


def test_pps_replicates_equal_block_sizes_matches_ht_on_same_draws():
    blocks = {2026: [[2.0], [0.0]]}  # tamanhos iguais, N=2
    draws = {2026: [[0, 1], [1, 1]]}
    ht = ht_replicates(blocks, reps=2, seed_keys=None, draws_override=draws)
    pps = pps_replicates(blocks, reps=2, seed_keys=None, draws_override=draws)
    assert pps.tolist() == pytest.approx(ht.tolist())


def test_pps_replicates_seeded_shape():
    blocks = _single_obs_blocks(2026, list(range(13)))
    reps = pps_replicates(blocks, reps=7, seed_keys={2026: _key(purpose="ci")})
    assert reps.shape == (7,)


def test_block_dataclass_from_form_blocks_is_accepted_by_ht():
    blocks = form_blocks([(date(2024, 1, 1), 1.0), (date(2024, 1, 8), -1.0)], block_weeks=1)
    assert isinstance(blocks[2024][0], Block)
    reps = ht_replicates(blocks, reps=1, seed_keys=None,
                         draws_override={2024: [[0, 1]]})
    assert reps.tolist() == pytest.approx([0.0])


# ---------------------------------------------------------------------------
# Task 7 FIX (reviewer fresh): leading zeros, ISO aware string, int() guard,
# seed_keys upfront no caminho bloqueado
# ---------------------------------------------------------------------------

def test_derive_seed_rejects_leading_zero_numeric_namespace():
    with pytest.raises(ResearchError) as excinfo:
        derive_seed(_key(namespace="04004"))
    assert excinfo.value.code == "invalid_bootstrap_seed"


def test_derive_seed_rejects_leading_zero_numeric_partition():
    with pytest.raises(ResearchError) as excinfo:
        derive_seed(_key(partition="02026"))
    assert excinfo.value.code == "invalid_bootstrap_seed"


def test_derive_seed_accepts_alphanumeric_partition_with_zero_digit():
    # Particao alfanumerica com digito 0 nao e numerica: continua valida.
    key = _key(partition="iid-ext0")
    seed, digest, ascii_key = derive_seed(key)
    assert ascii_key == key
    assert len(digest) == 32
    assert isinstance(seed, int)


def test_form_blocks_iso_aware_string_converted_to_ny_date():
    # "2024-01-08T02:00+00:00" UTC = 2024-01-07 21:00 EST (NY): data NY
    # 2024-01-07 (domingo) -> segunda-feira 2024-01-01, nao 2024-01-08.
    blocks = form_blocks([("2024-01-08T02:00+00:00", 1.0)], block_weeks=1)
    assert sorted(blocks) == [2024]
    assert blocks[2024][0].week_mondays == (date(2024, 1, 1),)
    assert blocks[2024][0].values == (1.0,)
    # Virada de ano: 2025-01-01T02:00Z = 2024-12-31 em NY -> ano 2024.
    blocks2 = form_blocks([("2025-01-01T02:00+00:00", 2.0)], block_weeks=1)
    assert sorted(blocks2) == [2024]
    assert blocks2[2024][0].week_mondays == (date(2024, 12, 30),)


def test_derive_seed_rejects_excessively_long_block_weeks():
    bad = _key(block_weeks="9" * 5000)
    with pytest.raises(ResearchError) as excinfo:
        derive_seed(bad)
    assert excinfo.value.code == "invalid_bootstrap_seed"


def test_coerce_year_rejects_excessively_long_year_string():
    huge_year = "9" * 5000
    with pytest.raises(ResearchError) as excinfo:
        ht_replicates({huge_year: [[1.0], [2.0]]}, reps=1, seed_keys="bogus")  # type: ignore[dict-item]
    assert excinfo.value.code == "invalid_bootstrap_blocks"


def test_null_test_blocked_b1_validates_seed_keys_upfront():
    blocks = {2026: [[1.0, 2.0]]}  # B=1 -> insufficient/blocked
    with pytest.raises(ResearchError) as excinfo:
        null_test(blocks, {2026: "bogus"}, reps=10)
    assert excinfo.value.code == "invalid_bootstrap_seed"


def test_ci95_blocked_b1_validates_seed_keys_upfront():
    blocks = {2026: [[1.0, 2.0]]}  # B=1 -> insufficient/blocked
    with pytest.raises(ResearchError) as excinfo:
        ci95(blocks, "bogus", reps=10)
    assert excinfo.value.code == "invalid_bootstrap_seed"
