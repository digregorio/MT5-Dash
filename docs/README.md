# Documentação do MT5 Dash

Este diretório separa **estado vigente**, **decisões**, **runbooks**, **evidências** e **histórico**. Para operar ou implementar uma feature, comece pelos pontos de verdade abaixo — não por um plano datado.

## Pontos de verdade

- [`STATUS.md`](STATUS.md) — o que está vigente no HEAD da integração, implementado sem aceite, pendente ou rejeitado. Informa branch, commit, evidência e data de verificação.
- [`DECISIONS.md`](DECISIONS.md) — índice curto de decisões arquiteturais e operacionais (`accepted`, `rejected`, `pending`, `superseded`).
- [`OFFICIAL_SOURCE_OF_TRUTH.md`](OFFICIAL_SOURCE_OF_TRUTH.md) — fronteiras arquiteturais e regras fail-closed que continuam normativas.

## Guias e runbooks atuais

| Documento | Uso |
|---|---|
| [`../README.md`](../README.md) | Visão geral, inicialização, configuração e validação do projeto. |
| [`../QUICK_START.md`](../QUICK_START.md) | Primeira execução no Windows. |
| [`AUTOMATION_STATES.md`](AUTOMATION_STATES.md) | Estados e transições das automações vigentes. |
| [`IA.md`](IA.md) | Camada de IA, revisão sombra, prompts v2/v3 e Drex. |
| [`ICT_VALUE_PROFILE_DIAGNOSTIC.md`](ICT_VALUE_PROFILE_DIAGNOSTIC.md) | Runbook normativo do diagnóstico Value Profile. |
| [`TIMEZONE_STANDARDS.md`](TIMEZONE_STANDARDS.md) | Timezone, DST e timestamps. |
| [`ict-market-sessions.md`](ict-market-sessions.md) | Sessões de mercado e killzones. |
| [`ANALISES_ESTRATEGIAS_INDICADORES.md`](ANALISES_ESTRATEGIAS_INDICADORES.md) | Registro obrigatório de avaliações de estratégias/indicadores, hipóteses, evidências, decisões e critérios de reabertura. |

## Inventários históricos preservados na raiz

| Documento | Classificação e uso |
|---|---|
| [`AUTOMATIONS_CURRENT_STRUCTURE.md`](AUTOMATIONS_CURRENT_STRUCTURE.md) | **Histórico**: inventário da estrutura anterior à substituição; não é guia atual de operação, diagnóstico ou validação. Use `AUTOMATION_STATES.md`. |

## Taxonomia

| Local | Significado | Pode orientar trabalho atual? |
|---|---|---|
| `STATUS.md` / `DECISIONS.md` | Estado e decisões reconciliados | **Sim, começar aqui.** |
| Runbooks atuais | Como operar/validar o comportamento vigente | Sim, junto com o status. |
| `forensics/` | Evidência datada de incidente, auditoria ou verificação | Como evidência; não como backlog automático. |
| `superpowers/specs/` | Desenho de uma iniciativa | Somente junto com seu estado no plano/status. |
| `superpowers/plans/` | Passos de execução de uma iniciativa | Somente se estiver vigente; checkbox não prova conclusão. |
| `history/` | Planos, análises e snapshots superados ou parcialmente integrados | **Não executar.** Consultar contexto e links atuais. |

## Regra de encerramento de uma iniciativa

O ciclo documental é:

`spec → plan → ledger/evidence → verification → STATUS/runbook → commit de integração`

No encerramento:

1. registre o commit de integração e a evidência essencial em arquivo versionado;
2. atualize `STATUS.md`, distinguindo teste offline de aceite operacional;
3. crie/atualize um ADR se houve decisão, rejeição ou substituição;
4. marque o plano como `planned`, `in_progress`, `implemented_offline`, `integrated`, `accepted_operationally`, `rejected` ou `superseded`;
5. preserve checkboxes como transcrição histórica — **não os use como fonte de verdade**;
6. acrescente addendums a relatórios antigos em vez de reescrever sua narrativa.

Logs brutos podem permanecer locais, mas comando, commit, data, contagem, falhas/skips, reviewer e limites devem ficar no relatório final versionado.

## Navegação histórica e forense

- [`history/README.md`](history/README.md) — índice dos documentos arquivados e seu estado atual.
- [`forensics/`](forensics/) — incidentes, auditorias e verificações datadas.
- [`superpowers/specs/`](superpowers/specs/) — especificações.
- [`superpowers/plans/`](superpowers/plans/) — planos de implementação.

## Reorganização documental

A limpeza não destrutiva classificada em 2026-12-10 e portada para esta integração moveu 11 documentos para `history/` e 2 relatórios para `forensics/`. Os corpos foram preservados; banners e addendums fazem a reconciliação com os pontos de verdade atuais. O inventário completo está em [`history/README.md`](history/README.md).
