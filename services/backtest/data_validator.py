"""Data Validator for Backtest - Pre-validation of historical data quality

This module provides comprehensive data validation before running backtests,
including gap detection, coverage analysis, and quality metrics.
"""
import logging
import MetaTrader5 as mt5
import pandas as pd
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Tuple
from datetime import datetime, timedelta

from utils.asset_classification import ASSET_TYPES, classify_symbol

logger = logging.getLogger(__name__)


@dataclass
class DataGap:
    """Represents a gap in historical data"""
    start: datetime
    end: datetime
    missing_bars: int
    gap_type: str  # 'weekend', 'holiday', 'data_missing'


@dataclass 
class DataValidationReport:
    """Complete validation report for backtest data"""
    symbol: str
    timeframe: int
    start_date: datetime
    end_date: datetime
    
    # Validation results
    is_valid: bool
    
    # Data metrics
    total_bars: int
    expected_bars: int
    coverage_pct: float
    
    # Gaps
    gaps: List[DataGap] = field(default_factory=list)
    weekend_gaps: int = 0
    unexpected_gaps: int = 0
    
    # Messages
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    
    # Context data (for MTF strategies)
    context_bars: Optional[int] = None
    context_valid: bool = True
    asset_class: str = "forex"
    calendar: str = "weekdays"
    
    def get_status_emoji(self) -> str:
        """Return emoji status indicator"""
        if not self.is_valid:
            return "❌"
        elif len(self.warnings) > 0:
            return "⚠️"
        return "✅"
    
    def get_summary(self) -> str:
        """Return concise summary string"""
        status = self.get_status_emoji()
        return f"{status} {self.symbol}: {self.total_bars}/{self.expected_bars} bars ({self.coverage_pct:.1f}%)"


# Bars per day lookup (forex 24h market)
BARS_PER_DAY = {
    mt5.TIMEFRAME_M1: 1440,
    mt5.TIMEFRAME_M5: 288,
    mt5.TIMEFRAME_M15: 96,
    mt5.TIMEFRAME_M30: 48,
    mt5.TIMEFRAME_H1: 24,
    mt5.TIMEFRAME_H4: 6,
    mt5.TIMEFRAME_D1: 1,
}


def _normalize_asset_class(asset_class: Optional[str]) -> str:
    value = str(asset_class or "forex").strip().lower()
    known = {item.key for item in ASSET_TYPES}
    if value not in known:
        raise ValueError(f"Unknown asset_class: {asset_class!r}")
    return value


def _calendar_for_asset(asset_class: Optional[str]) -> str:
    return "24/7" if _normalize_asset_class(asset_class) == "crypto" else "weekdays"


def _estimate_expected_bars(start: datetime, end: datetime, timeframe: int,
                            asset_class: str = "forex") -> int:
    """Estimate expected bars using the asset's trading calendar."""
    asset_class = _normalize_asset_class(asset_class)
    total_days = (end - start).days + 1
    trading_days = total_days if asset_class == "crypto" else total_days * 5 / 7
    bars_per_day = BARS_PER_DAY.get(timeframe, 96)
    return int(trading_days * bars_per_day)


def _detect_gaps(df: pd.DataFrame, timeframe: int,
                 asset_class: str = "forex") -> Tuple[List[DataGap], int, int]:
    """Detect gaps in data and classify them.
    
    Returns:
        Tuple of (gaps list, weekend_gaps count, unexpected_gaps count)
    """
    if df.empty or len(df) < 2:
        return [], 0, 0
    
    gaps = []
    weekend_gaps = 0
    unexpected_gaps = 0
    
    # Expected gap between bars in minutes
    tf_minutes = {
        mt5.TIMEFRAME_M1: 1,
        mt5.TIMEFRAME_M5: 5,
        mt5.TIMEFRAME_M15: 15,
        mt5.TIMEFRAME_M30: 30,
        mt5.TIMEFRAME_H1: 60,
        mt5.TIMEFRAME_H4: 240,
        mt5.TIMEFRAME_D1: 1440,
    }.get(timeframe, 15)
    
    expected_gap = timedelta(minutes=tf_minutes)
    # Allow some tolerance (2x expected gap before flagging)
    gap_threshold = expected_gap * 3
    
    df = df.copy()
    df['time'] = pd.to_datetime(df['time'])
    df = df.sort_values('time')
    
    for i in range(1, len(df)):
        prev_time = df.iloc[i-1]['time']
        curr_time = df.iloc[i]['time']
        actual_gap = curr_time - prev_time
        
        if actual_gap > gap_threshold:
            # Calculate missing bars
            missing = int(actual_gap / expected_gap) - 1
            
            # Forex weekend closures are expected; crypto trades 24/7, so the
            # same gap is anomalous there.
            is_weekend = (asset_class != "crypto" and prev_time.weekday() == 4
                          and curr_time.weekday() in [0, 6])
            
            gap_type = 'weekend' if is_weekend else 'data_missing'
            
            gaps.append(DataGap(
                start=prev_time,
                end=curr_time,
                missing_bars=missing,
                gap_type=gap_type
            ))
            
            if is_weekend:
                weekend_gaps += 1
            else:
                unexpected_gaps += 1
    
    return gaps, weekend_gaps, unexpected_gaps


