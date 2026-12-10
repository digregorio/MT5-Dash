# DST Shadow no dashboard

## O que o painel mostra

Na página **Estratégias → DEMA Supertrend**, o painel **DST Shadow —
observabilidade** lê o arquivo experimental configurado por
`DST_SHADOW_DB_PATH` (padrão `data/dst-shadow-v1.sqlite`) e o manifesto
configurado por `DST_SHADOW_MANIFEST_PATH`. A rota correspondente é:

```text
GET /api/dema-supertrend/shadow?after_id=0&limit=25
```

A consulta é somente leitura. Não cria o arquivo se ainda não houver coleta;
nesse caso, o endpoint responde `status: "not_collected"`. A interface atualiza
a leitura a cada 30 segundos e pagina as observações com `after_id`; o tamanho
máximo aceito é 100.

## Como interpretar

- O estado descreve o **arquivo arquivado**, não se o worker está rodando.
- Fase e horário são derivados da última barra válida registrada no arquivo e
  usam o relógio broker local. Sem timestamp válido, a fase aparece como
  **indeterminada**.
- As métricas são contagens de captura: observações canônicas, registros brutos,
  revisões/conflitos e snapshots. Cada identidade é contada pela primeira
  observação arquivada; revisões ficam fora das contagens de decisão.
- **Seria mantida**, **seria rejeitada** e **dados insuficientes** são
  classificações hipotéticas dos candidatos chop, spike e combinação. Não são
  decisões aplicadas às entradas reais.
- `flips_last_50 >= 3` caracteriza chop; `atr_ratio > 1.5` caracteriza spike;
  a combinação rejeitaria se qualquer um dos dois critérios rejeitasse.
  Distância à DEMA é apenas diagnóstico.
- Os totais são de observações capturadas, não da amostra elegível do holdout.
  O painel não apresenta P/L, resultados em R, intervalos de confiança,
  recomendação, reconciliação ou replay.

O aviso do painel é deliberado: o Shadow **não bloqueia nem altera sinais,
trades, alertas ou o gate Drex**. Não há controles para ativar a coleta ou
promover filtros no dashboard. A coleta continua opt-in e é configurada fora
dele, conforme o procedimento operacional em
[`dst-shadow-v1.md`](dst-shadow-v1.md).

## Relatório oficial

Para análise descritiva do holdout após o encerramento da janela e as 48 horas
de tolerância, use o relatório CLI documentado no procedimento operacional:

```powershell
python scripts/evaluate_dst_shadow.py report --ops-db data/ops.sqlite --experiment-db data/dst-shadow-v1.sqlite --manifest docs/experiments/dst-shadow-v1.manifest.json --as-of 2026-12-23T00:00:00 --output-dir data/dst-shadow-v1/holdout
```

O relatório CLI, e não o dashboard, é a fonte de análise de desempenho e
reconciliação do experimento.
