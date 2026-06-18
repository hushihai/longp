from dataclasses import dataclass, replace
from datetime import date
from typing import Dict, List, Optional, Sequence, Set

from markets import (
    APPROVED_LEVERAGED_ETF, COOLING_POOL, CRYPTO_STOCKS, DAILY_FALLBACK_ETF,
    DEFENSIVE_FALLBACK_ETF, LEVERAGED_ETF, RISK_CONFIG, SCORE_CONFIG,
)

LONG_NASDAQ_ETF = {"TQQQ.US", "SOXL.US", "FNGU.US", "DRAM.US"}
SHORT_NASDAQ_ETF = {"SQQQ.US", "SOXS.US"}
LONG_GOLD_ETF = {"GDXU.US", "NUGT.US", "JNUG.US"}
SHORT_GOLD_ETF = {"DUST.US"}
LONG_SECTOR_ETF = {"NAIL.US", "LABU.US", "KORU.US"}
DISABLED_INVERSE_ETF = {"DUST.US"}
BENCHMARK_SYMBOLS = {"QQQ.US", "SPY.US", "GDX.US"}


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
    avg_turnover_20d: float = 0.0
    decision_date: Optional[date] = None
    theme: str = ""
    theme_score: float = 0.0
    theme_status: str = "cold"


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
    entry_type: str = "pullback"
    max_hold_days: int = 0
    theme: str = ""
    theme_score: float = 0.0
    theme_status: str = "cold"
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


def classify_entry(candidate: StrategyCandidate, market: MarketSnapshot) -> str:
    closes = candidate.closes
    if len(closes) < 21:
        return ""
    current = closes[-1]
    prev = closes[-2]
    prev2 = closes[-3]
    ret_1d = (current - prev) / prev * 100 if prev > 0 else 0.0
    ret_prev_1d = (prev - prev2) / prev2 * 100 if prev2 > 0 else 0.0
    ret_5d = (current - closes[-6]) / closes[-6] * 100 if closes[-6] > 0 else 0.0
    ret_20d = (current - closes[-21]) / closes[-21] * 100 if closes[-21] > 0 else 0.0
    high = candidate.highs[-1] if candidate.highs else current
    close_location = current / high if high > 0 else 0.0

    if candidate.is_leveraged:
        long_lev = {"SOXL.US", "TQQQ.US", "FNGU.US", "DRAM.US", "GDXU.US"}
        inverse_lev = {"SQQQ.US", "SOXS.US"}
        is_long_lev = candidate.symbol in long_lev
        is_inverse_lev = candidate.symbol in inverse_lev

        # 正向杠杆：QQQ非熊市才允许趋势突破；反向杠杆：QQQ明确熊市才允许
        if (is_long_lev and market.state("QQQ.US") != "bearish") or (is_inverse_lev and market.state("QQQ.US") == "bearish"):
            if ret_1d >= 8 and candidate.turnover >= 200_000_000 and close_location >= 0.94:
                return "leveraged_trend_breakout"

        # 超跌反弹：正反向分开，各自只在有利市场方向下触发
        if is_long_lev and market.state("QQQ.US") != "bearish":
            if ret_5d <= -8 and ret_1d > 0 and candidate.turnover_ratio >= 1.5 and candidate.volume_ratio >= 1.5 and close_location >= 0.92:
                return "leveraged_rebound"
        if is_inverse_lev and market.state("QQQ.US") == "bearish":
            if ret_5d <= -8 and ret_1d > 0 and candidate.turnover_ratio >= 1.5 and candidate.volume_ratio >= 1.5 and close_location >= 0.92:
                return "leveraged_rebound"

        if etf_direction_allowed(candidate.symbol, market) and not entry_timing_filter_reason(candidate):
            return "pullback"
        return ""

    large_turnover_breakout = candidate.turnover >= 800_000_000 and candidate.turnover_ratio >= 1.05
    confirmed_breakout = candidate.turnover_ratio >= 2.0 and candidate.volume_ratio >= 1.8
    big_up_days = sum(
        1 for idx in range(max(1, len(closes) - 5), len(closes))
        if closes[idx - 1] > 0 and (closes[idx] - closes[idx - 1]) / closes[idx - 1] * 100 >= 4
    )
    if (
        ret_1d >= 8
        and candidate.turnover >= 500_000_000
        and (large_turnover_breakout or confirmed_breakout)
        and close_location >= 0.96
    ):
        return "breakout_first"

    if market.state("QQQ.US") in {"bullish", "mixed"} or market.state("SPY.US") in {"bullish", "mixed"}:
        if 5 <= ret_20d <= 50 and not entry_timing_filter_reason(candidate):
            return "pullback"
    return ""