def validate_backtest_data(
    symbol: str,
    timeframe: int,
    start_date: datetime,
    end_date: datetime,
    df: Optional[pd.DataFrame] = None,
    df_context: Optional[pd.DataFrame] = None,
    asset_class: Optional[str] = None,
) -> DataValidationReport:
    """Validate data quality before running backtest.
    
    Args:
        symbol: Trading symbol
        timeframe: MT5 timeframe constant
        start_date: Backtest start date
        end_date: Backtest end date
        df: Pre-fetched data (optional, will fetch if not provided)
        df_context: Context data for MTF strategies (optional)
        asset_class: Validation calendar class; inferred from symbol when omitted.
        
    Returns:
        DataValidationReport with complete validation results
    """
    warnings = []
    errors = []
    
    asset_class = _normalize_asset_class(asset_class or classify_symbol(symbol).key)
    calendar = _calendar_for_asset(asset_class)

    # Estimate expected bars using this asset's calendar.
    expected_bars = _estimate_expected_bars(start_date, end_date, timeframe, asset_class)
    
    # Get actual data if not provided
    if df is None:
        try:
            rates = mt5.copy_rates_range(symbol, timeframe, start_date, end_date)
            if rates is not None and len(rates) > 0:
                df = pd.DataFrame(rates)
            else:
                df = pd.DataFrame()
        except Exception as e:
            errors.append(f"Failed to fetch data: {e}")
            df = pd.DataFrame()
    
    total_bars = len(df) if df is not None else 0
    
    # Coverage check
    coverage_pct = (total_bars / expected_bars * 100) if expected_bars > 0 else 0
    
    # Gap detection
    gaps, weekend_gaps, unexpected_gaps = _detect_gaps(
        df, timeframe, asset_class=asset_class,
    ) if not df.empty else ([], 0, 0)
    
    # Validation logic
    is_valid = True
    
    if total_bars == 0:
        is_valid = False
        errors.append("No data available for this symbol/period")
    elif total_bars < 100:
        is_valid = False
        errors.append(f"Insufficient data: {total_bars} bars (minimum 100 required)")
    elif coverage_pct < 50:
        is_valid = False
        errors.append(f"Low data coverage: {coverage_pct:.1f}% (minimum 50% required)")
    
    # Warnings
    if coverage_pct < 80 and is_valid:
        warnings.append(f"Data coverage below 80%: {coverage_pct:.1f}%")
    
    if unexpected_gaps > 0:
        warnings.append(f"{unexpected_gaps} unexpected data gaps detected")
    
    # Context data validation (MTF strategies)
    context_bars = None
    context_valid = True
    
    if df_context is not None:
        context_bars = len(df_context)
        if context_bars < 20:
            context_valid = False
            errors.append(f"Insufficient context data: {context_bars} bars")
    
    return DataValidationReport(
        symbol=symbol,
        timeframe=timeframe,
        start_date=start_date,
        end_date=end_date,
        is_valid=is_valid,
        total_bars=total_bars,
        expected_bars=expected_bars,
        coverage_pct=coverage_pct,
        gaps=gaps,
        weekend_gaps=weekend_gaps,
        unexpected_gaps=unexpected_gaps,
        warnings=warnings,
        errors=errors,
        context_bars=context_bars,
        context_valid=context_valid,
        asset_class=asset_class,
        calendar=calendar,
    )


def validate_watchlist_for_backtest(
    watchlist: List[str],
    timeframe: int,
    start_date: datetime,
    end_date: datetime
) -> Dict[str, DataValidationReport]:
    """Validate all symbols in a watchlist for backtest readiness.
    
    Args:
        watchlist: List of symbol names
        timeframe: MT5 timeframe constant
        start_date: Backtest start date
        end_date: Backtest end date
        
    Returns:
        Dict mapping symbol -> DataValidationReport
    """
    results = {}
    
    for symbol in watchlist:
        if "FAKE_DATA" in symbol:
            # Skip validation for fake data
            results[symbol] = DataValidationReport(
                symbol=symbol,
                timeframe=timeframe,
                start_date=start_date,
                end_date=end_date,
                is_valid=True,
                total_bars=1000,
                expected_bars=1000,
                coverage_pct=100.0,
                warnings=["Using synthetic test data"],
                errors=[]
            )
        else:
            results[symbol] = validate_backtest_data(symbol, timeframe, start_date, end_date)
    
    return results
