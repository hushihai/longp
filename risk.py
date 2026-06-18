"""Account-aware risk filtering for strategy results."""
from typing import Any, Dict, List

from portfolio import get_current_positions
from strategy import StrategyResult, apply_position_limits


def apply_risk(
    results: List[StrategyResult],
    account: Dict[str, Any],
    current_symbols: set | None = None,
    current_count: int | None = None,
    used_new_pct: float = 0.0,
    used_new_count: int = 0,
) -> List[StrategyResult]:
    if current_symbols is None or current_count is None:
        current_positions = get_current_positions()
        current_symbols = {p["symbol"] for p in current_positions}
        current_count = len(current_positions)
    return apply_position_limits(results, current_symbols, current_count, used_new_pct, used_new_count)
