# Regras Arquiteturais do Projeto

Este documento define regras arquiteturais críticas que devem ser seguidas em todas as alterações do projeto.

**⚠️ ATENÇÃO: Este é um problema RECORRENTE. Sempre verifique as regras abaixo antes de fazer qualquer mudança que possa afetar o auto-refresh.**

---

## ⚠️ REGRA CRÍTICA: Auto-Refresh sem Flickering

**STATUS: PROBLEMA RECORRENTE** - Este problema já ocorreu múltiplas vezes e deve ser prevenido com extremo cuidado.

### Problema
O **💰 Profit Management** precisa manter atualização constante dos valores de profit, mas isso NÃO pode causar flickering (piscamento) nas outras tabs do dashboard.

### Causa Raiz
O uso de `st.rerun()` causa rerun completo da aplicação Streamlit, fazendo todas as tabs renderizarem novamente, mesmo que não estejam visíveis, causando flickering e má experiência do usuário.

### Solução Implementada

#### 1. **Atualização Condicional com Containers**
- Usar `st.empty()` containers para elementos que precisam atualização constante
- Apenas atualizar containers específicos, não toda a página
- Usar `st.container()` com `key` para controle fino de atualização

#### 2. **Marcador de Tab Ativa**
- Usar marcadores de session state (`_overview_tab_marker`) para identificar qual tab está ativa
- Apenas executar auto-refresh quando a tab Overview estiver ativa
- Limpar marcador ao mudar de tab

#### 3. **Evitar st.rerun() Desnecessário**
- **NUNCA** usar `st.rerun()` em funções de tabs que não são Overview
- Se precisar atualizar dados, atualizar apenas os containers específicos
- Usar `st.rerun()` APENAS na tab Overview E apenas quando necessário

#### 4. **Atualização Assíncrona de Dados**
- Manter dados atualizados em session state
- Serviços devem atualizar dados em background sem triggerar rerun
- UI deve ler dados do session state, não fazer queries diretas a cada render

### Exemplo de Implementação Correta

```python
# ✅ CORRETO: Atualização condicional com containers
def render_profit_management():
    # Container que será atualizado sem rerun completo
    profit_container = st.container()
    
    with profit_container:
        # Atualizar dados em background (sem rerun)
        if '_profit_data' not in st.session_state:
            st.session_state._profit_data = {}
        
        # Atualizar dados apenas se necessário (comparar timestamps)
        last_update = st.session_state._profit_data.get('last_update', 0)
        now = time.time()
        if now - last_update > refresh_interval:
            # Atualizar dados em session state
            st.session_state._profit_data = {
                'current_profit': profit_manager.get_global_profit(),
                'max_profit': profit_manager.max_profit,
                'min_profit': profit_manager.min_profit,
                'last_update': now
            }
        
        # Renderizar usando dados do session state
        data = st.session_state._profit_data
        st.metric("Current Profit", format_profit(data['current_profit']))
        st.metric("Max Profit", format_profit(data['max_profit']))
```

### Exemplo de Implementação Incorreta

```python
# ❌ INCORRETO: Rerun completo causando flickering
def render_profit_management():
    # Isso causa rerun completo e flickering em todas as tabs!
    if time.time() - last_update > refresh_interval:
        st.rerun()  # ❌ NUNCA fazer isso em tabs que não são Overview
```

### Regras de Ouro (OBRIGATÓRIAS)

1. **🚫 NUNCA use `st.rerun()` fora da tab Overview**, exceto em casos específicos de ação explícita do usuário (botões, forms, etc.)

2. **🚫 NUNCA chame `st.rerun()` em funções de renderização de tabs** que não sejam Overview (`tabs/overview.py`)

3. **🚫 NUNCA dispare reruns em loops ou atualizações automáticas** que possam afetar outras tabs

4. **✅ SEMPRE use ProfitUpdater service** (`services/profit_updater.py`) para atualizações de dados de profit em background - ele atualiza dados SEM triggerar reruns

5. **✅ SEMPRE verifique o marcador de tab** (`_overview_tab_marker`) ANTES de fazer rerun - faça double-check

6. **✅ Use containers vazios (`st.empty()`) para atualização parcial** quando precisar atualizar apenas alguns elementos

7. **✅ Atualize dados em session state**, não faça queries diretas a cada render

8. **✅ Use timestamps para controle de atualização** - só atualize dados se passou tempo suficiente desde última atualização

9. **✅ Mantenha lógica de auto-refresh isolada** - só execute quando tab Overview estiver ativa

### Checklist OBRIGATÓRIO para Novas Features

Ao implementar novas features que precisam de atualização constante:

- [ ] **Verifique se realmente precisa de atualização constante** ou se pode usar eventos
- [ ] **Use `st.empty()` containers** para elementos que mudam frequentemente
- [ ] **Atualize dados em session state**, não em render direto
- [ ] **Use timestamps** para evitar atualizações excessivas
- [ ] **TESTE se causa flickering em outras tabs** - este é o teste mais importante
- [ ] **Se usar `st.rerun()`**, justifique por que é necessário e documente
- [ ] **Verifique se está na tab Overview** antes de usar `st.rerun()`
- [ ] **Verifique o marcador `_overview_tab_marker`** existe antes de rerun
- [ ] **Faça double-check do marcador** após sleep interval

### Checklist ANTES de Adicionar `st.rerun()`

**Antes de adicionar QUALQUER `st.rerun()` no código, pergunte:**

1. [ ] Estou na tab Overview (`tabs/overview.py`)?
2. [ ] Isso é acionado por ação explícita do usuário (botão, form)?
3. [ ] Isso fará outras tabs re-renderizarem desnecessariamente?
4. [ ] Posso fazer isso com ProfitUpdater ou atualização de session_state?
5. [ ] Verifiquei o marcador `_overview_tab_marker` antes do rerun?

**Se QUALQUER resposta for "Não" ou você tiver dúvidas: NÃO use `st.rerun()`**

### Referências

- Ver `tabs/overview.py` para exemplo de implementação correta
- Ver `app.py` para lógica de auto-refresh condicional
- Ver `services/profit_manager.py` para atualização de dados em background

---

## Outras Regras Arquiteturais

### Dependency Injection
- Sempre injetar dependências (especialmente `DataStorage`) ao invés de criar instâncias internas
- Ver `ARCHITECTURAL_IMPROVEMENTS.md` para detalhes

### Session State Management
- Usar helpers de `utils/session_state.py` para inicialização consistente
- Nunca acessar `st.session_state` diretamente sem verificar existência

### Configuração
- Usar `ConfigManager` para atualizar configurações aninhadas
- Evitar padrão load/update/save manual repetitivo

