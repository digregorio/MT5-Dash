"""
MT5 Data Validator - Defensive Instrumentation Layer

This module provides validation for MT5 market data before it's processed by
trading strategies. It catches data quality issues that could cause silent
failures in signal generation.
"""

import pandas as pd
import numpy as np
import logging
from typing import Tuple, List, Dict, Any
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)


class MT5DataValidator:
    """Validates MT5 data before strategy processing
    
    Catches common issues:
    - NaN/Inf values in OHLC
    - Invalid OHLC relationships (high < low, etc.)
    - Duplicate timestamps
    - Large gaps in data
    - Indicator calculation issues
    """
    
    @staticmethod
    def validate_ohlc(df: pd.DataFrame) -> Tuple[bool, List[str]]:
        """Validate OHLC data integrity
        
        Args:
            df: DataFrame with 'open', 'high', 'low', 'close' columns
            
        Returns:
            Tuple of (is_valid, list_of_issues)
        """
        issues = []
        
        if df is None or df.empty:
            issues.append("DataFrame is empty or None")
            return False, issues
        
        required_cols = ['open', 'high', 'low', 'close']
        missing_cols = [c for c in required_cols if c not in df.columns]
        if missing_cols:
            issues.append(f"Missing columns: {missing_cols}")
            return False, issues
        
        # Check for inf values
        for col in required_cols:
            inf_count = df[col].isin([np.inf, -np.inf]).sum()
            if inf_count > 0:
                issues.append(f"'{col}' contains {inf_count} infinite values")
        
        # Check for NaN values
        for col in required_cols:
            nan_count = df[col].isna().sum()
            if nan_count > 0:
                issues.append(f"'{col}' contains {nan_count} NaN values")
        
        # Check OHLC validity (High >= Open, Close; Low <= Open, Close)
        invalid_high = df[(df['high'] < df['open']) | (df['high'] < df['close'])]
        invalid_low = df[(df['low'] > df['open']) | (df['low'] > df['close'])]
        invalid_hl = df[df['high'] < df['low']]
        
        if not invalid_high.empty:
            issues.append(f"{len(invalid_high)} bars have High < Open or Close")
        if not invalid_low.empty:
            issues.append(f"{len(invalid_low)} bars have Low > Open or Close")
        if not invalid_hl.empty:
            issues.append(f"{len(invalid_hl)} bars have High < Low")
        
        return len(issues) == 0, issues
    
    @staticmethod
    def validate_timestamps(df: pd.DataFrame, expected_interval_minutes: int = 15) -> Tuple[bool, List[str]]:
        """Validate timestamp continuity and uniqueness
        
        Args:
            df: DataFrame with 'time' column
            expected_interval_minutes: Expected gap between bars
            
        Returns:
            Tuple of (is_valid, list_of_issues)
        """
        issues = []
        
        if 'time' not in df.columns:
            issues.append("Missing 'time' column")
            return False, issues
        
        # Check for duplicates
        duplicates = df['time'].duplicated().sum()
        if duplicates > 0:
            issues.append(f"{duplicates} duplicate timestamps found")
        
        # Check for large gaps (> 2x expected interval, excluding weekends)
        if len(df) > 1:
            df = df.copy()
            df['time_diff'] = pd.to_datetime(df['time']).diff()
            expected_gap = pd.Timedelta(minutes=expected_interval_minutes)
            max_allowed_gap = expected_gap * 3  # Allow 3x for session breaks
            
            # Filter out weekend gaps (Friday to Monday ~60 hours)
            weekend_threshold = pd.Timedelta(hours=50)
            large_gaps = df[(df['time_diff'] > max_allowed_gap) & (df['time_diff'] < weekend_threshold)]
            
            if not large_gaps.empty:
                issues.append(f"{len(large_gaps)} unexpected gaps > {max_allowed_gap}")
        
        # Check for sorted order
        if not df['time'].is_monotonic_increasing:
            issues.append("Timestamps are not in chronological order")
        
        return len(issues) == 0, issues
    
    @staticmethod
    def validate_indicators(df: pd.DataFrame) -> Tuple[bool, List[str]]:
        """Validate calculated indicator values
        
        Args:
            df: DataFrame with indicator columns
            
        Returns:
            Tuple of (is_valid, list_of_issues)
        """
        issues = []
        
        # Check equilibrium for inf values (common bug indicator)
        if 'equilibrium' in df.columns:
            inf_count = df['equilibrium'].isin([np.inf, -np.inf]).sum()
            if inf_count > 0:
                issues.append(f"CRITICAL: equilibrium contains {inf_count} infinite values!")
        
        # Check RSI bounds
        if 'rsi' in df.columns:
            invalid_rsi = ((df['rsi'] < 0) | (df['rsi'] > 100))
            invalid_count = invalid_rsi.sum()
            if invalid_count > 0:
                issues.append(f"RSI has {invalid_count} out-of-range values (should be 0-100)")
        
        # Check EMA for reasonable values
        if 'ema' in df.columns and 'close' in df.columns:
            # EMA should be within reasonable range of close prices
            ema_deviation = abs(df['ema'] - df['close']) / df['close']
            extreme_dev = (ema_deviation > 0.5).sum()  # > 50% deviation
            if extreme_dev > 0:
                issues.append(f"EMA has {extreme_dev} values > 50% deviation from close")
        
        # Check trend values
        if 'trend' in df.columns:
            valid_trends = df['trend'].isin([0, 1, -1])
            invalid_count = (~valid_trends).sum()
            if invalid_count > 0:
                issues.append(f"trend has {invalid_count} invalid values (should be -1, 0, or 1)")
        
        return len(issues) == 0, issues
    
    @classmethod
    def validate_for_strategy(cls, df_m15: pd.DataFrame, df_h4: pd.DataFrame, 
                              symbol: str = "") -> Tuple[bool, Dict[str, Any]]:
        """Complete validation for strategy processing
        
        Args:
            df_m15: M15 entry timeframe data
            df_h4: H4 context timeframe data
            symbol: Symbol name for logging
            
        Returns:
            Tuple of (is_valid, detailed_report)
        """
        report = {
            'symbol': symbol,
            'timestamp': datetime.now().isoformat(),
            'm15_issues': [],
            'h4_issues': [],
            'indicator_issues': [],
            'warnings': [],
            'is_valid': True
        }
        
        # Validate M15 OHLC
        valid, issues = cls.validate_ohlc(df_m15)
        if not valid:
            report['m15_issues'].extend(issues)
            report['is_valid'] = False
            
        # Validate M15 timestamps
        valid, issues = cls.validate_timestamps(df_m15, expected_interval_minutes=15)
        if not valid:
            report['m15_issues'].extend(issues)
        
        # Validate H4 OHLC
        valid, issues = cls.validate_ohlc(df_h4)
        if not valid:
            report['h4_issues'].extend(issues)
            report['is_valid'] = False
            
        # Validate H4 timestamps
        valid, issues = cls.validate_timestamps(df_h4, expected_interval_minutes=240)
        if not valid:
            report['h4_issues'].extend(issues)
        
        # Validate indicators if present
        for df, name in [(df_m15, 'M15'), (df_h4, 'H4')]:
            valid, issues = cls.validate_indicators(df)
            if not valid:
                report['indicator_issues'].extend([f"{name}: {i}" for i in issues])
                # Critical indicator issues should fail validation
                if any('CRITICAL' in i for i in issues):
                    report['is_valid'] = False
        
        # Add warnings for potential issues
        if len(df_m15) < 500:
            report['warnings'].append(f"M15 data has only {len(df_m15)} bars - may be insufficient for warmup")
        if len(df_h4) < 50:
            report['warnings'].append(f"H4 data has only {len(df_h4)} bars - may be insufficient for context")
        
        # Log results
        if not report['is_valid']:
            logger.error(f"Data validation FAILED for {symbol}:")
            for issue in report['m15_issues'] + report['h4_issues'] + report['indicator_issues']:
                logger.error(f"  - {issue}")
        elif report['warnings']:
            logger.warning(f"Data validation PASSED with warnings for {symbol}:")
            for warning in report['warnings']:
                logger.warning(f"  - {warning}")
        
        return report['is_valid'], report


