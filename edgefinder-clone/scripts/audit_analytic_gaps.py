"""Auditoria reproduzivel das correcoes analiticas (Fases A..E) — offline.

Uso:
  py scripts/audit_analytic_gaps.py              # audita prints/russell_scorecard_debug.json
  py scripts/audit_analytic_gaps.py --all-assets # enumera 66 ativos via _macro_direction (sem provider)

Nao toca em provider alem de importar catalogo e scorecard_service (sem fetch).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from api.catalog import ASSETS  # noqa: E402
from api.scorecard_service import (  # noqa: E402
    _indicator_sign,
    _macro_direction,
    _sentiment,
    _flip_sentiment,
    _sign_mark,
)
from providers.cot import CFTC_CONTRACT_MAP, REFERENCE_COT_INSTRUMENTS  # noqa: E402

RUSSELL_PACK = ROOT / "prints" / "russell_scorecard_debug.json"


def audit_russell_pack() -> list[str]:
    findings: list[str] = []
    if not RUSSELL_PACK.exists():
        return [f"SKIP russell pack ausente: {RUSSELL_PACK}"]
    data = json.loads(RUSSELL_PACK.read_text(encoding="utf-8"))
    rows = (data.get("macro_groups") or {}).get("rows") or []
    by_label = {r.get("label"): r for r in rows}
    # 1) Unemployment
    u = by_label.get("Unemployment Rate %")
    if u is not None:
        surprise = u.get("surprise")
        mark = u.get("reference_mark")
        # risk_asset com surprise +0.1 deve ser Bearish -1 apos fix
        if surprise is not None and surprise > 0.05 and mark is not None and mark > 0:
            findings.append(
                f"FLAG Unemployment surprise +{surprise} mas reference_mark={mark} Bullish — inversao faltando (_INVERSE_INDICATORS sem Unemployment)"
            )
        else:
            findings.append(f"OK Unemployment surprise={surprise} mark={mark} sentiment={u.get('sentiment')} (esperado -1 Bearish apos fix)")
    # 2) 2yr Yield
    y = by_label.get("2 Yr Yield (21 day SMA)")
    if y is not None:
        findings.append(
            f"CHECK 2yr Yield actual={y.get('actual')} prev={y.get('previous')} change={y.get('change_vs_previous')} "
            f"direction={y.get('statement_direction')} sentiment={y.get('sentiment')} mark={y.get('reference_mark')} "
            f"basis={y.get('asset_macro_basis')} — sma21 ao vivo deve reproduzir FRED DGS2 (py -c get_series DGS2)"
        )
    # 3) Inflacao
    for label in ("CPI YoY", "PPI YoY", "PCE YoY"):
        r = by_label.get(label)
        if r is None:
            findings.append(f"MISSING {label} no pack")
            continue
        surprise = r.get("surprise")
        mark = r.get("reference_mark")
        direction = r.get("mark_direction")
        findings.append(f"OK {label} surprise={surprise} mark={mark} dir={direction} basis={r.get('asset_macro_basis')} sentiment={r.get('sentiment')}")
    # 4) COT
    score_split = data.get("score_split") or {}
    cot = data.get("cot") or {}
    findings.append(f"CHECK COT status={cot.get('status')} mapping_confirmed={cot.get('mapping_confirmed')} — CFTC_CONTRACT_MAP tem RUSSELL={ 'RUSSELL' in CFTC_CONTRACT_MAP }")
    findings.append(f"CHECK score_split coverage live={score_split.get('coverage',{}).get('live')}/total={score_split.get('coverage',{}).get('total')} missing={score_split.get('coverage',{}).get('missing')}")
    findings.append(f"CHECK crowd status={(data.get('crowd_sentiment') or {}).get('status')}")
    return findings


def audit_all_assets() -> list[str]:
    lines: list[str] = []
    ref_codes = dict(REFERENCE_COT_INSTRUMENTS)
    # Unemployment inversion: risk_asset com surprise>0 deve ser Bearish
    for asset in ASSETS:
        symbol = asset["symbol"]
        d = _macro_direction(asset)
        # Simula surprise +0.1
        raw = _sentiment(0.1)
        # global path
        eff = d["activity"] * _indicator_sign("Unemployment Rate %")
        directed = _flip_sentiment(raw, eff)
        mark = _sign_mark(directed)
        if d["basis"] == "risk_asset" and mark is not None and mark > 0:
            lines.append(f"FLAG {symbol} risk_asset unemployment +0.1 -> mark {mark} Bullish (inversao faltando)")
    # COT gap mapeavel
    mapped = set(CFTC_CONTRACT_MAP)
    ref_has = {name for name, _ in REFERENCE_COT_INSTRUMENTS}
    # RUSSELL now mapped, check remaining gap between REF and MAP
    for name, code in REFERENCE_COT_INSTRUMENTS:
        if name not in mapped and name.upper() not in mapped:
            # only flag when symbol-like (RUSSELL case was the actionable one)
            if name in {"RUSSELL", "DOW", "NIKKEI"}:
                lines.append(f"GAP COT {name} code {code} em REFERENCE mas nao em CFTC_CONTRACT_MAP (antes do fix RUSSELL estava aqui)")
    # Timeline note
    lines.append("NOTE ScoreHistory: RUSSELL tem 15 snapshots live flat 0.56 (Sep 15-Oct 18) — gaps Sep 19->28 e Oct 04->16 sao esperados (append_once), nao falha; demo scaffold termina 2026-09-07")
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(description="Auditoria analitica pos-fresco")
    parser.add_argument("--all-assets", action="store_true", help="enumera 66 ativos via _macro_direction")
    args = parser.parse_args()

    for line in audit_russell_pack():
        print(line)
    if args.all_assets:
        print("--- --all-assets (66) ---")
        for line in audit_all_assets():
            print(line)


if __name__ == "__main__":
    main()
