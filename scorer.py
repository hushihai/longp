"""K 线评分：趋势、量能、均线、振幅。"""
from dataclasses import dataclass
from typing import Dict, List, Optional

from markets import COOLING_POOL, SCORE_CONFIG
from scanner import Candidate
from strategy import MarketSnapshot, StrategyCandidate, evaluate_daily_candidates, market_ma_state


@dataclass
class ScoredCandidate:
    symbol: str
    name: str
    last_price: float
    change_pct: float
    volume: int
    amplitude: float
    score: float = 0.0
    score_detail: str = ""
    ret_5d: float = 0.0
    ret_20d: float = 0.0
    vol_ratio: float = 1.0
    ma_alignment: str = "unknown"
    suggested_pct: float = 0.0
    reason: str = ""
    risk_note: str = ""


def _calc_ma(prices: List[float], period: int) -> Optional[float]:
    if len(prices) < period:
        return None
    return sum(prices[-period:]) / period


def _score_one(c: Candidate, closes: List[float], volumes: List[int]) -> Optional[ScoredCandidate]:
    if len(closes) < 30:
        return None
    current = closes[-1]
    ret_5d = ((current - closes[-6]) / closes[-6] * 100) if len(closes) >= 6 else 0.0
    ret_20d = ((current - closes[-21]) / closes[-21] * 100) if len(closes) >= 21 else 0.0

    ma5 = _calc_ma(closes, 5)
    ma10 = _calc_ma(closes, 10)
    ma20 = _calc_ma(closes, 20)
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

    score = 0.0
    detail_parts = []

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
    if 3 < c.amplitude < 12:
        score += w; detail_parts.append(f"amp{c.amplitude:.1f}%({w})")
    elif c.amplitude > 0:
        score += w * 0.4; detail_parts.append(f"amp({w*0.4:.0f})")

    if c.amplitude > 15:
        score -= 5; detail_parts.append("amp_over(-5)")

    score = max(0, min(100, score))

    from markets import LEVERAGED_ETF
    is_lev = c.symbol in LEVERAGED_ETF
    if score >= 85:
        suggested_pct = 8.0 if is_lev else 10.0
    elif score >= 75:
        suggested_pct = 5.0 if is_lev else 8.0
    elif score >= 65:
        suggested_pct = 0.0
    else:
        suggested_pct = 0.0

    reasons = []
    if ret_5d > 3: reasons.append(f"5日涨{ret_5d:.1f}%")
    if ret_20d > 10: reasons.append(f"20日涨{ret_20d:.1f}%")
    if vol_ratio > 1.5: reasons.append(f"放量{vol_ratio:.1f}倍")
    if ma_align == "bullish": reasons.append("站上多条均线")

    risk = ""
    if is_lev:
        risk = "杠杆ETF,控制仓位"
    if c.symbol in COOLING_POOL:
        risk = "冷却中"

    return ScoredCandidate(
        symbol=c.symbol,
        name=c.name,
        last_price=c.last_price,
        change_pct=c.change_pct,
        volume=c.volume,
        amplitude=c.amplitude,
        score=round(score, 1),
        score_detail=" ".join(detail_parts),
        ret_5d=round(ret_5d, 2),
        ret_20d=round(ret_20d, 2),
        vol_ratio=round(vol_ratio, 2),
        ma_alignment=ma_align,
        suggested_pct=suggested_pct,
        reason="; ".join(reasons) if reasons else "综合评分",
        risk_note=risk,
    )


def _market_states_from_candidates(candidates: List[object]) -> Dict[str, str]:
    states: Dict[str, str] = {}
    for candidate in candidates:
        if isinstance(candidate, StrategyCandidate) and candidate.symbol in {"QQQ.US", "SPY.US", "GDX.US", "GLD.US"}:
            states[candidate.symbol] = market_ma_state(candidate.closes)
    return states


def score_candidates(candidates: List[object], top_n: int = 300, market_states: Optional[Dict[str, str]] = None) -> List[object]:
    """对候选评分，StrategyCandidate 使用统一策略管线，旧 Candidate 保持兼容。"""
    if not candidates:
        return []
    if isinstance(candidates[0], StrategyCandidate):
        from themes import assign_candidate_themes, calculate_theme_heat
        states = market_states if market_states is not None else _market_states_from_candidates(candidates)
        market = MarketSnapshot(states)
        strategy_candidates = candidates[:top_n]
        if not any(c.symbol not in {"QQQ.US", "SPY.US", "GDX.US", "GLD.US"} for c in strategy_candidates):
            return []
        heats = calculate_theme_heat(strategy_candidates)
        assign_candidate_themes(strategy_candidates, heats)
        return evaluate_daily_candidates(strategy_candidates, market)

    from longport.openapi import AdjustType, Period, QuoteContext
    from config import create_longport_config

    config = create_longport_config()
    ctx = QuoteContext(config)
    to_score = sorted(candidates, key=lambda c: abs(c.change_pct), reverse=True)[:top_n]
    scored: List[ScoredCandidate] = []

    for c in to_score:
        try:
            candles = ctx.candlesticks(
                symbol=c.symbol,
                period=Period.Day,
                adjust_type=AdjustType.ForwardAdjust,
                count=30,
            )
        except Exception:
            continue

        closes = [float(k.close) for k in (candles or [])]
        volumes = [int(k.volume) for k in (candles or []) if hasattr(k, "volume")]
        if len(closes) < 20:
            continue

        sc = _score_one(c, closes, volumes)
        if sc is None:
            continue
        if sc.symbol in COOLING_POOL:
            continue
        scored.append(sc)

    scored.sort(key=lambda s: s.score, reverse=True)
    return scored
