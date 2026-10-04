"""
cot.py — Cliente para dados de COT (Commitments of Traders) direto da API
oficial da CFTC (Socrata / SODA), gratuita e sem chave.

Documentação geral: https://publicreporting.cftc.gov/
Datasets usados (podem ser confirmados/atualizados em
https://publicreporting.cftc.gov/browse):

  LEGACY_FUTURES_ONLY = "6dca-aqww"   -> commodities "clássicas" (ouro, prata, petróleo...)
  DISAGG_COMBINED     = "kh3c-gbw2"   -> agrícolas/metais, futuros+opções
  TFF_FUTURES_ONLY    = "gpe5-46if"   -> moedas, índices, treasuries (futuros)
  TFF_COMBINED        = "yw9f-hn96"   -> moedas, índices, treasuries (futuros+opções)

Nota: a CFTC pode reindexar dataset IDs raramente. Se um endpoint parar de
responder, confira o catálogo em publicreporting.cftc.gov/browse e atualize
o dicionário DATASETS abaixo.
"""

from __future__ import annotations

import requests
from dataclasses import dataclass
from typing import Optional

BASE_URL = "https://publicreporting.cftc.gov/resource"

DATASETS = {
    "legacy_futures_only": "6dca-aqww",
    "disaggregated_combined": "kh3c-gbw2",
    "tff_futures_only": "gpe5-46if",
    "tff_combined": "yw9f-hn96",
}

# Nomes de contrato como aparecem em "market_and_exchange_names" no dataset.
# Ajuste/complete conforme os ativos que você acompanha no Hermes.
MARKET_NAMES = {
    "GOLD": "GOLD - COMMODITY EXCHANGE INC.",
    "SILVER": "SILVER - COMMODITY EXCHANGE INC.",
    "EUR": "EURO FX - CHICAGO MERCANTILE EXCHANGE",
    "GBP": "BRITISH POUND STERLING - CHICAGO MERCANTILE EXCHANGE",
    "JPY": "JAPANESE YEN - CHICAGO MERCANTILE EXCHANGE",
    "AUD": "AUSTRALIAN DOLLAR - CHICAGO MERCANTILE EXCHANGE",
    "CAD": "CANADIAN DOLLAR - CHICAGO MERCANTILE EXCHANGE",
    "CHF": "SWISS FRANC - CHICAGO MERCANTILE EXCHANGE",
    "US500": "E-MINI S&P 500 - CHICAGO MERCANTILE EXCHANGE",
    "BTC": "BITCOIN - CHICAGO MERCANTILE EXCHANGE",
}


@dataclass
class CotSnapshot:
    market: str
    report_date: str
    noncomm_long: int
    noncomm_short: int
    noncomm_net: int
    comm_long: int
    comm_short: int
    comm_net: int
    open_interest: int


def _get(dataset_key: str, params: dict) -> list[dict]:
    dataset_id = DATASETS[dataset_key]
    url = f"{BASE_URL}/{dataset_id}.json"
    resp = requests.get(url, params=params, timeout=20, headers={
        "User-Agent": "hermes-research/0.1 (contato pessoal, uso nao comercial)"
    })
    resp.raise_for_status()
    return resp.json()


def get_latest_legacy(market_key: str) -> Optional[CotSnapshot]:
    """
    Busca o registro mais recente do relatório Legacy (Futures Only) para um
    mercado (ex.: 'GOLD'). Bom para commodities.
    """
    market_name = MARKET_NAMES[market_key]
    params = {
        "$where": f"market_and_exchange_names='{market_name}'",
        "$order": "report_date_as_yyyy_mm_dd DESC",
        "$limit": 1,
    }
    rows = _get("legacy_futures_only", params)
    if not rows:
        return None
    r = rows[0]
    nc_long = int(r.get("noncomm_positions_long_all", 0))
    nc_short = int(r.get("noncomm_positions_short_all", 0))
    c_long = int(r.get("comm_positions_long_all", 0))
    c_short = int(r.get("comm_positions_short_all", 0))
    return CotSnapshot(
        market=market_key,
        report_date=r.get("report_date_as_yyyy_mm_dd", ""),
        noncomm_long=nc_long,
        noncomm_short=nc_short,
        noncomm_net=nc_long - nc_short,
        comm_long=c_long,
        comm_short=c_short,
        comm_net=c_long - c_short,
        open_interest=int(r.get("open_interest_all", 0)),
    )


def get_latest_tff(market_key: str, combined: bool = False) -> Optional[dict]:
    """
    Busca o registro mais recente do relatório TFF (Traders in Financial
    Futures) — usado para moedas, índices e treasuries. Retorna o dict cru
    da API pois os nomes de campo do TFF diferem do Legacy (asset manager,
    leveraged funds, dealer/intermediary etc.) — vale inspecionar uma vez
    e adaptar ao seu modelo do Hermes.
    """
    market_name = MARKET_NAMES[market_key]
    dataset_key = "tff_combined" if combined else "tff_futures_only"
    params = {
        "$where": f"market_and_exchange_names='{market_name}'",
        "$order": "report_date_as_yyyy_mm_dd DESC",
        "$limit": 1,
    }
    rows = _get(dataset_key, params)
    return rows[0] if rows else None


if __name__ == "__main__":
    # Exemplo rápido — requer acesso de rede a publicreporting.cftc.gov
    for key in ("GOLD", "EUR", "US500"):
        try:
            if key in ("EUR", "US500"):
                data = get_latest_tff(key)
                print(key, "(TFF):", data and {
                    k: v for k, v in data.items()
                    if "net" in k or "report_date" in k or "positions_long" in k or "positions_short" in k
                })
            else:
                snap = get_latest_legacy(key)
                print(key, "(Legacy):", snap)
        except Exception as exc:  # noqa: BLE001
            print(key, "-> erro:", exc)
