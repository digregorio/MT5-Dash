"""Smart Money Visualizer - Render Smart Money Concepts on Plotly charts"""
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import pandas as pd
import numpy as np
from typing import Dict, List, Optional
import logging

logger = logging.getLogger(__name__)

# Color constants
GREEN = "#089981"
RED = "#F23645"
BLUE = "#2157f3"
GRAY = "#878b94"
MONO_BULLISH = "#b2b5be"
MONO_BEARISH = "#5d606b"


class SmartMoneyVisualizer:
    """Visualizer for Smart Money Concepts indicators on Plotly charts"""
    
    def __init__(self, style: str = "colored"):
        """Initialize SmartMoneyVisualizer
        
        Args:
            style: "colored" or "monochrome"
        """
        self.style = style
        
        # Color scheme
        if style == "monochrome":
            self.bullish_color = MONO_BULLISH
            self.bearish_color = MONO_BEARISH
            self.fvg_bullish = f"rgba(178, 181, 190, 0.3)"  # Semi-transparent
            self.fvg_bearish = f"rgba(93, 96, 107, 0.3)"
            self.ob_bullish = f"rgba(178, 181, 190, 0.2)"
            self.ob_bearish = f"rgba(93, 96, 107, 0.2)"
        else:
            self.bullish_color = GREEN
            self.bearish_color = RED
            self.fvg_bullish = f"rgba(0, 255, 104, 0.3)"  # Green semi-transparent
            self.fvg_bearish = f"rgba(255, 0, 8, 0.3)"  # Red semi-transparent
            self.ob_bullish = f"rgba(49, 121, 245, 0.2)"  # Blue semi-transparent
            self.ob_bearish = f"rgba(247, 124, 128, 0.2)"  # Pink semi-transparent
    
    def create_chart(self, df: pd.DataFrame, smart_money_data: Dict,
                    show_structure: bool = True,
                    show_order_blocks: bool = True,
                    show_fair_value_gaps: bool = True,
                    show_premium_discount: bool = True,
                    historical_signals: Optional[List[Dict]] = None) -> go.Figure:
        """Create a candlestick chart with Smart Money overlays
        
        Args:
            df: DataFrame with OHLCV data
            smart_money_data: Dict with Smart Money calculated data
            show_structure: Show structure lines and labels
            show_order_blocks: Show order blocks
            show_fair_value_gaps: Show Fair Value Gaps
            show_premium_discount: Show premium/discount zones
            historical_signals: Optional list of historical signal dicts to display on chart
            
        Returns:
            Plotly Figure with all Smart Money elements
        """
        if df.empty:
            return go.Figure()
        
        # Create candlestick chart
        fig = go.Figure()
        
        # Add candlesticks
        fig.add_trace(go.Candlestick(
            x=df['time'],
            open=df['open'],
            high=df['high'],
            low=df['low'],
            close=df['close'],
            name="Price"
        ))
        
        # Add structure lines
        if show_structure:
            self._add_structure_lines(fig, df, smart_money_data)
            self._add_structure_labels(fig, df, smart_money_data)
        
        # Add order blocks
        if show_order_blocks:
            self._add_order_blocks(fig, df, smart_money_data)
        
        # Add Fair Value Gaps
        if show_fair_value_gaps:
            self._add_fair_value_gaps(fig, df, smart_money_data)
        
        # Add Premium/Discount zones
        if show_premium_discount:
            self._add_premium_discount_zones(fig, df, smart_money_data)
            # Add Strong High/Low labels
            self._add_strong_high_low_labels(fig, df, smart_money_data)
        
        # Add historical signals markers
        if historical_signals:
            self._add_historical_signals(fig, df, historical_signals)
        
        # Calculate dynamic y-axis range based on data
        price_min = df['low'].min()
        price_max = df['high'].max()
        price_range = price_max - price_min
        # Add 5% padding above and below
        y_min = price_min - (price_range * 0.05)
        y_max = price_max + (price_range * 0.05)
        
        # Update layout
        symbol = smart_money_data.get('symbol', '')
        timeframe = smart_money_data.get('timeframe', '')
        
        fig.update_layout(
            title=f"{symbol} - Smart Money Analysis ({timeframe})",
            xaxis_title="Time",
            yaxis_title="Price",
            height=800,
            xaxis_rangeslider_visible=False,
            template="plotly_white",
            hovermode='x unified',
            showlegend=True,
            yaxis=dict(
                range=[y_min, y_max],
                autorange=False
            )
        )
        
        return fig
    
    def _add_structure_lines(self, fig: go.Figure, df: pd.DataFrame, 
                            smart_money_data: Dict):
        """Add structure lines (BOS/CHoCH) to chart
        
        Args:
            fig: Plotly Figure
            df: DataFrame with OHLCV data
            smart_money_data: Smart Money data
        """
        # Swing structure lines
        swing_structure = smart_money_data.get('swing_structure', {})
        pivot_high = swing_structure.get('pivot_high', {})
        pivot_low = swing_structure.get('pivot_low', {})
        
        if pivot_high.get('price', 0) > 0:
            # Draw horizontal line at pivot high
            fig.add_hline(
                y=pivot_high['price'],
                line_dash="solid",
                line_color=self.bearish_color,
                line_width=2,
                opacity=0.7,
                annotation_text="Swing High",
                annotation_position="right"
            )
        
        if pivot_low.get('price', 0) > 0:
            # Draw horizontal line at pivot low
            fig.add_hline(
                y=pivot_low['price'],
                line_dash="solid",
                line_color=self.bullish_color,
                line_width=2,
                opacity=0.7,
                annotation_text="Swing Low",
                annotation_position="right"
            )
        
        # Internal structure lines (dashed)
        internal_structure = smart_money_data.get('internal_structure', {})
        int_pivot_high = internal_structure.get('pivot_high', {})
        int_pivot_low = internal_structure.get('pivot_low', {})
        
        if int_pivot_high.get('price', 0) > 0:
            fig.add_hline(
                y=int_pivot_high['price'],
                line_dash="dash",
                line_color=self.bearish_color,
                line_width=1,
                opacity=0.5,
                annotation_text="Internal High",
                annotation_position="right"
            )
        
        if int_pivot_low.get('price', 0) > 0:
            fig.add_hline(
                y=int_pivot_low['price'],
                line_dash="dash",
                line_color=self.bullish_color,
                line_width=1,
                opacity=0.5,
                annotation_text="Internal Low",
                annotation_position="right"
            )
    
    def _add_structure_labels(self, fig: go.Figure, df: pd.DataFrame,
                             smart_money_data: Dict):
        """Add structure labels (BOS/CHoCH) to chart
        
        Args:
            fig: Plotly Figure
            df: DataFrame with OHLCV data
            smart_money_data: Smart Money data
        """
        # Swing structures
        swing_structure = smart_money_data.get('swing_structure', {})
        structures = swing_structure.get('structures', [])
        
        for struct in structures[-5:]:  # Last 5 structures
            struct_type = struct.get('type', '')
            price = struct.get('price', 0)
            time = struct.get('time')
            bias = struct.get('bias', 'NEUTRAL')
            
            if price > 0 and time:
                # Find closest time in dataframe
                time_diff = (df['time'] - pd.to_datetime(time)).abs()
                closest_idx = time_diff.idxmin()
                
                color = self.bullish_color if bias == 'BULLISH' else self.bearish_color
                
                fig.add_annotation(
                    x=df.iloc[closest_idx]['time'],
                    y=price,
                    text=struct_type,
                    showarrow=True,
                    arrowhead=2,
                    arrowsize=1,
                    arrowwidth=2,
                    arrowcolor=color,
                    font=dict(color=color, size=10, family="Arial Black"),
                    bgcolor="white",
                    bordercolor=color,
                    borderwidth=1,
                    yshift=20 if bias == 'BULLISH' else -20
                )
        
        # Internal structures (smaller labels)
        internal_structure = smart_money_data.get('internal_structure', {})
        int_structures = internal_structure.get('structures', [])
        
        for struct in int_structures[-3:]:  # Last 3 internal structures
            struct_type = struct.get('type', '')
            price = struct.get('price', 0)
            time = struct.get('time')
            bias = struct.get('bias', 'NEUTRAL')
            
            if price > 0 and time:
                time_diff = (df['time'] - pd.to_datetime(time)).abs()
                closest_idx = time_diff.idxmin()
                
                color = self.bullish_color if bias == 'BULLISH' else self.bearish_color
                
                fig.add_annotation(
                    x=df.iloc[closest_idx]['time'],
                    y=price,
                    text=f"i{struct_type}",
                    showarrow=True,
                    arrowhead=1,
                    arrowsize=0.5,
                    arrowwidth=1,
                    arrowcolor=color,
                    font=dict(color=color, size=8),
                    bgcolor="white",
                    bordercolor=color,
                    borderwidth=1,
                    opacity=0.7,
                    yshift=15 if bias == 'BULLISH' else -15
                )
    
    def _add_order_blocks(self, fig: go.Figure, df: pd.DataFrame,
                         smart_money_data: Dict):
        """Add order blocks as shaded rectangles
        
        Args:
            fig: Plotly Figure
            df: DataFrame with OHLCV data
            smart_money_data: Smart Money data
        """
        # Swing order blocks
        swing_obs = smart_money_data.get('swing_order_blocks', [])
        
        for ob in swing_obs[:10]:  # Last 10 order blocks
            if ob.get('mitigated', False):
                continue  # Skip mitigated order blocks
            
            high = ob.get('high', 0)
            low = ob.get('low', 0)
            time = ob.get('time')
            bias = ob.get('bias', 'NEUTRAL')
            
            if high > 0 and low > 0 and time:
                color = self.ob_bullish if bias == 'BULLISH' else self.ob_bearish
                
                # Find time in dataframe
                time_diff = (df['time'] - pd.to_datetime(time)).abs()
                closest_idx = time_diff.idxmin()
                
                if closest_idx < len(df):
                    start_time = df.iloc[closest_idx]['time']
                    end_time = df.iloc[-1]['time']  # Extend to current time
                    
                    # Use border for better visibility (like TradingView)
                    border_color = self.bullish_color if bias == 'BULLISH' else self.bearish_color
                    fig.add_shape(
                        type="rect",
                        x0=start_time,
                        x1=end_time,
                        y0=low,
                        y1=high,
                        fillcolor=color,
                        line=dict(width=1, color=border_color, dash="dot"),
                        layer="below",
                        opacity=0.25  # Slightly more visible
                    )
        
        # Internal order blocks (lighter)
        internal_obs = smart_money_data.get('internal_order_blocks', [])
        
        for ob in internal_obs[:5]:  # Last 5 internal order blocks
            if ob.get('mitigated', False):
                continue
            
            high = ob.get('high', 0)
            low = ob.get('low', 0)
            time = ob.get('time')
            bias = ob.get('bias', 'NEUTRAL')
            
            if high > 0 and low > 0 and time:
                color = self.ob_bullish if bias == 'BULLISH' else self.ob_bearish
                
                time_diff = (df['time'] - pd.to_datetime(time)).abs()
                closest_idx = time_diff.idxmin()
                
                if closest_idx < len(df):
                    start_time = df.iloc[closest_idx]['time']
                    end_time = df.iloc[-1]['time']
                    
                    fig.add_shape(
                        type="rect",
                        x0=start_time,
                        x1=end_time,
                        y0=low,
                        y1=high,
                        fillcolor=color,
                        line=dict(width=0),
                        layer="below",
                        opacity=0.15
                    )
    
    def _add_fair_value_gaps(self, fig: go.Figure, df: pd.DataFrame,
                            smart_money_data: Dict):
        """Add Fair Value Gaps as shaded rectangles
        
        Args:
            fig: Plotly Figure
            df: DataFrame with OHLCV data
            smart_money_data: Smart Money data
        """
        fvgs = smart_money_data.get('fair_value_gaps', [])
        
        for fvg in fvgs[:20]:  # Last 20 FVGs
            if fvg.get('mitigated', False):
                continue  # Skip mitigated FVGs
            
            top = fvg.get('top', 0)
            bottom = fvg.get('bottom', 0)
            time = fvg.get('time')
            bias = fvg.get('bias', 'NEUTRAL')
            
            if top > 0 and bottom > 0 and top > bottom and time:
                color = self.fvg_bullish if bias == 'BULLISH' else self.fvg_bearish
                
                # Find time in dataframe
                time_diff = (df['time'] - pd.to_datetime(time)).abs()
                closest_idx = time_diff.idxmin()
                
                if closest_idx < len(df):
                    start_time = df.iloc[closest_idx]['time']
                    # Extend FVG 1 bar forward
                    if closest_idx + 1 < len(df):
                        end_time = df.iloc[closest_idx + 1]['time']
                    else:
                        end_time = df.iloc[-1]['time']
                    
                    fig.add_shape(
                        type="rect",
                        x0=start_time,
                        x1=end_time,
                        y0=bottom,
                        y1=top,
                        fillcolor=color,
                        line=dict(width=1, color=color.replace('0.3', '0.7')),
                        layer="below",
                        opacity=0.4
                    )
    
    def _add_premium_discount_zones(self, fig: go.Figure, df: pd.DataFrame,
                                   smart_money_data: Dict):
        """Add Premium/Discount zones as background colors
        
        Args:
            fig: Plotly Figure
            df: DataFrame with OHLCV data
            smart_money_data: Smart Money data
        """
        zones = smart_money_data.get('premium_discount_zones', {})
        
        if not zones:
            return
        
        premium = zones.get('premium', {})
        discount = zones.get('discount', {})
        equilibrium = zones.get('equilibrium', {})
        
        if premium.get('top', 0) > 0:
            # Premium zone (red background)
            premium_color = "rgba(242, 54, 69, 0.1)" if self.style == "colored" else "rgba(93, 96, 107, 0.1)"
            fig.add_shape(
                type="rect",
                x0=df.iloc[0]['time'],
                x1=df.iloc[-1]['time'],
                y0=premium.get('bottom', 0),
                y1=premium.get('top', 0),
                fillcolor=premium_color,
                line=dict(width=0),
                layer="below",
                opacity=0.2
            )
            
            # Premium label
            fig.add_annotation(
                x=df.iloc[-1]['time'],
                y=premium.get('top', 0),
                text="Premium",
                showarrow=False,
                font=dict(color=RED if self.style == "colored" else MONO_BEARISH, size=10),
                bgcolor="white",
                bordercolor=RED if self.style == "colored" else MONO_BEARISH,
                borderwidth=1,
                xshift=50
            )
        
        if discount.get('bottom', 0) > 0:
            # Discount zone (green background)
            discount_color = "rgba(8, 153, 129, 0.1)" if self.style == "colored" else "rgba(178, 181, 190, 0.1)"
            fig.add_shape(
                type="rect",
                x0=df.iloc[0]['time'],
                x1=df.iloc[-1]['time'],
                y0=discount.get('bottom', 0),
                y1=discount.get('top', 0),
                fillcolor=discount_color,
                line=dict(width=0),
                layer="below",
                opacity=0.2
            )
            
            # Discount label
            fig.add_annotation(
                x=df.iloc[-1]['time'],
                y=discount.get('bottom', 0),
                text="Discount",
                showarrow=False,
                font=dict(color=GREEN if self.style == "colored" else MONO_BULLISH, size=10),
                bgcolor="white",
                bordercolor=GREEN if self.style == "colored" else MONO_BULLISH,
                borderwidth=1,
                xshift=50
            )
        
        if equilibrium.get('top', 0) > 0:
            # Equilibrium zone (gray background)
            eq_color = "rgba(135, 139, 148, 0.1)"
            fig.add_shape(
                type="rect",
                x0=df.iloc[0]['time'],
                x1=df.iloc[-1]['time'],
                y0=equilibrium.get('bottom', 0),
                y1=equilibrium.get('top', 0),
                fillcolor=eq_color,
                line=dict(width=0),
                layer="below",
                opacity=0.15
            )
            
            # Equilibrium label
            eq_mid = (equilibrium.get('top', 0) + equilibrium.get('bottom', 0)) / 2
            fig.add_annotation(
                x=df.iloc[-1]['time'],
                y=eq_mid,
                text="Equilibrium",
                showarrow=False,
                font=dict(color=GRAY, size=9),
                bgcolor="white",
                bordercolor=GRAY,
                borderwidth=1,
                xshift=50
            )
    
    def _add_historical_signals(self, fig: go.Figure, df: pd.DataFrame, 
                                signals: List[Dict]):
        """Add historical signal markers to chart
        
        Args:
            fig: Plotly Figure
            df: DataFrame with OHLCV data
            signals: List of signal dictionaries with timestamp, action, entry_price
        """
        from datetime import datetime
        
        # Convert df time column to datetime if needed
        if not pd.api.types.is_datetime64_any_dtype(df['time']):
            df['time'] = pd.to_datetime(df['time'])
        
        for signal in signals:
            try:
                # Parse signal timestamp
                if isinstance(signal.get('timestamp'), str):
                    signal_time = pd.to_datetime(signal['timestamp'])
                else:
                    signal_time = signal.get('timestamp')
                
                if signal_time is None:
                    continue
                
                # Find closest candle time
                time_diffs = abs(df['time'] - signal_time)
                closest_idx = time_diffs.idxmin()
                
                if closest_idx is None:
                    continue
                
                entry_price = signal.get('entry_price', 0)
                action = signal.get('action', '')
                
                if entry_price <= 0:
                    continue
                
                # Choose marker color and symbol based on action
                if action == "BUY":
                    marker_color = self.bullish_color
                    marker_symbol = "triangle-up"
                    marker_text = "BUY"
                elif action == "SELL":
                    marker_color = self.bearish_color
                    marker_symbol = "triangle-down"
                    marker_text = "SELL"
                else:
                    continue
                
                # Add marker annotation
                fig.add_scatter(
                    x=[df.iloc[closest_idx]['time']],
                    y=[entry_price],
                    mode='markers+text',
                    marker=dict(
                        size=15,
                        color=marker_color,
                        symbol=marker_symbol,
                        line=dict(width=2, color='white')
                    ),
                    text=[marker_text],
                    textposition="top center",
                    textfont=dict(
                        color=marker_color,
                        size=10,
                        family="Arial Black"
                    ),
                    name=f"Signal: {marker_text}",
                    showlegend=False,
                    hovertemplate=f"<b>{marker_text} Signal</b><br>" +
                                 f"Entry: {entry_price:.5f}<br>" +
                                 f"SL: {signal.get('stop_loss', 'N/A')}<br>" +
                                 f"TP: {signal.get('take_profit', 'N/A')}<br>" +
                                 f"Score: {signal.get('confluence_score', 'N/A')}<extra></extra>"
                )
            except Exception as e:
                logger.warning(f"Error adding historical signal marker: {e}")
                continue
    
    def _add_strong_high_low_labels(self, fig: go.Figure, df: pd.DataFrame,
                                    smart_money_data: Dict):
        """Add Strong High/Low labels based on trailing extremes and structure
        
        Args:
            fig: Plotly Figure
            df: DataFrame with OHLCV data
            smart_money_data: Smart Money data
        """
        zones = smart_money_data.get('premium_discount_zones', {})
        trailing_top = zones.get('trailing_top', 0)
        trailing_bottom = zones.get('trailing_bottom', 0)
        trailing_time = zones.get('trailing_time')
        
        swing_structure = smart_money_data.get('swing_structure', {})
        swing_trend = swing_structure.get('trend', 'NEUTRAL')
        
        if trailing_top > 0 and trailing_time:
            # Determine if it's a Strong High or Weak High based on trend
            # Strong High: when trend is bearish (weak high when bullish)
            label_text = "Strong High" if swing_trend == 'BEARISH' else "Weak High"
            color = self.bearish_color
            
            # Find closest time in dataframe
            try:
                time_diff = (df['time'] - pd.to_datetime(trailing_time)).abs()
                closest_idx = time_diff.idxmin()
                
                if closest_idx < len(df):
                    fig.add_annotation(
                        x=df.iloc[closest_idx]['time'],
                        y=trailing_top,
                        text=label_text,
                        showarrow=True,
                        arrowhead=2,
                        arrowsize=1,
                        arrowwidth=2,
                        arrowcolor=color,
                        font=dict(color=color, size=10, family="Arial Black"),
                        bgcolor="white",
                        bordercolor=color,
                        borderwidth=1,
                        yshift=25,
                        # Add horizontal line extending to right
                        ax=50,  # Arrow length
                        ay=0
                    )
                    
                    # Add horizontal line extending to current time
                    fig.add_shape(
                        type="line",
                        x0=df.iloc[closest_idx]['time'],
                        x1=df.iloc[-1]['time'],
                        y0=trailing_top,
                        y1=trailing_top,
                        line=dict(color=color, width=1, dash="dash"),
                        layer="below"
                    )
            except:
                pass
        
        if trailing_bottom > 0 and trailing_time:
            # Determine if it's a Strong Low or Weak Low based on trend
            # Strong Low: when trend is bullish (weak low when bearish)
            label_text = "Strong Low" if swing_trend == 'BULLISH' else "Weak Low"
            color = self.bullish_color
            
            try:
                time_diff = (df['time'] - pd.to_datetime(trailing_time)).abs()
                closest_idx = time_diff.idxmin()
                
                if closest_idx < len(df):
                    fig.add_annotation(
                        x=df.iloc[closest_idx]['time'],
                        y=trailing_bottom,
                        text=label_text,
                        showarrow=True,
                        arrowhead=2,
                        arrowsize=1,
                        arrowwidth=2,
                        arrowcolor=color,
                        font=dict(color=color, size=10, family="Arial Black"),
                        bgcolor="white",
                        bordercolor=color,
                        borderwidth=1,
                        yshift=-25,
                        # Add horizontal line extending to right
                        ax=50,
                        ay=0
                    )
                    
                    # Add horizontal line extending to current time
                    fig.add_shape(
                        type="line",
                        x0=df.iloc[closest_idx]['time'],
                        x1=df.iloc[-1]['time'],
                        y0=trailing_bottom,
                        y1=trailing_bottom,
                        line=dict(color=color, width=1, dash="dash"),
                        layer="below"
                    )
            except:
                pass