def build_exit_plan(candidate: StrategyCandidate, entry_type: str = "pullback") -> ExitPlan:
    if entry_type == "breakout_first":
        return ExitPlan(3.5, 8.0, round(candidate.last_price * 0.965, 2), round(candidate.last_price * 1.08, 2))
    if entry_type == "fallback_daily":
        return ExitPlan(2.0, 4.0, round(candidate.last_price * 0.98, 2), round(candidate.last_price * 1.04, 2))
    if entry_type in {"leveraged_rebound", "leveraged_trend_breakout"}:
        return ExitPlan(5.0, 10.0, round(candidate.last_price * 0.95, 2), round(candidate.last_price * 1.10, 2))
    if not candidate.is_leveraged:
        return ExitPlan(2.0, 5.0, round(candidate.last_price * 0.98, 2), round(candidate.last_price * 1.05, 2))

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


def entry_timing_filter_reason(candidate: StrategyCandidate) -> str:
    closes = candidate.closes
    if len(closes) < 6:
        return ""
    ma5 = calc_ma(closes, 5)
    if ma5 is None or ma5 <= 0 or closes[-2] <= 0 or closes[-3] <= 0:
        return ""
    current = closes[-1]
    ma5_distance = (current - ma5) / ma5 * 100
    max_distance = RISK_CONFIG["max_leveraged_ma5_distance_pct"] if candidate.is_leveraged else RISK_CONFIG["max_stock_ma5_distance_pct"]
    if ma5_distance > max_distance:
        return "entry_too_far_from_ma5"

    recent = closes[-6:]
    up_days = sum(1 for idx in range(1, len(recent)) if recent[idx] > recent[idx - 1])
    if up_days > RISK_CONFIG["max_up_days_in_last_5"]:
        return "entry_too_many_recent_up_days"

    ret_1d = (closes[-1] - closes[-2]) / closes[-2] * 100
    ret_prev_1d = (closes[-2] - closes[-3]) / closes[-3] * 100
    if ret_1d > RISK_CONFIG["max_accelerating_1d_return_pct"] and ret_1d > ret_prev_1d:
        return "entry_accelerating_without_pullback"
    return ""


def filter_reason(candidate: StrategyCandidate, market: MarketSnapshot) -> str:
    if candidate.symbol in COOLING_POOL:
        return "cooling_pool"
    if candidate.last_price < RISK_CONFIG["min_price"]:
        return "price_too_low"
    if not candidate.volumes or candidate.volumes[-1] <= 0:
        return "no_volume"
    if candidate.turnover_ratio > RISK_CONFIG["max_turnover_ratio"]:
        return "turnover_ratio_too_high"
    entry_type = classify_entry(candidate, market)
    if candidate.is_leveraged:
        if candidate.turnover < RISK_CONFIG["min_etf_turnover"]:
            return "etf_turnover_too_low"
        if entry_type in {"leveraged_trend_breakout", "leveraged_rebound"}:
            return ""
        if candidate.turnover_ratio < RISK_CONFIG["min_etf_turnover_ratio"]:
            return "etf_turnover_ratio_too_low"
        if not entry_type:
            return "etf_entry_blocked"
        return ""
    if candidate.last_price < 5.0:
        return "stock_price_too_low"
    if candidate.market_cap < RISK_CONFIG["min_market_cap"]:
        return "market_cap_too_low"
    if candidate.turnover < RISK_CONFIG["min_stock_turnover"]:
        return "stock_turnover_too_low"
    if candidate.avg_turnover_20d and candidate.avg_turnover_20d < RISK_CONFIG["min_avg_turnover_20d"]:
        return "avg_turnover_too_low"
    if entry_type == "breakout_first":
        return ""
    if candidate.turnover_ratio < RISK_CONFIG["min_stock_turnover_ratio"]:
        return "stock_turnover_ratio_too_low"
    if not entry_type:
        return "stock_entry_blocked"
    return ""


