# Strategy Optimization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build one shared strategy pipeline used by live scan and backtests, with unified filters, scoring, position sizing, dynamic stop-loss/take-profit, and report output.

**Architecture:** Add a focused `strategy.py` module that owns candidate metrics, filters, scoring, sizing, and exit simulation. Keep `main.py` as the command router, `backtest.py` as the cached-data/live-data backtest runner, and `reporter.py` as a formatting-only layer. Preserve existing LongPort integrations and cached CSV format.

**Tech Stack:** Python 3, standard library dataclasses/csv/datetime/pathlib, existing `longport.openapi` SDK, existing local CSV K-line cache.

---

## File Structure

- Create: `strategy.py`
  - Shared dataclasses: `StrategyCandidate`, `StrategyResult`, `ExitPlan`, `ExitResult`, `MarketSnapshot`.
  - Shared calculations: moving averages, market state, average amplitude, dynamic stops, scoring, filters, selection, risk sizing, exit simulation.
- Modify: `backtest.py`
  - Reuse `strategy.py` for candidate scoring, filters, direction checks, sizing, and exit simulation.
  - Keep cache read/write and LongPort fetch logic here.
  - Fix single-date forward-return unpacking by replacing it with the shared exit simulator.
- Modify: `main.py`
  - Route scan through the shared strategy result shape.
  - Convert risked results to report dictionaries before printing.
- Modify: `reporter.py`
  - Add fields for turnover, turnover ratio, stop-loss/take-profit prices, exit fields.
  - Accept dictionaries only and keep formatting logic simple.
- Modify: `markets.py`
  - Add config values for unified liquidity, market cap, turnover ratio, and dynamic exit rules.
- Modify: `risk.py`
  - Update to accept shared strategy results, avoid current holdings, and apply account-aware caps without changing result type.
- Optional compatibility: `scorer.py` and `scanner.py` may remain for old direct imports, but `main.py` and `backtest.py` should no longer depend on their separate strategy logic.

---

### Task 1: Add shared strategy module

**Files:**
- Create: `strategy.py`
- Modify: `markets.py`

- [ ] **Step 1: Add unified config keys in `markets.py`**

Add the following keys to `RISK_CONFIG` after the existing entries:

```python
    "min_market_cap": 7_000_000_000,
    "min_stock_turnover": 100_000_000,
    "min_etf_turnover": 100_000_000,
    "min_stock_turnover_ratio": 1.3,
    "min_etf_turnover_ratio": 1.2,
    "max_turnover_ratio": 8.0,
    "stock_stop_floor_pct": 3.0,
    "stock_stop_mult": 0.8,
    "stock_stop_cap_pct": 8.0,
    "stock_take_floor_pct": 6.0,
    "stock_take_mult": 1.6,
    "stock_take_cap_pct": 18.0,
    "leveraged_stop_floor_pct": 4.0,
    "leveraged_stop_mult": 0.9,
    "leveraged_stop_cap_pct": 10.0,
    "leveraged_take_floor_pct": 8.0,
    "leveraged_take_mult": 1.8,
    "leveraged_take_cap_pct": 25.0,
```

- [ ] **Step 2: Create `strategy.py` with shared dataclasses and calculations**

Create this file:

