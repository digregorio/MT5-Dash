# Plano de Implementação — Análise de Put-Call Ratio (5-Day MA) no EdgeFinder Clone

> **Status consolidado:** [`PARITY_REGISTER.md`](PARITY_REGISTER.md). O cabeçalho
> abaixo é o estado de 10/09/2026; a cobertura de opções e o default SPX500 foram
> atualizados depois (ver REF-13/REF-14/REF-15).

> **STATUS (10/09/2026): IMPLEMENTADO (Etapas 1, 2, 4, 5 — fixture-first) + ETAPA 3 CONCLUÍDA (provider live Tradier).**
> Endpoint `GET /api/options/{symbol}/put-call-ratio` + `GET /api/options/{symbol}/positioning`
> + `GET /api/options/coverage`; fixture golden em `fixtures/contracts/v1/put_call_ratio.json`
> (curva GOLD calibrada no print `prints/put-callratio.png`, limiares 0.65/0.39, MA5, zonas
> bearish/bullish/neutral); UI `Put-Call Ratio (5d MA)` no frontend (gradientes, limiares
> rotulados, seletor `Symbol:` e faixas de data).
>
> **Etapa 3 (provider live) — implementada via Tradier** (`providers/options_provider.py`,
> endpoints verificados: `/markets/options/expirations` + `/markets/options/chains`, Bearer;
> sandbox → `delayed`, nunca `live`). Snapshot diário put/call da expiração mais próxima do
> proxy (`XAUUSD→GLD`, `USOIL→USO`) coletado 1×/sessão no store durável
> `data/store/pcr_history/` (merge por data; fixture nunca sobrescreve live) via
> `jobs/persist_daily.py` ou primeiro acesso do dia. MA-5 constrói-se dia a dia, **nunca
> retroalimentada** (< 5 sessões → MA `null` + aviso `history_building.5d_ma_pending`).
> Ativação: `OPTIONS_API_KEY` no `.env` (ver `.env.example`). Sem chave, fixture rotulado.
> Cobertura honesta: apenas XAUUSD, USOIL, SPY, GLD têm mapeamento de opções; os demais
> símbolos retornam 404 (dado ausente nunca é inventado — DATA_SPEC §4).

## 1. Visão Geral e Contexto da Análise

A análise solicitada (baseada na interface de referência do EdgeFinder / A1 Trading) exibe o indicador **Put-Call Ratio (5 day MA)** com os seguintes elementos chave:
- **Título & Metadados:** "Put-Call Ratio (5 day MA)" com tooltip explicativo `(i)`.
- **Filtros Interativos:**
  - Seletor de Intervalo de Datas (ex: `Jul 27, 2026 - Sep 10, 2026`).
  - Seletor de Ativo/Símbolo (ex: `Symbol: GOLD (1)`).
- **Indicador Principal:** Linha contínua correspondente à média móvel simples de 5 dias do Put/Call Ratio:
  $$\text{PCR}_{5d} = \frac{1}{5} \sum_{i=0}^{4} \left( \frac{\text{Put Volume}_i}{\text{Call Volume}_i} \right)$$
- **Faixas de Sentimento & Limiares (Thresholds):**
  - **Zona Bearish (Superior):** Área sombreada em gradiente avermelhado rotulada como `BEARISH SENTIMENT`.
  - **Linha de Limiar "High Put Volume":** Linha tracejada horizontal vermelha fixada em $\sim 0{,}65$. Quando a média de 5 dias cruza acima desse valor, sinaliza forte volume de puts (hedging institucional agressivo ou aposta em queda).
  - **Zona Bullish (Inferior):** Área sombreada em gradiente azulado rotulada como `BULLISH SENTIMENT`.
  - **Linha de Limiar "High Call Volume":** Linha tracejada horizontal azul fixada em $\sim 0{,}39$. Quando o ratio cai abaixo desse valor, sinaliza predomínio de calls (visão otimista / compra direcional).
  - **Zona Neutra:** Região intermediária ($0{,}39 \le \text{PCR}_{5d} \le 0{,}65$).
- **Eixos Y:** Escala de $0{,}0$ a $1{,}6$ com marcações a cada $0{,}2$ (repetida na esquerda e direita).
- **Eixo X:** Escala temporal diária.

---

## 2. Diagnóstico de Fontes de Dados

