from __future__ import annotations

from typing import Any


def _number(row: dict[str, Any], key: str, default: float = 0.0) -> float:
    value = row.get(key)
    try:
        return float(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def rank_candidates(
    rows: list[dict[str, Any]],
    config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """
    Add a transparent 0-100 review-priority score without replacing the
    book-based 0-10 technical score.

    The priority gates are deliberately conservative and are designed to
    reduce the daily review queue, not to predict returns or create buy signals.
    """
    cfg = (config or {}).get("priority", {})
    min_book_score = int(cfg.get("min_book_score", 7))
    min_turnover = float(cfg.get("min_average_daily_traded_value_inr", 100_000_000))
    min_rs = float(cfg.get("min_relative_strength_ratio_63", 1.0))
    min_adx = float(cfg.get("min_adx", 18))
    min_rsi = float(cfg.get("min_rsi", 45))
    max_rsi = float(cfg.get("max_rsi", 75))
    min_ema20_distance = float(cfg.get("min_ema20_distance_pct", -3))
    max_ema20_distance = float(cfg.get("max_ema20_distance_pct", 10))
    min_priority_score = float(cfg.get("min_priority_score", 82))
    breakout_min_volume = float(cfg.get("breakout_min_volume_ratio", 1.5))
    min_priority_liquidity = float(cfg.get("min_priority_liquidity_inr", min_turnover))

    decorated: list[dict[str, Any]] = []
    for source in rows:
        row = dict(source)
        score = _number(row, "score")
        rsi = _number(row, "rsi14", -1)
        adx = _number(row, "adx14", -1)
        plus_di = _number(row, "plus_di14", -1)
        minus_di = _number(row, "minus_di14", -1)
        rs = _number(row, "relative_strength_ratio_63", 0)
        turnover = _number(row, "average_daily_traded_value_20_inr", 0)
        volume_ratio = _number(row, "volume_ratio_20", 0)
        ema20_distance = _number(row, "distance_ema20_pct", 999)
        close = _number(row, "close")
        ema50 = _number(row, "ema50")
        ema200 = _number(row, "ema200")
        weekly_bull = bool(row.get("weekly_bull"))
        setup = str(row.get("setup") or "Watch")

        checks = {
            "book_score": score >= min_book_score,
            "weekly_trend": weekly_bull,
            "daily_trend": close > ema50 and ema50 > ema200,
            "liquidity": turnover >= min_priority_liquidity,
            "relative_strength": rs >= min_rs,
            "adx_direction": adx >= min_adx and plus_di > minus_di,
            "rsi_zone": min_rsi <= rsi <= max_rsi,
            "not_overextended": min_ema20_distance <= ema20_distance <= max_ema20_distance,
            "actionable_setup": setup in {"Breakout", "Trend pullback", "Momentum continuation"},
            "breakout_volume": setup != "Breakout" or volume_ratio >= breakout_min_volume,
        }
        eligible = all(checks.values())

        # Transparent 100-point review score: preserve the original book score
        # as the anchor, then reward confirmation and liquidity, and penalise
        # late/overextended entries.
        priority = score * 3.0
        priority += 8 if weekly_bull else 0
        priority += 5 if close > ema50 else 0
        priority += 2 if ema50 > ema200 else 0
        if adx >= 30:
            priority += 10
        elif adx >= 25:
            priority += 8
        elif adx >= 20:
            priority += 6
        elif adx >= min_adx:
            priority += 4
        priority += 5 if plus_di > minus_di else 0
        if rs >= min_rs:
            priority += min(15, 8 + (rs - min_rs) * 35)
        # Scaled liquidity contribution reaches full marks at ~₹100 Cr/day.
        import math
        turnover_crore = max(turnover / 10_000_000, 0.1)
        priority += max(0.0, min(10.0, (math.log10(turnover_crore / 10) + 1) * 10))
        if volume_ratio >= 2:
            priority += 10
        elif volume_ratio >= 1.5:
            priority += 8
        elif volume_ratio >= 1.2:
            priority += 6
        elif volume_ratio >= 1:
            priority += 3
        priority += {"Breakout": 5, "Trend pullback": 4, "Momentum continuation": 2}.get(setup, 0)
        priority -= max(0.0, min(20.0, ema20_distance - 8)) * 1.2
        priority -= max(0.0, min(20.0, rsi - 72)) * 0.5
        priority = round(max(0.0, min(100.0, priority)), 1)

        failed_checks = [name for name, passed in checks.items() if not passed]
        reasons = []
        if weekly_bull and close > ema50 and ema50 > ema200:
            reasons.append("daily and weekly trend alignment")
        if rs >= min_rs:
            reasons.append("outperforming NIFTY over 63 sessions")
        if adx >= min_adx and plus_di > minus_di:
            reasons.append("ADX confirms positive directional trend")
        if turnover >= min_priority_liquidity:
            reasons.append("adequate average traded value")
        if setup == "Breakout" and volume_ratio >= breakout_min_volume:
            reasons.append("breakout has volume confirmation")
        elif setup == "Trend pullback":
            reasons.append("trend pullback structure")
        elif setup == "Momentum continuation":
            reasons.append("momentum continuation structure")

        flags = []
        if ema20_distance > 8:
            flags.append("extended above EMA20")
        if rsi > 75:
            flags.append("RSI elevated")
        if volume_ratio < 1:
            flags.append("latest volume below 20-day average")
        if turnover < min_priority_liquidity:
            flags.append("below priority liquidity floor")
        if close < ema50:
            flags.append("below EMA50")

        row["priority_score"] = priority
        row["priority_eligible"] = eligible
        row["priority_status"] = (
            "Priority" if eligible and priority >= min_priority_score
            else "Qualified watch" if eligible
            else "Not shortlisted"
        )
        row["priority_reasons"] = reasons
        row["priority_failed_checks"] = failed_checks
        row["priority_risk_flags"] = flags
        decorated.append(row)

    decorated.sort(
        key=lambda row: (
            row["priority_status"] == "Priority",
            row["priority_eligible"],
            row["priority_score"],
            _number(row, "score"),
            _number(row, "relative_strength_ratio_63"),
            _number(row, "market_cap_inr"),
        ),
        reverse=True,
    )
    for index, row in enumerate(decorated, start=1):
        row["overall_rank"] = index
    priority_rank = 0
    for row in decorated:
        if row["priority_status"] == "Priority":
            priority_rank += 1
            row["priority_rank"] = priority_rank
        else:
            row["priority_rank"] = None
    return decorated
