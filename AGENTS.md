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
