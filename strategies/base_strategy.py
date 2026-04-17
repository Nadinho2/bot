import pandas as pd
import numpy as np
from typing import Optional
from abc import ABC, abstractmethod

class BaseStrategy(ABC):
    def add_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add base indicators like ATR to the DataFrame."""
        if df.empty:
            return df
            
        # Standard ATR(14) for all strategies (used for SL calculation)
        high_low = df['high'] - df['low']
        high_close = np.abs(df['high'] - df['close'].shift())
        low_close = np.abs(df['low'] - df['close'].shift())
        ranges = pd.concat([high_low, high_close, low_close], axis=1)
        true_range = np.max(ranges, axis=1)
        df['ATR'] = true_range.rolling(window=14).mean()
        
        return df

    @abstractmethod
    def check_signals(self, df: pd.DataFrame) -> Optional[str]:
        """Check for entry signals. Returns 'long', 'short', or None."""
        pass

    @abstractmethod
    def check_exit(self, df: pd.DataFrame, position_side: str) -> bool:
        """Check for exit signals."""
        pass
