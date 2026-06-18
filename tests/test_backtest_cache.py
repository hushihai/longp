import csv
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import backtest
from strategy import StrategyResult


class BacktestCacheTest(unittest.TestCase):
    def test_read_candle_rows_returns_ohlcv_rows_from_cache(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            original = backtest.CACHE_DIR
            backtest.CACHE_DIR = Path(tmpdir)
            try:
                path = backtest.CACHE_DIR / "AAA.US.csv"
                start = date(2026, 1, 1)
                with path.open("w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=["date", "open", "high", "low", "close", "volume", "turnover"])
                    writer.writeheader()
                    for i in range(40):
                        close = 100 + i
                        writer.writerow({
                            "date": (start + timedelta(days=i)).isoformat(),
                            "open": close - 1,
                            "high": close + 2,
                            "low": close - 2,
                            "close": close,
                            "volume": 1_000_000 + i,
                            "turnover": 120_000_000 + i,
                        })

                rows = backtest._read_candle_rows("AAA.US", start + timedelta(days=39), min_days=35)

                self.assertEqual(len(rows), 35)
                self.assertEqual(rows[-1].close, 139)
                self.assertEqual(rows[-1].turnover, 120_000_039)
            finally:
                backtest.CACHE_DIR = original

    def test_has_forward_data_requires_a_future_cached_row(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            original = backtest.CACHE_DIR
            backtest.CACHE_DIR = Path(tmpdir)
            try:
                path = backtest.CACHE_DIR / "AAA.US.csv"
                start = date(2026, 6, 15)
                with path.open("w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=["date", "open", "high", "low", "close", "volume", "turnover"])
                    writer.writeheader()
                    for i in range(2):
                        writer.writerow({
                            "date": (start + timedelta(days=i)).isoformat(),
                            "open": 100,
                            "high": 101,
                            "low": 99,
                            "close": 100,
                            "volume": 1_000_000,
                            "turnover": 100_000_000,
                        })

                self.assertTrue(backtest._has_forward_data("AAA.US", start, start + timedelta(days=2)))
                self.assertFalse(backtest._has_forward_data("AAA.US", start + timedelta(days=1), start + timedelta(days=2)))
            finally:
                backtest.CACHE_DIR = original

    def test_cache_needs_refresh_when_existing_rows_do_not_cover_requested_days(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            original = backtest.CACHE_DIR
            backtest.CACHE_DIR = Path(tmpdir)
            try:
                path = backtest.CACHE_DIR / "AAA.US.csv"
                start = date(2026, 1, 1)
                with path.open("w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=["date", "open", "high", "low", "close", "volume", "turnover"])
                    writer.writeheader()
                    for i in range(120):
                        writer.writerow({
                            "date": (start + timedelta(days=i)).isoformat(),
                            "open": 100,
                            "high": 101,
                            "low": 99,
                            "close": 100,
                            "volume": 1_000_000,
                            "turnover": 100_000_000,
                        })

                self.assertTrue(backtest._cache_needs_refresh("AAA.US", days=365))
                self.assertFalse(backtest._cache_needs_refresh("AAA.US", days=90))
            finally:
                backtest.CACHE_DIR = original

    def test_read_candle_rows_rejects_stale_cache_before_decision_day(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            original = backtest.CACHE_DIR
            backtest.CACHE_DIR = Path(tmpdir)
            try:
                path = backtest.CACHE_DIR / "AAA.US.csv"
                start = date(2026, 1, 1)
                with path.open("w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=["date", "open", "high", "low", "close", "volume", "turnover"])
                    writer.writeheader()
                    for i in range(40):
                        writer.writerow({
                            "date": (start + timedelta(days=i)).isoformat(),
                            "open": 100,
                            "high": 101,
                            "low": 99,
                            "close": 100,
                            "volume": 1_000_000,
                            "turnover": 100_000_000,
                        })

                rows = backtest._read_candle_rows("AAA.US", start + timedelta(days=40), min_days=35)

                self.assertIsNone(rows)
            finally:
                backtest.CACHE_DIR = original

    def test_build_daily_candidates_keeps_cash_fallback_etf_without_market_cap(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            original = backtest.CACHE_DIR
            backtest.CACHE_DIR = Path(tmpdir)
            try:
                path = backtest.CACHE_DIR / "SGOV.US.csv"
                start = date(2026, 5, 1)
                with path.open("w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=["date", "open", "high", "low", "close", "volume", "turnover"])
                    writer.writeheader()
                    for i in range(40):
                        writer.writerow({
                            "date": (start + timedelta(days=i)).isoformat(),
                            "open": 100.0,
                            "high": 100.1,
                            "low": 99.9,
                            "close": 100.0,
                            "volume": 10_000_000,
                            "turnover": 1_000_000_000,
                        })

                candidates = backtest._build_daily_candidates(
                    ctx=None,
                    day=start + timedelta(days=39),
                    symbols=[("SGOV.US", "SGOV")],
                    market_cap_map={},
                    min_market_cap=20_000_000_000,
                    assume_large_if_missing=False,
                )

                self.assertEqual([c.symbol for c in candidates], ["SGOV.US"])
            finally:
                backtest.CACHE_DIR = original

    def test_multi_backtest_allows_same_symbol_on_multiple_days(self):
        day1 = date(2026, 6, 1)
        day2 = date(2026, 6, 2)
        result = StrategyResult(
            symbol="AAA.US",
            name="AAA",
            last_price=100.0,
            score=80.0,
            score_detail="",
            ret_5d=5.0,
            ret_20d=12.0,
            volume_ratio=1.5,
            turnover=1_000_000_000,
            turnover_ratio=1.5,
            market_cap=100_000_000_000,
            ma_alignment="bullish",
            avg_amplitude=2.0,
            suggested_pct=5.0,
            reason="daily",
            risk_note="",
            stop_loss_pct=2.0,
            take_profit_pct=4.0,
            stop_loss_price=98.0,
            take_profit_price=104.0,
        )
        originals = {
            "get_us_trading_days": backtest.get_us_trading_days,
            "_create_quote_context": backtest._create_quote_context,
            "_load_us_symbols": backtest._load_us_symbols,
            "_load_market_cap_map": backtest._load_market_cap_map,
            "_market_snapshot": backtest._market_snapshot,
            "_build_daily_candidates": backtest._build_daily_candidates,
            "calculate_theme_heat": backtest.calculate_theme_heat,
            "assign_candidate_themes": backtest.assign_candidate_themes,
            "_select_daily_top20": backtest._select_daily_top20,
            "evaluate_daily_candidates": backtest.evaluate_daily_candidates,
            "_has_forward_data": backtest._has_forward_data,
            "_with_exit": backtest._with_exit,
        }
        try:
            backtest.get_us_trading_days = lambda start, end: [day1, day2]
            backtest._create_quote_context = lambda: None
            backtest._load_us_symbols = lambda ctx: [("AAA.US", "AAA")]
            backtest._load_market_cap_map = lambda ctx, symbols: {}
            backtest._market_snapshot = lambda ctx, day: object()
            backtest._build_daily_candidates = lambda **kwargs: []
            backtest.calculate_theme_heat = lambda candidates: {}
            backtest.assign_candidate_themes = lambda candidates, heats: None
            backtest._select_daily_top20 = lambda candidates: []
            backtest.evaluate_daily_candidates = lambda candidates, market, min_score=65: [result]
            backtest._has_forward_data = lambda symbol, start, end: True
            backtest._with_exit = lambda r, day, end: r

            days = backtest.run_multi_backtest(day1, day2 + timedelta(days=1), max_stocks=1)

            self.assertEqual([len(results) for _, results in days], [1, 1])
        finally:
            for name, value in originals.items():
                setattr(backtest, name, value)

    def test_fuse_cooldown_uses_cash_fallback_instead_of_skipping_day(self):
        day1 = date(2026, 6, 1)
        day2 = date(2026, 6, 2)
        loss_result = StrategyResult(
            symbol="AAA.US",
            name="AAA",
            last_price=100.0,
            score=80.0,
            score_detail="",
            ret_5d=5.0,
            ret_20d=12.0,
            volume_ratio=1.5,
            turnover=1_000_000_000,
            turnover_ratio=1.5,
            market_cap=100_000_000_000,
            ma_alignment="bullish",
            avg_amplitude=2.0,
            suggested_pct=5.0,
            reason="daily",
            risk_note="",
            stop_loss_pct=2.0,
            take_profit_pct=4.0,
            stop_loss_price=98.0,
            take_profit_price=104.0,
            forward_return=-6.5,
        )
        cash_result = StrategyResult(
            symbol="SGOV.US",
            name="SGOV",
            last_price=100.0,
            score=66.0,
            score_detail="",
            ret_5d=0.1,
            ret_20d=0.3,
            volume_ratio=1.0,
            turnover=500_000_000,
            turnover_ratio=1.0,
            market_cap=0.0,
            ma_alignment="neutral",
            avg_amplitude=0.1,
            suggested_pct=5.0,
            reason="fallback_daily",
            risk_note="",
            stop_loss_pct=0.5,
            take_profit_pct=1.0,
            stop_loss_price=99.5,
            take_profit_price=101.0,
        )
        cash_candidate = backtest.StrategyCandidate(
            symbol="SGOV.US",
            name="SGOV",
            last_price=100.0,
            closes=[100.0] * 30,
            highs=[100.1] * 30,
            lows=[99.9] * 30,
            volumes=[1_000_000] * 30,
            turnover=500_000_000,
            turnover_ratio=1.0,
            volume_ratio=1.0,
        )
        originals = {
            "get_us_trading_days": backtest.get_us_trading_days,
            "_create_quote_context": backtest._create_quote_context,
            "_load_us_symbols": backtest._load_us_symbols,
            "_load_market_cap_map": backtest._load_market_cap_map,
            "_market_snapshot": backtest._market_snapshot,
            "_build_daily_candidates": backtest._build_daily_candidates,
            "calculate_theme_heat": backtest.calculate_theme_heat,
            "assign_candidate_themes": backtest.assign_candidate_themes,
            "_select_daily_top20": backtest._select_daily_top20,
            "evaluate_daily_candidates": backtest.evaluate_daily_candidates,
            "_has_forward_data": backtest._has_forward_data,
            "_with_exit": backtest._with_exit,
        }
        try:
            evaluate_calls = []
            backtest.get_us_trading_days = lambda start, end: [day1, day2]
            backtest._create_quote_context = lambda: None
            backtest._load_us_symbols = lambda ctx: [("AAA.US", "AAA"), ("SGOV.US", "SGOV")]
            backtest._load_market_cap_map = lambda ctx, symbols: {}
            backtest._market_snapshot = lambda ctx, day: object()
            backtest._build_daily_candidates = lambda **kwargs: [cash_candidate]
            backtest.calculate_theme_heat = lambda candidates: {}
            backtest.assign_candidate_themes = lambda candidates, heats: None
            backtest._select_daily_top20 = lambda candidates: candidates
            def fake_evaluate(candidates, market, min_score=65):
                evaluate_calls.append([c.symbol for c in candidates])
                if len(evaluate_calls) == 1:
                    return [loss_result]
                return [cash_result] if candidates and candidates[0].symbol == "SGOV.US" else []

            backtest.evaluate_daily_candidates = fake_evaluate
            backtest._has_forward_data = lambda symbol, start, end: True
            backtest._with_exit = lambda r, day, end: r

            days = backtest.run_multi_backtest(day1, day2 + timedelta(days=1), max_stocks=2)

            self.assertEqual(days[0][1][0].symbol, "AAA.US")
            self.assertEqual(days[1][1][0].symbol, "SGOV.US")
        finally:
            for name, value in originals.items():
                setattr(backtest, name, value)

    def test_fuse_cooldown_tries_next_cash_fallback_when_first_lacks_forward_data(self):
        day1 = date(2026, 6, 1)
        day2 = date(2026, 6, 2)
        loss_result = StrategyResult(
            symbol="AAA.US",
            name="AAA",
            last_price=100.0,
            score=80.0,
            score_detail="",
            ret_5d=5.0,
            ret_20d=12.0,
            volume_ratio=1.5,
            turnover=1_000_000_000,
            turnover_ratio=1.5,
            market_cap=100_000_000_000,
            ma_alignment="bullish",
            avg_amplitude=2.0,
            suggested_pct=5.0,
            reason="daily",
            risk_note="",
            stop_loss_pct=2.0,
            take_profit_pct=4.0,
            stop_loss_price=98.0,
            take_profit_price=104.0,
            forward_return=-6.5,
        )

        def cash_candidate(symbol):
            return backtest.StrategyCandidate(
                symbol=symbol,
                name=symbol,
                last_price=100.0,
                closes=[100.0] * 30,
                highs=[100.1] * 30,
                lows=[99.9] * 30,
                volumes=[1_000_000] * 30,
                turnover=500_000_000,
                turnover_ratio=1.0,
                volume_ratio=1.0,
            )

        def cash_result(symbol):
            return StrategyResult(
                symbol=symbol,
                name=symbol,
                last_price=100.0,
                score=66.0,
                score_detail="",
                ret_5d=0.1,
                ret_20d=0.3,
                volume_ratio=1.0,
                turnover=500_000_000,
                turnover_ratio=1.0,
                market_cap=0.0,
                ma_alignment="neutral",
                avg_amplitude=0.1,
                suggested_pct=5.0,
                reason="fallback_daily",
                risk_note="",
                stop_loss_pct=0.5,
                take_profit_pct=1.0,
                stop_loss_price=99.5,
                take_profit_price=101.0,
            )

        originals = {
            "get_us_trading_days": backtest.get_us_trading_days,
            "_create_quote_context": backtest._create_quote_context,
            "_load_us_symbols": backtest._load_us_symbols,
            "_load_market_cap_map": backtest._load_market_cap_map,
            "_market_snapshot": backtest._market_snapshot,
            "_build_daily_candidates": backtest._build_daily_candidates,
            "calculate_theme_heat": backtest.calculate_theme_heat,
            "assign_candidate_themes": backtest.assign_candidate_themes,
            "_select_daily_top20": backtest._select_daily_top20,
            "evaluate_daily_candidates": backtest.evaluate_daily_candidates,
            "_has_forward_data": backtest._has_forward_data,
            "_with_exit": backtest._with_exit,
        }
        try:
            evaluate_calls = []
            backtest.get_us_trading_days = lambda start, end: [day1, day2]
            backtest._create_quote_context = lambda: None
            backtest._load_us_symbols = lambda ctx: [("AAA.US", "AAA"), ("SGOV.US", "SGOV"), ("BIL.US", "BIL")]
            backtest._load_market_cap_map = lambda ctx, symbols: {}
            backtest._market_snapshot = lambda ctx, day: object()
            backtest._build_daily_candidates = lambda **kwargs: [cash_candidate("SGOV.US"), cash_candidate("BIL.US")]
            backtest.calculate_theme_heat = lambda candidates: {}
            backtest.assign_candidate_themes = lambda candidates, heats: None
            backtest._select_daily_top20 = lambda candidates: candidates

            def fake_evaluate(candidates, market, min_score=65):
                evaluate_calls.append([c.symbol for c in candidates])
                if len(evaluate_calls) == 1:
                    return [loss_result]
                return [cash_result(candidates[0].symbol)] if candidates else []

            backtest.evaluate_daily_candidates = fake_evaluate
            backtest._has_forward_data = lambda symbol, start, end: symbol != "SGOV.US"
            backtest._with_exit = lambda r, day, end: r

            days = backtest.run_multi_backtest(day1, day2 + timedelta(days=1), max_stocks=3)

            self.assertEqual(days[1][1][0].symbol, "BIL.US")
        finally:
            for name, value in originals.items():
                setattr(backtest, name, value)

    def test_multi_backtest_uses_cash_fallback_when_normal_day_has_no_signal(self):
        day1 = date(2026, 6, 1)
        cash_candidate = backtest.StrategyCandidate(
            symbol="SGOV.US",
            name="SGOV",
            last_price=100.0,
            closes=[100.0] * 30,
            highs=[100.1] * 30,
            lows=[99.9] * 30,
            volumes=[1_000_000] * 30,
            turnover=500_000_000,
            turnover_ratio=1.0,
            volume_ratio=1.0,
        )
        cash_result = StrategyResult(
            symbol="SGOV.US",
            name="SGOV",
            last_price=100.0,
            score=66.0,
            score_detail="",
            ret_5d=0.1,
            ret_20d=0.3,
            volume_ratio=1.0,
            turnover=500_000_000,
            turnover_ratio=1.0,
            market_cap=0.0,
            ma_alignment="neutral",
            avg_amplitude=0.1,
            suggested_pct=5.0,
            reason="fallback_daily",
            risk_note="",
            stop_loss_pct=0.5,
            take_profit_pct=1.0,
            stop_loss_price=99.5,
            take_profit_price=101.0,
        )
        originals = {
            "get_us_trading_days": backtest.get_us_trading_days,
            "_create_quote_context": backtest._create_quote_context,
            "_load_us_symbols": backtest._load_us_symbols,
            "_load_market_cap_map": backtest._load_market_cap_map,
            "_market_snapshot": backtest._market_snapshot,
            "_build_daily_candidates": backtest._build_daily_candidates,
            "calculate_theme_heat": backtest.calculate_theme_heat,
            "assign_candidate_themes": backtest.assign_candidate_themes,
            "_select_daily_top20": backtest._select_daily_top20,
            "evaluate_daily_candidates": backtest.evaluate_daily_candidates,
            "_has_forward_data": backtest._has_forward_data,
            "_with_exit": backtest._with_exit,
        }
        try:
            evaluate_calls = []
            backtest.get_us_trading_days = lambda start, end: [day1]
            backtest._create_quote_context = lambda: None
            backtest._load_us_symbols = lambda ctx: [("SGOV.US", "SGOV")]
            backtest._load_market_cap_map = lambda ctx, symbols: {}
            backtest._market_snapshot = lambda ctx, day: object()
            backtest._build_daily_candidates = lambda **kwargs: [cash_candidate]
            backtest.calculate_theme_heat = lambda candidates: {}
            backtest.assign_candidate_themes = lambda candidates, heats: None
            backtest._select_daily_top20 = lambda candidates: []

            def fake_evaluate(candidates, market, min_score=65):
                evaluate_calls.append([c.symbol for c in candidates])
                return [cash_result] if candidates else []

            backtest.evaluate_daily_candidates = fake_evaluate
            backtest._has_forward_data = lambda symbol, start, end: True
            backtest._with_exit = lambda r, day, end: r

            days = backtest.run_multi_backtest(day1, day1 + timedelta(days=1), max_stocks=1)

            self.assertEqual(days[0][1][0].symbol, "SGOV.US")
        finally:
            for name, value in originals.items():
                setattr(backtest, name, value)



if __name__ == "__main__":
    unittest.main()
