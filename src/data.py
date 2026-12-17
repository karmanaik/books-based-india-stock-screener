from __future__ import annotations

import logging
import time

import pandas as pd
import yfinance as yf

LOG = logging.getLogger(__name__)


def _extract_ticker_frame(downloaded: pd.DataFrame, ticker: str) -> pd.DataFrame:
    if downloaded is None or downloaded.empty:
        return pd.DataFrame()
    if isinstance(downloaded.columns, pd.MultiIndex):
        for level in range(downloaded.columns.nlevels):
            values = downloaded.columns.get_level_values(level)
            if ticker in values:
                frame = downloaded.xs(ticker, axis=1, level=level, drop_level=True)
                if isinstance(frame.columns, pd.MultiIndex):
                    frame.columns = frame.columns.get_level_values(-1)
                return frame
        return pd.DataFrame()
    return downloaded.copy()


def download_history(
    tickers: list[str],
    period: str = "2y",
    interval: str = "1d",
    batch_size: int = 35,
    attempts: int = 3,
) -> tuple[dict[str, pd.DataFrame], dict[str, str]]:
    histories: dict[str, pd.DataFrame] = {}
    failures: dict[str, str] = {}

    for start in range(0, len(tickers), batch_size):
        batch = tickers[start : start + batch_size]
        downloaded = None
        for attempt in range(1, attempts + 1):
            try:
                downloaded = yf.download(
                    tickers=batch,
                    period=period,
                    interval=interval,
                    auto_adjust=True,
                    actions=False,
                    repair=False,
                    group_by="ticker",
                    threads=True,
                    progress=False,
                    multi_level_index=True,
                    timeout=30,
                )
                break
            except Exception as exc:
                LOG.warning("Download batch failed (%s/%s): %s", attempt, attempts, exc)
                if attempt == attempts:
                    for ticker in batch:
                        failures[ticker] = f"batch download failed: {exc}"
                else:
                    time.sleep(2 * attempt)

        if downloaded is None or downloaded.empty:
            for ticker in batch:
                failures.setdefault(ticker, "Yahoo returned an empty batch")
            continue

        for ticker in batch:
            frame = _extract_ticker_frame(downloaded, ticker)
            if frame.empty:
                failures[ticker] = "No history returned"
                continue
            needed = ["Open", "High", "Low", "Close", "Volume"]
            if not set(needed).issubset(frame.columns):
                failures[ticker] = f"Missing OHLCV columns: {list(frame.columns)}"
                continue
            frame = frame[needed].copy()
            frame.index = pd.to_datetime(frame.index)
            if frame.index.tz is not None:
                frame.index = frame.index.tz_localize(None)
            frame = frame.dropna(subset=needed).sort_index()
            if frame.empty:
                failures[ticker] = "History contained no valid OHLCV bars"
            else:
                histories[ticker] = frame

    return histories, failures


def download_benchmark(symbol: str, period: str = "2y") -> pd.DataFrame:
    df = yf.Ticker(symbol).history(
        period=period, interval="1d", auto_adjust=True, actions=False, repair=False
    )
    if df.empty or "Close" not in df:
        raise RuntimeError(f"Benchmark history unavailable for {symbol}")
    df.index = pd.to_datetime(df.index)
    if df.index.tz is not None:
        df.index = df.index.tz_localize(None)
    return df[["Open", "High", "Low", "Close", "Volume"]].dropna().sort_index()