def score_candidate(candidate: StrategyCandidate, entry_type: str = "pullback") -> Optional[StrategyResult]:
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
    is_breakout = entry_type == "breakout_first"
    skip_extreme_penalty = is_breakout or candidate.is_leveraged
    if 3 <= ret_5d <= 15:
        score += w; detail_parts.append(f"5d+{ret_5d:.1f}%({w})")
    elif 15 < ret_5d <= 20:
        score += w * 0.5; detail_parts.append(f"5d+{ret_5d:.1f}%({w*0.5:.0f})")
    elif ret_5d > 20 and not skip_extreme_penalty:
        score -= 10; detail_parts.append("5d_over(-10)")
    elif 0 < ret_5d < 3:
        score += w * 0.5; detail_parts.append(f"5d+{ret_5d:.1f}%({w*0.5:.0f})")

    w = SCORE_CONFIG["weight_20d_return"]
    if 10 <= ret_20d <= 40:
        score += w; detail_parts.append(f"20d+{ret_20d:.1f}%({w})")
    elif 40 < ret_20d <= 50:
        score += w * 0.5; detail_parts.append(f"20d+{ret_20d:.1f}%({w*0.5:.0f})")
    elif ret_20d > 50 and not skip_extreme_penalty:
        score -= 10; detail_parts.append("20d_over(-10)")
    elif 0 < ret_20d < 10:
        score += w * 0.5; detail_parts.append(f"20d+{ret_20d:.1f}%({w*0.5:.0f})")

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

    if today_amp > 15:
        score -= 5; detail_parts.append("amp_over(-5)")

    score = max(0, min(100, score))
    if entry_type == "breakout_first":
        suggested_pct = 15.0 if score >= 85 else 10.0
    elif entry_type == "fallback_daily":
        suggested_pct = 5.0
    elif entry_type == "leveraged_trend_breakout":
        suggested_pct = 10.0
    elif entry_type == "leveraged_rebound":
        suggested_pct = 5.0
    elif score >= 85:
        suggested_pct = 25.0
    elif score >= 75:
        suggested_pct = 20.0
    elif score >= 65:
        suggested_pct = 12.0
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

    exit_plan = build_exit_plan(candidate, entry_type)
    max_hold_days = 4 if entry_type in {"breakout_first", "fallback_daily"} else 3 if entry_type in {"leveraged_rebound", "leveraged_trend_breakout"} else 0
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
        entry_type=entry_type,
        max_hold_days=max_hold_days,
        theme=candidate.theme,
        theme_score=candidate.theme_score,
        theme_status=candidate.theme_status,
    )


