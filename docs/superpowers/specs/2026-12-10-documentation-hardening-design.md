# Documentação e higiene da consolidação

**Data:** 2026-12-10  
**Estado:** aprovado em 2026-12-10

## 1. Objetivo

Levar à integração as correções documentais já revisadas no checkout principal, revalidando-as contra o código consolidado. Não haverá cópia cega de status, contagens, commits ou aceites.

## 2. Template e guias operacionais

- `.env.example`: `OPERATIONAL_ALLOW_COMMANDS=false`, `NTFY_ENABLED=false`, tópico vazio, sem opção deprecada, calendário 168 h e chaves documentadas/ausentes alinhadas ao código.
- README/quick start/fonte oficial: oito papéis, Python 3.14, alertas `IDEA_*`, catch-up com piso de dois TFs, contrato `trade_history.v1.json`, armazenamento JSON residual e limites reais.
- Automação: save tenta armar, watch pode rearmar após restart/reconnect, falha latched e flat por ciclo; aviso global de `stop_dashboard.bat`.
- IA: v2 default/v3 selecionável, candidatos `armada,na_zona`, limites diário/por braço no transporte e horário no reviewer, sem prometer enforcement Drex.
- Value Profile: runs locais não equivalem a aceite e Fases B/C continuam fora.

## 3. Taxonomia documental

Portar e revalidar `docs/README.md`, `STATUS.md`, `DECISIONS.md`, `history/` e índices. Históricos permanecem preservados com banners/addendums; nenhum plano antigo vira backlog por checkbox.

A revisão incluirá também os menores antes diferidos:

- cinco banners receberão links para STATUS e DECISIONS;
- `AUTOMATIONS_CURRENT_STRUCTURE.md` deixará de ser listado como guia atual.

`STATUS.md` será reescrito para o HEAD final da integração, não copiado de `7c518b8`.

## 4. Relatório de resíduos e PR body

O relatório `2026-12-10-consolidation-residuals-review.md` receberá addendum de hardening, preservando a investigação original e corrigindo por referência:

- HEAD/contagens atuais;
- 45F+3E como reconstrução histórica e baseline atual 46F+3E;
- deltas corretos 118+41/469/628;
- aceite shadow sem feed/toast;
- proposta Drex B refutada pelo adaptador real;
- resultados RED→GREEN e limites restantes.

`pr-body.md` será atualizado ao final com HEAD real, escopo pure-merge versus hardening posterior, descartes com zero adições, resíduos resolvidos, testes finais e limites de aprovação. Não será usado como está nem descreverá suite verde antes da prova.

## 5. Evidência e verificação

- Evidência aditiva `docs/forensics/2026-12-10-consolidation-hardening-verification.md` com baseline, testes por subprojeto, manifesto/aprovações e limites.
- Verificador stdlib de links locais e caminhos antigos.
- `git diff --check`, inventário de arquivos e revisão independente final.
- Nenhum aceite MT5/browser/providers/VP será inventado; aceites pendentes continuam explícitos.

## 6. Fora de escopo

Atualização global do graphify, novas features, reescrita de narrativas históricas, alteração de baselines antigos, merge/push/commit sem confirmação específica e qualquer aprovação operacional não registrada.
