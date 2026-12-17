from __future__ import annotations

import numpy as np
import pandas as pd


def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False, min_periods=period).mean()


def rsi_wilder(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    out = 100 - (100 / (1 + rs))
    out = out.where(avg_loss != 0, 100.0)
    return out


def atr_wilder(frame: pd.DataFrame, period: int = 14) -> pd.Series:
    prev_close = frame["Close"].shift(1)
    tr = pd.concat(
        [
            frame["High"] - frame["Low"],
            (frame["High"] - prev_close).abs(),
            (frame["Low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def adx_dmi(frame: pd.DataFrame, period: int = 14) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Wilder-smoothed ADX with positive and negative directional indicators."""
    high, low = frame["High"].astype(float), frame["Low"].astype(float)
    prev_high, prev_low = high.shift(1), low.shift(1)
    up_move = high - prev_high
    down_move = prev_low - low
    plus_dm = up_move.where((up_move > down_move) & (up_move > 0), 0.0)
    minus_dm = down_move.where((down_move > up_move) & (down_move > 0), 0.0)
    atr = atr_wilder(frame, period)
    smooth_plus = plus_dm.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    smooth_minus = minus_dm.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    plus_di = 100 * smooth_plus / atr.replace(0, np.nan)
    minus_di = 100 * smooth_minus / atr.replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    adx = dx.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    return adx, plus_di, minus_di


def obv_series(close: pd.Series, volume: pd.Series) -> pd.Series:
    direction = np.sign(close.diff()).fillna(0)
    return (direction * volume).cumsum()


def kst_intermediate_daily(close: pd.Series) -> tuple[pd.Series, pd.Series]:
    """
    Pring Table 15.2 intermediate daily starting formula:
    ROC 10/13/15/20, SMA smoothing 10/13/15/20, weights 1/2/3/4.
    The usual signal line in this implementation is a 9-session SMA.
    """
    periods = (10, 13, 15, 20)
    smooth = (10, 13, 15, 20)
    weights = (1, 2, 3, 4)
    components = []
    for roc_period, smooth_period in zip(periods, smooth):
        roc = close.pct_change(roc_period) * 100.0
        components.append(roc.rolling(smooth_period, min_periods=smooth_period).mean())
    kst = sum(component * weight for component, weight in zip(components, weights))
    signal = kst.rolling(9, min_periods=9).mean()
    return kst, signal


def weekly_bars(frame: pd.DataFrame) -> pd.DataFrame:
    weekly = frame.resample("W-FRI").agg(
        {
            "Open": "first",
            "High": "max",
            "Low": "min",
            "Close": "last",
            "Volume": "sum",
        }
    )
    weekly = weekly.loc[weekly.index <= frame.index[-1]]
    return weekly.dropna(subset=["Close"])


def analyze_symbol(
    symbol: str,
    frame: pd.DataFrame,
    benchmark: pd.DataFrame | None,
    market_cap_inr: int,
    name: str = "",
    config: dict | None = None,
) -> dict:
    cfg = config or {}
    screen_cfg = cfg.get("screen", {})
    lookback_rs = int(screen_cfg.get("relative_strength_lookback", 63))
    breakout_lookback = int(screen_cfg.get("breakout_lookback", 20))
    obv_lookback = int(screen_cfg.get("obv_lookback", 20))
    vol_threshold = float(screen_cfg.get("volume_ratio_min", 1.2))
    pullback_max = float(screen_cfg.get("pullback_to_ema20_max_pct", 3.0))

    frame = frame.copy().dropna(subset=["Open", "High", "Low", "Close", "Volume"])
    frame = frame[~frame.index.duplicated(keep="last")].sort_index()
    if len(frame) < int(cfg.get("market_data", {}).get("min_history_bars", 210)):
        raise ValueError(f"{symbol}: insufficient history ({len(frame)} bars)")

    close = frame["Close"].astype(float)
    volume = frame["Volume"].astype(float)

    e20, e50, e200 = ema(close, 20), ema(close, 50), ema(close, 200)
    rsi = rsi_wilder(close, 14)
    atr = atr_wilder(frame, 14)
    adx, plus_di, minus_di = adx_dmi(frame, 14)
    average_daily_traded_value_20 = (close * volume).rolling(20, min_periods=20).mean()

    macd = ema(close, 12) - ema(close, 26)
    macd_signal = ema(macd, 9)
    macd_hist = macd - macd_signal

    kst, kst_signal = kst_intermediate_daily(close)
    obv = obv_series(close, volume)

    prior_volume_avg = volume.shift(1).rolling(20, min_periods=20).mean()
    volume_ratio = volume / prior_volume_avg

    prior_20d_high = frame["High"].shift(1).rolling(
        breakout_lookback, min_periods=breakout_lookback
    ).max()
    breakout = bool(close.iloc[-1] > prior_20d_high.iloc[-1])

    weekly = weekly_bars(frame)
    weekly_close = weekly["Close"]
    weekly_e13 = ema(weekly_close, 13)
    weekly_e26 = ema(weekly_close, 26)
    weekly_bull = bool(
        pd.notna(weekly_e13.iloc[-1])
        and pd.notna(weekly_e26.iloc[-1])
        and weekly_close.iloc[-1] > weekly_e13.iloc[-1] > weekly_e26.iloc[-1]
    )

    last_close = float(close.iloc[-1])
    last_e20 = float(e20.iloc[-1])
    last_e50 = float(e50.iloc[-1])
    last_e200 = float(e200.iloc[-1])
    last_rsi = float(rsi.iloc[-1])
    last_atr = float(atr.iloc[-1])
    last_volume_ratio = float(volume_ratio.iloc[-1])
    last_macd_hist = float(macd_hist.iloc[-1])
    last_kst = float(kst.iloc[-1]) if pd.notna(kst.iloc[-1]) else None
    last_kst_signal = float(kst_signal.iloc[-1]) if pd.notna(kst_signal.iloc[-1]) else None

    daily_trend_1 = last_close > last_e50
    daily_trend_2 = last_e50 > last_e200
    trend_points = int(daily_trend_1) + int(daily_trend_2) + int(weekly_bull)

    momentum_rsi = 50 <= last_rsi <= 70
    momentum_signal = (last_macd_hist > 0) or (
        last_kst is not None and last_kst_signal is not None and last_kst > last_kst_signal
    )
    momentum_points = int(momentum_rsi) + int(momentum_signal)

    obv_values = obv.dropna()
    obv_rising = bool(
        len(obv_values) > obv_lookback
        and obv_values.iloc[-1] > obv_values.iloc[-1 - obv_lookback]
    )
    volume_expansion = last_volume_ratio >= vol_threshold
    participation_points = int(volume_expansion) + int(obv_rising)

    relative_strength_ratio = None
    if benchmark is not None and not benchmark.empty:
        aligned = pd.concat(
            [close.rename("stock"), benchmark["Close"].rename("benchmark")], axis=1
        ).dropna()
        if len(aligned) > lookback_rs:
            stock_return = aligned["stock"].iloc[-1] / aligned["stock"].iloc[-1 - lookback_rs]
            benchmark_return = (
                aligned["benchmark"].iloc[-1] / aligned["benchmark"].iloc[-1 - lookback_rs]
            )
            if benchmark_return > 0:
                relative_strength_ratio = float(stock_return / benchmark_return)
    relative_points = int(relative_strength_ratio is not None and relative_strength_ratio > 1.0)

    ema20_distance_pct = abs(last_close / last_e20 - 1) * 100 if last_e20 else None
    pullback = bool(
        ema20_distance_pct is not None
        and ema20_distance_pct <= pullback_max
        and last_e20 > last_e50
        and 40 <= last_rsi <= 65
    )
    structure_points = 2 if (breakout or pullback) else 0

    total_score = (
        trend_points + momentum_points + participation_points + relative_points + structure_points
    )
    pullback_setup = pullback and weekly_bull
    breakout_setup = breakout and weekly_bull and volume_expansion
    momentum_setup = (
        last_close > last_e20 > last_e50
        and 50 <= last_rsi <= 70
        and last_macd_hist > 0
    )
    if breakout_setup:
        setup = "Breakout"
    elif pullback_setup:
        setup = "Trend pullback"
    elif momentum_setup:
        setup = "Momentum continuation"
    else:
        setup = "Watch"

    atr_stop_multiple = float(cfg.get("risk", {}).get("atr_stop_multiple", 2.0))
    stop = last_close - last_atr * atr_stop_multiple

    account_equity = cfg.get("risk", {}).get("account_equity_inr")
    quantity = None
    risk_budget = None
    if account_equity is not None and float(account_equity) > 0:
        risk_budget = float(account_equity) * float(
            cfg.get("risk", {}).get("risk_pct_per_trade", 1.0)
        ) / 100
        risk_per_share = last_close - stop
        quantity = int(risk_budget // risk_per_share) if risk_per_share > 0 else 0

    return {
        "symbol": symbol,
        "name": name,
        "market_cap_inr": int(market_cap_inr),
        "market_cap_crore": round(market_cap_inr / 10_000_000, 2),
        "date": frame.index[-1].date().isoformat(),
        "close": round(last_close, 4),
        "ema20": round(last_e20, 4),
        "ema50": round(last_e50, 4),
        "ema200": round(last_e200, 4),
        "weekly_bull": weekly_bull,
        "rsi14": round(last_rsi, 2),
        "macd_histogram": round(last_macd_hist, 6),
        "kst": round(last_kst, 6) if last_kst is not None else None,
        "kst_signal": round(last_kst_signal, 6) if last_kst_signal is not None else None,
        "volume_ratio_20": round(last_volume_ratio, 3),
        "obv_rising_20": obv_rising,
        "relative_strength_ratio_63": (
            round(relative_strength_ratio, 4) if relative_strength_ratio is not None else None
        ),
        "breakout_20d": breakout,
        "pullback_ema20": pullback,
        "setup": setup,
        "score": total_score,
        "score_max": 10,
        "score_breakdown": {
            "trend": trend_points,
            "momentum": momentum_points,
            "participation": participation_points,
            "relative_strength": relative_points,
            "price_structure": structure_points,
        },
        "atr14": round(last_atr, 4),
        "adx14": round(float(adx.iloc[-1]), 2) if pd.notna(adx.iloc[-1]) else None,
        "plus_di14": round(float(plus_di.iloc[-1]), 2) if pd.notna(plus_di.iloc[-1]) else None,
        "minus_di14": round(float(minus_di.iloc[-1]), 2) if pd.notna(minus_di.iloc[-1]) else None,
        "average_daily_traded_value_20_inr": round(float(average_daily_traded_value_20.iloc[-1]), 2) if pd.notna(average_daily_traded_value_20.iloc[-1]) else None,
        "distance_ema20_pct": round((last_close / last_e20 - 1) * 100, 2) if last_e20 else None,
        "distance_ema50_pct": round((last_close / last_e50 - 1) * 100, 2) if last_e50 else None,
        "distance_ema200_pct": round((last_close / last_e200 - 1) * 100, 2) if last_e200 else None,
        "atr_stop_estimate": round(stop, 4),
        "risk_budget_inr": round(risk_budget, 2) if risk_budget is not None else None,
        "estimated_quantity": quantity,
    }
