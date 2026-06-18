import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import reporter


class ReportingTest(unittest.TestCase):
    def test_save_report_accepts_strategy_result_dicts_with_exit_fields(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            original = reporter.REPORTS_DIR
            reporter.REPORTS_DIR = Path(tmpdir)
            try:
                row = {
                    "symbol": "AAA.US",
                    "name": "AAA",
                    "last_price": 100.0,
                    "change_pct": 0.0,
                    "score": 80.0,
                    "ret_5d": 5.0,
                    "ret_20d": 12.0,
                    "vol_ratio": 2.0,
                    "volume_ratio": 2.0,
                    "turnover": 150_000_000,
                    "turnover_ratio": 1.5,
                    "market_cap": 10_000_000_000,
                    "ma_alignment": "bullish",
                    "avg_amplitude": 4.0,
                    "suggested_pct": 8.0,
                    "suggested_amount": 800.0,
                    "stop_loss_pct": 3.2,
                    "stop_loss_price": 96.8,
                    "take_profit_pct": 6.4,
                    "take_profit_price": 106.4,
                    "exit_reason": "take_profit",
                    "exit_price": 106.4,
                    "forward_return": 6.4,
                    "forward_days": 3,
                    "reason": "站上多条均线",
                    "risk_note": "",
                }

                reporter.save_report([row], {"net_assets": 10_000, "currency": "HKD"}, [row], "2099-01-01")

                csv_text = (Path(tmpdir) / "2099-01-01-candidates.csv").read_text(encoding="utf-8-sig")
                self.assertIn("stop_loss_price", csv_text)
                self.assertIn("take_profit_price", csv_text)
                self.assertIn("AAA.US", csv_text)
            finally:
                reporter.REPORTS_DIR = original


if __name__ == "__main__":
    unittest.main()
