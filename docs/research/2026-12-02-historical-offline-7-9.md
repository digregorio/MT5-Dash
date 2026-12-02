# Pesquisa histórica offline — etapas 7B–9C

Data: 2 de dezembro de 2026. **Estado: implementação e passagem material
commitadas; pesquisa integral e comparação nominal concluídas.** Este documento
não é aprovação humana G2 nem autorização para avançar à etapa 10.

## Escopo autorizado e commits

Autoridades: [spec original](../superpowers/specs/2026-12-01-historical-research-design.md),
[plano detalhado](../superpowers/plans/2026-12-01-historical-research.md) e
[índice 7–9](../superpowers/plans/2026-12-02-historical-offline-7-9.md).
Base deste lote: `0f714ffc116eff9c8a96d950e52b510565bb5fa0`.

| Unidade | Entrega | Commit |
| --- | --- | --- |
| Pré-requisito autorizado por “sim” | Replay puro separado do wrapper operacional, sem mudar o algoritmo | `a2b0c65` |
| 7B | Adapter ICT e paridade nativa não vazia, com import isolado | `e8278ec` |
| 7C | Normalização de caminhos, incerteza temporal e qualidade | `7953dbb` |
| 8A | Seleção de regimes de custo travados na entrada | `ae5c93c` |
| 8B | Custos em R, cenários líquidos e `gross_only` explícito | `c8adef3` |
| 9A | Registry lazy e fingerprint do superset aprovado | `af2749c` |
| 9B | Runner sequencial por instrumento físico | `9c747ce` |
| 9C | Workers spawn e orçamento cooperativo estimado | `538dda9` |
| Passagem material única | I1–I4, testes e manifesto aditivo atualizado | `eec8920c4022a89db2040319debdf978dbf2de64` |

Trabalho inline no worktree isolado existente, branch
`research/historical-offline-g1`. A entrega 7A foi preservada. A única mudança
de fronteira operacional é a extração expressamente autorizada:
`services.ict.replay.replay_symbol` recebe `canonical` e `offset_for` explícitos;
`services.ict.backfill.replay_symbol` conserva a assinatura e os defaults
legados. Não houve redesign dos motores nem alteração de configuração,
treinamento, persistência, execução ou APIs de backtest legadas.

O [blocker histórico](2026-12-02-historical-offline-7-9-blocker.md) permanece
preservado como relato anterior à autorização da extração, não como estado atual.

## Contratos e limites técnicos

- **ICT:** a igualdade de replay com o mesmo input não prova fidelidade do feed
  histórico nem equivalência operacional. `native_input_parity` mantém histórico
  `unverified` e `operational_parity='not_claimed'`. O domínio histórico fora de
  UTC/zero não foi aprovado nem ampliado.
- **Normalização:** `limit` e `m5` são caminhos alternativos, não trades somáveis.
  Instantes intrabar permanecem intervalos inclusivos quando não exatos.
  Carry-in, censura e outcomes nativos são preservados; o fim do tracking não
  fabrica liquidação. Falta de M5 bloqueia `m5`; M5 fornecido mas incompleto
  também pode bloquear `limit`, que participa do merge nativo.
- **Cobertura:** contexto, avaliação, tail e M5 são auditados sobre barras reais
  com calendário congelado. `data_end_utc` é cutoff, não prova de observações.
  Closures declaradas não são confundidas com barras negociáveis ausentes.
  Resultados descritivos podem ser retidos com qualidade bloqueante.
- **Custos:** regra `entry_locked`, unidades decimais exatas e financiamento pela
  maior duração compatível com a evidência. Desconhecido não vira custo zero nem
  líquido gratuito. Overlap e custos negativos/não finitos são erros estruturais,
  inclusive sem trades. Resultados abertos não recebem fechamento líquido fictício.
- **Runner:** um job por instrumento físico/fonte, sem particionar por ano; carga
  reutilizada entre variantes e replay reutilizado entre cenários de custo.
  Jobs com zero registros também entram no inventário de qualidade.