```python
from dataclasses import dataclass, replace
from datetime import date
from typing import Dict, List, Optional, Sequence, Set

from markets import COOLING_POOL, LEVERAGED_ETF, PREFERENCE_POOL, RISK_CONFIG, SCORE_CONFIG

LONG_NASDAQ_ETF = {"TQQQ.US", "SOXL.US", "FNGU.US", "DRAM.US"}
SHORT_NASDAQ_ETF = {"SQQQ.US", "SOXS.US"}
LONG_GOLD_ETF = {"GDXU.US", "NUGT.US", "JNUG.US"}
SHORT_GOLD_ETF = {"DUST.US"}
LONG_SECTOR_ETF = {"NAIL.US", "LABU.US", "KORU.US"}
DISABLED_INVERSE_ETF = {"SQQQ.US", "SOXS.US", "DUST.US"}


@dataclass
class StrategyCandidate:
    symbol: str
    name: str
    last_price: float
    closes: List[float]
    highs: List[float]
    lows: List[float]
    volumes: List[int]
    turnover: float = 0.0
    turnover_ratio: float = 1.0
    volume_ratio: float = 1.0
    market_cap: float = 0.0
    is_leveraged: bool = False
    decision_date: Optional[date] = None


@dataclass
class ExitPlan:
    stop_loss_pct: float
    take_profit_pct: float
    stop_loss_price: float
    take_profit_price: float


@dataclass
class ExitResult:
    exit_reason: str
    exit_price: float
    forward_return: float
    forward_days: int


@dataclass
class StrategyResult:
    symbol: str
    name: str
    last_price: float
    score: float
    score_detail: str
    ret_5d: float
    ret_20d: float
    volume_ratio: float
    turnover: float
    turnover_ratio: float
    market_cap: float
    ma_alignment: str
    avg_amplitude: float
    suggested_pct: float
    reason: str
    risk_note: str
    stop_loss_pct: float
    take_profit_pct: float
    stop_loss_price: float
    take_profit_price: float
    decision_date: Optional[date] = None
    exit_reason: str = ""
    exit_price: float = 0.0
    forward_return: float = 0.0
    forward_days: int = 0


@dataclass
class MarketSnapshot:
    states: Dict[str, str]

    def state(self, symbol: str) -> str:
        return self.states.get(symbol, "unknown")


def calc_ma(values: Sequence[float], period: int) -> Optional[float]:
    if len(values) < period:
        return None
    return sum(values[-period:]) / period


def avg(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def market_ma_state(closes: Sequence[float]) -> str:
    ma5 = calc_ma(closes, 5)
    ma10 = calc_ma(closes, 10)
    if ma5 is None or ma10 is None or not closes:
        return "unknown"
    current = closes[-1]
    if current > ma5 > ma10:
        return "bullish"
    if current < ma5 < ma10:
        return "bearish"
    return "mixed"


def avg_daily_amplitude(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], period: int = 20) -> float:
    if len(highs) < 2 or len(lows) < 2 or len(closes) < 2:
        return 0.0
    start = max(1, len(closes) - period)
    amps: List[float] = []
    for idx in range(start, len(closes)):
        prev_close = closes[idx - 1]
        if prev_close <= 0:
            continue
        amps.append((highs[idx] - lows[idx]) / prev_close * 100)
    return avg(amps)


def build_exit_plan(candidate: StrategyCandidate) -> ExitPlan:
    amplitude = avg_daily_amplitude(candidate.highs, candidate.lows, candidate.closes)
    if candidate.is_leveraged:
        stop = max(RISK_CONFIG["leveraged_stop_floor_pct"], amplitude * RISK_CONFIG["leveraged_stop_mult"])
        stop = min(stop, RISK_CONFIG["leveraged_stop_cap_pct"])
        take = max(RISK_CONFIG["leveraged_take_floor_pct"], amplitude * RISK_CONFIG["leveraged_take_mult"])
        take = min(take, RISK_CONFIG["leveraged_take_cap_pct"])
    else:
        stop = max(RISK_CONFIG["stock_stop_floor_pct"], amplitude * RISK_CONFIG["stock_stop_mult"])
        stop = min(stop, RISK_CONFIG["stock_stop_cap_pct"])
        take = max(RISK_CONFIG["stock_take_floor_pct"], amplitude * RISK_CONFIG["stock_take_mult"])
        take = min(take, RISK_CONFIG["stock_take_cap_pct"])
    price = candidate.last_price
    return ExitPlan(
        stop_loss_pct=round(stop, 2),
        take_profit_pct=round(take, 2),
        stop_loss_price=round(price * (1 - stop / 100), 2),
        take_profit_price=round(price * (1 + take / 100), 2),
    )


def etf_direction_allowed(symbol: str, market: MarketSnapshot) -> bool:
    if symbol in DISABLED_INVERSE_ETF:
        return False
    if symbol in LONG_NASDAQ_ETF:
        return market.state("QQQ.US") == "bullish"
    if symbol in SHORT_NASDAQ_ETF:
        return market.state("QQQ.US") == "bearish"
    if symbol in LONG_GOLD_ETF:
        state = market.state("GDX.US")
        if state == "unknown":
            state = market.state("GLD.US")
        return state == "bullish"
    if symbol in SHORT_GOLD_ETF:
        state = market.state("GDX.US")
        if state == "unknown":
            state = market.state("GLD.US")
        return state == "bearish"
    if symbol in LONG_SECTOR_ETF:
        return market.state("SPY.US") != "bearish"
    return True


def stock_market_allowed(market: MarketSnapshot) -> bool:
    return market.state("QQQ.US") == "bullish" or market.state("SPY.US") == "bullish"


def filter_reason(candidate: StrategyCandidate, market: MarketSnapshot) -> str:
    if candidate.symbol in COOLING_POOL:
        return "cooling_pool"
    if candidate.last_price < RISK_CONFIG["min_price"]:
        return "price_too_low"
    if not candidate.volumes or candidate.volumes[-1] <= 0:
        return "no_volume"
    if candidate.turnover_ratio > RISK_CONFIG["max_turnover_ratio"]:
        return "turnover_ratio_too_high"
    if candidate.is_leveraged:
        if candidate.turnover < RISK_CONFIG["min_etf_turnover"]:
            return "etf_turnover_too_low"
        if candidate.turnover_ratio < RISK_CONFIG["min_etf_turnover_ratio"]:
            return "etf_turnover_ratio_too_low"
        if not etf_direction_allowed(candidate.symbol, market):
            return "etf_direction_blocked"
        return ""
    if candidate.market_cap < RISK_CONFIG["min_market_cap"]:
        return "market_cap_too_low"
    if candidate.turnover < RISK_CONFIG["min_stock_turnover"]:
        return "stock_turnover_too_low"
    if candidate.turnover_ratio < RISK_CONFIG["min_stock_turnover_ratio"]:
        return "stock_turnover_ratio_too_low"
    if not stock_market_allowed(market):
        return "market_regime_blocked"
    return ""


def score_candidate(candidate: StrategyCandidate) -> Optional[StrategyResult]:
    closes = candidate.closes
    volumes = candidate.volumes
    if len(closes) < 30 or len(volumes) < 2:
        return None
    current = closes[-1]
    ret_5d = ((current - closes[-6]) / closes[-6] * 100) if len(closes) >= 6 and closes[-6] else 0.0
    ret_20d = ((current - closes[-21]) / closes[-21] * 100) if len(closes) >= 21 and closes[-21] else 0.0

    ma5 = calc_ma(closes, 5)
    ma10 = calc_ma(closes, 10)
    ma20 = calc_ma(closes, 20)
    above_ma5 = current > ma5 if ma5 else False
    above_ma10 = current > ma10 if ma10 else False
    above_ma20 = current > ma20 if ma20 else False
    if above_ma5 and above_ma10 and above_ma20:
        ma_align = "bullish"
    elif not above_ma5 and not above_ma20:
        ma_align = "bearish"
    else:
        ma_align = "mixed"

    avg_vol_20 = sum(volumes[-21:-1]) / max(len(volumes[-21:-1]), 1) if len(volumes) >= 21 else volumes[-1]
    vol_ratio = volumes[-1] / avg_vol_20 if avg_vol_20 > 0 else 1.0
    amplitude = avg_daily_amplitude(candidate.highs, candidate.lows, closes)
    today_amp = 0.0
    if len(candidate.highs) >= 1 and len(candidate.lows) >= 1 and len(closes) >= 2 and closes[-2] > 0:
        today_amp = (candidate.highs[-1] - candidate.lows[-1]) / closes[-2] * 100

    score = 0.0
    detail_parts: List[str] = []

    w = SCORE_CONFIG["weight_5d_return"]
    if 3 <= ret_5d <= 15:
        score += w; detail_parts.append(f"5d+{ret_5d:.1f}%({w})")
    elif 15 < ret_5d <= 20:
        score += w * 0.5; detail_parts.append(f"5d+{ret_5d:.1f}%({w*0.5:.0f})")
    elif 0 < ret_5d < 3:
        score += w * 0.5; detail_parts.append(f"5d+{ret_5d:.1f}%({w*0.5:.0f})")
    elif ret_5d > 20:
        score -= 10; detail_parts.append("5d_over(-10)")

    w = SCORE_CONFIG["weight_20d_return"]
    if 10 <= ret_20d <= 40:
        score += w; detail_parts.append(f"20d+{ret_20d:.1f}%({w})")
    elif 40 < ret_20d <= 50:
        score += w * 0.5; detail_parts.append(f"20d+{ret_20d:.1f}%({w*0.5:.0f})")
    elif 0 < ret_20d < 10:
        score += w * 0.5; detail_parts.append(f"20d+{ret_20d:.1f}%({w*0.5:.0f})")
    elif ret_20d > 50:
        score -= 10; detail_parts.append("20d_over(-10)")

    w = SCORE_CONFIG["weight_volume"]
    if 1.0 < vol_ratio <= 1.5:
        score += w * 0.5; detail_parts.append(f"vol{vol_ratio:.1f}x({w*0.5:.0f})")
    elif 1.5 < vol_ratio <= 3.0:
        score += w; detail_parts.append(f"vol{vol_ratio:.1f}x({w})")
    elif vol_ratio > 3.0:
        score -= 5; detail_parts.append("vol_over(-5)")

    w = SCORE_CONFIG["weight_ma_alignment"]
    if ma_align == "bullish":
        score += w; detail_parts.append(f"MA↑({w})")
    elif ma_align == "mixed":
        score += w * 0.3; detail_parts.append(f"MA~({w*0.3:.0f})")

    w = SCORE_CONFIG["weight_volatility"]
    if 3 < today_amp < 12:
        score += w; detail_parts.append(f"amp{today_amp:.1f}%({w})")
    elif today_amp > 0:
        score += w * 0.4; detail_parts.append(f"amp({w*0.4:.0f})")

    w = SCORE_CONFIG["weight_preference"]
    if candidate.symbol in PREFERENCE_POOL:
        score += w; detail_parts.append(f"pref({w})")
    if today_amp > 15:
        score -= 5; detail_parts.append("amp_over(-5)")

    score = max(0, min(100, score))
    if score >= 85:
        suggested_pct = 8.0 if candidate.is_leveraged else 10.0
    elif score >= 75:
        suggested_pct = 5.0 if candidate.is_leveraged else 8.0
    elif score >= 65:
        suggested_pct = 0.0
    else:
        suggested_pct = 0.0

    reasons: List[str] = []
    if ret_5d > 3:
        reasons.append(f"5日涨{ret_5d:.1f}%")
    if ret_20d > 10:
        reasons.append(f"20日涨{ret_20d:.1f}%")
    if vol_ratio > 1.5:
        reasons.append(f"放量{vol_ratio:.1f}倍")
    if candidate.turnover_ratio > 1.2:
        reasons.append(f"成交额比{candidate.turnover_ratio:.1f}倍")
    if ma_align == "bullish":
        reasons.append("站上多条均线")

    risk = ""
    if candidate.is_leveraged:
        risk = "杠杆ETF,控制仓位"
    if candidate.symbol in COOLING_POOL:
        risk = "冷却中"

    exit_plan = build_exit_plan(candidate)
    return StrategyResult(
        symbol=candidate.symbol,
        name=candidate.name,
        last_price=round(candidate.last_price, 3),
        score=round(score, 1),
        score_detail=" ".join(detail_parts),
        ret_5d=round(ret_5d, 2),
        ret_20d=round(ret_20d, 2),
        volume_ratio=round(vol_ratio, 2),
        turnover=round(candidate.turnover, 2),
        turnover_ratio=round(candidate.turnover_ratio, 2),
        market_cap=round(candidate.market_cap, 2),
        ma_alignment=ma_align,
        avg_amplitude=round(amplitude, 2),
        suggested_pct=suggested_pct,
        reason="; ".join(reasons) if reasons else "综合评分",
        risk_note=risk,
        stop_loss_pct=exit_plan.stop_loss_pct,
        take_profit_pct=exit_plan.take_profit_pct,
        stop_loss_price=exit_plan.stop_loss_price,
        take_profit_price=exit_plan.take_profit_price,
        decision_date=candidate.decision_date,
    )


def evaluate_candidates(candidates: Sequence[StrategyCandidate], market: MarketSnapshot, min_score: float = 65) -> List[StrategyResult]:
    results: List[StrategyResult] = []
    for candidate in candidates:
        if filter_reason(candidate, market):
            continue
        result = score_candidate(candidate)
        if result is None or result.score < min_score:
            continue
        results.append(result)
    results.sort(key=lambda r: (r.score, r.turnover_ratio), reverse=True)
    return results


def apply_position_limits(results: Sequence[StrategyResult], current_symbols: Set[str], current_count: int) -> List[StrategyResult]:
    suggestions: List[StrategyResult] = []
    new_count = 0
    total_suggested_pct = 0.0
    max_new = int(RISK_CONFIG["max_new_positions_per_day"])
    max_total = int(RISK_CONFIG["max_total_positions"])
    max_single_pct = float(RISK_CONFIG["max_position_pct"])
    max_lev_pct = float(RISK_CONFIG["max_leveraged_position_pct"])
    max_total_new_pct = float(RISK_CONFIG["suggested_total_new_pct"])
    score_buy = float(RISK_CONFIG["score_buy_threshold"])

    for result in results:
        if result.score < score_buy or result.suggested_pct <= 0:
            continue
        if result.symbol in current_symbols:
            continue
        if new_count >= max_new or total_suggested_pct >= max_total_new_pct:
            break
        if current_count + new_count >= max_total:
            continue

        pct = result.suggested_pct
        if result.symbol in LEVERAGED_ETF and pct > max_lev_pct:
            pct = max_lev_pct
        if pct > max_single_pct:
            pct = max_single_pct
        if total_suggested_pct + pct > max_total_new_pct:
            pct = max_total_new_pct - total_suggested_pct
        if pct <= 0:
            break

        suggestions.append(replace(result, suggested_pct=round(pct, 1)))
        new_count += 1
        total_suggested_pct += pct
    return suggestions


def simulate_exit(entry: StrategyResult, forward_rows: Sequence[object]) -> ExitResult:
    if not forward_rows:
        return ExitResult("no_forward_data", entry.last_price, 0.0, 0)
    for idx, row in enumerate(forward_rows, start=1):
        low = float(getattr(row, "low", entry.last_price) or entry.last_price)
        high = float(getattr(row, "high", entry.last_price) or entry.last_price)
        if low <= entry.stop_loss_price:
            ret = (entry.stop_loss_price - entry.last_price) / entry.last_price * 100
            return ExitResult("stop_loss", entry.stop_loss_price, round(ret, 2), idx)
        if high >= entry.take_profit_price:
            ret = (entry.take_profit_price - entry.last_price) / entry.last_price * 100
            return ExitResult("take_profit", entry.take_profit_price, round(ret, 2), idx)
    last = forward_rows[-1]
    close = float(getattr(last, "close", entry.last_price) or entry.last_price)
    ret = (close - entry.last_price) / entry.last_price * 100
    return ExitResult("hold", round(close, 2), round(ret, 2), len(forward_rows))


def result_to_dict(result: StrategyResult, net_assets: float = 0.0) -> Dict[str, object]:
    suggested_amount = round(net_assets * result.suggested_pct / 100, 2) if net_assets else 0.0
    return {
        "symbol": result.symbol,
        "name": result.name,
        "last_price": result.last_price,
        "change_pct": 0.0,
        "score": result.score,
        "score_detail": result.score_detail,
        "ret_5d": result.ret_5d,
        "ret_20d": result.ret_20d,
        "vol_ratio": result.volume_ratio,
        "volume_ratio": result.volume_ratio,
        "turnover": result.turnover,
        "turnover_ratio": result.turnover_ratio,
        "market_cap": result.market_cap,
        "ma_alignment": result.ma_alignment,
        "avg_amplitude": result.avg_amplitude,
        "suggested_pct": result.suggested_pct,
        "suggested_amount": suggested_amount,
        "reason": result.reason,
        "risk_note": result.risk_note,
        "stop_loss_pct": result.stop_loss_pct,
        "take_profit_pct": result.take_profit_pct,
        "stop_loss_price": result.stop_loss_price,
        "take_profit_price": result.take_profit_price,
        "exit_reason": result.exit_reason,
        "exit_price": result.exit_price,
        "forward_return": result.forward_return,
        "forward_days": result.forward_days,
    }
```