def alert_zero_trades(symbol: str, timeframe: str, bar_count: int, 
                      strategy_name: str = "IVR") -> None:
    """Alert when a backtest produces zero trades
    
    This function should be called when a backtest completes with 0 trades
    to help diagnose MT5 data issues.
    
    Args:
        symbol: Symbol that was tested
        timeframe: Timeframe used
        bar_count: Number of bars processed
        strategy_name: Name of strategy used
    """
    logger.warning("=" * 60)
    logger.warning("ZERO TRADES ALERT")
    logger.warning("=" * 60)
    logger.warning(f"Symbol: {symbol}")
    logger.warning(f"Timeframe: {timeframe}")
    logger.warning(f"Bars Processed: {bar_count}")
    logger.warning(f"Strategy: {strategy_name}")
    logger.warning("")
    logger.warning("Possible causes:")
    logger.warning("1. Symbol name may be broker-specific (e.g., GOLD instead of XAUUSD)")
    logger.warning("2. Data quality issues - run diagnose_mt5_data.py for analysis")
    logger.warning("3. Market conditions may not match strategy requirements")
    logger.warning("4. Warmup period may be longer than available data")
    logger.warning("")
    logger.warning("Recommended action: Run tests/diagnose_mt5_data.py <symbol>")
    logger.warning("=" * 60)