- **Paralelismo:** contratos atravessam a fronteira por JSON e factory importável
  `module/qualname`, sem fallback sequencial oculto para factory local.
  JobResults inline e spawn usam o mesmo roundtrip JSON. Modelos dentro de
  `Config` podem tornar-se mappings, sem alteração dos valores econômicos.
- **Memória:** orçamento cooperativo estimado, não limite rígido de RSS/OOM.
  Crescimento pós-carga libera a tentativa recusada e solicita nova reserva
  global, sem publicar/checkpointar aquela tentativa. O pico RSS do processo
  não é uma medida exclusiva da memória do job.

### Recursos e proveniência da implementação

`AdapterRegistry.register(strategy_id, factory, resources=(...))` permite declarar
recursos estáticos da estratégia com paths relativos ao repositório. A declaração
atravessa captura e workers. Expressões estáticas suportadas são resolvidas por
AST; leituras dinâmicas não declaradas são recusadas durante chamadas puras da
estratégia. Carga de datasets e I/O de checkpoint permanecem fora desse guard.
Ele é uma barreira de reprodutibilidade, **não um sandbox contra código hostil**.

Os fingerprints contêm paths relativos, hashes do superset aprovado,
distribuições instaladas, Python/tzdata e recursos declarados; não contêm paths
absolutos do host ou conteúdo de credenciais. A captura real pós-passagem contém
**568 fontes, 58 distribuições e 608 recursos**. A invalidação conservadora é
intencional. Além de `README.md`, `.env.example` e aliases públicos, foram
declarados explicitamente dois CSVs públicos de fixtures já observados no
superset de tooling; nunca `.env` ou arquivos de credenciais.

`services/research/provenance.py` registra a fonte observada no import somente
quando o código executado coincide com a compilação desses bytes. Módulos stale,
bytecode stale ou código sem atestação verificável são recusados, não recarregados.
Em um **processo novo**, o bootstrap deve ser instalado antes de importar módulos
locais do projeto. Exemplo de integração, não uma nova CLI:

```python
import importlib.util
from pathlib import Path
import sys

root = Path("CAMINHO_DO_REPOSITORIO").resolve()
spec = importlib.util.spec_from_file_location(
    "services.research.provenance", root / "services/research/provenance.py"
)
provenance = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = provenance
spec.loader.exec_module(provenance)
provenance.install()

# Só depois: imports locais do projeto e chamadas de pesquisa autorizadas.
```

O path no exemplo deve ser fornecido pelo integrador; não é dado capturado nem
recurso de produção. Não repetir esse bootstrap para abençoar módulos já carregados:
hosts antigos ou com transformação de código não verificável devem iniciar uma
fronteira limpa. O launcher offline preservado instala o bootstrap no pai e nos
filhos e usa `--assert=plain`, mantendo as asserções e todas as sentinelas herdadas.

O [manifesto aditivo](baselines/2026-12-02-offline-7-9.json) preserva o G0 original
`2026-12-01.json`, SHA-256
`84d99f18b060d365e24789b668b00789619930510da555f7e9ef00c1bcfde581`.
A aprovação de escopo técnico nele registrada não presume G2.

## Revisão única e passagem material

A [revisão independente integral](evidence/2026-12-02-offline-7-9-independent-review.md)
cobriu `0f714ff..538dda9` e identificou **quatro Important, nenhum Critical ou
novo Minor**. O parecer foi “not yet technically ready” antes das correções.
Ele não avaliou a passagem posterior nem este handoff. Não houve re-review.

| Achado | RED observado | GREEN focado | Correção |
| --- | --- | --- | --- |
| I1, identidade dos recursos | 5 failed; dois controles já passavam | 7 passed | Declarações registry→captura→spawn, AST e guard fail-closed |
| I2, fonte executada | 4 failed | 4 passed | Atestação de import, rejeição stale/sem evidência, sem reload |
| I3, dependências ICT | 4 failed | 30 passed | Auditoria real/calendário para contexto, tail e M5 |
| I4, admissão pós-carga | 2 failed | 2 passed | Liberação e reagendamento com reserva global maior |