### 2.1 Estado Atual do `edgefinder-clone`
No momento, o repositório possui:
1. **Twelve Data** (`providers/twelvedata.py`): fornece apenas cotações e OHLCV de mercado spot/CFD. O plano standard não fornece dados de opções ou volumes put/call.
2. **FRED** (`providers/fred.py`): fornece séries macroeconômicas. Inclui apenas os índices CBOE agregados para o mercado acionário americano geral (série `PUTCALL` para equities, `TOTALPC`, `INDEXPC`), **sem dados segmentados por ativo individual como GOLD (ouro), USOIL (petróleo), moedas ou índices internacionais**.
3. **CFTC COT** (`providers/cot.py`): fornece relatórios semanais de compromisso dos traders (Legacy e Disaggregated), com contratos futuros e opções combinadas em *Open Interest*, mas **não possui o volume diário de negociação de opções (put volume vs call volume)**.
4. **Auditoria Prévia do Projeto (`docs/PAGES_AUDIT.md` e `docs/DATA_REQUIREMENTS.md`):**
   > *"Options positioning: put/call, open interest, walls, expiry | intraday/daily | none confirmed | licensed options feed | Adiar do MVP até fonte e orçamento aprovados."*

**Conclusão imediata:** O projeto **NÃO** possui atualmente fontes de dados ativas e conectadas suficientes para alimentar dados de opções ao vivo de ativos individuais.

---

### 2.2 Fontes Externas Viáveis e Avaliação Técnica

Para viabilizar a funcionalidade de forma profissional e escalável, foram avaliadas as seguintes opções:

| Fonte / Provedor | Cobertura do Ativo (ex: GOLD) | Frequência | Custo / Acesso | Viabilidade no Projeto |
|---|---|---|---|---|
| **OCC (Options Clearing Corporation)** | Total (Opções listadas nos EUA: proxy **GLD**, SLV, USO, SPY, QQQ) | Diária (end-of-day) | **Gratuito / Público** (Arquivos diários e Volume Query) | **Alta (Recomendada para proxy ETF)**: Dados oficiais da câmara de compensação de opções dos EUA. |
| **CME Group (COMEX Gold Options `OG`)** | Ouro Futuro puro (COMEX Gold Options) | Diária (end-of-day) | **Público no Daily Bulletin / Volume & OI**; API paga (CME DataMine) | **Média/Alta**: Fonte institucional mais pura para contratos futuros de ouro. Pode ser obtida via ingestão diária do boletim oficial. |
| **CBOE Data** | ETFs e Ações (GLD, etc.) | Diária | Gratuito para estatísticas agregadas; DataShop pago para séries históricas customizadas | **Média**: Muito usado para mercado geral, exige assinatura para histórico completo de símbolos individuais. |
| **Tradier API** | Opções de US Equities e ETFs (GLD, SPY, etc.) | Diária e Intraday | **Developer Sandbox gratuito**; API REST com volume de puts/calls | **Alta**: Fácil integração via REST, suporte a GLD como proxy de GOLD. |
| **Polygon.io / FMP (Financial Modeling Prep)** | Opções de Equities e ETFs | Diária | Comercial / Chave de API paga | **Média**: Excelente DX, mas requer orçamento de licença. |
| **Arquitetura Hermética Fixture-First (Padrão do Projeto)** | Catálogo completo (GOLD, USOIL, SPY, etc.) | Diária | **Zero custo, 100% determinístico** | **Essencial**: Cumpre o requisito do projeto de rodar hermeticamente em testes e offline com dados golden calibrados com a imagem. |

---

## 3. Arquitetura da Solução Proposta

Seguindo os princípios estritos do `edgefinder-clone`:
1. **Fixture-first e Hermético:** Criar dataset de fixtures golden para GOLD (`fixtures/contracts/v1/put_call_ratio_gold.json`) replicando exatamente a curva do screenshot de referência (valores oscilando entre $0{,}30$ e $0{,}88$, cruzamentos em agosto e setembro de 2026).
2. **Contratos Pydantic Estritos:** Modelo canônico `PutCallRatioResponse` com envelope de `Provenance` (`source`, `status: live | fixture | stale`, `observed_at`).
3. **Mapeamento Canônico de Ativos:** Mapear `GOLD` para seu proxy de opções (`CME:OG` ou `ETF:GLD`), com limiares específicos configuráveis por ativo.
4. **Backend Options Service:** Módulo para cálculo da média móvel simples de 5 dias, determinação da zona de sentimento (`bullish`, `bearish`, `neutral`) e suporte a fallback gracioso.
5. **UI Looker-Style:** Componente React com renderização visual fiel à imagem de referência (fundo dark, gradiente superior vermelho, gradiente inferior azul, linhas tracejadas com badges e linha sólida branca).

