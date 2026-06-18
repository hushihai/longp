import sys
import unittest
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from strategy import (
    MarketSnapshot,
    StrategyCandidate,
    build_exit_plan,
    evaluate_candidates,
    evaluate_daily_candidates,
    simulate_exit,
)


@dataclass
class Row:
    high: float
    low: float
    close: float


def make_candidate(symbol="AAA.US", leveraged=False, turnover_ratio=2.0):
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
        turnover_ratio=turnover_ratio,
        volume_ratio=2.0,
        market_cap=30_000_000_000,
        avg_turnover_20d=250_000_000,
        is_leveraged=leveraged,
    )


class StrategyTest(unittest.TestCase):
    def test_dynamic_exit_plan_uses_recent_amplitude_for_leveraged_pullback(self):
        candidate = make_candidate(leveraged=True)

        plan = build_exit_plan(candidate)

        self.assertGreaterEqual(plan.stop_loss_pct, 4.0)
        self.assertGreaterEqual(plan.take_profit_pct, 8.0)
        self.assertLess(plan.stop_loss_price, candidate.last_price)
        self.assertGreater(plan.take_profit_price, candidate.last_price)

    def test_simulate_exit_uses_stop_loss_when_same_day_hits_stop_and_take_profit(self):
        candidate = make_candidate()
        result = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "bullish"}), min_score=65)[0]
        row = Row(high=result.take_profit_price * 1.01, low=result.stop_loss_price * 0.99, close=result.last_price)

        exit_result = simulate_exit(result, [row])

        self.assertEqual(exit_result.exit_reason, "stop_loss")
        self.assertEqual(exit_result.exit_price, result.stop_loss_price)
        self.assertLess(exit_result.forward_return, 0)

    def test_evaluate_candidates_filters_stock_when_market_is_not_bullish(self):
        candidate = make_candidate()

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "bearish", "SPY.US": "bearish"}), min_score=65)

        self.assertEqual(results, [])

    def test_cooling_pool_no_longer_blocks_strong_stock_signal(self):
        candidate = make_candidate("SNDK.US")
        candidate.closes = [100.0] * 27 + [105.0, 104.0, 113.0]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.03 for c in candidate.closes[:-1]] + [114.0]
        candidate.lows = [c * 0.97 for c in candidate.closes[:-1]] + [105.0]
        candidate.volumes = [5_000_000] * 25 + [7_000_000, 8_000_000, 9_000_000, 8_000_000, 12_000_000]
        candidate.turnover = 2_000_000_000
        candidate.turnover_ratio = 2.0
        candidate.volume_ratio = 2.0
        candidate.market_cap = 200_000_000_000
        candidate.avg_turnover_20d = 1_000_000_000
        candidate.theme = "semiconductor"
        candidate.theme_score = 80.0
        candidate.theme_status = "hot"

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "bullish", "SPY.US": "bullish"}), min_score=0)

        self.assertEqual(len(results), 1)

    def test_unapproved_leveraged_etf_is_filtered_even_when_signal_is_strong(self):
        candidate = make_candidate("CONL.US", leveraged=True)
        candidate.closes = [7.0] * 25 + [7.4, 7.2, 7.3, 7.25, 7.35]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.03 for c in candidate.closes]
        candidate.lows = [c * 0.97 for c in candidate.closes]
        candidate.volumes = [20_000_000] * 25 + [25_000_000, 22_000_000, 23_000_000, 21_000_000, 32_000_000]
        candidate.turnover = 255_000_000
        candidate.turnover_ratio = 1.6
        candidate.volume_ratio = 1.6
        candidate.market_cap = 0

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "mixed", "SPY.US": "mixed"}), min_score=0)

        self.assertEqual(results, [])

    def test_inverse_etf_allowed_when_market_is_bearish(self):
        candidate = make_candidate("SQQQ.US", leveraged=True)
        candidate.closes = [50.0] * 25 + [53.0, 52.5, 54.0, 53.5, 58.5]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.03 for c in candidate.closes[:-1]] + [59.0]
        candidate.lows = [c * 0.97 for c in candidate.closes[:-1]] + [54.0]
        candidate.volumes = [80_000_000] * 25 + [90_000_000, 85_000_000, 95_000_000, 90_000_000, 120_000_000]
        candidate.turnover = 6_500_000_000
        candidate.turnover_ratio = 1.6
        candidate.volume_ratio = 1.4
        candidate.market_cap = 0

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "bearish", "SPY.US": "bearish"}), min_score=0)

        self.assertEqual(len(results), 1)
        self.assertIn(results[0].entry_type, {"leveraged_trend_breakout", "leveraged_rebound"})

    def test_inverse_etf_blocked_when_market_is_bullish(self):
        candidate = make_candidate("SQQQ.US", leveraged=True)
        candidate.closes = [50.0] * 25 + [53.0, 52.5, 54.0, 53.5, 58.5]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.03 for c in candidate.closes[:-1]] + [59.0]
        candidate.lows = [c * 0.97 for c in candidate.closes[:-1]] + [54.0]
        candidate.volumes = [80_000_000] * 25 + [90_000_000, 85_000_000, 95_000_000, 90_000_000, 120_000_000]
        candidate.turnover = 6_500_000_000
        candidate.turnover_ratio = 1.6
        candidate.volume_ratio = 1.4
        candidate.market_cap = 0

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "bullish", "SPY.US": "bullish"}), min_score=0)

        self.assertEqual(results, [])

    def test_inverse_etf_blocked_in_mixed_market(self):
        candidate = make_candidate("SQQQ.US", leveraged=True)
        candidate.closes = [50.0] * 25 + [53.0, 52.5, 54.0, 53.5, 58.5]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.03 for c in candidate.closes[:-1]] + [59.0]
        candidate.lows = [c * 0.97 for c in candidate.closes[:-1]] + [54.0]
        candidate.volumes = [80_000_000] * 25 + [90_000_000, 85_000_000, 95_000_000, 90_000_000, 120_000_000]
        candidate.turnover = 6_500_000_000
        candidate.turnover_ratio = 1.6
        candidate.volume_ratio = 1.4
        candidate.market_cap = 0

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "mixed", "SPY.US": "mixed"}), min_score=0)

        self.assertEqual(results, [])

    def test_soxs_inverse_allowed_in_bearish_gdx_market(self):
        candidate = make_candidate("SOXS.US", leveraged=True)
        candidate.closes = [30.0] * 25 + [32.0, 31.5, 32.5, 32.0, 35.5]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.03 for c in candidate.closes[:-1]] + [36.0]
        candidate.lows = [c * 0.97 for c in candidate.closes[:-1]] + [33.0]
        candidate.volumes = [50_000_000] * 25 + [55_000_000, 52_000_000, 58_000_000, 55_000_000, 80_000_000]
        candidate.turnover = 2_600_000_000
        candidate.turnover_ratio = 1.6
        candidate.volume_ratio = 1.5
        candidate.market_cap = 0

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "bearish", "SPY.US": "bearish"}), min_score=0)

        self.assertEqual(len(results), 1)

    def test_crypto_stock_is_filtered_even_when_signal_is_strong(self):
        candidate = make_candidate("COIN.US")
        candidate.closes = [220.0] * 25 + [218.0, 220.0, 223.0, 232.35, 260.07]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.03 for c in candidate.closes[:-1]] + [263.0]
        candidate.lows = [c * 0.97 for c in candidate.closes[:-1]] + [235.0]
        candidate.volumes = [15_000_000] * 30
        candidate.turnover = 4_277_000_000
        candidate.turnover_ratio = 2.0
        candidate.volume_ratio = 2.0
        candidate.market_cap = 80_000_000_000
        candidate.theme = "crypto"
        candidate.theme_score = 90.0
        candidate.theme_status = "hot"

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "mixed", "SPY.US": "mixed"}), min_score=0)

        self.assertEqual(results, [])

    def test_fallback_daily_entry_selects_two_liquid_stocks_when_no_primary_signal(self):
        """牛市中无主信号时，保底最多选2只。"""
        candidates = []
        for idx, symbol in enumerate(["MSFT.US", "NVDA.US", "AVGO.US"]):
            candidate = make_candidate(symbol)
            candidate.closes = [100.0] * 25 + [101.0, 100.5, 101.5, 101.0, 102.0 + idx]
            candidate.last_price = candidate.closes[-1]
            candidate.highs = [c * 1.01 for c in candidate.closes]
            candidate.lows = [c * 0.99 for c in candidate.closes]
            candidate.volumes = [10_000_000] * 25 + [12_000_000, 13_000_000, 14_000_000, 15_000_000, 16_000_000]
            candidate.turnover = 2_000_000_000 + idx * 100_000_000
            candidate.turnover_ratio = 1.15 + idx * 0.1
            candidate.volume_ratio = 1.6
            candidate.market_cap = 2_000_000_000_000
            candidate.avg_turnover_20d = 1_500_000_000
            candidate.theme = "semiconductor"
            candidate.theme_score = 60.0 + idx
            candidate.theme_status = "warm"
            candidates.append(candidate)

        results = evaluate_candidates(candidates, MarketSnapshot({"QQQ.US": "bullish", "SPY.US": "bullish"}), min_score=65)

        self.assertEqual(len(results), 2)
        self.assertTrue(all(r.entry_type == "fallback_daily" for r in results))
        self.assertTrue(all(r.suggested_pct == 5.0 for r in results))

    def test_fallback_limits_to_one_in_mixed_market_when_no_primary_signal(self):
        """混合市场中无主信号时，保底只选1只而非3只。"""
        candidates = []
        for idx, symbol in enumerate(["MSFT.US", "NVDA.US", "AVGO.US"]):
            candidate = make_candidate(symbol)
            candidate.closes = [100.0] * 25 + [101.0, 100.5, 101.5, 101.0, 102.0 + idx]
            candidate.last_price = candidate.closes[-1]
            candidate.highs = [c * 1.01 for c in candidate.closes]
            candidate.lows = [c * 0.99 for c in candidate.closes]
            candidate.volumes = [10_000_000] * 25 + [12_000_000, 13_000_000, 14_000_000, 15_000_000, 16_000_000]
            candidate.turnover = 2_000_000_000 + idx * 100_000_000
            candidate.turnover_ratio = 1.15 + idx * 0.1
            candidate.volume_ratio = 1.6
            candidate.market_cap = 2_000_000_000_000
            candidate.avg_turnover_20d = 1_500_000_000
            candidate.theme = "semiconductor"
            candidate.theme_score = 60.0 + idx
            candidate.theme_status = "warm"
            candidates.append(candidate)

        results = evaluate_candidates(candidates, MarketSnapshot({"QQQ.US": "mixed", "SPY.US": "mixed"}), min_score=65)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].entry_type, "fallback_daily")

    def test_daily_fallback_selects_inverse_etf_in_bearish_market(self):
        candidate = make_candidate("SQQQ.US", leveraged=True, turnover_ratio=1.0)
        candidate.closes = [45.0] * 25 + [46.0, 45.5, 46.5, 46.0, 46.8]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.01 for c in candidate.closes]
        candidate.lows = [c * 0.99 for c in candidate.closes]
        candidate.volumes = [80_000_000] * 25 + [90_000_000, 85_000_000, 95_000_000, 90_000_000, 100_000_000]
        candidate.turnover = 4_700_000_000
        candidate.volume_ratio = 1.2

        results = evaluate_daily_candidates([candidate], MarketSnapshot({"QQQ.US": "bearish", "SPY.US": "bearish"}), min_score=65)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].symbol, "SQQQ.US")
        self.assertEqual(results[0].entry_type, "fallback_daily")
        self.assertEqual(results[0].suggested_pct, 5.0)

    def test_fallback_daily_fills_primary_results_to_three(self):
        primary = make_candidate("ORCL.US")
        primary.closes = [170.0] * 25 + [180.0, 185.0, 190.0, 192.0, 248.15]
        primary.last_price = primary.closes[-1]
        primary.highs = [c * 1.03 for c in primary.closes[:-1]] + [249.0]
        primary.lows = [c * 0.97 for c in primary.closes[:-1]] + [235.0]
        primary.volumes = [20_000_000] * 25 + [25_000_000, 28_000_000, 30_000_000, 35_000_000, 60_000_000]
        primary.turnover = 11_681_000_000
        primary.turnover_ratio = 2.9
        primary.volume_ratio = 2.3
        primary.market_cap = 600_000_000_000
        primary.theme = "software_cloud"
        primary.theme_score = 55.0
        primary.theme_status = "warm"

        fallback = make_candidate("MSFT.US")
        fallback.closes = [100.0] * 25 + [101.0, 100.5, 101.5, 101.0, 102.0]
        fallback.last_price = fallback.closes[-1]
        fallback.highs = [c * 1.01 for c in fallback.closes]
        fallback.lows = [c * 0.99 for c in fallback.closes]
        fallback.volumes = [10_000_000] * 25 + [12_000_000, 13_000_000, 14_000_000, 15_000_000, 16_000_000]
        fallback.turnover = 2_000_000_000
        fallback.turnover_ratio = 1.15
        fallback.volume_ratio = 1.6
        fallback.market_cap = 2_000_000_000_000
        fallback.avg_turnover_20d = 1_500_000_000
        fallback.theme = "software_cloud"
        fallback.theme_score = 60.0
        fallback.theme_status = "warm"

        results = evaluate_candidates([primary, fallback], MarketSnapshot({"QQQ.US": "bullish", "SPY.US": "bullish"}), min_score=65)

        self.assertEqual(len(results), 2)
        self.assertEqual({r.entry_type for r in results}, {"fallback_daily", "breakout_first"})

    def test_fallback_daily_allows_neutral_liquid_stock_when_not_chasing(self):
        candidate = make_candidate("JPM.US")
        candidate.closes = [100.0] * 25 + [100.5, 100.2, 101.0, 100.7, 101.5]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.008 for c in candidate.closes]
        candidate.lows = [c * 0.992 for c in candidate.closes]
        candidate.volumes = [10_000_000] * 25 + [12_000_000, 12_500_000, 13_000_000, 13_500_000, 14_000_000]
        candidate.turnover = 1_500_000_000
        candidate.turnover_ratio = 1.2
        candidate.volume_ratio = 1.4
        candidate.market_cap = 500_000_000_000
        candidate.avg_turnover_20d = 1_000_000_000
        candidate.theme = ""
        candidate.theme_score = 0.0
        candidate.theme_status = "cold"

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "bullish", "SPY.US": "bullish"}), min_score=65)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].entry_type, "fallback_daily")

    def test_fallback_daily_entry_selects_liquid_stock_when_no_primary_signal(self):
        candidate = make_candidate("MSFT.US")
        candidate.closes = [100.0] * 25 + [101.0, 100.5, 101.5, 101.0, 102.0]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.01 for c in candidate.closes]
        candidate.lows = [c * 0.99 for c in candidate.closes]
        candidate.volumes = [10_000_000] * 25 + [12_000_000, 13_000_000, 14_000_000, 15_000_000, 16_000_000]
        candidate.turnover = 2_000_000_000
        candidate.turnover_ratio = 1.15
        candidate.volume_ratio = 1.6
        candidate.market_cap = 2_000_000_000_000
        candidate.avg_turnover_20d = 1_500_000_000
        candidate.theme = "software_cloud"
        candidate.theme_score = 60.0
        candidate.theme_status = "warm"

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "bullish", "SPY.US": "bullish"}), min_score=65)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].entry_type, "fallback_daily")
        self.assertEqual(results[0].suggested_pct, 5.0)
        self.assertEqual(results[0].stop_loss_pct, 2.0)
        self.assertEqual(results[0].take_profit_pct, 4.0)

    def test_evaluate_candidates_filters_low_quality_ordinary_stock(self):
        candidate = make_candidate()
        candidate.last_price = 4.5
        candidate.market_cap = 10_000_000_000
        candidate.turnover = 300_000_000
        candidate.avg_turnover_20d = 100_000_000

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "bullish"}), min_score=0)

        self.assertEqual(results, [])

    def test_evaluate_candidates_scores_eligible_stock_with_risk_fields(self):
        candidate = make_candidate()

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "bullish"}), min_score=65)

        self.assertEqual(len(results), 1)
        result = results[0]
        self.assertGreaterEqual(result.score, 65)
        self.assertGreater(result.stop_loss_price, 0)
        self.assertGreater(result.take_profit_price, result.last_price)
        self.assertEqual(result.turnover_ratio, 2.0)

    def test_ordinary_pullback_uses_tighter_exit_than_breakout(self):
        candidate = make_candidate()

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "bullish"}), min_score=65)

        self.assertEqual(len(results), 1)
        result = results[0]
        self.assertEqual(result.entry_type, "pullback")
        self.assertEqual(result.stop_loss_pct, 2.0)
        self.assertEqual(result.take_profit_pct, 5.0)

    def test_low_score_breakout_keeps_signal_but_uses_smaller_position(self):
        candidate = make_candidate("ORCL.US")
        candidate.closes = [170.0] * 25 + [180.0, 185.0, 190.0, 192.0, 248.15]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.03 for c in candidate.closes[:-1]] + [249.0]
        candidate.lows = [c * 0.97 for c in candidate.closes[:-1]] + [235.0]
        candidate.volumes = [20_000_000] * 25 + [25_000_000, 28_000_000, 30_000_000, 35_000_000, 60_000_000]
        candidate.turnover = 11_681_000_000
        candidate.turnover_ratio = 2.9
        candidate.volume_ratio = 2.3
        candidate.market_cap = 600_000_000_000
        candidate.theme = "software_cloud"
        candidate.theme_score = 55.0
        candidate.theme_status = "warm"

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "mixed", "SPY.US": "mixed"}), min_score=65)

        self.assertEqual(len(results), 1)
        result = results[0]
        self.assertEqual(result.entry_type, "breakout_first")
        self.assertGreaterEqual(result.score, 65)
        self.assertLessEqual(result.suggested_pct, 10.0)

    def test_evaluate_candidates_filters_stock_too_far_above_ma5(self):
        candidate = make_candidate()
        candidate.closes = [100.0] * 30 + [110.0]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.02 for c in candidate.closes]
        candidate.lows = [c * 0.98 for c in candidate.closes]
        candidate.turnover = 600_000_000
        candidate.turnover_ratio = 1.4
        candidate.volume_ratio = 1.2

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "bullish"}), min_score=0)

        self.assertEqual(results, [])

    def test_evaluate_candidates_filters_accelerating_entry_without_pullback(self):
        candidate = make_candidate()
        candidate.closes = [100 + i for i in range(29)] + [130.0, 135.0]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.02 for c in candidate.closes]
        candidate.lows = [c * 0.98 for c in candidate.closes]

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "bullish"}), min_score=0)

        self.assertEqual(results, [])

    def test_evaluate_candidates_filters_four_up_days_in_last_five(self):
        candidate = make_candidate()
        candidate.turnover = 600_000_000
        candidate.closes = [100.0] * 26 + [101.0, 102.0, 103.0, 104.0, 103.5]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.02 for c in candidate.closes]
        candidate.lows = [c * 0.98 for c in candidate.closes]

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "bullish"}), min_score=0)

        self.assertEqual(results, [])

    def test_first_breakout_allows_mrvl_early_breakout_with_tight_two_to_one_exit(self):
        candidate = make_candidate("MRVL.US")
        candidate.closes = [160.0] * 27 + [204.84, 219.43, 290.79]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.03 for c in candidate.closes[:-1]] + [291.30]
        candidate.lows = [c * 0.97 for c in candidate.closes[:-1]] + [252.43]
        candidate.volumes = [35_000_000] * 27 + [32_926_892, 112_646_194]
        candidate.turnover = 31_547_000_000
        candidate.turnover_ratio = 4.0
        candidate.volume_ratio = 3.2
        candidate.market_cap = 100_000_000_000
        candidate.theme = "semiconductor"
        candidate.theme_score = 75.0
        candidate.theme_status = "hot"

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "mixed", "SPY.US": "mixed"}), min_score=0)

        self.assertEqual(len(results), 1)
        result = results[0]
        self.assertEqual(result.entry_type, "breakout_first")
        self.assertGreater(result.suggested_pct, 0)
        self.assertEqual(result.stop_loss_pct, 3.5)
        self.assertEqual(result.take_profit_pct, 8.0)
        self.assertEqual(result.max_hold_days, 4)

    def test_late_breakout_filters_mrvl_after_multiple_large_up_days(self):
        candidate = make_candidate("MRVL.US")
        candidate.closes = [160.0] * 25 + [204.84, 219.43, 290.79, 301.65, 316.43]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.03 for c in candidate.closes[:-1]] + [321.50]
        candidate.lows = [c * 0.97 for c in candidate.closes[:-1]] + [277.56]
        candidate.volumes = [35_000_000] * 25 + [32_926_892, 112_646_194, 115_542_750, 86_903_499]
        candidate.turnover = 26_305_000_000
        candidate.turnover_ratio = 3.12
        candidate.volume_ratio = 2.27
        candidate.market_cap = 100_000_000_000

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "mixed", "SPY.US": "mixed"}), min_score=0)

        self.assertEqual(results, [])

    def test_leveraged_trend_breakout_allows_dram(self):
        candidate = make_candidate("DRAM.US", leveraged=True)
        candidate.closes = [55.0] * 25 + [65.70, 57.37, 59.07, 57.37, 65.12]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.03 for c in candidate.closes[:-1]] + [65.12]
        candidate.lows = [c * 0.97 for c in candidate.closes[:-1]] + [58.0]
        candidate.volumes = [2_000_000] * 25 + [2_400_000, 2_100_000, 2_200_000, 2_300_000, 2_400_000]
        candidate.turnover = 2_975_000_000
        candidate.turnover_ratio = 1.27
        candidate.volume_ratio = 1.2
        candidate.market_cap = 0
        candidate.theme = "semiconductor"
        candidate.theme_score = 70.0
        candidate.theme_status = "warm"

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "mixed", "SPY.US": "mixed"}), min_score=0)

        self.assertEqual(len(results), 1)
        result = results[0]
        self.assertEqual(result.entry_type, "leveraged_trend_breakout")
        self.assertEqual(result.suggested_pct, 10.0)
        self.assertEqual(result.stop_loss_pct, 5.0)
        self.assertEqual(result.take_profit_pct, 10.0)

    def test_non_theme_low_score_breakout_is_filtered(self):
        candidate = make_candidate("NOK.US")
        candidate.closes = [14.0] * 25 + [14.4, 14.9, 15.2, 15.0, 16.25]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.03 for c in candidate.closes[:-1]] + [16.3]
        candidate.lows = [c * 0.97 for c in candidate.closes[:-1]] + [15.0]
        candidate.turnover = 2_740_000_000
        candidate.turnover_ratio = 1.6
        candidate.volume_ratio = 1.2
        candidate.market_cap = 30_000_000_000
        candidate.avg_turnover_20d = 500_000_000

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "mixed", "SPY.US": "mixed"}), min_score=0)

        self.assertEqual(results, [])

    def test_breakout_first_allows_nbis_with_huge_absolute_turnover_even_low_turnover_ratio(self):
        candidate = make_candidate("NBIS.US")
        candidate.closes = [220.0] * 25 + [218.0, 220.0, 223.0, 232.35, 260.07]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.03 for c in candidate.closes[:-1]] + [263.0]
        candidate.lows = [c * 0.97 for c in candidate.closes[:-1]] + [235.0]
        candidate.volumes = [15_000_000] * 30
        candidate.turnover = 4_277_000_000
        candidate.turnover_ratio = 1.09
        candidate.volume_ratio = 0.96
        candidate.market_cap = 20_000_000_000
        candidate.theme = "ai_power"
        candidate.theme_score = 72.0
        candidate.theme_status = "hot"

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "mixed", "SPY.US": "mixed"}), min_score=0)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].entry_type, "breakout_first")

    def test_leveraged_trend_breakout_allows_gdxu(self):
        candidate = make_candidate("GDXU.US", leveraged=True)
        candidate.closes = [93.0] * 25 + [109.0, 112.0, 116.0, 113.0, 128.47]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.03 for c in candidate.closes[:-1]] + [135.65]
        candidate.lows = [c * 0.97 for c in candidate.closes[:-1]] + [120.0]
        candidate.volumes = [1_500_000] * 25 + [1_650_000, 1_720_000, 1_800_000, 1_680_000, 2_100_000]
        candidate.turnover = 235_000_000
        candidate.turnover_ratio = 1.2
        candidate.volume_ratio = 1.2
        candidate.market_cap = 0
        candidate.theme = "gold_miners"
        candidate.theme_score = 70.0
        candidate.theme_status = "hot"

        results = evaluate_candidates([candidate], MarketSnapshot({"GDX.US": "mixed", "GLD.US": "mixed", "SPY.US": "mixed"}), min_score=0)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].entry_type, "leveraged_trend_breakout")

    def test_leveraged_rebound_filters_weak_soxl_washout_close(self):
        candidate = make_candidate("SOXL.US", leveraged=True)
        candidate.closes = [260.0] * 25 + [266.32, 280.54, 262.70, 182.54, 211.44, 201.68]
        candidate.last_price = candidate.closes[-1]
        candidate.highs = [c * 1.03 for c in candidate.closes[:-1]] + [231.02]
        candidate.lows = [c * 0.97 for c in candidate.closes[:-1]] + [157.56]
        candidate.volumes = [50_000_000] * 25 + [42_799_670, 49_817_248, 59_036_010, 108_280_347, 68_180_491, 124_754_262]
        candidate.turnover = 24_131_000_000
        candidate.turnover_ratio = 2.04
        candidate.volume_ratio = 2.08
        candidate.market_cap = 0

        results = evaluate_candidates([candidate], MarketSnapshot({"QQQ.US": "bearish", "SPY.US": "bearish"}), min_score=0)

        self.assertEqual(results, [])


if __name__ == "__main__":
    unittest.main()