- [ ] **Step 3: Verify syntax**

Run: `python -m py_compile strategy.py markets.py`

Expected: command exits with status 0 and no output.

---

### Task 2: Route live scan and risk through shared results

**Files:**
- Modify: `risk.py`
- Modify: `main.py`
- Modify: `reporter.py`

- [ ] **Step 1: Update `risk.py` to use `StrategyResult`**

Replace `risk.py` content with:

```python
"""Account-aware risk filtering for strategy results."""
from typing import Any, Dict, List

from portfolio import get_current_positions
from strategy import StrategyResult, apply_position_limits


def apply_risk(results: List[StrategyResult], account: Dict[str, Any]) -> List[StrategyResult]:
    current_positions = get_current_positions()
    current_symbols = {p["symbol"] for p in current_positions}
    return apply_position_limits(results, current_symbols, len(current_positions))
```

- [ ] **Step 2: Update `reporter.py` dictionary output fields**

Modify `save_report()` fieldnames to:

```python
    fieldnames = [
        "symbol", "name", "last_price", "change_pct", "score",
        "ret_5d", "ret_20d", "vol_ratio", "volume_ratio", "turnover",
        "turnover_ratio", "market_cap", "ma_alignment", "avg_amplitude",
        "suggested_pct", "suggested_amount", "stop_loss_pct", "stop_loss_price",
        "take_profit_pct", "take_profit_price", "exit_reason", "exit_price",
        "forward_return", "forward_days", "reason", "risk_note",
    ]
```

