# edgefinder_lite

Esqueleto em Python que replica, com fontes gratuitas, os blocos de dados do
dashboard estilo EdgeFinder: COT Data, Crowd Sentiment, Economic
Heatmaps/Calendar e Forex Scorecard (força relativa). "Top Setups" e "Macro
Scanners" no sentido de screener não têm um substituto gratuito direto e
ficaram fora deste esqueleto — a sugestão nesse caso é o screener
não-oficial do TradingView ou o Finviz, que exigem uma camada própria de
scraping por serem mais dinâmicos.

## Estrutura

- `cot.py` — CFTC Socrata API (Legacy, Disaggregated, TFF). Gratuita, sem
  chave. Cobre ouro, prata, moedas, S&P 500, BTC.
- `sentiment.py` — Myfxbook Community Outlook via API oficial (grátis, mas
  exige conta) + fallback de scraping do FXSSI Current Ratio (sem API,
  HTML pode mudar).
- `economic_calendar.py` — feed JSON semi-oficial do ForexFactory
  (`nfs.faireconomy.media`), usado por EAs de MT4/MT5. Gratuito, sem chave,
  mas com rate limit — não fazer polling agressivo.
- `strength.py` — Forex Scorecard calculado a partir de dados diários do
  BCE via Frankfurter API (gratuita, sem chave). Só granularidade diária.
- `aggregator.py` — junta tudo num snapshot JSON único.

## Antes de rodar

```bash
pip install -r requirements.txt
export MYFXBOOK_EMAIL="seu-email"       # conta gratuita em myfxbook.com
export MYFXBOOK_PASSWORD="sua-senha"
python aggregator.py > snapshot.json
```

## Limitações honestas

- **Não testei contra a rede real** — o ambiente onde este código foi
  gerado não tem acesso de saída a `cftc.gov`, `myfxbook.com`,
  `faireconomy.media` nem `frankfurter.dev`. A lógica segue a documentação
  e exemplos públicos dessas APIs, mas rode um teste local antes de plugar
  no Hermes em produção.
- IDs de dataset da CFTC (Socrata) raramente mudam de código — se um
  endpoint parar de responder, confira
  `https://publicreporting.cftc.gov/browse`.
- O scraping do FXSSI é o elo mais frágil: sem API oficial, os seletores em
  `sentiment.py` vão quebrar quando o HTML do site mudar. Trate como
  best-effort.
- Frankfurter só tem candles diários (fechamento do BCE) — bom para
  contexto macro/swing, não para timing intraday SMC/ICT.
- Respeite os limites de requisição de cada fonte gratuita (principalmente
  o feed do ForexFactory) para não ser bloqueado.

## Como isso se encaixa no Hermes

Cada módulo devolve dataclasses/dicts simples — dá para plugar direto como
uma camada de "Fase 0" de coleta de dados antes das camadas de decisão do
Hermes (Gold, Bitcoin, Forex), sem depender de nenhum provedor pago.