def evaluate_candidates(candidates: Sequence[StrategyCandidate], market: MarketSnapshot, min_score: float = 65) -> List[StrategyResult]:
    results: List[StrategyResult] = []
    for candidate in candidates:
        if candidate.symbol in BENCHMARK_SYMBOLS:
            continue
        if candidate.symbol in CRYPTO_STOCKS:
            continue
        if candidate.is_leveraged and candidate.symbol not in APPROVED_LEVERAGED_ETF:
            continue
        if filter_reason(candidate, market):
            continue
        entry_type = classify_entry(candidate, market)
        if not entry_type:
            continue
        result = score_candidate(candidate, entry_type)
        if result is None:
            continue
        # 最低分：杠杆类允许稍低，breakout_first 和 pullback 要求更高
        floor = 40 if entry_type in ("leveraged_trend_breakout", "leveraged_rebound") else min_score
        if result.score < floor:
            continue
        if entry_type == "breakout_first" and result.theme_status == "cold" and (result.score < 88 or result.turnover_ratio < 2.0):
            continue
        if entry_type == "leveraged_trend_breakout" and result.theme_status == "cold" and result.score < 70:
            continue
        results.append(result)
    results.sort(key=lambda r: (r.theme_score, r.score, r.turnover_ratio), reverse=True)
    qqq_state = market.state("QQQ.US")
    spy_state = market.state("SPY.US")
    market_tradeable = qqq_state in {"bullish", "mixed"} or spy_state in {"bullish", "mixed"}
    is_bullish = qqq_state == "bullish" or spy_state == "bullish"
    max_total = 2 if is_bullish else 1
    results = results[:max_total]
    if len(results) < max_total and market_tradeable:
        existing_symbols = {r.symbol for r in results}
        fallback_results: List[StrategyResult] = []
        for candidate in candidates:
            if candidate.symbol in existing_symbols or candidate.symbol in BENCHMARK_SYMBOLS or candidate.symbol in CRYPTO_STOCKS or candidate.is_leveraged:
                continue
            if candidate.last_price < RISK_CONFIG["min_price"]:
                continue
            if candidate.market_cap < RISK_CONFIG["min_market_cap"]:
                continue
            if candidate.turnover < RISK_CONFIG["min_stock_turnover"]:
                continue
            if candidate.avg_turnover_20d and candidate.avg_turnover_20d < RISK_CONFIG["min_avg_turnover_20d"]:
                continue
            if candidate.turnover_ratio < 1.05 or candidate.turnover_ratio > RISK_CONFIG["max_turnover_ratio"]:
                continue
            ma5 = calc_ma(candidate.closes, 5)
            if ma5 is None or candidate.closes[-1] <= ma5:
                continue
            if len(candidate.closes) >= 2:
                ret_1d = (candidate.closes[-1] - candidate.closes[-2]) / candidate.closes[-2] * 100 if candidate.closes[-2] else 0.0
                ma5_distance = (candidate.closes[-1] - ma5) / ma5 * 100 if ma5 else 0.0
                today_amp = (candidate.highs[-1] - candidate.lows[-1]) / candidate.closes[-2] * 100 if candidate.highs and candidate.lows and candidate.closes[-2] else 0.0
                recent = candidate.closes[-6:]
                up_days = sum(1 for idx in range(1, len(recent)) if recent[idx] > recent[idx - 1])
                if ret_1d > 4.0 or ma5_distance > 3.0 or today_amp > 6.0 or up_days > 3:
                    continue
            result = score_candidate(candidate, "fallback_daily")
            if result is not None:
                fallback_results.append(result)
        fallback_results.sort(key=lambda r: (r.theme_score, r.score, r.turnover_ratio), reverse=True)
        results = (results + fallback_results)[:max_total]
    return results


def daily_fallback_reason(candidate: StrategyCandidate, market: MarketSnapshot) -> str:
    if candidate.symbol in BENCHMARK_SYMBOLS and candidate.symbol not in DAILY_FALLBACK_ETF:
        return "benchmark"
    if candidate.symbol in CRYPTO_STOCKS:
        return "benchmark_or_crypto"
    if candidate.symbol in COOLING_POOL:
        return "cooling_pool"
    if candidate.last_price < RISK_CONFIG["min_price"]:
        return "price_too_low"
    if candidate.turnover_ratio > RISK_CONFIG["max_turnover_ratio"]:
        return "turnover_ratio_too_high"
    timing = entry_timing_filter_reason(candidate)
    if timing:
        return timing

    qqq_state = market.state("QQQ.US")
    spy_state = market.state("SPY.US")
    if qqq_state == "bearish" and spy_state == "bearish":
        if candidate.symbol in DEFENSIVE_FALLBACK_ETF:
            if candidate.turnover < RISK_CONFIG["min_etf_turnover"]:
                return "etf_turnover_too_low"
            return ""
        if candidate.symbol not in SHORT_NASDAQ_ETF:
            return "bearish_requires_inverse_etf"
        if candidate.turnover < RISK_CONFIG["min_etf_turnover"]:
            return "etf_turnover_too_low"
        return ""

    if candidate.symbol in DAILY_FALLBACK_ETF:
        if candidate.turnover < RISK_CONFIG["min_etf_turnover"]:
            return "etf_turnover_too_low"
        return ""

    if candidate.is_leveraged:
        if candidate.symbol not in APPROVED_LEVERAGED_ETF:
            return "unapproved_leveraged_etf"
        if not etf_direction_allowed(candidate.symbol, market):
            return "etf_direction_blocked"
        if candidate.turnover < RISK_CONFIG["min_etf_turnover"]:
            return "etf_turnover_too_low"
        return ""

    if candidate.market_cap < RISK_CONFIG["min_market_cap"]:
        return "market_cap_too_low"
    if candidate.turnover < RISK_CONFIG["min_stock_turnover"]:
        return "stock_turnover_too_low"
    if candidate.avg_turnover_20d and candidate.avg_turnover_20d < RISK_CONFIG["min_avg_turnover_20d"]:
        return "avg_turnover_too_low"
    return ""


