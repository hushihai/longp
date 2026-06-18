"""全美股扫描：过滤流动性、低价、冷却标的。"""
from dataclasses import dataclass
from typing import Dict, List, Tuple

from markets import COOLING_POOL, LEVERAGED_ETF, RISK_CONFIG
from strategy import StrategyCandidate


@dataclass
class Candidate:
    symbol: str
    name: str = ""
    last_price: float = 0.0
    prev_close: float = 0.0
    change_pct: float = 0.0
    volume: int = 0
    turnover: float = 0.0
    high: float = 0.0
    low: float = 0.0
    open: float = 0.0
    amplitude: float = 0.0


def _us_symbols(ctx: object) -> List[Tuple[str, str]]:
    from longport.openapi import Market

    securities = ctx.security_list(market=Market.US, category=None)
    all_symbols: List[Tuple[str, str]] = []
    for sec in securities:
        sym = str(sec.symbol) if hasattr(sec, "symbol") else str(sec)
        if not sym.endswith(".US"):
            continue
        if any(k in sym for k in ["WARRANT", "CALL", "PUT"]):
            continue
        name = str(getattr(sec, "name", "") or getattr(sec, "symbol_name", "") or "")
        all_symbols.append((sym, name))
    return all_symbols


def scan_market(max_stocks: int = 8000) -> List[Candidate]:
    """扫描全美股，返回初筛候选列表。"""
    from longport.openapi import QuoteContext
    from config import create_longport_config

    config = create_longport_config()
    ctx = QuoteContext(config)
    all_symbols = [sym for sym, _ in _us_symbols(ctx)]

    candidates: List[Candidate] = []
    batch_size = 200

    for i in range(0, min(len(all_symbols), max_stocks), batch_size):
        batch = all_symbols[i : i + batch_size]
        try:
            quotes = ctx.quote(batch)
        except Exception:
            continue
        for q in quotes:
            try:
                last = float(getattr(q, "last_done", 0) or getattr(q, "last_price", 0) or 0)
                prev = float(getattr(q, "prev_close", 0) or 0)
                vol = int(getattr(q, "volume", 0) or 0)
                turnover = float(getattr(q, "turnover", 0) or 0)
            except (ValueError, TypeError):
                continue

            sym = str(getattr(q, "symbol", ""))
            if last < RISK_CONFIG["min_price"]:
                continue
            if vol <= 0:
                continue
            if sym in COOLING_POOL:
                continue
            if prev <= 0:
                continue

            change = ((last - prev) / prev * 100) if prev else 0.0
            high = float(getattr(q, "high", last) or last)
            low = float(getattr(q, "low", last) or last)
            amp = ((high - low) / prev * 100) if prev and low else 0.0

            candidates.append(Candidate(
                symbol=sym,
                name=str(getattr(q, "symbol_name", "") or getattr(q, "name", "") or ""),
                last_price=last,
                prev_close=prev,
                change_pct=round(change, 2),
                volume=vol,
                turnover=turnover,
                high=high,
                low=low,
                open=float(getattr(q, "open", last) or last),
                amplitude=round(amp, 2),
            ))

    candidates.sort(key=lambda c: abs(c.change_pct), reverse=True)
    return candidates


def _static_shares(ctx: object, symbols: List[str]) -> Dict[str, float]:
    shares: Dict[str, float] = {}
    for i in range(0, len(symbols), 200):
        try:
            infos = ctx.static_info(symbols[i:i + 200])
        except Exception:
            continue
        for info in infos:
            sym = str(getattr(info, "symbol", ""))
            shares[sym] = float(getattr(info, "total_shares", 0) or 0)
    return shares


