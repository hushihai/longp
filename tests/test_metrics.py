import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backtest import max_drawdown


class MetricsTest(unittest.TestCase):
    def test_max_drawdown_calculates_peak_to_trough_loss(self):
        self.assertEqual(max_drawdown([10.0, -5.0, -5.0, 8.0]), -10.0)

    def test_max_drawdown_returns_zero_when_no_loss(self):
        self.assertEqual(max_drawdown([1.0, 2.0, 3.0]), 0.0)


if __name__ == "__main__":
    unittest.main()
