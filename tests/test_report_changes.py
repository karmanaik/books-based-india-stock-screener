import unittest

from src.report import _build_changes


class ReportChangeTests(unittest.TestCase):
    def test_entering_priority_band_is_highlighted(self):
        previous = {
            "ranked": [{
                "symbol": "ABC.NS",
                "score": 8,
                "setup": "Trend pullback",
                "priority_status": "Qualified watch",
                "priority_score": 80.0,
                "priority_rank": None,
            }]
        }
        current = [{
            "symbol": "ABC.NS",
            "score": 8,
            "setup": "Trend pullback",
            "priority_status": "Priority",
            "priority_score": 83.0,
            "priority_rank": 4,
        }]
        changes = _build_changes(current, previous)
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]["type"], "Entered priority band")

    def test_leaving_priority_band_is_highlighted(self):
        previous = {
            "ranked": [{
                "symbol": "ABC.NS",
                "score": 8,
                "setup": "Trend pullback",
                "priority_status": "Priority",
                "priority_score": 83.0,
                "priority_rank": 4,
            }]
        }
        current = [{
            "symbol": "ABC.NS",
            "score": 7,
            "setup": "Watch",
            "priority_status": "Not shortlisted",
            "priority_score": 70.0,
            "priority_rank": None,
        }]
        changes = _build_changes(current, previous)
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]["type"], "Left priority band")

    def test_legacy_snapshot_does_not_create_rank_noise(self):
        previous = {
            "ranked": [{
                "symbol": "ABC.NS",
                "score": 8,
                "setup": "Trend pullback",
            }]
        }
        current = [{
            "symbol": "ABC.NS",
            "score": 8,
            "setup": "Trend pullback",
            "priority_status": "Priority",
            "priority_score": 83.0,
            "priority_rank": 4,
            "overall_rank": 1,
        }]
        self.assertEqual(_build_changes(current, previous), [])


if __name__ == "__main__":
    unittest.main()