def evaluate_daily_candidates(candidates: Sequence[StrategyCandidate], market: MarketSnapshot, min_score: float = 65) -> List[StrategyResult]:
    results = evaluate_candidates(candidates, market, min_score)
    if results:
        return results

    fallback_results: List[StrategyResult] = []
    for candidate in candidates:
        if daily_fallback_reason(candidate, market):
            continue
        result = score_candidate(candidate, "fallback_daily")
        if result is None:
            continue
        result.suggested_pct = 5.0
        fallback_results.append(result)

    fallback_results.sort(key=lambda r: (r.score, r.theme_score, r.turnover), reverse=True)
    return fallback_results[:1]


def apply_position_limits(
    results: Sequence[StrategyResult],
    current_symbols: Set[str],
    current_count: int,
    used_new_pct: float = 0.0,
    used_new_count: int = 0,
) -> List[StrategyResult]:
    suggestions: List[StrategyResult] = []
    new_count = used_new_count
    total_suggested_pct = used_new_pct
    max_new = int(RISK_CONFIG["max_new_positions_per_day"])
    max_total = int(RISK_CONFIG["max_total_positions"])
    max_single_pct = float(RISK_CONFIG["max_position_pct"])
    max_lev_pct = float(RISK_CONFIG["max_leveraged_position_pct"])
    max_total_new_pct = float(RISK_CONFIG["suggested_total_new_pct"])
    score_buy = float(RISK_CONFIG["score_buy_threshold"])

    for result in results:
        if result.entry_type != "fallback_daily" and result.score < score_buy:
            continue
        if result.suggested_pct <= 0:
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
    rows_to_check = forward_rows[:entry.max_hold_days] if entry.max_hold_days > 0 else forward_rows
    for idx, row in enumerate(rows_to_check, start=1):
        low = float(getattr(row, "low", entry.last_price) or entry.last_price)
        high = float(getattr(row, "high", entry.last_price) or entry.last_price)
        if low <= entry.stop_loss_price:
            ret = (entry.stop_loss_price - entry.last_price) / entry.last_price * 100
            return ExitResult("stop_loss", entry.stop_loss_price, round(ret, 2), idx)
        if high >= entry.take_profit_price:
            ret = (entry.take_profit_price - entry.last_price) / entry.last_price * 100
            return ExitResult("take_profit", entry.take_profit_price, round(ret, 2), idx)
    if not rows_to_check:
        return ExitResult("no_forward_data", entry.last_price, 0.0, 0)
    last = rows_to_check[-1]
    close = float(getattr(last, "close", entry.last_price) or entry.last_price)
    ret = (close - entry.last_price) / entry.last_price * 100
    return ExitResult("hold", round(close, 2), round(ret, 2), len(rows_to_check))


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
        "entry_type": result.entry_type,
        "max_hold_days": result.max_hold_days,
        "theme": result.theme,
        "theme_score": result.theme_score,
        "theme_status": result.theme_status,
        "exit_reason": result.exit_reason,
        "exit_price": result.exit_price,
        "forward_return": result.forward_return,
        "forward_days": result.forward_days,
    }
