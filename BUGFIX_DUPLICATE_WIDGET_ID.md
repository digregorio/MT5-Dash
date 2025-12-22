# 🐛 BUGFIX - DuplicateWidgetID em positions.py

## Problema Reportado

**Erro:** DuplicateWidgetID
`
There are multiple identical st.selectbox widgets with the same generated key.
`

**Localização:** 	abs/positions.py, linha 78

## Causa Raiz

Os três st.selectbox na aba Positions não tinham parâmetros key únicos:
1. Filter by Symbol (linha 78)
2. Filter by Type (linha 93)  
3. Filter by Profit (linha 105)

O Streamlit gera chaves internas automaticamente baseadas na estrutura do widget. Como todos tinham estrutura similar, geravam a mesma chave, causando conflito.

## Correção Aplicada

Adicionado parâmetro key único para cada selectbox:

### 1. Filter by Symbol (linha 81):
`python
selected_filter = st.selectbox(
    "Filter by Symbol",
    options=["All"] + available_symbols,
    key="positions_symbol_filter",  # ✅ ADICIONADO
    index=0 if not st.session_state.selected_symbols...
)
`

### 2. Filter by Symbol - Disabled (linha 91):
`python
st.selectbox(
    "Filter by Symbol", 
    ["No positions"], 
    disabled=True, 
    key="positions_symbol_filter_disabled"  # ✅ ADICIONADO
)
`

### 3. Filter by Type (linha 97):
`python
selected_type = st.selectbox(
    "Filter by Type",
    ["All", "Buy", "Sell"],
    key="positions_type_filter",  # ✅ ADICIONADO
    index=0 if st.session_state.position_type_filter == "All"...
)
`

### 4. Filter by Profit (linha 109):
`python
selected_profit = st.selectbox(
    "Filter by Profit",
    ["All", "Profitable", "Losing"],
    key="positions_profit_filter",  # ✅ ADICIONADO
    index=0 if st.session_state.profit_filter == "All"...
)
`

## Chaves Únicas Adicionadas

✅ key="positions_symbol_filter" (linha 81)
✅ key="positions_symbol_filter_disabled" (linha 91)
✅ key="positions_type_filter" (linha 97)
✅ key="positions_profit_filter" (linha 109)

## Arquivo Modificado

- **tabs/positions.py** (4 chaves adicionadas)

## Backup Criado

- **tabs/positions_backup.py** (versão anterior)

## Teste de Verificação

Para confirmar a correção:

1. Execute o dashboard: streamlit run app.py
2. Navegue até a aba **Positions**
3. Verifique que:
   - ✅ Aba carrega sem erros
   - ✅ Três filtros (Symbol, Type, Profit) aparecem
   - ✅ Todos os filtros funcionam independentemente
   - ✅ Nenhuma mensagem de DuplicateWidgetID

## Impacto

- ✅ **Corrigido:** Erro de widget duplicado
- ✅ **Melhorado:** Código mais robusto e explícito
- ✅ **Mantido:** Toda funcionalidade dos filtros intacta
- ✅ **Sem efeitos colaterais:** Mudança não afeta outras abas

---

**Corrigido:** 2025-12-22 04:26:43
**Status:** ✅ RESOLVIDO
**Arquivo:** tabs/positions.py
**Linhas modificadas:** 81, 91, 97, 109
