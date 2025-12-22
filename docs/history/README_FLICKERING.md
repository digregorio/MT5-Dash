# 🚨 AVISO CRÍTICO: Problema de Flickering

## Status: PROBLEMA RECORRENTE

O flickering (piscamento das tabs) é um problema que **JÁ OCORREU MÚLTIPLAS VEZES** neste projeto. Este README serve como alerta imediato para desenvolvedores e Cursor AI.

---

## O Que é Flickering?

Flickering é quando as tabs do dashboard "piscam", "tremem" ou "flasheiam" constantemente, tornando o dashboard inutilizável. Isso acontece quando há reruns desnecessários do Streamlit.

---

## Regra Mais Importante

### ❌ **NUNCA** use `st.rerun()` fora da tab Overview

**EXCEÇÃO:** Apenas para ações explícitas do usuário (botões, forms).

---

## Checklist Obrigatório

Antes de **QUALQUER** mudança no código:

- [ ] Li o arquivo `.cursorrules`
- [ ] Li o arquivo `FLICKERING_PREVENTION.md`
- [ ] Verifiquei se minha mudança usa `st.rerun()`
- [ ] Se usar `st.rerun()`, verifiquei se está na tab Overview
- [ ] Testei se causa flickering em outras tabs

---

## Arquivos de Referência

1. **`.cursorrules`** - Regras para Cursor AI (LEIA PRIMEIRO!)
2. **`FLICKERING_PREVENTION.md`** - Guia rápido de prevenção
3. **`docs/ARCHITECTURE_RULES.md`** - Regras arquiteturais completas
4. **`IMPLEMENTATION_AUTO_REFRESH_FIX.md`** - Detalhes da implementação

---

## Como Identificar Flickering

1. Abra o dashboard
2. Vá para uma tab diferente de Overview (ex: Positions, Assets, etc.)
3. Observe se a tab está "piscando" ou "tremendo"
4. Se sim: **TEM FLICKERING - CORRIJA IMEDIATAMENTE**

---

## Se Você Encontrar Flickering

1. **PARE** todas as mudanças
2. **IDENTIFIQUE** onde está o `st.rerun()` problemático
3. **REMOVA** ou **CORRIJA** seguindo as regras
4. **TESTE** que o flickering parou
5. **DOCUMENTE** a correção

---

## Código Crítico

O código de auto-refresh está em `app.py` (linhas ~347-366). **NÃO QUEBRE ESSA LÓGICA!**

A solução usa:
- `ProfitUpdater` - Atualiza dados SEM rerun
- `_overview_tab_marker` - Só rerun quando Overview está ativa
- Double-check do marcador antes de rerun

**MANTENHA ESSA LÓGICA INTACTA!**

