# Research — fingerprints, EOL e aprovação de baseline

**Data:** 2026-12-10  
**Estado:** aprovado em 2026-12-10

## 1. Objetivo

Fazer a prova fail-closed voltar a funcionar sobre a árvore integrada sem esconder dependências nem aprovar código automaticamente. O manifesto final só será produzido após G2/DST e demais correções de código.

## 2. `hash_basis` consumido

`CodeBaseline` ganha `hash_basis: str = ""` como último campo/default, preservando construtores antigos. O vazio significa legado desconhecido e é aceito apenas por compatibilidade; manifests novos devem declarar base explícita.

Classificação por arquivo, sobre os mesmos bytes já hasheados:

- somente LF → `lf`;
- somente CRLF → `crlf`;
- LF e CRLF no mesmo arquivo → `mixed`, sempre incompatível com base declarada;
- sem quebra de linha → neutro, compatível com qualquer base.

Agregação: base única se todos os arquivos não neutros tiverem o mesmo modo; `mixed` quando arquivos diferentes usam modos diferentes. Base declarada vazia é compatível por legado. Base declarada incompatível falha cedo com `ResearchError("incompatible_hash_basis", detalhe)`.

`capture_code()` classifica todos os arquivos do manifesto e valida a base antes de concluir a captura. Não haverá amostra de um único arquivo nem normalização de bytes para fazer o hash “passar”.

## 3. Carregamento compartilhado

Um helper único de baseline será usado por `tests/research/runner_fixture.py` e `scripts/benchmark_research.py`:

- lê `2026-12-01.json` sem alterá-lo;
- inclui `services/research`, `tests/research` e os sete caminhos explícitos existentes;
- faz união aditiva de `2026-12-10-integration-sources.json` quando existir;
- recalcula hashes sobre os bytes atuais;
- preserva `synthetic-test-scope-only` nos testes e `synthetic-test-scope-only; NOT approval for a real campaign` no benchmark.

O manifesto proposto nunca é usado como aprovação de produção; `configuration.py` continua exigindo `approval_reference` não vazio.

## 4. Manifesto proposto e assinatura

Novo arquivo aditivo `docs/research/baselines/2026-12-10-integration-sources.json` conterá:

- `schema_version`, `predecessor`, `commit`, `review_range`;
- `source_manifest` completo e `hash_basis`;
- deltas contra o predecessor de 587: **41 novos, 118 substituídos, 469 idênticos** (recalculados no final);
- `approval_reference` inicialmente vazio e estado `proposed`.

Processo obrigatório:

1. corrigir textos do relatório que misturam 522/468/54/106 com 587/469/118/41 por addendum;
2. somente com autorização explícita, commitar o código final limpo;
3. gerar a proposta sobre esse commit limpo, registrando `commit=<SHA real do código>` e `review_range=15bb796..<SHA real do código>`, mantendo `approval_reference` vazio;
4. validar clausura estática e suíte real para descobrir dependências dinâmicas;
5. apresentar ao usuário a lista de 118+41, os hashes e o diff exato dessa proposta para revisão;
6. com aprovação explícita do usuário, preencher somente metadados de aprovação em commit separado e anexar o SHA final à evidência append-only.

O commit de assinatura não altera `source_manifest`, `hash_basis`, `commit` nem `review_range`; ele registra quem aprovou aquela árvore exata. Se o usuário não aprovar, o projeto permanece não pronto para merge e nenhum campo é falsificado para contornar o gate.

## 5. Testes

- LF puro, CRLF puro, misto no mesmo arquivo e arquivo neutro;
- base agregada mista entre arquivos e base legada vazia;
- erro `incompatible_hash_basis` sem leitura adicional tardia;
- fixture e benchmark usam o mesmo helper e a união aditiva;
- as 17 dependências atuais entram no manifesto; suíte research comprova a clausura dinâmica;
- manifesto proposto não possui `approval_reference` preenchido nem é aceito em produção.

## 6. Fora de escopo

Sem edição de `2026-12-01.json`/predecessores, normalização EOL, `.gitattributes`, ocultação de arquivos, redução de escopo para passar no teste ou assinatura automática.
