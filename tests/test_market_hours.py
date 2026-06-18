import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from main import is_us_regular_market_hours


class MarketHoursTest(unittest.TestCase):
    def test_utc_server_time_is_converted_to_beijing_time_before_market_check(self):
        self.assertFalse(is_us_regular_market_hours(datetime(2026, 6, 17, 2, 56, tzinfo=timezone.utc)))

    def test_beijing_evening_during_us_regular_session_is_allowed(self):
        self.assertTrue(is_us_regular_market_hours(datetime(2026, 6, 17, 22, 0)))

    def test_us_server_local_afternoon_during_regular_session_is_allowed(self):
        new_york_time = datetime(2026, 6, 16, 14, 56, tzinfo=ZoneInfo("America/New_York"))
        self.assertTrue(is_us_regular_market_hours(new_york_time))


if __name__ == "__main__":
    unittest.main()
