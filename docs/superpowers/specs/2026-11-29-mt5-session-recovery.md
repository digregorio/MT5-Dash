# Recuperação automática da sessão MT5

## Especificação aprovada

O pedido de implementação refere-se à seção 7 do relatório de 29/11/2026,
`docs/forensics/2026-11-29-ict-parado-sem-progresso.md`, existente no checkout
operacional. Esta cópia da especificação permite revisar a worktree sem copiar
dados, configuração ou o relatório operacional não rastreado.

- Uma leitura autoritativa de conta ou posições que retorna `None` invalida a
  sessão e seus caches, nunca confirma conta flat. Capturar `last_error()` na
  mesma execução nativa, antes de qualquer outra chamada MT5.
- Recuperar na única thread proprietária, retendo os parâmetros de conexão
  configurados. Tentativas mal sucedidas usam backoff exponencial limitado;
  chamadas concorrentes não podem iniciar tentativas simultâneas ou duplicadas.
- Só considerar a sessão conectada após `initialize`, conta e posições válidos.
  Tupla de posições vazia é válida; `None` é falha.
- Timeouts continuam fail-closed e respeitam o circuit breaker existente.
  Chamadas nativas atrasadas não podem criar uma segunda thread proprietária.
- Preservar o last-good do runtime, a intenção de proteção e a validade de
  posições por thread. Não repetir automaticamente comandos de negociação.
- `GET_ASSETS`: `symbols_get() == None` é falha explícita com diagnóstico nativo,
  não catálogo vazio bem-sucedido. Catálogo vazio válido continua sendo `[]`.
- Expor estado da sessão, tentativas, próxima tentativa e último erro sem expor
  senha ou demais parâmetros de autenticação.
- Mercado fechado, ticks antigos e ausência de velas novas não indicam perda de
  sessão. A recuperação deve permitir ao ICT resolver novamente seu universo.

## Desenho mínimo

Centralizar a aquisição autoritativa em um helper executado pelo owner. Antes
de ler, ele recupera a sessão se necessário; após `None`, invalida a sessão e
captura o erro. A decisão de reconectar, o backoff e o handshake completo
também pertencem ao owner, de modo que leitores enfileirados compartilhem a
mesma tentativa. Caches só são usados com sessão conectada e são descartados
ao perder a sessão. A montagem das posições, incluindo projeções MT5, passa
inteiramente pela thread proprietária. O runtime publica diagnóstico adicional
sem alterar seus gates nem seu mecanismo last-good. O ICT conserva seu universo
em falhas de aquisição e deve tentar resolver novamente ao receber catálogo
válido, inclusive após um catálogo vazio anterior.

## Garantias adicionais após revisão

- Fixar `(login, server)` no primeiro handshake válido da instância. Recuperação
  implícita e reconfiguração de transporte não autorizam trocar de identidade.
  O monitor valida a identidade armada antes de instalar/remover TP ou fechar
  posições; durante divergência conserva a intenção de proteção original.
- A geração da sessão cobre toda a aquisição, inclusive enriquecimento e cache.
  Um timeout ou uma reconfiguração revoga resultados em voo; sua conclusão tardia
  não pode reconectar nem publicar dados antigos como uma nova leitura válida.
- Nas aquisições de sessão, somente confirmação nativa nova e válida na tarefa
  pode registrar sucesso no circuit breaker. Cache e backoff mantêm HALF_OPEN
  até uma leitura real bem-sucedida, sem modificar a implementação do breaker.

## Verificação e aceite

As regressões usam o serviço e owner reais, MT5 simulado e armazenamento
temporário. Cobrem restart, backoff concorrente, timeout e reconfiguração em voo,
identidade divergente, conta flat válida, validade por thread, catálogo e retomada
do universo, publicação do diagnóstico e preservação de last-good/proteção.
Os comandos, contagens e a revisão independente estão no ledger do plano.

Limitação menor adiada: no primeiro timeout após configurar a conexão,
`last_error` pode manter o evento `configure`; o chamador recebe o timeout
correto. Isso não altera os gates de validade ou de execução.

## Limites operacionais

Somente arquivos desta worktree. MT5 simulado nos testes; nenhum restart,
deploy, ordem real, merge, push ou commit implícito. Aceite operacional depende
de autorização separada e de leituras reais válidas após implantação.