O GREEN combinado posterior foi **97 passed em 944.71s, exit 0** em
`fix-combined-green-1.log`, cobrindo fingerprints, runner, scheduling,
isolamento e ICT. Isso não substitui os gates integrais abaixo.

## Verificação integral

Execuções pós-passagem sobre `eec8920`, sem alterações posteriores nas fontes:

```text
py -3.14 -B .superpowers/sdd/2026-12-02-historical-offline-7-9/spawn_offline_pytest.py tests/research -q
py -3.14 -B .superpowers/sdd/2026-12-02-historical-offline-7-9/spawn_offline_pytest.py -q --continue-on-collection-errors
```

**Pesquisa:** `final-research-2.log` concluiu com **415 passed, 1 skipped em
1271.73s (21min11s), exit 0**. Esse resultado encerra o gate integral de pesquisa
da passagem material única; não altera o parecer independente anterior.

**Projeto geral:** `final-project-2.log` concluiu com **87 failed, 1621 passed,
4 skipped, 11 warnings e 6 errors em 2113.10s (35min13s), exit 1**. O comparador
`compare_final.py --suffix 2` terminou com exit 0: as 87 falhas e os seis erros
de coleta têm nomes idênticos aos do original e de 7A, sem adições ou resoluções.
O delta de passed é +415 contra o original e +119 contra 7A.

O [inventário nominal completo](evidence/2026-12-02-offline-7-9-verification.md)
publica nomes, contagens, hashes e limites de interpretação. Igualdade nominal
não prova identidade causal das falhas nem ausência de toda regressão.
O projeto **não é declarado verde**. O geral pré-passagem parou em seis erros de
coleta e não substitui este inventário executado com continuação após a coleta.

## Decisões do executor e custos se estiverem erradas

Lista, em ordem, das linhas `Ruling:` do ledger deste lote; decisões técnicas
aprovadas no plano não são atribuídas ao usuário como escolhas espontâneas.

1. **Locations process-local fora do fingerprint serializado:** preservar
   identidade sem paths do host, reconstruindo verificação no worker.
   **Custo:** handoff entre processos precisa ser revalidado.
2. **JSON e factories importáveis:** não transportar mappingproxy por pickle.
   **Custo:** factories locais precisam ir para módulo aprovado; sem fallback oculto.
3. **Índice/workspace próprios:** manter plano original como autoridade.
   **Custo:** dois documentos de planejamento precisam continuar vinculados.
4. **Autorização técnica 8–9 não é G2:** implementar só o escopo liberado.
   **Custo:** integração humana ainda necessária.
5. **Preservar workspace em vez da limpeza da skill:** prevalece a restrição
   explícita do usuário. **Custo:** armazenamento local retido.
6. **Extração exige ausência de config/store no import de pesquisa:** substituir
   a expectativa WIP de observar suas definições, mantendo as proibições reais.
   **Custo:** compatibilidade do wrapper demonstrada separadamente.
7. **Prefixo causal e fixture real aberta:** não exigir entrada futura nem fechar
   artificialmente o trade; ciclo fechado testado separadamente.
   **Custo:** cobertura de prefixo mais estreita.
8. **Manifesto aditivo, inventários conservadores e recursos públicos explícitos:**
   preservar G0 e não aprovar segredos. **Custo:** invalidação extra e revisão de templates.
9. **Inventário de paths fresco por captura:** reduzir stats repetidos, mantendo
   rehash e detecção de novos shadows. **Custo:** risco de dependência não manifestada,
   coberto pelas regressões de import/recurso/módulo carregado/shadow.
10. **Worker por JSON/module/qualname e estimativa por instrumento:** manter o
    contrato imutável e separar medições. **Custo:** factories locais exigem migração;
    não há promessa de limite rígido de memória.
11. **Alias de main por identidade e launcher spawn guardado:** isentar só o
    mesmo objeto `__main__`, preservar wrapper/sentinelas herdados.
    **Custo:** drift do launcher bloqueia; mais um artefato de verificação.
