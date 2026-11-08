# Design — Sweep Reversal Map no gráfico DEMA + painel de detalhe do ativo

## Intent
O DEMA Supertrend board mostra a entrada mecânica, mas o operador perde o
contexto de **reversão por sweep de liquidez** que o Pine "Sweep Reversal Map
[Herman]" desenha no TradingView, e perde o **contexto do ativo** ao clicar
numa linha do board. Este trabalho adiciona:

1. O motor do Sweep Reversal Map (port fiel do Pine para Python puro) no
   gráfico do DEMA (só o TF do gráfico — M15 por enquanto, sem HTF).
2. Um painel de detalhe mecânico por ativo (sinal, trade em curso com R
   não realizado, histórico do ativo, ações do console).

## Decisões
- **Porta fiel**, não reuso do engine ICT (lógica diferente: pivot de swing
  → sweep com penetração ATR → reclaim → structure break com displacement →
  expiração em N barras).
- Motor em `services/sweep_reversal.py`, função pura sobre barras fechadas
  (sem repaint; o cache só tem barras fechadas).
- ATR = Wilder RMA(14) (mesma implementação de `wilder_atr` em
  `dema_supertrend_indicators` — reutilizar).
- Parâmetros padrão = os do Pine: swing 5, ATR 14, penetração mín 0.0 ATR,
  estrutura 3, max confirmação 12, displacement 0.2 ATR, histórico 80.
- Servido dentro de `GET /api/dema-supertrend/chart` (chave `sweeps`), um
  fetch só no gráfico.
- Render via `IctOverlay` (já existe, suporta boxes/lines/labels com
  cores/opacidades): caixas laranja `#FF9F43` (em formação alpha 0.12;
  confirmada alpha 0.65), linha do nível `#7F1D1D` (dotted em formação,
  sólida confirmada) e label "×" no pivot. Extensão de 2 barras na caixa
  confirmada.
- Painel de detalhe: **só mecânico** (sem Drex). R não realizado calculado
  no cliente: long `(close-entry)/(entry-stop)`, short
  `(entry-close)/(stop-entry)`.
- Sem novo estado persistido; sem mudança no worker (o gráfico já busca
  barras fechadas na rota).

## Non-goals
- Camadas HTF (H1) do indicador — futuramente via `htf1` na rota.
- Alertas/notifications de sweep reversal — o board e o gráfico bastam.
- Persistir zonas de sweep (o gráfico recalcula do cache a cada fetch).

## Abordagens consideradas
- A (escolhida): port fiel do Pine em Python puro + render via IctOverlay.
- B (descartada): reusar sweeps do engine ICT — não reproduz o indicador.
