# Prophet H4 — política observacional do snapshot MT5

**Estado:** congelada para uma execução offline separada da política confirmatória.
Esta política incorpora a decisão de usar o snapshot real do MetaTrader como fonte
de verdade das barras observadas, sem completar ou deslocar a série para um
calendário público.

## Fonte e identidade

- A entrada é somente o snapshot imutável
  `data/research/prophet_h4/imports/mt5-snapshot-20251205/`.
- XAUUSD e NAS100 continuam sendo séries físicas independentes; não há aliases,
  proxies ou concatenação.
- `open_at_utc` e `close_at_utc` são consumidos exatamente como serializados pelo
  export do MT5, com offset explícito. Esta via **não** interpreta o `+00:00` como
  relógio de servidor e não aplica UTC+2/+3.
- A base Bid/Last não é afirmada: o relatório chamará a base de preço de
  `MT5_OHLC_basis_unrecorded`. Isso não invalida o uso observacional do feed, mas
  limita a interpretação e impede qualquer liberação confirmatória.
- `available_at_utc = close_at_utc` é uma reconstrução histórica de disponibilidade,
  não uma observação de chegada nem prova contra revisões posteriores.

## Alvo e lacunas

- O alvo é a amplitude relativa da **próxima barra observada** na mesma série:
  `100 * (high(next) - low(next)) / close(current)`.
- Uma transição é aceita se a abertura seguinte estiver entre 3h45 e 4h15, ou
  entre 24h e 56h depois da abertura atual. A primeira faixa aceita pequenos
  atrasos sem remodelar o timestamp; a segunda aceita pausas semanais efetivamente
  observadas no feed sem afirmar cobertura durante a pausa.
- Transições fora dessas faixas são registradas como lacuna/pausa ambígua; não
  geram rótulo adjacente, não pulam para uma barra posterior e reiniciam a história
  contígua de 20 rótulos. Isso inclui, por exemplo, 8h e 76h.
- O denominador de barras esperadas do calendário não é reconstruído. Contagens
  de `slots.csv` nesta via são contagens de barras observadas, não cobertura de
  sessões. O relatório separa `observed_rows`, `contiguous_pairs` e
  `ambiguous_transitions`.

## Cortes, causalidade e decisão

- Mantêm-se os cortes UTC congelados de 26/12/16 semanas. Origem e alvo devem
  pertencer à mesma partição para pontuar; não há travessia de corte.
- O conjunto final só é aberto depois de seleção e calibração no desenvolvimento.
  Os mínimos de 500 rótulos de aquecimento, 200 pares de desenvolvimento, 250
  pares de teste, 16 semanas e 50 observações por regime permanecem.
- As métricas, comparadores, Prophet, bootstrap e sementes permanecem os do
  protocolo `h4-v1`.
- Um resultado com vantagem é reportado como evidência **observacional**. Esta
  via não produz `eligible_for_shadow`; falta-lhe o denominador independente de
  slots programados e a confirmação de chegada de dados. Se os gates quantitativos
  passarem, o estado permanece `insufficient_evidence` com motivo explícito.

## Artefatos

O importador escreve um pré-registro separado com `mode=observational`, os hashes
do snapshot, código, lock e política, a sequência observada por ativo e os CSVs
canônicos derivados sem modificar o snapshot. O relatório deve publicar métricas
por ativo, transições excluídas, disponibilidade reconstruída e limites da
inferência, sem incluir OHLC bruto em arquivos compartilháveis.
