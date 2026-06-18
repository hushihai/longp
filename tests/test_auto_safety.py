import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import portfolio
from strategy import StrategyResult, apply_position_limits


class FakeOrder:
    def __init__(self, symbol, status, side="Buy", remark="auto-strategy", quantity=10, executed_quantity=0, price=100):
        self.symbol = symbol
        self.status = status
        self.side = side
        self.remark = remark
        self.quantity = quantity
        self.executed_quantity = executed_quantity
        self.price = price
        self.order_id = f"order-{symbol}"
        self.submitted_at = datetime(2026, 6, 17, 2, 57)


class AutoSafetyTest(unittest.TestCase):
    def test_today_orders_uses_beijing_trade_date_not_server_utc_date(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            original = portfolio.ORDERS_LOG
            portfolio.ORDERS_LOG = Path(tmpdir) / "auto_orders.jsonl"
            try:
                portfolio.ORDERS_LOG.write_text(
                    json.dumps({"ts": "2026-06-17T02:57:20+00:00", "symbol": "AAA.US", "status": "submitted"}) + "\n",
                    encoding="utf-8",
                )

                orders = portfolio.get_today_orders(datetime(2026, 6, 17, 3, 10, tzinfo=timezone.utc))

                self.assertEqual([o["symbol"] for o in orders], ["AAA.US"])
            finally:
                portfolio.ORDERS_LOG = original

    def test_sync_order_log_updates_submitted_orders_to_latest_broker_status(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            original = portfolio.ORDERS_LOG
            portfolio.ORDERS_LOG = Path(tmpdir) / "auto_orders.jsonl"
            try:
                portfolio.ORDERS_LOG.write_text(
                    json.dumps({"ts": "2026-06-17T02:57:20", "symbol": "AAA.US", "status": "submitted", "order_id": "order-AAA.US", "quantity": 10}) + "\n",
                    encoding="utf-8",
                )

                portfolio.sync_order_log_statuses([FakeOrder("AAA.US", "Canceled", executed_quantity=0)])

                rows = [json.loads(line) for line in portfolio.ORDERS_LOG.read_text(encoding="utf-8").splitlines()]
                self.assertEqual(rows[0]["status"], "Canceled")
                self.assertEqual(rows[0]["executed_quantity"], 0.0)
                self.assertEqual(rows[0]["broker_status_synced"], True)
            finally:
                portfolio.ORDERS_LOG = original

    def test_active_auto_buy_orders_excludes_canceled_and_non_auto_orders(self):
        orders = [
            FakeOrder("AAA.US", "Canceled"),
            FakeOrder("BBB.US", "Submitted", executed_quantity=0),
            FakeOrder("CCC.US", "Filled", executed_quantity=5),
            FakeOrder("DDD.US", "Submitted", side="Sell"),
            FakeOrder("EEE.US", "Submitted", remark="manual"),
        ]

        active = portfolio.active_auto_buy_orders(orders)

        self.assertEqual([o["symbol"] for o in active], ["BBB.US", "CCC.US"])
        self.assertEqual(active[0]["status"], "Submitted")
        self.assertEqual(active[1]["executed_quantity"], 5.0)

    def test_position_limits_allow_fallback_daily_small_position_below_buy_score(self):
        result = StrategyResult(
            symbol="AVGO.US",
            name="AVGO",
            last_price=100.0,
            score=46.0,
            score_detail="",
            ret_5d=4.0,
            ret_20d=8.0,
            volume_ratio=1.2,
            turnover=1_000_000_000,
            turnover_ratio=1.1,
            market_cap=500_000_000_000,
            ma_alignment="bullish",
            avg_amplitude=2.0,
            suggested_pct=5.0,
            reason="fallback",
            risk_note="",
            stop_loss_pct=2.0,
            take_profit_pct=4.0,
            stop_loss_price=98.0,
            take_profit_price=104.0,
            entry_type="fallback_daily",
        )

        limited = apply_position_limits([result], set(), current_count=0)

        self.assertEqual(len(limited), 1)
        self.assertEqual(limited[0].suggested_pct, 5.0)

    def test_position_limits_count_already_selected_orders_against_daily_budget(self):
        results = [
            StrategyResult(
                symbol=f"AAA{i}.US",
                name="AAA",
                last_price=100.0,
                score=90.0,
                score_detail="",
                ret_5d=5.0,
                ret_20d=12.0,
                volume_ratio=2.0,
                turnover=1_000_000_000,
                turnover_ratio=2.0,
                market_cap=30_000_000_000,
                ma_alignment="bullish",
                avg_amplitude=4.0,
                suggested_pct=25.0,
                reason="",
                risk_note="",
                stop_loss_pct=2.5,
                take_profit_pct=5.0,
                stop_loss_price=97.5,
                take_profit_price=105.0,
            )
            for i in range(4)
        ]

        limited = apply_position_limits(results, set(), current_count=0, used_new_pct=50.0, used_new_count=2)

        self.assertEqual(len(limited), 1)
        self.assertEqual(limited[0].suggested_pct, 10.0)


if __name__ == "__main__":
    unittest.main()
