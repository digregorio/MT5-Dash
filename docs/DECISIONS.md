# Decisões do Projeto

> Registro das decisões arquiteturais e operacionais do MetaTrader Dash + ICT/SMC.

## IA — Credencial Única (24/10/2026)

**Decisão:** Usar uma única credencial de IA para todo o projeto (root + Edgefinder), armazenada em `.env.ai` na raiz, com nomes de projeto.

**Contexto:** O projeto tem múltiplas features de IA (revisão de setups, geração de comentários, etc.) e um clone do Edgefinder que também usa IA. Cada feature não deve ter sua própria variável de ambiente — isso dificulta o controle de custos e cria confusão sobre qual chave está em uso.

**Decisão:**
- Arquivo `.env.ai` na raiz, gitignored, com:
  - `METATRADER_DASH_AI_API_KEY`
  - `METATRADER_DASH_AI_BASE_URL` (default: `https://vyceai.com/v1`)
  - `METATRADER_DASH_AI_MODEL` (default: `deepseek-v4.1`)
- NÃO usar `VYCEAI_API_KEY` — esse nome pertence a outras contas/serviços fora deste projeto.
- `config.py` (root) expõe aliases `AI_API_KEY` / `AI_BASE_URL` / `AI_MODEL` que leem do `.env.ai`.
- Edgefinder (`edgefinder-clone/config.py`) foi unificado para ler os mesmos nomes (`METATRADER_DASH_AI_*`).

**Consequências:**
- Controle de custo simplificado: uma chave, um orçamento, um lugar para rotacionar.
- Todas as features de IA compartilham o limite diário de 300 chamadas.
- O worker ICT continua read-only — a IA só lê e revisa, nunca executa.
- `.env.example` no Edgefinder foi atualizado com os nomes do projeto.

## ICT — Ntfy Global (pendente)

**Decisão:** Pendente.

**Contexto:** O ICT alert worker está em modo desktop-only (toast + sound), com `ICT_NOTIFY_NTFY=false`. Outras features do dashboard ainda usam ntfy para notificações.

**Pergunta:** Devemos desligar o ntfy globalmente, ou mantê-lo apenas para as notificações do dashboard (não ICT)?

**Status:** ❓ Pendente decisão do usuário.
- ICT continua desktop-only independentemente.
- Commit da Fase 3 (14+ arquivos ICT + novos arquivos de IA) está pendente — nada foi commitado desde `8e1bd83`.