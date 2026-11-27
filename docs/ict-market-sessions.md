# Calendários opcionais do watermark ICT

`ICT_MARKET_SESSIONS` é um objeto JSON opcional, vazio por padrão. É usado
**somente no diagnóstico de progresso** do worker e de `/api/ict/health`.
Não habilita negociação, não altera gates e não fornece horários presumidos
por classe de ativo. O operador precisa confirmar sessões, feriados e fuso
com a corretora. Mudanças de ambiente exigem o procedimento operacional de
reinício; esta implementação não reinicia processos.

Exemplo **sintético**, não recomendado para nenhum instrumento real:

```json
{
  "ATIVO_DE_EXEMPLO": {
    "timezone": "America/New_York",
    "weekly": {
      "0": [["09:30", "12:00"], ["13:00", "16:00"]],
      "1": [["09:30", "16:00"]],
      "2": [["09:30", "16:00"]],
      "3": [["09:30", "16:00"]],
      "4": [["09:30", "16:00"]]
    },
    "exceptions": {"2026-12-25": [], "2026-12-24": [["09:30", "13:00"]]},
    "timeframes": {"H4": {"weekly": {"0": [["09:30", "16:00"]]}}}
  }
}
```

## Contrato

- Precedência: símbolo exato da corretora → símbolo canônico publicado → `*`.
  Ausência de regra preserva a classificação anterior por proxy de ticks.
- `timezone`: nome IANA (requer a base de fusos do Python/sistema) ou offset
  fixo `UTC+02:00` / `UTC-05:00`. IANA acompanha DST; offset fixo não acompanha.
- Dias semanais: `0` segunda-feira a `6` domingo; dia ausente não abre sessão.
- Janelas locais `[início,fim)`, strings `HH:MM`. `24:00` é permitido apenas
  no fim. Fim anterior ao início significa madrugada do dia seguinte.
  Início igual ao fim é inválido; um dia inteiro usa `00:00` → `24:00`.
- Exceções substituem as janelas **iniciadas** naquela data. Para remover a
  cauda de uma sessão overnight do dia anterior, também ajuste esse dia.
  Chaves exigem o formato canônico `YYYY-MM-DD`; datas compactas ou em formato
  de semana ISO são inválidas e aparecem como `unknown` com erro explícito.
- Override por timeframe substitui campos inteiros, não mescla dias do
  `weekly` nem datas de `exceptions`. Os outros campos são herdados.
- Janelas sobrepostas ou adjacentes são unificadas. Meia-noite dentro de uma
  sessão contínua não é uma reabertura. Na ambiguidade do recuo DST, abertura
  usa a primeira ocorrência e fechamento a última. Limite local inexistente
  no avanço DST produz erro explícito, sem inventar horário substituto.

## Leitura da saúde

Cada watermark inclui `session` (`source`, `open`, `error`, e, quando aberto,
`expected_first_close`) e `acquisition` (`status`, `ok`, `error`, `ticks_fresh`).
O calendário explícito prevalece sobre o proxy global para saber se aquela
sessão está aberta, **não** para afirmar que a aquisição está saudável.

A primeira barra completa precisa abrir na grade do timeframe pelo relógio
da corretora e dentro da sessão contínua. Até seu fechamento + 120 segundos
de tolerância, o progresso é `waiting`. Depois, barra anterior à sessão,
sucesso expirado ou timestamp futuro não são classificados como `fresh`.
Regras inválidas aparecem como `unknown` e `session.error`, nunca como
mercado fechado silenciosamente. Não há serviço automático de feriados.

## Feed e observabilidade

`/api/ict/alerts` preserva `items` e acrescenta `total`, `offset`, `limit`,
`has_more` e `snapshot_id`. `category=ideas|structure|all` filtra **antes** de
contar e paginar; `structure` significa todos os eventos não `IDEA_*`.
Retenha `snapshot_id` para navegar sem deslocamento por novas inserções.
Retenção/exclusão ainda pode encolher a população; não é snapshot histórico
imutável. A UI ajusta páginas inválidas e “Atualizar eventos” inicia um
recorte novo. O polling conserva o recorte atual.

`worker.ideas.outbox.by_channel` agrega os estados observados em
`delivery.channel_status` ou no alias legado `channel_receipts` (não soma
ambos). `without_channel_receipts` e `unknown.unknown` contam registros sem
recibos. Contagens por canal não são contagens de registros únicos e não
atestam leitura humana. O endpoint expõe o último snapshot do worker, não
consulta instantânea da outbox. Estados `submitted`, `scheduled`, `dry_run`,
`disabled`, `rejected` e `unknown` preservam seus significados observados.
