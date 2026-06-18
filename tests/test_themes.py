import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from strategy import StrategyCandidate
from themes import assign_candidate_themes, calculate_theme_heat


def candidate(symbol, ret1=0.0, ret5=0.0, turnover_ratio=1.0, volume_ratio=1.0):
    base = 100.0
    day_minus_5 = base
    day_minus_1 = base * (1 + ret5 / 100) / (1 + ret1 / 100)
    current = day_minus_1 * (1 + ret1 / 100)
    closes = [base] * 25 + [day_minus_5, base, base, day_minus_1, current]
    highs = [c * 1.02 for c in closes]
    lows = [c * 0.98 for c in closes]
    volumes = [1_000_000] * len(closes)
    volumes[-1] = int(1_000_000 * volume_ratio)
    return StrategyCandidate(
        symbol=symbol,
        name=symbol,
        last_price=current,
        closes=closes,
        highs=highs,
        lows=lows,
        volumes=volumes,
        turnover=500_000_000,
        turnover_ratio=turnover_ratio,
        volume_ratio=volume_ratio,
        market_cap=30_000_000_000,
    )


class ThemeTest(unittest.TestCase):
    def test_calculate_theme_heat_marks_semiconductors_hot_on_broad_volume_move(self):
        candidates = [
            candidate("SMH.US", ret1=2.5, ret5=6.0, turnover_ratio=1.8, volume_ratio=1.7),
            candidate("NVDA.US", ret1=3.0, ret5=7.0, turnover_ratio=2.0, volume_ratio=1.9),
            candidate("KLAC.US", ret1=4.0, ret5=9.0, turnover_ratio=2.2, volume_ratio=2.0),
            candidate("LRCX.US", ret1=4.5, ret5=8.0, turnover_ratio=1.9, volume_ratio=1.8),
        ]

        heats = calculate_theme_heat(candidates)

        self.assertIn("semiconductor", heats)
        self.assertEqual(heats["semiconductor"].status, "hot")
        self.assertGreaterEqual(heats["semiconductor"].score, 70)

    def test_assign_candidate_themes_sets_theme_and_heat_on_candidates(self):
        candidates = [candidate("KLAC.US", ret1=4.0, ret5=9.0, turnover_ratio=2.0, volume_ratio=2.0)]
        heats = calculate_theme_heat(candidates)

        assign_candidate_themes(candidates, heats)

        self.assertEqual(candidates[0].theme, "semiconductor")
        self.assertGreater(candidates[0].theme_score, 0)


if __name__ == "__main__":
    unittest.main()
