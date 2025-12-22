"""Smart Money Visualizer - Chart creation for Smart Money Concepts (LuxAlgo style)"""
import plotly.graph_objects as go
import pandas as pd
from typing import Dict, List, Optional
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

# LuxAlgo color scheme
LUXALGO_GREEN = '#089981'      # Bullish
LUXALGO_RED = '#F23645'        # Bearish
LUXALGO_BLUE = '#2157f3'       # Neutral/Info
LUXALGO_GRAY = '#878b94'       # Monochrome
MONO_BULLISH = '#b2b5be'
MONO_BEARISH = '#5d606b'


class SmartMoneyVisualizer:
    """Visualizer for Smart Money Concepts charts"""
    
    def __init__(self):
        """Initialize SmartMoneyVisualizer"""
        pass
    
    def create_chart(self, df: pd.DataFrame, smart_money_data: Dict,
                    show_structure: bool = True,
                    show_order_blocks: bool = True,
                    show_fair_value_gaps: bool = True,
                    show_premium_discount: bool = True,
                    historical_signals: Optional[List[Dict]] = None,
                    price_alerts: Optional[List[Dict]] = None) -> go.Figure:
        """Create a Plotly chart with Smart Money Concepts
        
        Args:
            df: DataFrame with OHLCV data
            smart_money_data: Dictionary with Smart Money data (structures, order blocks, etc.)
            show_structure: Whether to show structure lines
            show_order_blocks: Whether to show order blocks
            show_fair_value_gaps: Whether to show FVGs
            show_premium_discount: Whether to show premium/discount zones
            historical_signals: List of historical signals to display
            price_alerts: List of active price alerts to display
            
        Returns:
            Plotly Figure object
        """
        if df is None or df.empty:
            # Return empty figure
            fig = go.Figure()
            fig.add_annotation(
                text="No data available",
                xref="paper", yref="paper",
                x=0.5, y=0.5,
                showarrow=False
            )
            return fig
        
        # Create base candlestick chart with dark theme
        fig = go.Figure(data=[
            go.Candlestick(
                x=df.index if hasattr(df.index, 'tolist') else range(len(df)),
                open=df['open'],
                high=df['high'],
                low=df['low'],
                close=df['close'],
                name='Price',
                increasing_line_color=LUXALGO_GREEN,
                decreasing_line_color=LUXALGO_RED,
                increasing_fillcolor=LUXALGO_GREEN,
                decreasing_fillcolor=LUXALGO_RED
            )
        ])
        
        # Add structure lines if enabled (LuxAlgo style: solid for swing, dashed for internal)
        if show_structure:
            try:
                # Swing structures (solid lines)
                swing_structure = smart_money_data.get('swing_structure', {})
                swing_structures = swing_structure.get('structures', []) if isinstance(swing_structure, dict) else []
                
                for struct in swing_structures[-20:]:  # Last 20 structures
                    if struct:
                        # Handle both dict and object types
                        if isinstance(struct, dict):
                            pivot_obj = struct.get('pivot', {})
                            if isinstance(pivot_obj, dict):
                                pivot_price = pivot_obj.get('price', 0)
                                pivot_time = pivot_obj.get('time')
                                pivot_bar_index = pivot_obj.get('bar_index', 0)
                            else:
                                pivot_price = 0
                                pivot_time = None
                                pivot_bar_index = 0
                            struct_type = struct.get('type', '')
                            bias = struct.get('bias', 0)
                        else:
                            if hasattr(struct, 'pivot') and struct.pivot:
                                pivot_price = getattr(struct.pivot, 'price', 0)
                                pivot_time = getattr(struct.pivot, 'time', None)
                                pivot_bar_index = getattr(struct.pivot, 'bar_index', 0)
                            else:
                                pivot_price = 0
                                pivot_time = None
                                pivot_bar_index = 0
                            struct_type = getattr(struct, 'type', '')
                            bias = getattr(struct, 'bias', 0)
                        
                        if pivot_price > 0:
                            # Convert time/bar_index to actual dataframe index
                            try:
                                if pivot_bar_index > 0 and pivot_bar_index < len(df):
                                    # Use bar_index if available and valid
                                    x0 = pivot_bar_index
                                elif 'time' in df.columns and pivot_time:
                                    # Try to find by time
                                    try:
                                        if hasattr(pivot_time, 'timestamp'):
                                            # Compare timestamps
                                            x0_idx = [i for i, t in enumerate(df['time']) if hasattr(t, 'timestamp') and abs(t.timestamp() - pivot_time.timestamp()) < 3600]
                                            x0 = x0_idx[0] if x0_idx else len(df) - 20
                                        else:
                                            x0_idx = df[df['time'] == pivot_time].index
                                            x0 = x0_idx[0] if len(x0_idx) > 0 else len(df) - 20
                                    except:
                                        x0 = len(df) - 20
                                else:
                                    # Default: recent bar
                                    x0 = max(0, len(df) - 20)
                            except:
                                x0 = max(0, len(df) - 20)
                            
                            x1 = len(df) - 1  # Extend to current bar
                            
                            # Color based on bias (bullish = green, bearish = red)
                            line_color = LUXALGO_GREEN if (bias == 1 or bias == 'BULLISH') else LUXALGO_RED
                            
                            # Add horizontal line (solid for swing structure)
                            fig.add_shape(
                                type="line",
                                x0=x0, x1=x1,
                                y0=pivot_price, y1=pivot_price,
                                line=dict(color=line_color, width=1.5, dash="solid"),
                                layer="below"
                            )
                            
                            # Add label (BOS or CHoCH) at midpoint
                            mid_x = (x0 + x1) / 2
                            label_text = struct_type if struct_type else ("BOS" if bias == 1 else "BOS")
                            label_color = line_color
                            
                            fig.add_annotation(
                                x=mid_x,
                                y=pivot_price,
                                text=label_text,
                                showarrow=False,
                                font=dict(color=label_color, size=10),
                                bgcolor="rgba(0,0,0,0)",
                                bordercolor=label_color,
                                borderwidth=1,
                                borderpad=2,
                                xref="x",
                                yref="y"
                            )
                
                # Internal structures (dashed lines)
                internal_structure = smart_money_data.get('internal_structure', {})
                internal_structures = internal_structure.get('structures', []) if isinstance(internal_structure, dict) else []
                
                for struct in internal_structures[-10:]:  # Last 10 internal structures
                    if struct:
                        if isinstance(struct, dict):
                            pivot_obj = struct.get('pivot', {})
                            if isinstance(pivot_obj, dict):
                                pivot_price = pivot_obj.get('price', 0)
                                pivot_time = pivot_obj.get('time')
                                pivot_bar_index = pivot_obj.get('bar_index', 0)
                            else:
                                pivot_price = 0
                                pivot_time = None
                                pivot_bar_index = 0
                            struct_type = struct.get('type', '')
                            bias = struct.get('bias', 0)
                        else:
                            if hasattr(struct, 'pivot') and struct.pivot:
                                pivot_price = getattr(struct.pivot, 'price', 0)
                                pivot_time = getattr(struct.pivot, 'time', None)
                                pivot_bar_index = getattr(struct.pivot, 'bar_index', 0)
                            else:
                                pivot_price = 0
                                pivot_time = None
                                pivot_bar_index = 0
                            struct_type = getattr(struct, 'type', '')
                            bias = getattr(struct, 'bias', 0)
                        
                        if pivot_price > 0:
                            # Convert time/bar_index to actual dataframe index
                            try:
                                if pivot_bar_index > 0 and pivot_bar_index < len(df):
                                    x0 = pivot_bar_index
                                elif 'time' in df.columns and pivot_time:
                                    try:
                                        if hasattr(pivot_time, 'timestamp'):
                                            x0_idx = [i for i, t in enumerate(df['time']) if hasattr(t, 'timestamp') and abs(t.timestamp() - pivot_time.timestamp()) < 3600]
                                            x0 = x0_idx[0] if x0_idx else len(df) - 10
                                        else:
                                            x0_idx = df[df['time'] == pivot_time].index
                                            x0 = x0_idx[0] if len(x0_idx) > 0 else len(df) - 10
                                    except:
                                        x0 = max(0, len(df) - 10)
                                else:
                                    x0 = max(0, len(df) - 10)
                            except:
                                x0 = max(0, len(df) - 10)
                            
                            x1 = len(df) - 1
                            
                            line_color = LUXALGO_GREEN if (bias == 1 or bias == 'BULLISH') else LUXALGO_RED
                            
                            # Add dashed line for internal structure
                            fig.add_shape(
                                type="line",
                                x0=x0, x1=x1,
                                y0=pivot_price, y1=pivot_price,
                                line=dict(color=line_color, width=1, dash="dash"),
                                layer="below",
                                opacity=0.7
                            )
                            
                            # Add small label for internal structure
                            mid_x = (x0 + x1) / 2
                            label_text = struct_type if struct_type else "BOS"
                            
                            fig.add_annotation(
                                x=mid_x,
                                y=pivot_price,
                                text=label_text,
                                showarrow=False,
                                font=dict(color=line_color, size=8),
                                bgcolor="rgba(0,0,0,0)",
                                xref="x",
                                yref="y",
                                opacity=0.7
                            )
                            
            except Exception as e:
                logger.debug(f"Error adding structure lines: {e}", exc_info=True)
        
        # Add order blocks if enabled
        if show_order_blocks:
            try:
                # Order blocks are returned as 'swing_order_blocks' and 'internal_order_blocks'
                swing_obs = smart_money_data.get('swing_order_blocks', [])
                for ob in swing_obs[:20]:  # Limit to last 20
                    if ob:
                        # Handle both dict and object types
                        if isinstance(ob, dict):
                            mitigated = ob.get('mitigated', False)
                            ob_time = ob.get('time')
                            ob_low = ob.get('low', 0)
                            ob_high = ob.get('high', 0)
                            bias = ob.get('bias', 0)
                        else:
                            mitigated = getattr(ob, 'mitigated', False)
                            ob_time = getattr(ob, 'time', None)
                            ob_low = getattr(ob, 'low', 0)
                            ob_high = getattr(ob, 'high', 0)
                            bias = getattr(ob, 'bias', 0)
                        
                        if not mitigated:
                            # Convert time to timestamp for x-axis
                            if ob_time:
                                if hasattr(ob_time, 'timestamp'):
                                    x_pos = ob_time.timestamp()
                                elif isinstance(ob_time, str):
                                    from datetime import datetime
                                    try:
                                        x_pos = datetime.fromisoformat(ob_time).timestamp()
                                    except:
                                        x_pos = 0
                                else:
                                    x_pos = 0
                            else:
                                x_pos = 0
                            
                            # Add rectangle for order block (LuxAlgo style: colored boxes)
                            bias_val = 1 if (bias == 1 or bias == 'BULLISH' or (hasattr(bias, 'name') and bias.name == 'BULLISH')) else -1
                            
                            # LuxAlgo colors for order blocks
                            if bias_val == 1:
                                ob_color = '#3179f5'  # Blue for bullish OB
                            else:
                                ob_color = '#f77c80'  # Red for bearish OB
                            
                            # Find x positions in dataframe
                            try:
                                if 'time' in df.columns and ob_time:
                                    if hasattr(ob_time, 'timestamp'):
                                        x0_idx = df[df['time'].apply(lambda x: hasattr(x, 'timestamp') and x.timestamp() == ob_time.timestamp() if x else False)].index
                                        x0 = x0_idx[0] if len(x0_idx) > 0 else len(df) - 20
                                    else:
                                        x0_idx = df[df['time'] == ob_time].index
                                        x0 = x0_idx[0] if len(x0_idx) > 0 else len(df) - 20
                                else:
                                    x0 = len(df) - 20
                            except:
                                x0 = len(df) - 20
                            
                            x1 = len(df) - 1  # Extend to right
                            
                            fig.add_shape(
                                type="rect",
                                x0=x0, x1=x1,
                                y0=ob_low, y1=ob_high,
                                fillcolor=ob_color,
                                opacity=0.15,
                                line=dict(color=ob_color, width=1),
                                layer="below"
                            )
            except Exception as e:
                logger.debug(f"Error adding order blocks: {e}")
        
        # Add Fair Value Gaps if enabled
        if show_fair_value_gaps and 'fair_value_gaps' in smart_money_data:
            try:
                fvgs = smart_money_data.get('fair_value_gaps', [])
                for fvg in fvgs[:20]:  # Limit to last 20
                    if fvg:
                        # Handle both dict and object types
                        if isinstance(fvg, dict):
                            mitigated = fvg.get('mitigated', False)
                            fvg_time = fvg.get('time')
                            fvg_bottom = fvg.get('bottom', 0)
                            fvg_top = fvg.get('top', 0)
                            bias = fvg.get('bias', 0)
                        else:
                            mitigated = getattr(fvg, 'mitigated', False)
                            fvg_time = getattr(fvg, 'time', None)
                            fvg_bottom = getattr(fvg, 'bottom', 0)
                            fvg_top = getattr(fvg, 'top', 0)
                            bias = getattr(fvg, 'bias', 0)
                        
                        if not mitigated:
                            # Convert time to timestamp for x-axis
                            if fvg_time:
                                if hasattr(fvg_time, 'timestamp'):
                                    x_pos = fvg_time.timestamp()
                                elif isinstance(fvg_time, str):
                                    from datetime import datetime
                                    try:
                                        x_pos = datetime.fromisoformat(fvg_time).timestamp()
                                    except:
                                        x_pos = 0
                                else:
                                    x_pos = 0
                            else:
                                x_pos = 0
                            
                            bias_val = 1 if (bias == 1 or bias == 'BULLISH' or (hasattr(bias, 'name') and bias.name == 'BULLISH')) else -1
                            
                            # LuxAlgo colors for FVGs
                            fvg_color = '#00ff68' if bias_val == 1 else '#ff0008'  # Bright green/red
                            
                            # Find x positions
                            try:
                                if 'time' in df.columns and fvg_time:
                                    if hasattr(fvg_time, 'timestamp'):
                                        x0_idx = df[df['time'].apply(lambda x: hasattr(x, 'timestamp') and x.timestamp() == fvg_time.timestamp() if x else False)].index
                                        x0 = x0_idx[0] if len(x0_idx) > 0 else len(df) - 20
                                    else:
                                        x0_idx = df[df['time'] == fvg_time].index
                                        x0 = x0_idx[0] if len(x0_idx) > 0 else len(df) - 20
                                else:
                                    x0 = len(df) - 20
                            except:
                                x0 = len(df) - 20
                            
                            x1 = len(df) - 1
                            
                            fig.add_shape(
                                type="rect",
                                x0=x0, x1=x1,
                                y0=fvg_bottom, y1=fvg_top,
                                fillcolor=fvg_color,
                                opacity=0.2,
                                line=dict(color=fvg_color, width=1),
                                layer="below"
                            )
            except Exception as e:
                logger.debug(f"Error adding fair value gaps: {e}")
        
        # Add premium/discount zones if enabled
        if show_premium_discount:
            zones = smart_money_data.get('premium_discount_zones', {})
            if zones:
                # Premium zone
                if 'premium' in zones:
                    premium = zones['premium']
                    fig.add_shape(
                        type="rect",
                        xref="paper",
                        x0=0, x1=1,
                        y0=premium.get('bottom', 0),
                        y1=premium.get('top', 0),
                        fillcolor="red",
                        opacity=0.1,
                        line_width=0,
                    )
                    fig.add_annotation(
                        xref="paper", x=0.02,
                        y=premium.get('top', 0),
                        text="Premium",
                        showarrow=False,
                        font=dict(color="red")
                    )
                
                # Discount zone
                if 'discount' in zones:
                    discount = zones['discount']
                    fig.add_shape(
                        type="rect",
                        xref="paper",
                        x0=0, x1=1,
                        y0=discount.get('bottom', 0),
                        y1=discount.get('top', 0),
                        fillcolor="green",
                        opacity=0.1,
                        line_width=0,
                    )
                    fig.add_annotation(
                        xref="paper", x=0.02,
                        y=discount.get('bottom', 0),
                        text="Discount",
                        showarrow=False,
                        font=dict(color="green")
                    )
        
        # Add historical signals if provided
        if historical_signals:
            for signal in historical_signals[-50:]:  # Last 50 signals
                entry_price = signal.get('entry_price')
                action = signal.get('action', '')
                timestamp = signal.get('timestamp')
                
                if entry_price and timestamp:
                    # Map timestamp to index or display directly if x is time
                    marker_color = LUXALGO_GREEN if action == 'BUY' else LUXALGO_RED
                    marker_symbol = 'triangle-up' if action == 'BUY' else 'triangle-down'
                    
                    # Add scatter point for signal
                    fig.add_trace(go.Scatter(
                        x=[timestamp],
                        y=[entry_price],
                        mode='markers',
                        marker=dict(
                            color='black',
                            line=dict(color=marker_color, width=2),
                            size=12,
                            symbol=marker_symbol
                        ),
                        name=f"{action} Signal",
                        hoverinfo='text',
                        hovertext=f"{action} Signal @ {entry_price:.5f}\n{timestamp}",
                        showlegend=False
                    ))
        
        # Add active price alerts
        if price_alerts:
            for alert in price_alerts:
                price = alert.get('price', 0)
                condition = alert.get('condition', 'cross')
                
                if price > 0:
                    # Color coding: Above (Alta) = Green, Below (Baixa) = Red, Others = Blue
                    if condition == 'above':
                        color = LUXALGO_GREEN
                        label = f"ALTA: {price:.5f}"
                    elif condition == 'below':
                        color = LUXALGO_RED
                        label = f"BAIXA: {price:.5f}"
                    else:
                        color = LUXALGO_BLUE
                        label = f"ALERTA: {price:.5f}"
                    
                    fig.add_shape(
                        type="line",
                        xref="paper", x0=0, x1=1,
                        yref="y", y0=price, y1=price,
                        line=dict(color=color, width=1.5, dash="dashdot"),
                        opacity=0.7
                    )
                    fig.add_annotation(
                        xref="paper", x=0.98,
                        yref="y", y=price,
                        text=label,
                        showarrow=False,
                        font=dict(color=color, size=11, family="Arial Black"),
                        bgcolor="rgba(0, 0, 0, 0.7)",
                        bordercolor=color,
                        borderwidth=1,
                        xanchor="right",
                        yanchor="bottom"
                    )

        
        # Update layout with dark theme (LuxAlgo style)
        fig.update_layout(
            title="Smart Money Concepts",
            xaxis_title="Time",
            yaxis_title="Price",
            height=600,
            showlegend=False,
            xaxis_rangeslider_visible=False,
            template="plotly_dark",
            plot_bgcolor='rgb(30, 30, 30)',
            paper_bgcolor='rgb(20, 20, 20)',
            font=dict(color='white'),
            xaxis=dict(
                gridcolor='rgba(128, 128, 128, 0.2)',
                showgrid=True
            ),
            yaxis=dict(
                gridcolor='rgba(128, 128, 128, 0.2)',
                showgrid=True
            )
        )
        
        return fig