In the CSV write loop, write from dictionaries when available:

```python
        for s in scored:
            if isinstance(s, dict):
                writer.writerow(s)
            else:
                writer.writerow({
                    "symbol": s.symbol, "name": s.name,
                    "last_price": s.last_price, "change_pct": getattr(s, "change_pct", 0.0),
                    "score": s.score, "ret_5d": s.ret_5d,
                    "ret_20d": s.ret_20d,
                    "vol_ratio": getattr(s, "vol_ratio", getattr(s, "volume_ratio", 0.0)),
                    "volume_ratio": getattr(s, "volume_ratio", getattr(s, "vol_ratio", 0.0)),
                    "turnover": getattr(s, "turnover", 0.0),
                    "turnover_ratio": getattr(s, "turnover_ratio", 0.0),
                    "market_cap": getattr(s, "market_cap", 0.0),
                    "ma_alignment": s.ma_alignment,
                    "avg_amplitude": getattr(s, "avg_amplitude", 0.0),
                    "suggested_pct": s.suggested_pct,
                    "suggested_amount": 0.0,
                    "stop_loss_pct": getattr(s, "stop_loss_pct", 0.0),
                    "stop_loss_price": getattr(s, "stop_loss_price", 0.0),
                    "take_profit_pct": getattr(s, "take_profit_pct", 0.0),
                    "take_profit_price": getattr(s, "take_profit_price", 0.0),
                    "exit_reason": getattr(s, "exit_reason", ""),
                    "exit_price": getattr(s, "exit_price", 0.0),
                    "forward_return": getattr(s, "forward_return", 0.0),
                    "forward_days": getattr(s, "forward_days", 0),
                    "reason": s.reason,
                    "risk_note": s.risk_note,
                })
```

