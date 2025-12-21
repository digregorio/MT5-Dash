# Documentação de Arquitetura - MetaTrader 5 Dashboard

## Sumário

1. [Visão Geral do Sistema](#visão-geral-do-sistema)
2. [Arquitetura de Alto Nível](#arquitetura-de-alto-nível)
3. [Componentes Principais](#componentes-principais)
4. [Decisões de Arquitetura](#decisões-de-arquitetura)
5. [Fluxo de Dados](#fluxo-de-dados)
6. [Padrões de Design](#padrões-de-design)
7. [Persistência de Dados](#persistência-de-dados)
8. [Sistema de Alertas](#sistema-de-alertas)
9. [Smart Money Concepts Integration](#smart-money-concepts-integration)
10. [Sistema de Backtesting e Otimização](#sistema-de-backtesting-e-otimização)
11. [Gerenciamento de Estado](#gerenciamento-de-estado)
12. [Interface do Usuário](#interface-do-usuário)
13. [Considerações de Performance](#considerações-de-performance)
14. [Extensibilidade](#extensibilidade)

---

## Visão Geral do Sistema

O **MetaTrader 5 Dashboard** é uma aplicação web interativa construída com Python e Streamlit que fornece uma interface moderna e abrangente para monitoramento e gestão de contas de trading no MetaTrader 5. O sistema integra múltiplas funcionalidades incluindo:

- Monitoramento em tempo real de contas e posições
- Gestão automatizada de lucros e perdas
- Sistema de alertas multi-canal
- Análise de Smart Money Concepts (SMC)
- Backtesting e otimização de estratégias
- Visualizações avançadas de dados de trading

### Stack Tecnológico

- **Frontend**: Streamlit (Python web framework)
- **Backend**: Python 3.8+
- **Integração MT5**: MetaTrader5 Python API
- **Visualizações**: Plotly
- **Manipulação de Dados**: Pandas, NumPy
- **Persistência**: JSON files (via `data_storage`)
- **Notificações**: plyer (desktop), win10toast (Windows), winsound (Windows)

---

## Arquitetura de Alto Nível

O sistema segue uma **arquitetura em camadas** (layered architecture) com separação clara de responsabilidades:

```
┌─────────────────────────────────────────────────────────────┐
│                    Streamlit UI Layer                        │
│                    (app.py - Views)                          │
└───────────────────────┬─────────────────────────────────────┘
                        │
┌───────────────────────▼─────────────────────────────────────┐
│                 Business Logic Layer                         │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐     │
│  │   Managers   │  │  Automation  │  │   Services   │     │
│  │              │  │              │  │              │     │
│  │ - Profit     │  │ - Trade      │  │ - Smart Money│     │
│  │ - Position   │  │ - Alerts     │  │ - Backtest   │     │
│  └──────────────┘  └──────────────┘  └──────────────┘     │
└───────────────────────┬─────────────────────────────────────┘
                        │
┌───────────────────────▼─────────────────────────────────────┐
│                  Data Access Layer                           │
│  ┌──────────────┐  ┌──────────────┐                        │
│  │ MT5 Service  │  │ Data Storage │                        │
│  │              │  │              │                        │
│  │ - Connection │  │ - JSON Files │                        │
│  │ - Operations │  │ - Persistence│                        │
│  └──────────────┘  └──────────────┘                        │
└───────────────────────┬─────────────────────────────────────┘
                        │
┌───────────────────────▼─────────────────────────────────────┐
│                  External Systems                            │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐     │
│  │  MetaTrader  │  │   OS Notif   │  │     Email    │     │
│  │      5       │  │   System     │  │     SMTP     │     │
│  └──────────────┘  └──────────────┘  └──────────────┘     │
└─────────────────────────────────────────────────────────────┘
```

### Princípios Arquiteturais

1. **Separação de Responsabilidades (SoC)**: Cada módulo tem uma responsabilidade única e bem definida
2. **Inversão de Dependência (DIP)**: Componentes de alto nível não dependem diretamente de implementações concretas
3. **Single Responsibility Principle (SRP)**: Cada classe/módulo tem uma única razão para mudar
4. **Dependency Injection**: Serviços são injetados via construtores, facilitando testes e manutenção

---

## Componentes Principais

### 1. Camada de Apresentação (`app.py`)

**Responsabilidade**: Interface do usuário e orquestração de componentes

**Características**:
- Usa Streamlit para renderização da UI
- Gerencia o estado da sessão (`st.session_state`)
- Coordena a comunicação entre componentes
- Renderiza múltiplas abas (tabs) para organização de funcionalidades

**Estrutura de Abas**:
- **📊 Overview**: Dashboard principal com métricas de conta e gestão de lucros
- **📈 Positions**: Gestão de posições abertas com filtros avançados
- **💹 Asset Analysis**: Análise de ativos individuais com gráficos
- **🧠 Smart Money**: Análise baseada em Smart Money Concepts
- **📊 Trading Performance**: Histórico e estatísticas de trading
- **🔔 Alerts & Automation**: Configuração de alertas e automações

**Decisão de Arquitetura**: O uso de tabs permite organizar funcionalidades complexas sem sobrecarregar a interface, mantendo a usabilidade.

### 2. Camada de Serviços

#### 2.1 MT5 Service (`services/mt5_service.py`)

**Responsabilidade**: Abstração da API do MetaTrader 5

**Funcionalidades Principais**:
- Gerenciamento de conexão com MT5
- Recuperação de informações de conta
- Operações com posições (listar, fechar)
- Acesso a dados históricos (candles, ticks)
- Cálculo de métricas de conta (profit global, margin level)

**Padrão de Design**: Facade Pattern - fornece interface simplificada para operações complexas do MT5

```python
class MT5Service:
    def initialize(path, login, password, server) -> Tuple[bool, str]
    def get_account_info() -> Dict
    def get_positions(symbol=None) -> pd.DataFrame
    def close_position(ticket: int) -> bool
    def get_historical_rates(symbol, timeframe, count, start_time, end_time) -> pd.DataFrame
```

**Decisão de Arquitetura**: Centralizar todas as operações MT5 em um único serviço facilita manutenção e permite adicionar cache, logging e tratamento de erros de forma consistente.

#### 2.2 Position Manager (`services/position_manager.py`)

**Responsabilidade**: Lógica de negócio para gestão de posições

**Funcionalidades**:
- Filtragem avançada de posições (por símbolo, tipo, lucro)
- Estatísticas de posições
- Operações em lote (fechar múltiplas posições)
- Cálculo de lucros por ativo

**Padrão de Design**: Manager Pattern - encapsula lógica de negócio relacionada a posições

#### 2.3 Profit Manager (`services/profit_manager.py`)

**Responsabilidade**: Rastreamento e automação de lucros

**Funcionalidades Principais**:
- Rastreamento de lucro global em tempo real
- Histórico de lucros (últimos 1000 registros)
- Gestão de targets de take profit
- Detecção de novos máximos e mínimos de lucro
- Automação de fechamento quando target é atingido

**Estado Persistido**:
- `max_profit`: Máximo lucro histórico
- `min_profit`: Mínimo lucro histórico (máxima perda)
- `profit_history`: Lista de registros históricos de lucro
- `take_profit_target`: Valor alvo configurado

**Decisão de Arquitetura**: Separação clara entre cálculo de lucro (MT5Service) e gestão de lucro (ProfitManager) permite reutilização e teste independente.

#### 2.4 Alert Service (`services/alert_service.py`)

**Responsabilidade**: Sistema de notificações multi-canal

**Canais de Notificação**:
1. **Desktop Notifications**: Notificações nativas do sistema operacional
   - Windows: `win10toast` (prioritário) ou `plyer` (fallback)
   - Outros: `plyer` (cross-platform)
2. **Sound Alerts**: Sons do sistema (Windows: `winsound`)
3. **Email Alerts**: Notificações via SMTP (opcional)

**Tipos de Alertas**:
- Profit threshold alerts
- New position alerts
- Position closed alerts
- Margin warning alerts
- Financial alerts (profit/loss thresholds)
- Price alerts (via PriceAlertService)

**Decisão de Arquitetura**: 
- Uso de `win10toast` no Windows prioriza notificações toast nativas (melhor UX)
- Fallback para `plyer` garante compatibilidade cross-platform
- Sistema extensível permite adicionar novos canais facilmente

#### 2.5 Smart Money Service (`services/smart_money_service.py`)

**Responsabilidade**: Cálculo de indicadores Smart Money Concepts

**Conceitos Implementados**:
- **Order Blocks**: Zonas de interesse institucional
- **Fair Value Gaps (FVG)**: Gaps de valor justo
- **Market Structure**: Identificação de estrutura de mercado (alta/baixa)
- **Premium/Discount Zones**: Zonas de premium e desconto
- **Liquidity Zones**: Zonas de liquidez
- **ATR (Average True Range)**: Para cálculos dinâmicos de SL/TP

**Decisão de Arquitetura**: Separação entre cálculo de indicadores (SmartMoneyService) e visualização (SmartMoneyVisualizer) permite reutilização em diferentes contextos (UI, backtesting, automação).

#### 2.6 Smart Money Automation (`services/smart_money_automation.py`)

**Responsabilidade**: Geração automática de sinais de trading baseados em SMC

**Funcionalidades**:
- Análise de candles históricos
- Geração de sinais BUY/SELL
- Cálculo de confluence score (0-100)
- Cálculo dinâmico de Stop Loss e Take Profit
  - Modo day trading: baseado em ATR
  - Modo padrão: baseado em order blocks e zonas

**Estrutura de Sinais**:
```python
@dataclass
class TradingSignal:
    symbol: str
    action: str  # "BUY" or "SELL"
    entry_price: float
    stop_loss: float
    take_profit: float
    confluence_score: int  # 0-100
    reasoning: str
    timestamp: datetime
    alerted: bool
```

**Decisão de Arquitetura**: Uso de dataclasses torna os sinais imutáveis e facilita serialização/persistência.

#### 2.7 Backtest Service (`services/backtest_service.py`)

**Responsabilidade**: Simulação de estratégias em dados históricos

**Funcionalidades**:
- Execução de backtests com sinais SMC
- Cálculo de métricas de performance
- Rastreamento de trades individuais
- Suporte a callbacks de progresso

**Métricas Calculadas**:
- Total de trades
- Trades vencedores/perdedores
- Win rate
- Profit factor
- Maximum drawdown
- Sharpe ratio (se aplicável)

#### 2.8 Score Optimizer (`services/score_optimizer.py`)

**Responsabilidade**: Otimização de parâmetros de estratégia

**Funcionalidades**:
- Teste de múltiplos valores de confluence score
- Comparação de resultados
- Identificação de score ótimo
- Suporte a diferentes critérios de otimização (profit, win rate, etc.)

**Decisão de Arquitetura**: Separação entre backtesting (BacktestService) e otimização (ScoreOptimizer) permite reutilizar o backtest service para outros propósitos.

#### 2.9 Data Storage (`services/data_storage.py`)

**Responsabilidade**: Persistência de dados da aplicação

**Arquivos Gerenciados** (em `data/`):
- `profit_tracking.json`: Histórico e estatísticas de lucro
- `alerts_config.json`: Configurações de alertas
- `alert_history.json`: Histórico de alertas
- `price_alerts.json`: Alertas de preço configurados
- `watchlist.json`: Lista de símbolos monitorados
- `smart_money_config.json`: Configurações de SMC
- `smart_money_signals.json`: Sinais gerados
- `trading_history.json`: Histórico de trades
- `optimization_results.json`: Resultados de otimizações

**Padrão de Design**: Repository Pattern - abstrai detalhes de persistência

**Decisão de Arquitetura**: 
- Uso de JSON files facilita debugging e permite edição manual se necessário
- Estrutura de arquivos separados por domínio facilita backup e migração
- Formato JSON é human-readable e fácil de parsear

---

## Decisões de Arquitetura

### 1. Uso de Streamlit para UI

**Decisão**: Usar Streamlit ao invés de frameworks web tradicionais (Flask/Django + React)

**Razões**:
- **Rapid Prototyping**: Desenvolvimento mais rápido para dashboards
- **Python Native**: Mesma linguagem em todo o stack
- **Menos Overhead**: Não requer conhecimento de JavaScript/HTML/CSS
- **Bom para Dashboards**: Streamlit é otimizado para aplicações de dados

**Trade-offs**:
- ✅ Menos código boilerplate
- ✅ Integração simples com pandas/plotly
- ❌ Menos controle sobre UI/UX customizado
- ❌ Limitações em interatividade avançada

### 2. Arquitetura em Camadas

**Decisão**: Separar em camadas de apresentação, lógica de negócio e acesso a dados

**Benefícios**:
- Testabilidade: Cada camada pode ser testada independentemente
- Manutenibilidade: Mudanças em uma camada não afetam outras
- Reutilização: Serviços podem ser usados em diferentes contextos

### 3. Gerenciamento de Estado via Session State

**Decisão**: Usar `st.session_state` do Streamlit para gerenciar estado da aplicação

**Implementação**:
- Serviços são inicializados uma vez e armazenados em `session_state`
- Configurações são persistidas via `DataStorage` e carregadas na inicialização
- Estado temporário (como resultados de backtest) é mantido em `session_state`

**Vantagens**:
- Estado persiste entre reruns do Streamlit
- Evita recriação desnecessária de objetos
- Facilita compartilhamento de estado entre componentes

### 4. Persistência via JSON Files

**Decisão**: Usar arquivos JSON ao invés de banco de dados

**Razões**:
- Simplicidade: Não requer setup de banco de dados
- Portabilidade: Arquivos podem ser facilmente movidos/backupados
- Debugging: Fácil inspecionar e editar manualmente
- Suficiente para o escopo: Volume de dados não justifica banco de dados

**Limitações Aceitas**:
- Não suporta queries complexas
- Potencial problema de concorrência (não é crítico para uso single-user)
- Performance pode degradar com arquivos muito grandes (mitigado por limites de histórico)

### 5. Sistema de Notificações Multi-canal

**Decisão**: Implementar múltiplos canais de notificação com fallback

**Implementação**:
1. Windows: Prioriza `win10toast` para notificações toast nativas
2. Fallback: Usa `plyer` para compatibilidade cross-platform
3. Som: Usa `winsound` no Windows (nativo, sem dependências)

**Benefícios**:
- Melhor experiência do usuário (notificações nativas)
- Robustez (fallback garante funcionamento mesmo se uma biblioteca falhar)
- Extensibilidade (fácil adicionar novos canais)

### 6. Separação entre Cálculo e Visualização (SMC)

**Decisão**: Separar `SmartMoneyService` (cálculos) de `SmartMoneyVisualizer` (visualização)

**Benefícios**:
- `SmartMoneyService` pode ser usado em backtesting sem overhead de visualização
- Fácil criar diferentes visualizações dos mesmos dados
- Testes unitários mais simples (testar cálculos isoladamente)

### 7. Sistema de Callbacks para Progresso

**Decisão**: Usar callbacks para reportar progresso de operações longas

**Implementação**:
- Backtests e otimizações aceitam `progress_callback`
- Callbacks são chamados periodicamente para atualizar UI
- Permite cancelamento via `stop_flag`

**Exemplo**:
```python
def optimize_confluence_score(..., progress_callback, stop_flag):
    for score in score_range:
        if stop_flag and stop_flag():
            break
        progress_callback(current, total, message)
        # ... executa backtest
```

**Benefícios**:
- UI responsiva mesmo durante operações longas
- Feedback ao usuário sobre progresso
- Possibilidade de cancelamento

---

## Fluxo de Dados

### Fluxo de Atualização do Dashboard

```
1. Usuário acessa dashboard (ou auto-refresh dispara)
   ↓
2. app.py::main() é executado
   ↓
3. MT5Service obtém dados atualizados do MT5
   ↓
4. ProfitManager atualiza tracking de lucros
   ↓
5. AlertService verifica condições de alertas
   ↓
6. UI é renderizada com dados atualizados
   ↓
7. Se auto-refresh habilitado e na tab Overview:
   → Aguarda intervalo configurado
   → st.rerun() reinicia o ciclo
```

### Fluxo de Geração de Sinais SMC

```
1. Usuário configura símbolo/timeframe na tab Smart Money
   ↓
2. SmartMoneyService calcula indicadores SMC
   ↓
3. SmartMoneyAutomation analisa estrutura e gera sinais
   ↓
4. Cada sinal recebe confluence score (0-100)
   ↓
5. Sinais acima do threshold mínimo são exibidos
   ↓
6. Se alertas habilitados, AlertService envia notificações
   ↓
7. Sinais são persistidos via DataStorage
```

### Fluxo de Backtesting

```
1. Usuário configura parâmetros (símbolo, timeframe, datas, volume, score mínimo)
   ↓
2. BacktestService itera sobre candles históricos
   ↓
3. Para cada candle, SmartMoneyAutomation analisa e gera sinais
   ↓
4. Sinais são executados simuladamente (abertura/fechamento de posições)
   ↓
5. Métricas são calculadas em tempo real
   ↓
6. Progress callback atualiza UI periodicamente
   ↓
7. Resultados finais são exibidos com gráficos e estatísticas
```

### Fluxo de Otimização

```
1. Usuário configura range de scores para testar
   ↓
2. ScoreOptimizer itera sobre cada score
   ↓
3. Para cada score, executa backtest completo
   ↓
4. Resultados são coletados e comparados
   ↓
5. Result callback exibe resumo após cada score
   ↓
6. Score com melhor resultado é identificado
   ↓
7. Resultados detalhados são exibidos (melhor score + todos os trades)
```

---

## Padrões de Design

### 1. Facade Pattern

**Onde**: `MT5Service`

**Propósito**: Esconder complexidade da API MT5 atrás de uma interface simples

**Benefício**: Código de negócio não precisa conhecer detalhes da API MT5

### 2. Manager Pattern

**Onde**: `PositionManager`, `ProfitManager`

**Propósito**: Encapsular lógica de negócio relacionada a um domínio específico

**Benefício**: Organização clara e responsabilidades bem definidas

### 3. Repository Pattern

**Onde**: `DataStorage`

**Propósito**: Abstrair detalhes de persistência

**Benefício**: Fácil trocar implementação de persistência (ex: JSON → SQLite) sem afetar código de negócio

### 4. Strategy Pattern (implícito)

**Onde**: Cálculo de SL/TP (day trading vs. padrão)

**Propósito**: Diferentes algoritmos para cálculo de SL/TP

**Benefício**: Fácil adicionar novos modos de cálculo

### 5. Observer Pattern (implícito)

**Onde**: Sistema de alertas (callbacks)

**Propósito**: Notificar componentes interessados sobre eventos

**Exemplo**: `ProfitManager` notifica `AlertService` quando novos máximos/mínimos são atingidos

---

## Persistência de Dados

### Estrutura de Arquivos

Todos os dados são armazenados em arquivos JSON no diretório `data/`:

```
data/
├── profit_tracking.json          # Rastreamento de lucros
├── alerts_config.json            # Configurações de alertas
├── alert_history.json            # Histórico de alertas (últimos 10)
├── price_alerts.json             # Alertas de preço configurados
├── watchlist.json                # Lista de símbolos monitorados
├── smart_money_config.json       # Configurações de SMC
├── smart_money_signals.json      # Sinais gerados
├── trading_history.json          # Histórico de trades (cache)
└── optimization_results.json     # Resultados de otimizações
```

### Formato de Dados

**Exemplo: profit_tracking.json**
```json
{
  "max_profit": 150.50,
  "min_profit": -75.25,
  "profit_history": [
    {"timestamp": "2024-01-01T10:00:00", "profit": 100.0},
    ...
  ],
  "equity_history": [
    {"timestamp": "2024-01-01T10:00:00", "equity": 10000.0},
    ...
  ]
}
```

**Exemplo: alerts_config.json**
```json
{
  "alert_settings": {
    "margin_threshold": 200.0,
    "desktop_enabled": true,
    "sound_enabled": true
  },
  "financial_alerts": [
    {
      "id": "uuid",
      "type": "profit",
      "value": 500.0,
      "enabled": true,
      "sound": {...}
    }
  ]
}
```

### Decisões de Persistência

1. **Limites de Histórico**: 
   - Profit history: Últimos 1000 registros (evita arquivos muito grandes)
   - Alert history: Últimos 10 alertas (apenas para exibição recente)

2. **Atomicidade**: 
   - Operações de escrita são atômicas (arquivo é sobrescrito completamente)
   - Não há transações, mas isso é aceitável para uso single-user

3. **Backup**:
   - Arquivos podem ser facilmente copiados para backup
   - Formato JSON permite recuperação parcial mesmo se arquivo estiver corrompido

---

## Sistema de Alertas

### Arquitetura de Alertas

O sistema de alertas é dividido em múltiplos serviços especializados:

1. **AlertService**: Core do sistema, gerencia canais de notificação
2. **PriceAlertService**: Alertas baseados em preços de ativos
3. **Integration**: Alertas são disparados por vários componentes (ProfitManager, PositionManager, etc.)

### Tipos de Alertas

#### 1. Financial Alerts
- **Profit Threshold**: Alerta quando lucro atinge valor específico
- **Loss Threshold**: Alerta quando perda atinge valor específico
- **Percentage-based**: Alertas baseados em porcentagem do equity

#### 2. Position Alerts
- **New Position**: Nova posição aberta
- **Position Closed**: Posição fechada
- **All Positions Closed**: Todas as posições foram fechadas

#### 3. Margin Alerts
- **Margin Warning**: Nível de margem abaixo do threshold

#### 4. Price Alerts
- **Above/Below/Equals**: Preço atinge valor específico

### Fluxo de Disparo de Alertas

```
Evento ocorre (ex: novo lucro máximo)
   ↓
Componente (ex: ProfitManager) chama AlertService
   ↓
AlertService verifica se alerta já foi disparado (evita duplicatas)
   ↓
AlertService envia notificações via múltiplos canais:
   - Desktop notification
   - Sound alert
   - Email (se configurado)
   ↓
Alerta é adicionado ao histórico
```

### Prevenção de Duplicatas

- **Triggered Alerts Set**: Conjunto de IDs de alertas já disparados
- Reset automático quando condição deixa de ser verdadeira
- Time-based throttling para alguns tipos (ex: "all positions closed")

---

## Smart Money Concepts Integration

### Conceitos Implementados

#### 1. Order Blocks
Zonas onde grandes players (smart money) podem ter posições. Identificadas como últimas candles antes de movimentos significativos.

#### 2. Fair Value Gaps (FVG)
Gaps de preço que tendem a ser preenchidos. Identificados como candles onde o corpo não sobrepõe com candles adjacentes.

#### 3. Market Structure
Identificação de estrutura de mercado:
- **Bullish Structure**: Máximos e mínimos crescentes
- **Bearish Structure**: Máximos e mínimos decrescentes

#### 4. Premium/Discount Zones
Zonas baseadas em Fibonacci ou outras metodologias que indicam áreas de valor.

#### 5. Liquidity Zones
Zonas onde há concentração de stops (liquidez) que podem ser alvos de manipulação.

### Cálculo de Confluence Score

O confluence score (0-100) é calculado combinando múltiplos fatores:

```python
score = 0

# Order Block confluence
if order_block_aligned:
    score += 30

# Market Structure
if structure_aligned:
    score += 25

# Fair Value Gap
if fvg_present:
    score += 20

# Premium/Discount
if in_premium_zone:
    score += 15

# Liquidity
if liquidity_nearby:
    score += 10

# Total: 0-100
```

### Day Trading Mode

Quando habilitado, o sistema usa ATR (Average True Range) para cálculos dinâmicos:

- **Stop Loss**: `entry_price ± (ATR * sl_multiplier)`
- **Take Profit**: `entry_price ± (ATR * tp_multiplier)`

Isso adapta os níveis de SL/TP à volatilidade atual do mercado.

---

## Sistema de Backtesting e Otimização

### Arquitetura de Backtesting

```
BacktestService
   ↓
Itera sobre candles históricos
   ↓
Para cada candle:
   - SmartMoneyAutomation analisa
   - Gera sinais (se condições atendidas)
   - Executa trades simulados
   - Atualiza métricas
   ↓
Retorna BacktestResult com:
   - Total trades
   - Win rate
   - Profit factor
   - Drawdown
   - Lista de trades
```

### Métricas Calculadas

1. **Total Trades**: Número total de trades executados
2. **Winning Trades**: Trades com lucro positivo
3. **Losing Trades**: Trades com prejuízo
4. **Win Rate**: `(winning_trades / total_trades) * 100`
5. **Total Profit**: Soma de todos os lucros/prejuízos
6. **Profit Factor**: `total_profit_wins / abs(total_profit_losses)`
7. **Maximum Drawdown**: Maior queda desde um pico
8. **Average Win/Loss**: Média de lucros e perdas

### Otimização de Scores

O `ScoreOptimizer` testa múltiplos valores de confluence score:

```
Para cada score no range (min, max, step):
   1. Executa backtest completo com esse score
   2. Coleta métricas
   3. Compara com resultados anteriores
   4. Atualiza melhor resultado se necessário
   5. Chama result_callback para exibir resumo
```

**Critérios de Otimização**:
- Total Profit (padrão)
- Win Rate
- Profit Factor
- Custom (via função)

---

## Gerenciamento de Estado

### Session State (Streamlit)

O Streamlit usa `st.session_state` para manter estado entre reruns:

```python
# Inicialização (uma vez por sessão)
if 'mt5_service' not in st.session_state:
    st.session_state.mt5_service = MT5Service()
    st.session_state.mt5_service.initialize(...)
```

### Componentes Persistentes

- **Serviços**: MT5Service, PositionManager, ProfitManager, etc.
- **Configurações**: Carregadas via DataStorage na inicialização
- **Estado Temporário**: Resultados de backtest, sinais atuais, etc.

### Auto-Refresh Mechanism

**Problema**: Streamlit renderiza todas as tabs, então precisamos detectar qual está ativa.

**Solução Implementada**:
1. `render_overview_tab()` define `_overview_tab_marker = True`
2. Outras tabs não definem este marcador
3. No final de `main()`, verificamos se o marcador existe
4. Se existe E auto-refresh habilitado → `st.rerun()` após intervalo

**Limitação**: Como todas as tabs são renderizadas, o marcador sempre existirá. A solução atual funciona porque o refresh só ocorre se o marcador existir, mas idealmente precisaríamos de detecção mais robusta (possível com JavaScript no futuro).

---

## Interface do Usuário

### Design System

#### Cores e Temas
- Custom CSS injetado via `utils/theme.py`
- Cores consistentes para profit/loss (verde/vermelho)
- Indicadores visuais para status (conexão, alertas)

#### Componentes Reutilizáveis
- Formatters (`utils/formatters.py`): Formatação consistente de valores
- Components (`utils/components.py`): Componentes UI reutilizáveis (se houver)

### Organização de Tabs

Cada tab é uma função separada (`render_*_tab()`) que encapsula toda a lógica de renderização daquela seção.

**Vantagens**:
- Código organizado e fácil de navegar
- Fácil adicionar novas tabs
- Isolamento de lógica por funcionalidade

### Responsividade

Streamlit adapta automaticamente ao tamanho da tela, mas o layout "wide" é usado para aproveitar melhor o espaço em telas grandes.

---

## Considerações de Performance

### Otimizações Implementadas

1. **Cache de Dados SMC**:
   - `SmartMoneyService` cacheia cálculos recentes
   - Evita recálculo desnecessário quando mesmo símbolo/timeframe é solicitado

2. **Limites de Histórico**:
   - Profit history limitado a 1000 registros
   - Alert history limitado a 10 alertas
   - Previne crescimento infinito de arquivos

3. **Lazy Loading**:
   - Dados são carregados apenas quando necessário
   - Histórico completo só é carregado quando tab Performance é acessada

4. **Progress Callbacks**:
   - Operações longas (backtest, otimização) reportam progresso
   - UI permanece responsiva durante processamento

### Limitações Conhecidas

1. **Reruns do Streamlit**:
   - Cada interação do usuário causa rerun completo
   - Serviços são mantidos em session_state para evitar recriação

2. **Processamento de Candles**:
   - Backtests com muitos candles podem ser lentos
   - Progress callbacks mitigam percepção de lentidão

3. **Persistência JSON**:
   - Arquivos grandes podem ser lentos para ler/escrever
   - Mitigado por limites de histórico

---

## Extensibilidade

### Adicionar Novo Tipo de Alerta

1. Adicionar método em `AlertService`:
```python
def alert_custom_event(self, data):
    title = "Custom Alert"
    message = f"Event: {data}"
    self.send_desktop_notification(title, message)
    self._add_to_history({...})
```

2. Chamar de componente relevante quando evento ocorre

### Adicionar Novo Indicador SMC

1. Adicionar método em `SmartMoneyService`:
```python
def calculate_new_indicator(self, candles_df):
    # Lógica de cálculo
    return indicator_data
```

2. Integrar em `SmartMoneyAutomation` se necessário para sinais

### Adicionar Nova Aba

1. Criar função `render_new_tab()` em `app.py`
2. Adicionar tab em `main()`:
```python
tab1, tab2, ..., tab7 = st.tabs([..., "New Tab"])
with tab7:
    render_new_tab()
```

### Adicionar Novo Canal de Notificação

1. Adicionar método em `AlertService`:
```python
def send_custom_notification(self, title, message):
    # Implementação específica
    pass
```

2. Integrar em métodos de alerta existentes

---

## Conclusão

Esta arquitetura foi projetada com os seguintes princípios em mente:

1. **Simplicidade**: Evita over-engineering, usa soluções simples quando suficiente
2. **Manutenibilidade**: Código organizado e bem separado facilita manutenção
3. **Extensibilidade**: Estrutura permite adicionar novas funcionalidades facilmente
4. **Testabilidade**: Separação de responsabilidades facilita testes unitários
5. **Performance**: Otimizações onde necessário, sem prematura otimização

O sistema é adequado para uso pessoal/profissional de trading, oferecendo funcionalidades avançadas mantendo simplicidade operacional.

---

## Referências

- [Streamlit Documentation](https://docs.streamlit.io/)
- [MetaTrader 5 Python API](https://www.mql5.com/en/docs/integration/python_metatrader5)
- [Smart Money Concepts](https://www.smc-trading.com/) (referência conceitual)
- [Plotly Python](https://plotly.com/python/)
- [Pandas Documentation](https://pandas.pydata.org/docs/)

---

**Versão**: 1.0  
**Última Atualização**: 2024  
**Autor**: Sistema de Documentação Automática


