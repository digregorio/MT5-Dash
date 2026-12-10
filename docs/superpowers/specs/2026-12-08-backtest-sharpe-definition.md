# Definição de Sharpe — decisão para destravar implementação

**Data:** 2026-12-08 · **Status:** Decidido (destrava F0′/B5) · **Escopo:** `services/backtest/` (motor clássico/MT5) + contrato canônico
**Contexto:** Plano v2 §5.5 mantém Sharpe fora do envelope v1 por falta de definição escrita. Laudo BT-06 confirma o defeito atual: `sqrt(252)` sobre retornos por trade/amostra de fechamento não é Sharpe diário. Esta nota fecha os 6 pontos pendentes. Nada aqui muda o motor; implementação estimada em ~1 dia após esta decisão.

## Decisão (6 pontos)

1. **Série de retornos — retornos simples diários sobre equity de fechamento observada.**
   - Entrada: `equity_curve: List[Tuple[datetime, float]]` (pós-B4b: um ponto por barra processada no fechamento, posição aberta marcada a mercado no close; END reconciliado no ponto final).
   - Colapso diário: agrupar por data de calendário (naive, convenção já existente — sem resolver timezone global aqui) e **manter só o último ponto de cada dia**.
   - Retorno diário: `r_t = E_t / E_{t-1} - 1`, exigindo `E_{t-1} > 0` e `E_t` finito. Se qualquer base do par for não-positiva/não-finita → Sharpe indisponível (ver §5).
   - **Não preencher dias ausentes** (fim de semana/feriado/gap de dados). Dias sem amostra simplesmente não geram retorno. Sem interpolação, sem forward-fill, sem retorno zero inventado.
   - Densidade intradiária não pode alterar o resultado (amostras extras no mesmo dia colapsam para o mesmo último ponto).
2. **Frequência — diária observada.** Cada `r_t` é um retorno diário. Frequência efetiva = número de retornos diários observados, não número de trades nem número de barras.
3. **Anualização — `sqrt(252)`.** `sharpe = mean(r) / std(r, ddof=1) * sqrt(252)`. O fator 252 é declarado no campo `sharpe_basis`, não embutido silenciosamente. Sem anualização alternativa (semanal/mensal) nesta decisão.
4. **Taxa livre de risco — `rf = 0`.** Excesso = retorno bruto. Justificativa: backtest compara estratégias entre si na mesma janela, sem benchmark de caixa; rf ≠ 0 exigiria série temporal de rf por moeda/data, fora do escopo. Registrar `rf=0` em `sharpe_basis` para auditoria futura.
5. **Amostra mínima — 2 retornos diários.** `sharpe_ratio: Optional[float]`; `None` (indisponível) quando `len(daily_returns) < 2`. Consequência: são necessários ≥ 3 dias distintos com equity positiva para publicar um número. Amostra curta, curva constante de 1 dia, ou base zero → `None`, nunca `0.0` como placeholder.
6. **Desvio zero → nulo.** Se `std(r, ddof=1) == 0` (curva diária flat em termos relativos, ex. equity constante ou crescimento perfeitamente linear em % idêntico) → `None`. Racional: Sharpe é indefinido (divisão por zero); `0.0` seria confundido com "retorno médio zero com risco" que é um zero legítimo e distinto. `mean == 0` com `std > 0` continua `0.0` válido.

## Interface (para o implementador)

```python
def daily_sharpe(equity_curve: list[tuple[datetime, float]]) -> float | None:
    """Último ponto por dia → retornos simples → mean/std(ddof=1)*sqrt(252), rf=0.
    Retorna None quando <2 retornos, base não-positiva/não-finita, ou std==0."""
```

- `BacktestResult.sharpe_ratio: Optional[float]` (hoje `float`; mudar para `Optional`).
- Campos aditivos: `metrics_version: str = '2'`, `sharpe_basis: str = 'observed_daily_close_252_rf0'` (valor exato desta decisão).
- `create_empty_result` usa os mesmos defaults (`None`, basis acima).
- `reporting.generate_report`: Sharpe `None` → `"N/D"`, nunca `f"{None:.2f}"`. Mesmo tratamento já exigido para PF `None`.
- Pré-condição B4b: sem curva mark-to-market por close (B4a+B4b), o Sharpe diário **não pode ser alegado** — manter `None` com `sharpe_basis` inalterado e registrar a limitação. Implementar B4b primeiro ou em conjunto.

## Exemplos de aceitação (contrato de teste)

- closes `100 / 110 / 99 / 108.9` → retornos `[+0.10, -0.10, +0.10]`; esperado `mean/std(ddof=1)*sqrt(252)` exato; inserir 5 amostras intradiárias extras por dia **não muda** o valor.
- 1 retorno diário → `None`. Curva constante `100/100/100` → `None` (std zero). Base `0` em qualquer `E_{t-1}` do par → `None`.
- `mean == 0, std > 0` (ex. `[+0.10, -0.10]`) → `0.0`, não `None`.

## O que fica explicitamente fora

- Sharpe por trade, por barra intradiária, ou com `std` populacional (`ddof=0`) — proibidos (eram o defeito BT-06).
- Sortino, Calmar, Sharpe com `rf > 0` ou anualização distinta — fora do envelope v1, reavaliar só com nova decisão escrita.
- Timezone global e calendário por classe de ativo (forex 5/7 vs cripto 24/7) — ficam no `data_quality`/B6, não nesta definição; dias ausentes apenas não geram retorno.
