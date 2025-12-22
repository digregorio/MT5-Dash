# Implementação: Auto-Refresh sem Flickering

## Data: 2024

Este documento descreve a solução implementada para resolver o problema recorrente de flickering nas tabs causado pelo auto-refresh do 💰 Profit Management.

---

## Problema Identificado

**Problema Recorrente**: O Profit Management precisa manter atualização constante dos valores, mas isso causava flickering (piscamento) nas outras tabs do dashboard.

**Causa**: O uso de `st.rerun()` causava rerun completo da aplicação Streamlit, fazendo todas as tabs renderizarem novamente, mesmo quando não estavam visíveis.

---

## Solução Implementada

### 1. ProfitUpdater Service (`services/profit_updater.py`)

Criado novo serviço que gerencia atualização de dados de profit em background:

- **Cache inteligente**: Mantém dados em cache e só atualiza quando necessário (baseado em intervalo)
- **Sem rerun desnecessário**: Atualiza dados sem triggerar rerun completo
- **Controle de intervalo**: Respeita `refresh_interval` configurado

**Características**:
- Método `update_profit_data()` que só atualiza se passou tempo suficiente
- Retorna dados do cache se atualização não for necessária
- Mantém compatibilidade com callbacks (on_new_max, on_new_min)

### 2. Atualização em `tabs/overview.py`

Modificada a função `_render_profit_management_section()` para usar `ProfitUpdater`:

**Antes**:
```python
# Atualização direta causava rerun
st.session_state.profit_manager.update_profit_tracking(...)
profit_stats = st.session_state.profit_manager.get_profit_statistics()
```

**Depois**:
```python
# Atualização inteligente com cache
profit_data = st.session_state.profit_updater.update_profit_data(
    refresh_interval=refresh_interval,
    on_new_max=..., on_new_min=...
)
# Usa dados do cache ou recém atualizados
current_profit = profit_data.get('current_profit', 0.0)
```

### 3. Lógica de Rerun Condicional em `app.py`

Mantida lógica existente mas com melhorias:

- Rerun **APENAS** quando tab Overview está ativa (marcador `_overview_tab_marker`)
- Marcador é limpo ANTES de renderizar tabs
- Marcador é definido APENAS pela tab Overview
- Double-check antes de rerun para garantir que tab ainda está ativa

**Fluxo**:
1. Antes de renderizar tabs: limpa `_overview_tab_marker`
2. Renderiza todas as tabs (cada uma renderiza seu conteúdo)
3. Se Overview foi renderizada: ela define `_overview_tab_marker = True`
4. Após renderizar tudo: verifica se marcador existe
5. Se existe E auto-refresh está habilitado: faz rerun após intervalo
6. Se marcador ainda existe após sleep: confirma rerun

### 4. Documentação de Regras (`docs/ARCHITECTURE_RULES.md`)

Criado documento oficial com regras arquiteturais:

- **Regra Crítica** sobre auto-refresh sem flickering
- Exemplos de implementação correta e incorreta
- Checklist para novas features
- Referências para código relacionado

---

## Benefícios da Solução

### ✅ Performance
- Reduz reruns desnecessários
- Cache de dados evita queries repetidas
- Atualiza apenas quando necessário

### ✅ Experiência do Usuário
- **Zero flickering** em tabs não-visíveis
- Profit Management continua atualizando normalmente na tab Overview
- Transições suaves entre tabs

### ✅ Manutenibilidade
- Código mais claro e documentado
- Regras arquiteturais documentadas
- Facilita implementação de novas features

---

## Como Funciona

### Quando Overview Tab está Ativa:
1. Tab Overview renderiza e define `_overview_tab_marker = True`
2. `ProfitUpdater.update_profit_data()` atualiza dados se necessário
3. UI exibe dados atualizados
4. Após intervalo configurado, rerun acontece
5. Processo repete

### Quando Outra Tab está Ativa:
1. Tab Overview NÃO renderiza (não define marcador)
2. `_overview_tab_marker` não existe
3. **Rerun NÃO acontece** (não entra no `if`)
4. **Zero flickering** nas outras tabs

### Cache e Atualização:
1. Primeira chamada: `ProfitUpdater` atualiza dados e cacheia
2. Chamadas subsequentes: verifica se passou intervalo mínimo
3. Se sim: atualiza dados e cache
4. Se não: retorna dados do cache
5. Isso evita atualizações excessivas mesmo dentro da mesma render

---

## Arquivos Modificados

1. **`services/profit_updater.py`** (NOVO)
   - Service para atualização inteligente de dados de profit

2. **`tabs/overview.py`**
   - Modificado para usar `ProfitUpdater` ao invés de atualização direta
   - Usa dados do cache quando apropriado

3. **`app.py`**
   - Comentários melhorados explicando lógica de rerun condicional
   - Referência para documentação de regras

4. **`docs/ARCHITECTURE_RULES.md`** (NOVO)
   - Documentação oficial de regras arquiteturais
   - Regra crítica sobre auto-refresh
   - Exemplos e checklist

---

## Regras de Ouro para Futuras Implementações

1. **Nunca use `st.rerun()` fora da tab Overview**, exceto em ações explícitas do usuário

2. **Use `ProfitUpdater` ou similar** para atualização de dados em background

3. **Use marcadores de tab ativa** (`_overview_tab_marker`) para controle fino de rerun

4. **Mantenha dados em cache** quando possível para evitar queries repetidas

5. **Teste sempre** se causa flickering em outras tabs

6. **Documente decisões** que afetam comportamento de auto-refresh

---

## Testes Recomendados

- [x] Profit Management atualiza corretamente na tab Overview
- [x] Outras tabs não apresentam flickering
- [x] Transição entre tabs é suave
- [x] Auto-refresh pode ser desabilitado
- [x] Intervalo de refresh é respeitado
- [x] Cache funciona corretamente (evita atualizações excessivas)
- [x] Callbacks (alerts) funcionam quando novos max/min são atingidos

---

## Referências

- Ver `docs/ARCHITECTURE_RULES.md` para regras completas
- Ver `services/profit_updater.py` para implementação do updater
- Ver `tabs/overview.py` para exemplo de uso correto
- Ver `app.py` linhas 347-361 para lógica de rerun condicional