def scan_strategy_candidates(max_stocks: int = 8000) -> List[StrategyCandidate]:
    """扫描实时市场并构建统一策略候选。"""
    from longport.openapi import AdjustType, Period, QuoteContext
    from config import create_longport_config

    config = create_longport_config()
    ctx = QuoteContext(config)
    symbols_with_names = _us_symbols(ctx)[:max_stocks]
    present = {sym for sym, _ in symbols_with_names}
    for benchmark in ["QQQ.US", "SPY.US", "GDX.US", "GLD.US"]:
        if benchmark not in present:
            symbols_with_names.append((benchmark, benchmark))
            present.add(benchmark)
    symbols = [sym for sym, _ in symbols_with_names]
    names = {sym: name for sym, name in symbols_with_names}
    shares = _static_shares(ctx, symbols)

    quote_rows: Dict[str, object] = {}
    for i in range(0, len(symbols), 200):
        batch = symbols[i:i + 200]
        try:
            quotes = ctx.quote(batch)
        except Exception:
            continue
        for q in quotes:
            sym = str(getattr(q, "symbol", ""))
            if sym:
                quote_rows[sym] = q

    candidates: List[StrategyCandidate] = []
    for sym, name in symbols_with_names:
        q = quote_rows.get(sym)
        if q is None or sym in COOLING_POOL:
            continue
        last = float(getattr(q, "last_done", 0) or getattr(q, "last_price", 0) or 0)
        turnover = float(getattr(q, "turnover", 0) or 0)
        if last < RISK_CONFIG["min_price"] or turnover <= 0:
            continue
        is_lev = sym in LEVERAGED_ETF
        market_cap = shares.get(sym, 0) * last
        if not is_lev and market_cap < RISK_CONFIG["min_market_cap"]:
            continue
        if is_lev and turnover < RISK_CONFIG["min_etf_turnover"]:
            continue
        if not is_lev and turnover < RISK_CONFIG["min_stock_turnover"]:
            continue

        try:
            candles = ctx.candlesticks(
                symbol=sym,
                period=Period.Day,
                adjust_type=AdjustType.ForwardAdjust,
                count=35,
            )
        except Exception:
            continue
        rows = list(candles or [])
        if len(rows) < 30:
            continue

        closes = [float(getattr(k, "close", 0) or 0) for k in rows]
        highs = [float(getattr(k, "high", 0) or 0) for k in rows]
        lows = [float(getattr(k, "low", 0) or 0) for k in rows]
        volumes = [int(getattr(k, "volume", 0) or 0) for k in rows]
        turnovers = [float(getattr(k, "turnover", 0) or 0) for k in rows]
        avg_turnover_20 = sum(turnovers[-21:-1]) / max(len(turnovers[-21:-1]), 1)
        avg_volume_20 = sum(volumes[-21:-1]) / max(len(volumes[-21:-1]), 1)
        turnover_ratio = turnover / avg_turnover_20 if avg_turnover_20 > 0 else 1.0
        volume_ratio = volumes[-1] / avg_volume_20 if avg_volume_20 > 0 else 1.0
        if not is_lev and avg_turnover_20 < RISK_CONFIG["min_avg_turnover_20d"]:
            continue

        candidates.append(StrategyCandidate(
            symbol=sym,
            name=name or names.get(sym, ""),
            last_price=last,
            closes=closes,
            highs=highs,
            lows=lows,
            volumes=volumes,
            turnover=turnover,
            turnover_ratio=turnover_ratio,
            volume_ratio=volume_ratio,
            market_cap=market_cap,
            is_leveraged=is_lev,
            avg_turnover_20d=avg_turnover_20,
        ))

    # 用 QQQ 的实时成交额比作为市场量能基准，修正个股成交额比
    market_factor = 1.0
    for c in candidates:
        if c.symbol == "QQQ.US" and c.turnover_ratio > 0:
            market_factor = c.turnover_ratio
            break
    if market_factor > 0 and market_factor != 1.0:
        for c in candidates:
            c.turnover_ratio = round(c.turnover_ratio / market_factor, 2)

    candidates.sort(key=lambda c: c.turnover_ratio, reverse=True)
    return candidates
