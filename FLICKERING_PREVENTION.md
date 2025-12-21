# Prevenção de Flickering - Guia de Referência Rápida

## 🚨🚨🚨 PROBLEMA RECORRENTE - ATENÇÃO CRÍTICA 🚨🚨🚨

O flickering (piscamento) nas tabs é um problema que **JÁ OCORREU MÚLTIPLAS VEZES** e continua ocorrendo. Este documento serve como referência rápida para prevenir esse problema.

**⚠️ SE VOCÊ ESTÁ FAZENDO MUDANÇAS NO CÓDIGO: LEIA ESTE DOCUMENTO PRIMEIRO!**

---

## O Que é Flickering?

Flickering é quando as tabs do dashboard "piscam" ou "tremem" constantemente, causando má experiência do usuário. Isso acontece quando há reruns desnecessários do Streamlit.

---

## Causa Raiz

**`st.rerun()` causa rerun COMPLETO da aplicação Streamlit**, fazendo TODAS as tabs renderizarem novamente, mesmo quando não estão visíveis.

---

## Regra de Ouro

### ❌ NUNCA FAÇA:

```python
# ❌ Em qualquer tab que não seja Overview
def render_positions_tab():
    # algum código
    st.rerun()  # ❌ ERRADO! Causa flickering!

# ❌ Sem verificar tab marker
if auto_refresh:
    st.rerun()  # ❌ ERRADO! Verifique marker primeiro!

# ❌ Em loops
for item in items:
    process(item)
    st.rerun()  # ❌ ERRADO! Isso vai flicker tudo!
```

### ✅ SEMPRE FAÇA:

```python
# ✅ Use ProfitUpdater para atualizações de background
profit_data = st.session_state.profit_updater.update_profit_data(
    refresh_interval=1.0
)
# Dados atualizados SEM rerun!

# ✅ Rerun APENAS na Overview tab com verificação dupla
if ('_overview_tab_marker' in st.session_state and 
    st.session_state.get('auto_refresh_enabled', True)):
    time.sleep(refresh_interval)
    if '_overview_tab_marker' in st.session_state:  # Double-check!
        st.rerun()

# ✅ Rerun APENAS para ações explícitas do usuário
if st.button("Save"):
    save_data()
    st.rerun()  # OK - usuário clicou no botão
```

---

## Checklist Rápido

Antes de adicionar `st.rerun()`:

- [ ] Estou na tab Overview?
- [ ] É ação explícita do usuário?
- [ ] Verifiquei o `_overview_tab_marker`?
- [ ] Testei se causa flickering em outras tabs?

Se qualquer resposta for "Não": **NÃO use `st.rerun()`**

---

## Como Testar

1. Abra o dashboard
2. Vá para uma tab diferente de Overview (ex: Positions)
3. Observe se a tab "pisca" ou "treme"
4. Se sim: **TEM FLICKERING - CORRIJA IMEDIATAMENTE**

---

## Arquivos Críticos

- `app.py` (linhas ~347-361) - Lógica de auto-refresh
- `tabs/overview.py` - Define `_overview_tab_marker`
- `services/profit_updater.py` - Atualiza dados SEM rerun

---

## Solução Atual

A solução implementada usa:
1. **ProfitUpdater** - Atualiza dados em background sem rerun
2. **Marcador de tab** (`_overview_tab_marker`) - Só rerun quando Overview está ativa
3. **Double-check** - Verifica marcador duas vezes antes de rerun

**NÃO QUEBRE ESSA LÓGICA!**

---

## Se Encontrar Flickering

1. **Pare imediatamente** de adicionar features
2. **Identifique** onde está o `st.rerun()` problemático
3. **Remova** ou **corrija** para seguir as regras acima
4. **Teste** que o flickering parou
5. **Documente** a correção

---

## Referências

- `.cursorrules` - Regras para o Cursor AI
- `docs/ARCHITECTURE_RULES.md` - Regras arquiteturais completas
- `IMPLEMENTATION_AUTO_REFRESH_FIX.md` - Detalhes da implementação

