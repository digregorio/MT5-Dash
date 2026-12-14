# Instruções do projeto MT5 Dash

## Referências vigentes

- Comece por `docs/README.md`, `docs/STATUS.md`, `docs/DECISIONS.md` e `docs/OFFICIAL_SOURCE_OF_TRUTH.md` para conhecer estado e fronteiras atuais. Planos datados e arquivos em `docs/history/` não autorizam implementação automaticamente.
- Preserve alterações locais preexistentes. Não iniciar MT5, providers, automações ou ordens apenas para produzir uma análise documental.

## Registro obrigatório de análises de estratégias e indicadores

**Toda análise de estratégia ou indicador deve ser registrada em `docs/ANALISES_ESTRATEGIAS_INDICADORES.md` antes de a tarefa ser declarada concluída**, mesmo sem alteração de código e mesmo quando a conclusão for rejeitar, adiar, usar somente visualmente ou não haver evidência suficiente.

1. Antes de analisar, consulte o índice do registro, as entradas relacionadas e as ADRs para não repetir abordagens já rejeitadas sem evidência nova.
2. Abra uma entrada com ID estável `AEI-NNN`, data, objeto/versão, fontes e estado `em_analise`; ao concluir, preencha todos os campos do modelo do documento. Uma análise curta pode ter uma entrada curta, mas não omitir os motivos.
3. Registre hipótese de valor incremental, comparação com o que já existe, alternativas mais simples, evidências e limitações, custos/riscos de complexidade, decisão fundamentada e critério para reabrir. Afirmações como “melhor”, “redundante” ou “não vale a pena” exigem justificativa e referências.
4. Para medições, informe universo, período/cutoff e relógio, fonte dos dados, critérios de inclusão/exclusão, disponibilidade temporal do sinal, controles, custos e métricas. Preserve comando e consulta/script ou artefato reproduzível em caminho rastreável pelo Git. Se não houver teste, declare `não testado` e não invente resultado; se os dados forem locais/ignorados, declare essa limitação.
5. Não trate backtest, origem `live`, revisão sombra ou recomendação como execução real, ganho comprovado, autorização de integração ou aceite operacional. Evidência insuficiente não prova prejuízo.
6. Atualize o índice na mesma alteração. Se houver decisão arquitetural/operacional, registre ou relacione a ADR em `docs/DECISIONS.md`; se alterar comportamento vigente, atualize também `docs/STATUS.md` e o runbook pertinente.
7. Preserve conclusões anteriores: uma revisão deve ser um adendo datado com evidência nova ou uma nova entrada que indique qual substitui. Não apague razões de rejeição.
8. Na entrega, informe o ID e o caminho da entrada, a decisão e os limites da validação. Se o registro estiver incompleto, declare a análise pendente em vez de concluída.

Esta é uma regra obrigatória de trabalho e revisão para agentes. Não existe, por esta alteração, bloqueio automático de CI, hook Git ou execução de análise no runtime.

## Estrutura de branches e definição de concluído (regra permanente)

Decisão do operador de 2026-12-12 (ADR-019 em `docs/DECISIONS.md`). Vale para todo trabalho futuro, incluindo o de agentes.

1. **A pasta oficial é o código atualizado.** `C:\Users\aland\Metatrader Dash\MT5-Dash` (ADR-001) deve estar sempre com a **branch de integração** em checkout. Nunca deixar branch de feature, `fix/*`, `rescue/*` ou worktree órfão como checkout dessa pasta.
2. **`main` é preservada.** Sem commits diretos, sem features e sem correções nela. É referência estável; promovê-la a partir da integração só com registro explícito em `docs/STATUS.md`.
3. **Existe uma única branch de integração de longa duração:** `integration/consolidate-features`. Todas as alterações e features são mergeadas nela. Renomear ou substituir essa branch exige nova ADR.
4. **Toda modificação futura é uma feature.** Cria-se branch própria derivada da integração (`feat/<slug>`, `fix/<slug>`, `docs/<slug>`), preferencialmente em worktree fora da pasta oficial. Nada é desenvolvido direto na integração (exceto merge) nem em `main`.
5. **Só está concluído o que foi mergeado na integração**, com testes/build verdes, `docs/STATUS.md` atualizado e — quando houver análise de estratégia/indicador — a entrada AEI registrada. Branch de feature, snapshot `rescue/*` ou worktree não mergeado é **trabalho em andamento**: nunca citar como implementado ou vigente no HEAD.
6. **Antes do merge:** reconciliar com as ADRs vigentes (conflito de decisão = parar e registrar, não sobrescrever — ex.: ADR-012), sem colisão de migrations, sem `git add -A`, preservando alterações locais de terceiros. Conflito não resolvido por evidência volta ao operador.
7. **Depois do merge confirmado**, a branch de feature pode ser apagada. `rescue/*` é snapshot de preservação, não branch de trabalho. Código sem uso real não fica "fincado" sem destino: cada item recebe dono, motivo e destino registrados (manter justificado, arquivar ou remover).
8. **Transição:** o estado encontrado em 2026-12-12 (múltiplas branches não mergeadas, checkout da pasta fora da integração) está fora desta regra e será resolvido pelo plano `docs/superpowers/plans/2026-12-12-consolidation-cleanup.md`. Até a limpeza terminar, todo relatório deve declarar em qual branch a pasta está e qual é a branch de integração.