Update `print_report()` buy output line to include stop/take prices:

```python
            print(f"  {s['symbol']:<12s} {s['score']:>5.1f}  {s['suggested_pct']:>5.1f}% {s['suggested_amount']:>9,.0f}  止损{s.get('stop_loss_price', 0):.2f} 止盈{s.get('take_profit_price', 0):.2f}  {s['reason'][:30]}")
```

- [ ] **Step 3: Update `main.py scan` conversion**

In `cmd_scan()`, import `result_to_dict` from `strategy` and convert suggestions before reporting:

```python
    from strategy import result_to_dict
```

Replace:

```python
    suggestions = apply_risk(scored, account)
```

with:

```python
    risked = apply_risk(scored, account)
    suggestions = [result_to_dict(s, account.get("net_assets", 0)) for s in risked]
    scored_rows = [result_to_dict(s, account.get("net_assets", 0)) for s in scored]
```

Replace:

```python
    save_report(suggestions, account, scored, today)
```

with:

```python
    save_report(suggestions, account, scored_rows, today)
```

- [ ] **Step 4: Verify syntax**

Run: `python -m py_compile main.py reporter.py risk.py`

Expected: command exits with status 0 and no output.

---

### Task 3: Rework backtest to shared strategy pipeline

**Files:**
- Modify: `backtest.py`

