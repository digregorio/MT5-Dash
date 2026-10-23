# Análise de Inversões Lógicas e Dados Faltando

**Data**: 2026-10-18  
**Contexto**: Análise do scorecard RUSSELL revelou múltiplas inversões de lógica e inconsistências analíticas que afetam todos os ativos.

## Problema Reportado

1. **Análises inversas**: o que deveria ser bullish é bearish
2. **Divergências em dados**: ex: 2yr yield
3. **Dados faltando**
4. **Leituras completamente erradas**

## Evidências no Russell (russell_scorecard_debug.json)

### 1. Unemployment Rate % - INVERSÃO CRÍTICA

```json
{
  "label": "Unemployment Rate %",
  "actual": 4.2,
  "forecast": 4.1,
  "previous": 4.1,
  "surprise": 0.1,
  "sentiment": "Bullish",  // ← INVERTIDO!
  "mark_direction": 1,
  "asset_macro_basis": "risk_asset"
}
```

**Problema**: Desemprego SUBIU (4.1% → 4.2%), surprise positivo (+0.1pp), mas está marcado como **Bullish**.

**Lógica correta**: 
- Desemprego subindo = **Bearish** para risk assets
- mark_direction deveria ser **-1** (inverted row)

---

### 2. CPI YoY - Lógica Correta mas Confusa

```json
{
  "label": "CPI YoY",
  "actual": 3.2,
  "forecast": 4.1,
  "surprise": -0.9,
  "sentiment": "Bullish",
  "mark_direction": -1  // inverted row
}
```

**Status**: Correto, mas a inversão não é óbvia.
- CPI abaixo do forecast (-0.9) = inflação moderando = **Bullish** para risk assets
- `mark_direction: -1` significa que a row é invertida (surprise negativo vira bullish)

---

### 3. PPI YoY - Lógica Correta

```json
{
  "label": "PPI YoY",
  "actual": 6.3,
  "forecast": 5.3,
  "surprise": 1.0,
  "sentiment": "Bearish",
  "mark_direction": -1
}
```

**Status**: Correto.
- PPI acima do forecast (+1.0) = inflação subindo = **Bearish** para risk assets

---

### 4. 2yr Yield - Dados Inconsistentes

```json
{
  "label": "2 Yr Yield (21 day SMA)",
  "actual": 4.8,
  "previous": 4.8,
  "change_vs_previous": 0.0,
  "sentiment": "Neutral",
  "mark_direction": -1,
  "mark_basis_kind": "change_vs_previous"
}
```

**Problema**: 
- `mark_direction: -1` implica que yield SUBINDO = Bullish para risk assets
- Mas a lógica econômica real: yield subindo = risk-off = **Bearish** para risk assets
- Possível confusão entre "yield direction" e "bond price direction"

---

### 5. Non-Farm Payroll - Lógica Aparentemente Correta

```json
{
  "label": "Non-Farm Payroll",
  "actual": 29.0,
  "forecast": 89.0,
  "surprise": -60.0,
  "sentiment": "Bearish",
  "mark_direction": 1
}
```

**Status**: Correto.
- NFP muito abaixo do forecast (-60k) = economia fraca = **Bearish** para risk assets

---

## Root Cause: Sistema `mark_direction`

O código usa `mark_direction` para definir se uma row é "normal" ou "inverted":

- `mark_direction: 1` = surprise positivo → bullish
- `mark_direction: -1` = surprise positivo → bearish (inverted row)

### Rows que DEVEM ser invertidas (`mark_direction: -1`):
- **Inflação** (CPI, PPI, PCE): inflação alta = bad para risk assets
- **Yields**: yield subindo = risk-off
- **Desemprego**: desemprego subindo = bad para economia

### Rows normais (`mark_direction: 1`):
- **Crescimento** (GDP, Retail Sales, PMIs)
- **Emprego** (NFP, ADP, JOLTS)

---

## Problemas Identificados

### P1: Unemployment Rate está com `mark_direction: 1` (ERRADO)

**Localização**: `api/scorecard_service.py` ou configuração de rows

**Correção**: `Unemployment Rate` deve ter `mark_direction: -1`

---

### P2: 2yr Yield `mark_direction: -1` pode estar invertido

**Análise necessária**: 
- Yield subindo → bond price caindo → risk-off → **Bearish** para equities
- Logo, `mark_direction` deveria ser `1` (não `-1`)?
- OU a lógica está medindo "bond attractiveness" (yield alto = bom para bonds = bad para equities)?

**Ação**: Investigar a lógica do 2yr yield no código

---

### P3: Dados faltando (COT, Crowd)

```json
"cot": {
  "status": "fixture",
  "net_noncommercial": null
},
"crowd_sentiment": {
  "status": "missing"
}
```

**Status**: Esperado para Russell (não tem COT mapping nem crowd coverage).

---

## Plano de Investigação

### Fase 1: Mapear todas as rows e suas inversões
- [ ] Listar todas as macro rows do sistema
- [ ] Identificar `mark_direction` de cada uma
- [ ] Validar contra lógica econômica real

### Fase 2: Corrigir Unemployment Rate
- [ ] Localizar onde `mark_direction` é definido
- [ ] Trocar Unemployment de `1` para `-1`
- [ ] Validar em múltiplos ativos (US500, RUSSELL, XAUUSD)

### Fase 3: Auditar 2yr Yield
- [ ] Entender a lógica pretendida (bond vs equity perspective)
- [ ] Verificar se `mark_direction: -1` está correto
- [ ] Validar contra prints de referência

### Fase 4: Varredura completa
- [ ] Testar todos os 66 ativos
- [ ] Identificar outras inversões
- [ ] Documentar casos edge

---

## Arquivos a Investigar

1. `api/scorecard_service.py` - lógica de macro rows e mark_direction
2. `api/macro_service.py` - construção das rows macro
3. `providers/investing_calendar.py` - consensus e surprise
4. `api/catalog.py` - configuração de ativos

---

## Próximos Passos

1. Buscar a definição de `mark_direction` no código
2. Identificar onde Unemployment Rate está configurado com `mark_direction: 1`
3. Corrigir para `mark_direction: -1`
4. Validar a correção em scorecard pack do Russell
5. Expandir para outros ativos e verificar consistência