---

## 4. Estrutura de Arquivos e Modificações

### 4.1 Backend e Dados
- `api/schemas.py`: Adicionar modelos `PutCallRatioPoint`, `SentimentThresholds`, `PutCallRatioSeriesResponse`.
- `api/options_service.py` (NOVO): Serviço para cálculo de SMA 5D, limiares e agregação de dados.
- `providers/options_provider.py` (NOVO): Adapter com suporte a OCC/Tradier/CME e fallback automático para fixtures.
- `fixtures/contracts/v1/put_call_ratio.json` (NOVO): Fixtures calibradas para os ativos do catálogo (destaque para GOLD com o histórico idêntico ao gráfico da imagem).
- `api/main.py`: Registrar endpoint `GET /api/options/{symbol}/put-call-ratio`.

### 4.2 Frontend
- `src/main.jsx`:
  - Adicionar nova página/aba `'pcr'` ("Put-Call Ratio") no roteamento e navegação.
  - Criar componente `PutCallRatioView`:
    - Dropdowns de período (`Jul 27, 2026 - Sep 10, 2026`, 30D, 90D, 1Y).
    - Seletor de símbolo integrado ao catálogo (`GOLD`, `USOIL`, `SPY`, etc.).
    - Gráfico interativo com SVG/Canvas desenhando as áreas sombreadas com gradientes `bearish` (topo) e `bullish` (base).
    - Linhas de corte com rótulos destacados (`High Put Volume` em 0.65 e `High Call Volume` em 0.39).
    - Status de proveniência (`live` vs `fixture`).
- `src/styles.css`: Estilos para as tags de threshold, gradientes e container de métricas.

### 4.3 Testes
- `tests/test_options_contracts.py` (NOVO): Validação de contratos Pydantic, cálculo do SMA 5-day, detecção de regimes e hermetismo de fallback.

---

## 5. Plano de Implementação Passo a Passo

### Etapa 1: Definição de Contratos e Fixtures Golden
1. Criar o schema `PutCallRatioSeriesResponse` em `api/schemas.py` com campos:
   - `symbol`: símbolo do ativo (ex: `GOLD`).
   - `underlying_type`: `futures_options` ou `etf_proxy` (ex: `COMEX:OG` ou `GLD`).
   - `thresholds`: `high_put_volume` (ex: 0.65), `high_call_volume` (ex: 0.39).
   - `series`: lista de registros com `date`, `put_volume`, `call_volume`, `raw_pcr`, `pcr_5d_ma`, `sentiment_zone`.
   - `provenance`: metadados canônicos de auditoria.
2. Criar fixture `put_call_ratio.json` cobrindo o período da imagem (27/07 a 10/09) com a curva idêntica.

### Etapa 2: Implementação do Serviço e Endpoint na API
1. Implementar `api/options_service.py` para calcular médias móveis e enriquecer cada ponto com a flag de sentimento.
2. Integrar a rota `GET /api/options/{symbol}/put-call-ratio` em `api/main.py` com validação de parâmetros de data (`start_date`, `end_date`).
3. Adicionar capability de opções no endpoint `GET /api/data-health`.

### Etapa 3: Integração de Provedor Live (Opcional/Configurável)
1. Implementar adapter de coleta via OCC ou Tradier em `providers/options_provider.py`.
2. Se `OPTIONS_API_KEY` ou scraper habilitado não estiver presente, degradar com transparência para labeled fixture (`status: fixture`).

### Etapa 4: Implementação Visual no Frontend (React + CSS)
1. Construir componente de gráfico em `src/main.jsx` respeitando a estética Looker Studio:
   - Fundo `#1e1e24` ou tom escuro da referência.
   - Gradiente superior vermelho translúcido (`rgba(165, 42, 42, 0.35)`).
   - Gradiente inferior azul translúcido (`rgba(65, 105, 225, 0.35)`).
   - Linhas horizontais pontilhadas com pills estilizadas (`High Put Volume` e `High Call Volume`).
   - Tooltip interativo ao passar o cursor sobre os pontos da curva branca.
2. Adicionar atalho na barra lateral e link direto para o ativo selecionado.

### Etapa 5: Testes e Validação
1. Executar testes unitários com pytest garantindo hermetismo (`100% pass`).
2. Validar que sem chaves no ambiente a aplicação carrega a fixture de GOLD perfeitamente.
3. Validar build do frontend com `npm run build`.