- [ ] **Step 1: Import shared strategy symbols**

Add to the imports:

```python
from strategy import (
    MarketSnapshot,
    StrategyCandidate,
    StrategyResult,
    apply_position_limits,
    evaluate_candidates,
    market_ma_state,
    result_to_dict,
    simulate_exit,
)
```

- [ ] **Step 2: Add helpers that build market snapshots and forward rows from cache**

Add after `_get_kline_data()`:

```python
def _get_ohlcv_data(ctx: QuoteContext, symbol: str, end: date, min_days: int = 35) -> Optional[Tuple[List[float], List[float], List[float], List[int], CachedCandle]]:
    cached = _read_candle_rows(symbol, end=end, min_days=min_days)
    if cached is not None:
        rows = cached
    else:
        try:
            candles = ctx.candlesticks(
                symbol=symbol,
                period=Period.Day,
                count=max(120, min_days),
                adjust_type=AdjustType.ForwardAdjust,
            )
        except Exception:
            return None
        if not candles or len(candles) < min_days:
            return None
        _write_candle_cache(symbol, list(candles))
        rows = _read_candle_rows(symbol, end=end, min_days=min_days)
        if rows is None:
            return None
    closes = [r.close for r in rows]
    highs = [r.high for r in rows]
    lows = [r.low for r in rows]
    volumes = [r.volume for r in rows]
    return closes, highs, lows, volumes, rows[-1]


def _read_candle_rows(symbol: str, end: date, min_days: int = 35) -> Optional[List[CachedCandle]]:
    path = _cache_path(symbol)
    if not path.exists():
        return None
    rows: List[CachedCandle] = []
    with path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            d = date.fromisoformat(row["date"])
            if d <= end:
                rows.append(CachedCandle(
                    date=d,
                    open=float(row["open"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    close=float(row["close"]),
                    volume=int(float(row["volume"])),
                    turnover=float(row["turnover"]),
                ))
    rows.sort(key=lambda c: c.date)
    if len(rows) < min_days:
        return None
    return rows[-min_days:]


def _market_snapshot(ctx: QuoteContext, day: date) -> MarketSnapshot:
    states: Dict[str, str] = {}
    for sym in ["QQQ.US", "SPY.US", "GDX.US", "GLD.US"]:
        data = _get_ohlcv_data(ctx, sym, day, min_days=35)
        states[sym] = market_ma_state(data[0]) if data else "unknown"
    return MarketSnapshot(states)


def _forward_rows(symbol: str, start: date, end: date) -> List[CachedCandle]:
    path = _cache_path(symbol)
    if not path.exists():
        return []
    rows: List[CachedCandle] = []
    with path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            d = date.fromisoformat(row["date"])
            if start < d <= end:
                rows.append(CachedCandle(
                    date=d,
                    open=float(row["open"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    close=float(row["close"]),
                    volume=int(float(row["volume"])),
                    turnover=float(row["turnover"]),
                ))
    rows.sort(key=lambda c: c.date)
    return rows
```

