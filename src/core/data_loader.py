"""Historical market data loader using yfinance."""

import os
import re
from pathlib import Path
from typing import List, Optional
import pandas as pd

try:
    import yfinance as yf
    YFINANCE_AVAILABLE = True
except ImportError:
    YFINANCE_AVAILABLE = False
    yf = None

_TICKER_RE = re.compile(r"^[A-Za-z0-9._^=-]{1,20}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class HistoricalDataLoader:
    """Downloads and caches historical market data safely (JSON, no pickle)."""

    def __init__(self, cache_dir: str = ".cache/market_data"):
        """
        Initialize data loader.

        Args:
            cache_dir: Directory for caching downloaded data
        """
        self.cache_dir = str(Path(cache_dir).resolve())
        os.makedirs(self.cache_dir, exist_ok=True)

    @staticmethod
    def _validate_ticker(ticker: str) -> str:
        clean = str(ticker).strip().upper()
        if not _TICKER_RE.match(clean):
            raise ValueError(f"Invalid ticker symbol: {ticker!r}")
        return clean

    @staticmethod
    def _validate_date(date_str: str) -> str:
        clean = str(date_str).strip()
        if not _DATE_RE.match(clean):
            raise ValueError(f"Invalid date format (expected YYYY-MM-DD): {date_str!r}")
        return clean

    def _get_cache_path(self, ticker: str, start_date: str, end_date: str) -> Path:
        """Generate traversal-safe cache file path for a ticker and date range."""
        safe_ticker = self._validate_ticker(ticker)
        safe_start = self._validate_date(start_date)
        safe_end = self._validate_date(end_date)
        safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", f"{safe_ticker}_{safe_start}_{safe_end}.json")
        cache_root = Path(self.cache_dir).resolve()
        candidate = (cache_root / safe_name).resolve()
        if not candidate.is_relative_to(cache_root):
            raise ValueError("Invalid cache path detected")
        return candidate

    def _load_from_cache(self, ticker: str, start_date: str, end_date: str) -> Optional[pd.DataFrame]:
        """Load data from safe JSON cache if available."""
        cache_path = self._get_cache_path(ticker, start_date, end_date)
        if cache_path.is_file():
            try:
                df = pd.read_json(cache_path, orient="split")
                df.index = pd.to_datetime(df.index)
                return df
            except Exception as e:
                print(f"Warning: Failed to load cache for {ticker}: {e}")
                return None
        return None

    def _save_to_cache(self, data: pd.DataFrame, ticker: str, start_date: str, end_date: str):
        """Save data to safe JSON cache (avoids arbitrary code execution risks of pickle)."""
        cache_path = self._get_cache_path(ticker, start_date, end_date)
        try:
            data.to_json(cache_path, orient="split", date_format="iso")
        except Exception as e:
            print(f"Warning: Failed to save cache for {ticker}: {e}")

    def load_data(
        self,
        tickers: List[str],
        start_date: str,
        end_date: str,
        use_cache: bool = True,
    ) -> pd.DataFrame:
        """
        Load historical OHLCV data for multiple tickers.

        Args:
            tickers: List of ticker symbols
            start_date: Start date in YYYY-MM-DD format
            end_date: End date in YYYY-MM-DD format
            use_cache: Whether to use cached data if available

        Returns:
            DataFrame with MultiIndex columns (ticker, field)
        """
        safe_start = self._validate_date(start_date)
        safe_end = self._validate_date(end_date)
        all_data = {}

        for raw_ticker in tickers:
            ticker = self._validate_ticker(raw_ticker)

            # Try to load from cache first
            if use_cache:
                cached_data = self._load_from_cache(ticker, safe_start, safe_end)
                if cached_data is not None:
                    all_data[ticker] = cached_data
                    print(f"Loaded {ticker} from cache")
                    continue

            # Download from yfinance
            if not YFINANCE_AVAILABLE:
                raise ImportError(
                    "yfinance is not installed. Please install it with: pip install yfinance"
                )

            print(f"Downloading {ticker} from {safe_start} to {safe_end}...")
            try:
                ticker_obj = yf.Ticker(ticker)
                data = ticker_obj.history(start=safe_start, end=safe_end)

                if data.empty:
                    print(f"Warning: No data returned for {ticker}")
                    continue

                # Save to cache
                if use_cache:
                    self._save_to_cache(data, ticker, safe_start, safe_end)

                all_data[ticker] = data

            except Exception as e:
                print(f"Error downloading {ticker}: {e}")
                continue

        if not all_data:
            raise ValueError("No data loaded for any ticker")

        # Combine all ticker data into a single DataFrame with MultiIndex columns
        combined_data = pd.concat(all_data, axis=1, keys=all_data.keys())

        # Ensure datetime index
        combined_data.index = pd.to_datetime(combined_data.index)

        # Fill forward missing data (holidays, etc.)
        combined_data = combined_data.ffill()

        return combined_data

    def get_price_series(
        self,
        data: pd.DataFrame,
        ticker: str,
        price_type: str = "Close",
    ) -> pd.Series:
        """Extract a specific price series for a ticker."""
        try:
            return data[ticker][price_type]
        except KeyError:
            raise ValueError(f"No {price_type} data found for {ticker}")

    def get_ohlcv(self, data: pd.DataFrame, ticker: str) -> pd.DataFrame:
        """Get OHLCV data for a specific ticker."""
        try:
            return data[ticker][["Open", "High", "Low", "Close", "Volume"]]
        except KeyError:
            raise ValueError(f"No OHLCV data found for {ticker}")

    def clear_cache(self, ticker: Optional[str] = None):
        """
        Clear cached data.

        Args:
            ticker: If specified, clear only this ticker's cache. Otherwise clear all.
        """
        cache_root = Path(self.cache_dir).resolve()
        if ticker:
            safe_ticker = re.sub(r"[^A-Za-z0-9._-]", "_", self._validate_ticker(ticker))
            for entry in cache_root.iterdir():
                if entry.is_file() and entry.name.startswith(f"{safe_ticker}_"):
                    entry.unlink()
                    print(f"Cleared cache for {safe_ticker}")
        else:
            for entry in cache_root.iterdir():
                if entry.is_file():
                    entry.unlink()
            print("Cleared all cache")
