# Centro de Controle IA — correção operacional

## Objetivo e autorização

Implementar as prioridades do diagnóstico operacional e remover StepFun e Kimi da operação, UI e registros operacionais. O usuário determinou: **sem backup** desses dados. Ideias de mercado, resultados, operações, decisões Drex e avaliações MiniMax devem ser preservados.

Este documento detalha o desenho para revisão junto com o plano; não afirma que houve implementação ou limpeza da base.

## 1. Remoção seletiva

- Modelos ativos padrão: `minimaxai/minimax-m3.1-flash` e `drex-max-finance`.
- Modelos a remover: `stepfun-ai/step-5-preview` e `moonshotai/kimi-k3.1-pro`. Identificar eventuais aliases efetivamente presentes antes da execução; nunca apagar modelos por um prefixo genérico como `minimax`.
- Remover defaults, roteamento dedicado, políticas de timeout, nomes e opções de UI dos dois modelos. Configuração antiga não pode reativá-los silenciosamente.
- A manutenção deve ter simulação, seleção explícita e contagens por tabela/arquivo. A aplicação é definitiva, sem exportação ou cópia de segurança.
- Limpar suas avaliações e referências em status/caches e seções IA de relatórios operacionais derivados. Preservar as seções de desempenho de mercado dos relatórios mistos.
- Remover apenas registros identificáveis desses modelos em logs dedicados ao revisor; não apagar logs inteiros ou outros registros para eliminar uma referência.
- Não reescrever histórico Git, documentos forenses ou relatórios autorais. Isso não é um apagamento forense de bytes de SQLite/WAL/disco.
- A instalação de código não exclui dados automaticamente. A limpeza ocorre explicitamente, após interromper os escritores antigos e validar o código novo.

## 2. Segurança e disponibilidade

- Manter `ICT_AI_GATE=false`; nenhuma promoção ou seleção de modelo pode ligá-lo.
- Exibir separadamente gate IA, permissão de comandos e estado do worker operacional. Não mudar permissões de trading nem parâmetros de proteção.
- Executar os dois braços independentemente, com no máximo duas requisições de revisão simultâneas e uma por braço no revisor. Um MiniMax lento não deve impedir novas revisões Drex em ciclos seguintes.
- Impedir duplicação da mesma revisão em voo no scheduler. Encerramento e `--once` devem ter comportamento definido, sem abandonar escrita de resultado.
- Isolar circuit breaker por `(base_url, modelo de transporte)`, compartilhando sua visão entre processos. Sucesso de outro modelo não encerra seu circuito.

## 3. Consumo persistente

- Registrar cada tentativa de transporte antes do envio: sucesso, timeout, resposta vazia, falha HTTP e retries contam. Retry de schema e fallback também contam.
- Não contar cache hit, falta de credencial, circuito aberto ou rejeição pelo orçamento como requisição enviada.
- Usar o mesmo armazenamento operacional para API, revisor e adaptador Drex; reservas de orçamento são atômicas entre threads/processos.
- Preservar os limites atuais: 15000/dia global, 1000/h e 2500/dia por braço, respeitando overrides válidos. Não aumentar limites nesta correção.
- Usar UTC para dia e janela móvel de uma hora do ledger; explicitar a convenção na API/UI. Preservar timestamps legados de exibição, sem reinterpretar hora de candle como hora UTC.
- Distinguir chamadas/tentativas, revisões válidas, inválidas e falhas. Totais anteriores à implantação do ledger são desconhecidos, não zero observado; não reconstruir retries antigos a partir de uma avaliação final.
- Falha do armazenamento de orçamento impede nova chamada paga, mas não derruba o worker de mercado.

## 4. Observabilidade e estatística

- Última revisão, último erro e último hash devem realmente corresponder aos registros mais recentes, com desempate determinístico.
- Separar saúde atual de 24h, histórico técnico de 7d e coorte financeira. Mostrar denominadores e cobertura das janelas, sem apresentar consultas truncadas como totais completos.
- Estatísticas de latência devem declarar sua população: respostas válidas e tentativas completas, incluindo falhas, são medidas distintas.
- Todos os cartões, progresso, ranking e promoção devem consumir a mesma projeção financeira: uma ideia por modelo, prompt, estágio e coorte. Metadados desconhecidos do histórico permanecem `legacy`, não são inventados.
- Uma nova coorte prospectiva registra o estágio da ideia no momento da revisão e não mistura versões antigas Drex com a bateria corrente.
- Preservar critérios conservadores existentes: ao menos 100 ideias rotuladas, 30 por decisão operar/pular, E[R] líquido positivo e IC95 positivo da diferença. Aplicar critérios por grupo, nunca somando braços para atingir mínimos.
- Preparar coleta pareada MiniMax v2×v3 por configuração explícita, desligada por padrão nesta aplicação. Os dois prompts usam o mesmo snapshot prospectivo e estágio, com identificador comum; sem contexto fresco ou orçamento não há par válido. Não comparar revisões feitas depois da resolução.
- Drex tem bateria própria: avaliar evidência financeira/calibração por versão; pareamento de prompts LLM v2×v3 é `não aplicável`, não um requisito dispensado para os demais modelos.
- Nenhum dado insuficiente, ausência de baseline de drift ou líder provisório constitui autorização de promoção. Toda promoção exige decisão humana.

## 5. Contexto externo

- O contrato operacional é `shared-contracts/context.v1.json`, exportado por `edgefinder-clone/jobs/export_contracts.py`.
- `shared-contracts/market_context.v1.json` é fixture/documentação de outro contrato; nunca usá-lo como substituto de contexto vivo.
- API e consumidor ICT devem distinguir arquivo ausente, JSON inválido, schema inválido, timestamp inválido, contexto stale e produtor degradado. Usar `SHARED_CONTEXT_MAX_AGE_SECONDS` existente.
- Contexto ausente/stale não é contexto saudável/vazio; bloquear sua inclusão como dado fresco na avaliação v3, mas não bloquear coleta de mercado ou execução dos braços elegíveis sem esse contexto.
- Diagnosticar/exportar pelo produtor real quando disponível. Não fabricar arquivo vivo a partir de fixture nem iniciar outra instância de worker indiscriminadamente.

## 6. Aplicação e critérios de aceite

- Testes usam SQLite temporário, relógio controlado e transporte simulado; não chamam provedores pagos ou executam trading.
- Build da UI e regressões de backend/frontend devem passar antes de tocar nos registros reais.
- Reinício restrito aos processos necessários, identificados por PID e comando. Não parar todos os processos Python ou reiniciar o worker MT5 para aplicar mudanças do revisor.
- Após limpeza: zero avaliações dos dois modelos, nenhum deles no status/UI operacional, contagens/conteúdo de ideias e resultados preservados, somente Drex/MiniMax ativos, orçamento consistente entre endpoints e gate desligado.
- Registrar no relatório final os testes executados, contagens excluídas, processos reiniciados e qualquer bloqueio externo, sem declarar contexto recuperado ou vantagem estatística sem evidência.
