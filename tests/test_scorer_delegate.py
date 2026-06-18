import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from strategy import StrategyCandidate
from scorer import score_candidates


def make_candidate(symbol="AAA.US", closes=None):
    if closes is None:
        closes = [100.0] * 25 + [110.0, 113.0, 112.0, 115.0, 114.0, 116.0]
    highs = [c * 1.03 for c in closes]
    lows = [c * 0.99 for c in closes]
    volumes = [1_000_000 for _ in closes]
    volumes[-1] = 2_000_000
    return StrategyCandidate(
        symbol=symbol,
        name="AAA",
        last_price=closes[-1],
        closes=closes,
        highs=highs,
        lows=lows,
        volumes=volumes,
        turnover=600_000_000,
        turnover_ratio=2.0,
        market_cap=30_000_000_000,
        avg_turnover_20d=250_000_000,
    )


class ScorerDelegateTest(unittest.TestCase):
    def test_score_candidates_delegates_strategy_candidates_to_shared_pipeline(self):
        results = score_candidates([make_candidate()], market_states={"QQQ.US": "bullish"})

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].symbol, "AAA.US")
        self.assertGreater(results[0].take_profit_price, results[0].last_price)

    def test_score_candidates_derives_market_state_from_benchmark_candidates(self):
        target = make_candidate("AAA.US")
        bearish = list(range(200, 169, -1))
        qqq = make_candidate("QQQ.US", closes=bearish)
        spy = make_candidate("SPY.US", closes=bearish)

        results = score_candidates([target, qqq, spy])

        self.assertEqual(results, [])

    def test_score_candidates_excludes_benchmarks_from_results(self):
        target = make_candidate("AAA.US")
        qqq = make_candidate("QQQ.US")
        spy = make_candidate("SPY.US")

        results = score_candidates([target, qqq, spy])

        self.assertEqual([r.symbol for r in results], ["AAA.US"])


if __name__ == "__main__":
    unittest.main()
