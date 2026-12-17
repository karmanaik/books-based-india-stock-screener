import unittest
import numpy as np
import pandas as pd

from src.indicators import ema, kst_intermediate_daily, rsi_wilder, atr_wilder, adx_dmi, obv_series, analyze_symbol, weekly_bars


class IndicatorTests(unittest.TestCase):
    def setUp(self):
        idx = pd.bdate_range("2023-01-02", periods=300)
        close = pd.Series(np.linspace(100, 180, len(idx)), index=idx)
        self.frame = pd.DataFrame(
            {
                "Open": close * 0.999,
                "High": close * 1.01,
                "Low": close * 0.99,
                "Close": close,
                "Volume": pd.Series(100000 + np.arange(len(idx)) * 10, index=idx),
            },
            index=idx,
        )

    def test_ema_has_expected_length_and_trend(self):
        result = ema(self.frame["Close"], 20)
        self.assertEqual(len(result), len(self.frame))
        self.assertGreater(result.iloc[-1], result.iloc[-2])

    def test_rsi_is_bounded(self):
        result = rsi_wilder(self.frame["Close"], 14).dropna()
        self.assertTrue(((result >= 0) & (result <= 100)).all())

    def test_atr_positive(self):
        result = atr_wilder(self.frame, 14).dropna()
        self.assertTrue((result > 0).all())


    def test_adx_and_directional_indicators_are_bounded(self):
        adx, plus_di, minus_di = adx_dmi(self.frame, 14)
        valid = adx.dropna()
        self.assertGreater(len(valid), 0)
        self.assertTrue(((valid >= 0) & (valid <= 100)).all())
        self.assertTrue(((plus_di.dropna() >= 0) & (plus_di.dropna() <= 100)).all())
        self.assertTrue(((minus_di.dropna() >= 0) & (minus_di.dropna() <= 100)).all())

    def test_kst_and_obv_lengths(self):
        kst, signal = kst_intermediate_daily(self.frame["Close"])
        obv = obv_series(self.frame["Close"], self.frame["Volume"])
        self.assertEqual(len(kst), len(self.frame))
        self.assertEqual(len(signal), len(self.frame))
        self.assertEqual(len(obv), len(self.frame))

    def test_weekly_bars_exclude_incomplete_current_week(self):
        frame = self.frame.iloc[:260].copy()
        frame = frame.loc[:"2023-12-28"]
        weekly = weekly_bars(frame)
        self.assertLessEqual(weekly.index[-1], frame.index[-1])

    def test_full_screen_outputs_score_out_of_ten(self):
        cfg = {
            "market_data": {"min_history_bars": 210},
            "screen": {},
            "risk": {"account_equity_inr": None, "atr_stop_multiple": 2},
        }
        result = analyze_symbol("TEST.NS", self.frame, None, 100_000_000_000, "Test Ltd", cfg)
        self.assertGreaterEqual(result["score"], 0)
        self.assertLessEqual(result["score"], 10)
        self.assertEqual(result["score_max"], 10)
        self.assertIn("adx14", result)
        self.assertIn("average_daily_traded_value_20_inr", result)
        self.assertIn(result["setup"], ["Breakout", "Trend pullback", "Momentum continuation", "Watch"])


if __name__ == "__main__":
    unittest.main()