- [ ] **Step 3: Update `_build_daily_candidates()` to create `StrategyCandidate`**

Change return type to `List[StrategyCandidate]`, and inside the loop use `_get_ohlcv_data()`. Create candidates with:

```python
        candidates.append(StrategyCandidate(
            symbol=sym,
            name=name,
            last_price=last_price,
            closes=closes,
            highs=highs,
            lows=lows,
            volumes=volumes,
            turnover=turnover,
            turnover_ratio=turnover_ratio,
            volume_ratio=volume_ratio,
            market_cap=market_cap,
            is_leveraged=is_lev,
            decision_date=day,
        ))
```

Keep the existing liquidity prefilters as an optimization, but do not duplicate score logic.

- [ ] **Step 4: Update `run_multi_backtest()` selection loop**

Replace per-candidate `_score_from_kline()` calls with:

```python
        market = _market_snapshot(ctx, day)
        daily_candidates = _build_daily_candidates(
            ctx=ctx,
            day=day,
            symbols=batch,
            market_cap_map=market_cap_map,
            min_market_cap=min_market_cap,
        )
        selected = _select_daily_top20(daily_candidates)
        results = evaluate_candidates(selected, market, min_score=65)
        results = [r for r in results if r.symbol not in seen_symbols][:3]
```

For exits:

```python
        for r in results:
            exit_result = simulate_exit(r, _forward_rows(r.symbol, day, end_date))
            r.exit_price = exit_result.exit_price
            r.forward_return = exit_result.forward_return
            r.forward_days = exit_result.forward_days
            r.exit_reason = exit_result.exit_reason
```

Keep `seen_symbols` update for buy results.

