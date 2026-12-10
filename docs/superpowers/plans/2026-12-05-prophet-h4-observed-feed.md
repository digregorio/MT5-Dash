# Prophet H4 — execução observacional do feed MT5

**Objetivo:** executar o ensaio de amplitude H4 usando as barras reais observadas
do snapshot MT5, sem exigir um calendário público como denominador e sem
transformar a saída em autorização confirmatória.

**Especificação:** `docs/superpowers/specs/2026-12-05-prophet-h4-observed-feed-design.md`.

## Tarefas

1. **Importação observacional (RED/GREEN)**
   - Adicionar testes para consumir timestamps UTC serializados, manter apenas as
     barras reais, registrar lacunas e criar uma inscrição independente por ativo.
   - Implementar `prepare_mt5_observed` e o subcomando
     `prepare-mt5-observed`; não alterar o importador confirmatório.
2. **Causalidade e classificação (RED/GREEN)**
   - Testar transições aceitas de 24–56h, lacunas fora das faixas e o modo
     `observational`.
   - Fazer o construtor de origens quebrar a história em lacunas e permitir que a
     classificação calcule métricas, mas nunca produza elegibilidade de sombra.
3. **Execução e relatório**
   - Preparar o snapshot original em diretório novo, rodar `develop`, abrir o
     holdout uma vez com `evaluate`, auditar e publicar relatório por ativo.
   - Recalcular/inspecionar os artefatos e registrar limites, falhas e contagens.

## Restrições

- Nenhum acesso a conta, MT5, banco operacional, dashboard, scoring ICT, ordens ou
  runtime.
- Não sobrescrever o pacote confirmatório `pepperstone-h4-prepared-v3` nem a
  execução `pepperstone-h4-status-v3`.
- Política observacional revisada: aceitar aberturas adjacentes em 3h45–4h15 ou
  24–56h; outros intervalos são ambíguos. Não sobrescrever pacotes/run anteriores
  criados com políticas diferentes.
- Testes primeiro para toda alteração de código.
