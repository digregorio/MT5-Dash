"""
sentiment.py — Sentimento de varejo (crowd sentiment).

Duas fontes:

1) Myfxbook — TEM API oficial e gratuita (basta criar conta grátis em
   myfxbook.com). Fluxo: login.json -> pega "session" -> get-community-outlook.json
   Docs: https://www.myfxbook.com/api

2) FXSSI Current Ratio — NÃO tem API pública; é scraping de HTML mesmo.
   Trate como fallback e revise o parser sempre que o layout mudar.
   https://fxssi.com/tools/current-ratio
"""

from __future__ import annotations

import os
import requests
from dataclasses import dataclass
from typing import Optional

MYFXBOOK_BASE = "https://www.myfxbook.com/api"
FXSSI_URL = "https://fxssi.com/tools/current-ratio"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; hermes-research/0.1; pessoal)"
}


@dataclass
class SentimentReading:
    symbol: str
    short_pct: float
    long_pct: float
    source: str


class MyfxbookClient:
    """
    Requer conta gratuita no myfxbook.com. Guarde as credenciais em
    variáveis de ambiente, nunca no código:
        export MYFXBOOK_EMAIL="..."
        export MYFXBOOK_PASSWORD="..."
    """

    def __init__(self, email: Optional[str] = None, password: Optional[str] = None):
        self.email = email or os.environ.get("MYFXBOOK_EMAIL")
        self.password = password or os.environ.get("MYFXBOOK_PASSWORD")
        self._session_id: Optional[str] = None

    def login(self) -> str:
        if not self.email or not self.password:
            raise RuntimeError(
                "Defina MYFXBOOK_EMAIL e MYFXBOOK_PASSWORD (conta gratuita)."
            )
        resp = requests.get(
            f"{MYFXBOOK_BASE}/login.json",
            params={"email": self.email, "password": self.password},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("error"):
            raise RuntimeError(f"Myfxbook login falhou: {data.get('message')}")
        self._session_id = data["session"]
        return self._session_id

    def get_outlook(self) -> list[SentimentReading]:
        if not self._session_id:
            self.login()
        resp = requests.get(
            f"{MYFXBOOK_BASE}/get-community-outlook.json",
            params={"session": self._session_id},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("error"):
            # sessão pode ter expirado — tenta logar de novo uma vez
            self.login()
            resp = requests.get(
                f"{MYFXBOOK_BASE}/get-community-outlook.json",
                params={"session": self._session_id},
                timeout=15,
            )
            data = resp.json()
        readings = []
        for row in data.get("symbols", []):
            readings.append(
                SentimentReading(
                    symbol=row.get("name", ""),
                    short_pct=float(row.get("shortPercentage", 0)),
                    long_pct=float(row.get("longPercentage", 0)),
                    source="myfxbook",
                )
            )
        return readings


def get_fxssi_current_ratio() -> list[SentimentReading]:
    """
    Scraping best-effort da página do FXSSI. O HTML muda de vez em quando —
    isso aqui é um ponto de partida, não algo "fire and forget". Requer
    BeautifulSoup (bs4) instalado.
    """
    from bs4 import BeautifulSoup  # import local: dependência opcional

    resp = requests.get(FXSSI_URL, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    readings: list[SentimentReading] = []
    # A estrutura real do FXSSI usa cards por ativo com atributos data-*.
    # Ajuste os seletores abaixo depois de inspecionar o HTML atual da página
    # (abra o dev tools do navegador e confira as classes correntes).
    for card in soup.select("[data-symbol]"):
        symbol = card.get("data-symbol", "").strip()
        short_pct = card.get("data-short", "")
        long_pct = card.get("data-long", "")
        if symbol and short_pct and long_pct:
            readings.append(
                SentimentReading(
                    symbol=symbol,
                    short_pct=float(short_pct),
                    long_pct=float(long_pct),
                    source="fxssi",
                )
            )
    return readings


if __name__ == "__main__":
    client = MyfxbookClient()
    try:
        for r in client.get_outlook()[:10]:
            print(r)
    except Exception as exc:  # noqa: BLE001
        print("Myfxbook falhou (configure MYFXBOOK_EMAIL/PASSWORD):", exc)