12. **Mesmo roundtrip JSON para JobResults inline/spawn:** seguir o contrato JSON
    de `Config`. **Custo:** consumidores não devem depender de tipos Python aninhados.
13. **Paridade do mesmo input não é verdade histórica/operacional:** manter
    `unverified`/`not_claimed` e G2 separado. **Custo:** uso diagnóstico ainda pode
    ser mal interpretado por quem ignorar os bloqueios.
14. **Domínio histórico ICT UTC/zero preservado:** não ampliar aprovação de relógio.
    **Custo:** feeds potencialmente úteis continuam conservadoramente excluídos.
15. **Lifecycle nativo herdado mantido:** corrigir evidência do adapter, não o
    algoritmo acordado. **Custo:** limitações de modelagem continuam nos registros.
16. **7A/G1/DST e minors não reabertos:** preservar entregas anteriores.
    **Custo:** limitações já divulgadas persistem.
17. **Etapas 10–14 e armazenamento atômico fora do escopo:** verificar identidade,
    sem alegar persistência não implementada. **Custo:** store externo defeituoso
    não fica crash-safe nesta entrega.
18. **Estimativas não são RSS/OOM/live:** preservar erros detectáveis e checkpoints
    anteriores. **Custo:** encerramento pelo SO pode impedir diagnósticos finais.
19. **Registros parciais descritivos com qualidade bloqueante:** não promover job
    ou coorte a sucesso. **Custo:** consumidor que ignorar qualidade pode usá-los mal.
20. **I4 libera e readmite com reserva global maior:** não emprestar o orçamento
    inteiro a cada worker simultâneo. **Custo:** recarga/I/O e latência adicionais.
21. **I1 declarações explícitas e guard só na estratégia:** datasets/checkpoints
    ficam fora da fronteira. **Custo:** efeitos de filesystem não declarados são recusados.
22. **I2 atestação de import e recusa sem reload:** bootstrap limpo e asserções
    plain no launcher. **Custo:** restart necessário em hosts stale ou com rewrite
    não verificável; recusa conservadora em vez de execução sem evidência.
23. **Revisão integral byte-idêntica:** preservar apenas as quebras Markdown de
    dois espaços nas linhas 52 e 91, com hash exato e checks normais no restante.
    **Custo:** uma exceção estreita e explícita de whitespace precisa ser mantida.

## Minors adiados, preservação e parada

Nenhum Minor novo nesta revisão. Continuam os dois herdados: killzone DST
rotulada `none` quando não calculada, e comparação de JSON bruto na identidade
Unicode G1. Não foram corrigidos incidentalmente.

Workspace próprio preservado:
`.superpowers/sdd/2026-12-02-historical-offline-7-9/`. Contém ledger, briefs,
revisão, logs RED/GREEN completos, captura, launcher, snapshots e comparadores.
O preflight da passagem verificou 279 arquivos herdados, sem ausências ou
alterações inesperadas; somente as duas fontes preexistentes autorizadas
(`backfill.py` e o teste de import) diferem do snapshot inicial do lote.
A verificação pós-passagem em `final-preservation-postfix-1.log` repetiu os
279 arquivos, sem ausências, alterações inesperadas ou fontes Python fora do
escopo; G0 manteve o SHA-256 acima. Os seis links locais deste handoff foram
verificados, e a revisão publicada permanece byte-idêntica ao original.
A comparação nominal foi concluída após a notificação de término da execução
geral, sem repetir suítes. O recibo próprio `final-evidence-sha256.csv`, no
workspace acima, registra paths relativos, tamanhos e hashes dos artefatos
imutáveis deste lote, dos três documentos de handoff/evidência, dos manifestos
e dos dois logs-base usados na comparação. Exclui a si próprio e o ledger
mutável; não sobrescreve logs, capturas, snapshots ou recibos anteriores.

**Sem etapa 10–14, instalações/downloads, aquisição/campanhas, MT5 real,
mudanças live, push, merge ou limpeza. G2 humano não aprovado.** Histórico longo
ausente não foi substituído por cache recente; não se recomenda uso operacional
com base apenas nestes testes sintéticos e de paridade.
