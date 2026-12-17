import unittest

from src.priority import rank_candidates


def candidate(**overrides):
    row = {
        "symbol": "TEST.NS",
        "score": 9,
        "score_max": 10,
        "setup": "Trend pullback",
        "weekly_bull": True,
        "close": 120.0,
        "ema50": 110.0,
        "ema200": 100.0,
        "adx14": 35.0,
        "plus_di14": 30.0,
        "minus_di14": 15.0,
        "relative_strength_ratio_63": 1.2,
        "average_daily_traded_value_20_inr": 1_000_000_000,
        "volume_ratio_20": 2.0,
        "rsi14": 60.0,
        "distance_ema20_pct": 2.0,
        "market_cap_inr": 100_000_000_000,
    }
    row.update(overrides)
    return row


class PriorityRankingTests(unittest.TestCase):
    def test_strong_candidate_enters_priority_band(self):
        result = rank_candidates([candidate()], {})[0]
        self.assertEqual(result["priority_status"], "Priority")
        self.assertTrue(result["priority_eligible"])
        self.assertGreaterEqual(result["priority_score"], 82)
        self.assertEqual(result["score"], 9)  # original book score is unchanged

    def test_daily_trend_alignment_is_required(self):
        result = rank_candidates([candidate(close=105)], {})[0]
        self.assertFalse(result["priority_eligible"])
        self.assertIn("daily_trend", result["priority_failed_checks"])

    def test_breakout_needs_volume_confirmation(self):
        result = rank_candidates([candidate(setup="Breakout", volume_ratio_20=1.2)], {})[0]
        self.assertFalse(result["priority_eligible"])
        self.assertIn("breakout_volume", result["priority_failed_checks"])

    def test_overextended_or_overbought_candidate_is_not_priority(self):
        row = candidate(distance_ema20_pct=15, rsi14=82)
        result = rank_candidates([row], {})[0]
        self.assertFalse(result["priority_eligible"])
        self.assertIn("not_overextended", result["priority_failed_checks"])
        self.assertIn("rsi_zone", result["priority_failed_checks"])

    def test_illiquid_candidate_is_not_priority(self):
        result = rank_candidates([candidate(average_daily_traded_value_20_inr=50_000_000)], {})[0]
        self.assertFalse(result["priority_eligible"])
        self.assertIn("liquidity", result["priority_failed_checks"])

    def test_priority_candidates_sort_before_other_stocks(self):
        good = candidate(symbol="GOOD.NS")
        weak = candidate(symbol="WEAK.NS", weekly_bull=False)
        result = rank_candidates([weak, good], {})
        self.assertEqual(result[0]["symbol"], "GOOD.NS")
        self.assertEqual(result[0]["priority_rank"], 1)
        self.assertIsNone(result[1]["priority_rank"])


if __name__ == "__main__":
    unittest.main()
