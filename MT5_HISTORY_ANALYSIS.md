# Análise das Capacidades do MetaTrader5 para Histórico de Operações

## Métodos Disponíveis na Biblioteca MetaTrader5

A biblioteca MetaTrader5 Python oferece os seguintes métodos para acessar histórico de operações:

### 1. `history_deals_get(date_from, date_to, group="*")`
- **Função**: Obtém histórico de deals (operações executadas) em um período
- **Parâmetros**:
  - `date_from`: Data/hora inicial (datetime)
  - `date_to`: Data/hora final (datetime)  
  - `group`: Filtro por grupo de símbolos (opcional, "*" = todos)
- **Retorna**: Lista de objetos Deal (negociações executadas)
- **Dados incluídos**: 
  - Ticket do deal
  - Ticket da ordem/posição
  - Símbolo
  - Tipo (compra/venda)
  - Volume
  - Preço
  - Lucro
  - Comissão
  - Swap
  - Data/hora
  - Razão do deal (abertura/fechamento de posição, etc.)

### 2. `history_orders_get(date_from, date_to, group="*")`
- **Função**: Obtém histórico de ordens em um período
- **Parâmetros**: Mesmos que `history_deals_get`
- **Retorna**: Lista de objetos Order (ordens executadas)
- **Dados incluídos**:
  - Ticket da ordem
  - Símbolo
  - Tipo de ordem
  - Volume inicial e atual
  - Preço
  - Data/hora
  - Estado da ordem

## Dados Disponíveis para Análise

Com esses métodos, é possível calcular:

### Lucro Diário/Semanal/Mensal
- Filtrar deals por período (date_from, date_to)
- Somar lucros de deals de fechamento de posição
- Agrupar por dia/semana/mês

### Métricas de Performance
- **Total de Trades**: Contar deals de fechamento
- **Trades Vencedores vs Perdedores**: Separar por lucro positivo/negativo
- **Win Rate**: % de trades lucrativos
- **Lucro Médio**: Lucro total / número de trades
- **Maior Lucro**: Máximo lucro por trade
- **Maior Perda**: Mínimo lucro por trade
- **Profit Factor**: Lucro total / Perda total (em valor absoluto)

### Drawdown
- Calcular equity ao longo do tempo baseado no histórico
- Identificar períodos de declínio do equity
- Calcular drawdown máximo e drawdown relativo

## Implementação Sugerida

### Estrutura de Serviço

```python
class HistoryService:
    """Service for retrieving and analyzing trading history"""
    
    def get_deals(self, date_from: datetime, date_to: datetime, symbol: str = "*"):
        """Get deals history from MT5"""
        deals = mt5.history_deals_get(date_from, date_to, group=symbol)
        return deals
    
    def get_closed_trades(self, date_from: datetime, date_to: datetime):
        """Get only closed position deals (entry + exit pairs)"""
        deals = self.get_deals(date_from, date_to)
        # Filter and pair entry/exit deals
        return closed_trades
    
    def calculate_daily_profit(self, date_from: datetime, date_to: datetime):
        """Calculate profit grouped by day"""
        closed_trades = self.get_closed_trades(date_from, date_to)
        # Group by date and sum profit
        return daily_profits
    
    def calculate_drawdown(self, date_from: datetime, date_to: datetime):
        """Calculate drawdown metrics"""
        deals = self.get_deals(date_from, date_to)
        # Calculate equity curve and drawdown
        return drawdown_data
```

### Integração com Dashboard

1. **Nova Seção no Dashboard**: "Histórico de Trading"
   - Filtros de período (diário, semanal, mensal, personalizado)
   - Seleção de símbolo (opcional)

2. **Gráficos Sugeridos**:
   - Equity Curve (curva de equity ao longo do tempo)
   - Profit/Loss por Período (gráfico de barras)
   - Drawdown Chart (gráfico de drawdown)
   - Distribuição de Lucros/Perdas (histograma)
   - Win Rate ao Longo do Tempo (linha)

3. **Tabelas**:
   - Resumo de Trades (todos os trades fechados)
   - Estatísticas por Período
   - Top Trades (melhores e piores)

## Limitações e Considerações

1. **Disponibilidade de Dados**: 
   - Depende do histórico mantido pela corretora/MT5
   - Períodos muito antigos podem não estar disponíveis

2. **Performance**:
   - Queries em períodos muito longos podem ser lentas
   - Considere cachear dados processados

3. **Cálculo de Drawdown**:
   - Requer calcular equity ao longo do tempo
   - Precisa considerar balance inicial e todos os deals

## Próximos Passos

1. Implementar `HistoryService` no projeto
2. Adicionar métodos para calcular métricas
3. Criar visualizações no dashboard
4. Integrar com o sistema de persistência existente