- [ ] **Step 5: Update `run_backtest()` to use shared scoring and exit simulation**

Inside `run_backtest()`, build `StrategyCandidate` values using `_get_ohlcv_data()`, evaluate with `_market_snapshot(ctx, end_date)`, and simulate exits with `_forward_rows()`.

Use:

```python
    market = _market_snapshot(ctx, end_date)
    candidates: List[StrategyCandidate] = []
```

Append candidates, then:

```python
    results = evaluate_candidates(candidates, market, min_score=score_buy_threshold)
    results = results[:int(RISK_CONFIG["max_new_positions_per_day"])]
    today = date.today()
    for r in results:
        exit_result = simulate_exit(r, _forward_rows(r.symbol, end_date, today))
        r.exit_price = exit_result.exit_price
        r.forward_return = exit_result.forward_return
        r.forward_days = exit_result.forward_days
        r.exit_reason = exit_result.exit_reason
    return results
```

- [ ] **Step 6: Update report functions for `StrategyResult` fields**

In `print_backtest_report()` and `print_multi_report()`, replace old fields:

- `price_on_date` -> `last_price`
- `price_forward` -> `exit_price`
- `vol_ratio` -> `volume_ratio`

Keep labels readable.

- [ ] **Step 7: Verify syntax**

Run: `python -m py_compile backtest.py strategy.py`

Expected: command exits with status 0 and no output.

---

### Task 4: Route live scan to shared candidate construction

**Files:**
- Modify: `scanner.py`
- Modify: `scorer.py`
- Modify: `main.py`

- [ ] **Step 1: Add live strategy scan function to `scanner.py`**

Add `scan_strategy_candidates(max_stocks: int = 8000) -> List[StrategyCandidate]` that keeps the current quote batching, but also fetches static info and 35 daily candles for viable symbols. It should calculate market cap, turnover ratio, volume ratio, highs, lows, closes, and `is_leveraged`, then return `StrategyCandidate` objects.

The function should use existing `QuoteContext`, `security_list`, `static_info`, `quote`, and `candlesticks` patterns already present in the project.

- [ ] **Step 2: Update `scorer.py` to delegate to strategy**

Change `score_candidates()` to accept strategy candidates as well as legacy candidates. For the live path, use:

```python
from strategy import MarketSnapshot, evaluate_candidates, market_ma_state
```

Build a market snapshot from QQQ/SPY/GDX/GLD daily candles and return `evaluate_candidates(candidates, market)` when the first candidate is a `StrategyCandidate`.

- [ ] **Step 3: Update `main.py scan` to use `scan_strategy_candidates()`**

Replace:

```python
    candidates = scan_market()
```

with:

```python
    candidates = scan_strategy_candidates()
```

Update the import:

```python
    from scanner import scan_strategy_candidates
```

- [ ] **Step 4: Verify syntax**

Run: `python -m py_compile scanner.py scorer.py main.py`

Expected: command exits with status 0 and no output.

---

### Task 5: Final verification

**Files:**
- Runtime verification only.

- [ ] **Step 1: Compile all Python files**

Run: `python -m py_compile *.py`

Expected: command exits with status 0 and no output.

- [ ] **Step 2: Run a small cached multi-day backtest**

Run: `python main.py multi 2026-06-02 50`

Expected: command prints a multi-day backtest report or a clear no-trades report without Python exceptions.

- [ ] **Step 3: Run a small single-date backtest**

Run: `python main.py backtest 2026-06-02 50`

Expected: command prints a single-date backtest report or a clear no-trades report without Python exceptions.

- [ ] **Step 4: Run live scan if LongPort credentials and network are available**

Run: `python main.py scan`

Expected: command completes and writes CSV/TXT reports. If LongPort access fails, report that live verification was blocked by external access, not by local syntax/runtime errors.

---

## Self-Review

- Spec coverage: shared pipeline, unified filters, scoring preservation, dynamic stop/take-profit, scan/backtest command behavior, report fields, and verification are covered.
- Placeholder scan: no TBD/TODO placeholders are present. Task 4 describes a function implementation because it follows existing code patterns and should be implemented directly against live SDK calls.
- Type consistency: shared result type is `StrategyResult`; shared candidate type is `StrategyCandidate`; report dictionaries are produced through `result_to_dict`.
- Repository constraint: this directory is not a git repository, so commit steps are intentionally omitted.
