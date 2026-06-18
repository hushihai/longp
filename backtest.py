"""历史回测：评分时只使用决策日及之前的数据。"""
import csv
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from markets import (
    APPROVED_LEVERAGED_ETF,
    CASH_FALLBACK_ETF,
    COOLING_POOL,
    CRYPTO_STOCKS,
    DAILY_FALLBACK_ETF,
    LEVERAGED_ETF,
    RISK_CONFIG,
)
from strategy import (
    MarketSnapshot,
    StrategyCandidate,
    StrategyResult,
    evaluate_daily_candidates,
    market_ma_state,
    simulate_exit,
)
from themes import assign_candidate_themes, calculate_theme_heat

CACHE_DIR = Path("/Users/mini/Documents/longb/cache/longport_kline")


@dataclass
class CachedCandle:
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int
    turnover: float


def _cache_path(symbol: str) -> Path:
    safe = symbol.replace("/", "_")
    return CACHE_DIR / f"{safe}.csv"


def _candle_date(candle: Any) -> date:
    ts = str(getattr(candle, "timestamp", ""))
    if ts:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).date()
    return date.today()


def _write_candle_cache(symbol: str, candles: List[Any]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = _cache_path(symbol)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["date", "open", "high", "low", "close", "volume", "turnover"])
        writer.writeheader()
        for c in candles:
            writer.writerow({
                "date": _candle_date(c).isoformat(),
                "open": float(getattr(c, "open", 0) or 0),
                "high": float(getattr(c, "high", 0) or 0),
                "low": float(getattr(c, "low", 0) or 0),
                "close": float(getattr(c, "close", 0) or 0),
                "volume": int(getattr(c, "volume", 0) or 0),
                "turnover": float(getattr(c, "turnover", 0) or 0),
            })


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
    if rows[-1].date != end:
        return None
    return rows[-min_days:]


def _read_candle_cache(symbol: str, end: date, min_days: int = 35) -> Optional[Tuple[List[float], List[int], CachedCandle]]:
    rows = _read_candle_rows(symbol, end, min_days)
    if rows is None:
        return None
    return [r.close for r in rows], [r.volume for r in rows], rows[-1]


def _get_ohlcv_data(
    ctx: Optional[object],
    symbol: str,
    end: date,
    min_days: int = 35,
) -> Optional[Tuple[List[float], List[float], List[float], List[int], CachedCandle]]:
    rows = _read_candle_rows(symbol, end=end, min_days=min_days)
    if rows is None and ctx is not None:
        try:
            from longport.openapi import AdjustType, Period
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


def _market_snapshot(ctx: Optional[object], day: date) -> MarketSnapshot:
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


def _has_forward_data(symbol: str, start: date, end: date) -> bool:
    return bool(_forward_rows(symbol, start, end))


def _cache_needs_refresh(symbol: str, days: int) -> bool:
    path = _cache_path(symbol)
    if not path.exists():
        return True
    count = 0
    with path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for _ in reader:
            count += 1
    return count < max(35, int(days * 0.65))


def _avg(values: List[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _cache_symbols() -> List[Tuple[str, str]]:
    if not CACHE_DIR.exists():
        return []
    symbols = sorted(path.name[:-4] for path in CACHE_DIR.glob("*.csv"))
    return [(sym, sym) for sym in symbols if sym.endswith(".US")]


def _create_quote_context() -> Optional[object]:
    try:
        from longport.openapi import QuoteContext
        from config import create_longport_config
        return QuoteContext(create_longport_config())
    except Exception as exc:
        print(f"[回测] 长桥不可用，使用本地缓存: {exc}")
        return None


def _load_us_symbols(ctx: Optional[object]) -> List[Tuple[str, str]]:
    if ctx is None:
        return _cache_symbols()
    try:
        from longport.openapi import Market
        securities = ctx.security_list(market=Market.US, category=None)
    except Exception as exc:
        print(f"[回测] 获取长桥股票列表失败，使用本地缓存: {exc}")
        return _cache_symbols()

    all_symbols: List[Tuple[str, str]] = []
    for sec in securities:
        sym = str(sec.symbol) if hasattr(sec, "symbol") else str(sec)
        if not sym.endswith(".US"):
            continue
        if any(k in sym for k in ["WARRANT", "CALL", "PUT"]):
            continue
        if sym in COOLING_POOL or sym in CRYPTO_STOCKS:
            continue
        name = str(getattr(sec, "name", "") or getattr(sec, "symbol_name", "") or "")
        all_symbols.append((sym, name))
    return all_symbols


def _load_market_cap_map(ctx: Optional[object], symbols: List[Tuple[str, str]]) -> Dict[str, float]:
    if ctx is None:
        return {}
    import time

    market_cap_map: Dict[str, float] = {}
    syms_only = [s for s, _ in symbols]
    for i in range(0, len(syms_only), 200):
        try:
            infos = ctx.static_info(syms_only[i:i + 200])
            for info in infos:
                sym = str(getattr(info, "symbol", ""))
                market_cap_map[sym] = float(getattr(info, "total_shares", 0) or 0)
        except Exception:
            continue
        time.sleep(0.05)
    return market_cap_map


def _build_daily_candidates(
    ctx: Optional[object],
    day: date,
    symbols: List[Tuple[str, str]],
    market_cap_map: Dict[str, float],
    min_market_cap: float,
    assume_large_if_missing: bool = False,
) -> List[StrategyCandidate]:
    candidates: List[StrategyCandidate] = []
    for sym, name in symbols:
        data = _get_ohlcv_data(ctx, sym, day)
        if data is None:
            continue
        closes, highs, lows, volumes, last_candle = data
        last_price = closes[-1]
        turnover = float(last_candle.turnover or 0)
        if last_price < RISK_CONFIG["min_price"] or turnover <= 0:
            continue

        rows = _read_candle_rows(sym, day, min_days=21) or []
        turnovers = [r.turnover for r in rows]
        prev_turnovers = turnovers[-21:-1]
        prev_volumes = volumes[-21:-1]
        avg_turnover_20 = _avg(prev_turnovers)
        avg_volume_20 = _avg([float(v) for v in prev_volumes])
        turnover_ratio = turnover / avg_turnover_20 if avg_turnover_20 > 0 else 1.0
        volume_ratio = volumes[-1] / avg_volume_20 if avg_volume_20 > 0 else 1.0

        is_lev = sym in LEVERAGED_ETF
        is_fallback_etf = sym in DAILY_FALLBACK_ETF
        if is_lev and sym not in APPROVED_LEVERAGED_ETF:
            continue
        shares = market_cap_map.get(sym, 0)
        market_cap = shares * last_price if shares > 0 else 0.0
        if not is_lev and not is_fallback_etf and market_cap <= 0 and assume_large_if_missing:
            market_cap = max(min_market_cap, RISK_CONFIG["min_market_cap"])
        if is_fallback_etf:
            if turnover < RISK_CONFIG["min_etf_turnover"]:
                continue
        elif not is_lev:
            if market_cap < min_market_cap:
                continue
            if turnover < RISK_CONFIG["min_stock_turnover"]:
                continue
            if avg_turnover_20 < RISK_CONFIG["min_avg_turnover_20d"]:
                continue
        if is_lev and turnover < RISK_CONFIG["min_etf_turnover"]:
            continue
        if turnover_ratio > RISK_CONFIG["max_turnover_ratio"]:
            continue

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
            avg_turnover_20d=avg_turnover_20,
            decision_date=day,
        ))
    return candidates


def _select_daily_top20(candidates: List[StrategyCandidate]) -> List[StrategyCandidate]:
    ordinary = [c for c in candidates if not c.is_leveraged]
    leveraged = [c for c in candidates if c.is_leveraged]
    ordinary.sort(key=lambda c: (c.theme_score, c.turnover_ratio), reverse=True)
    leveraged.sort(key=lambda c: (c.theme_score, c.turnover_ratio), reverse=True)
    hot = [c for c in ordinary if c.theme_status == "hot"][:20]
    selected = hot + ordinary[:30] + leveraged[:20]
    seen = set()
    deduped: List[StrategyCandidate] = []
    for c in selected:
        if c.symbol not in seen:
            deduped.append(c)
            seen.add(c.symbol)
    return deduped


def _with_exit(result: StrategyResult, day: date, end: date) -> StrategyResult:
    exit_result = simulate_exit(result, _forward_rows(result.symbol, day, end))
    result.exit_price = exit_result.exit_price
    result.forward_return = exit_result.forward_return
    result.forward_days = exit_result.forward_days
    result.exit_reason = exit_result.exit_reason
    return result


def run_backtest(
    end_date: date,
    max_stocks: int = 500,
    score_buy_threshold: float = 75,
) -> List[StrategyResult]:
    """在指定历史日期运行策略回测。"""
    ctx = _create_quote_context()
    all_symbols = _load_us_symbols(ctx)
    print(f"[回测] 共 {len(all_symbols)} 只美股，取前 {max_stocks} 只回测")

    batch = all_symbols[:max_stocks]
    market_cap_map = _load_market_cap_map(ctx, batch)
    market = _market_snapshot(ctx, end_date)
    candidates = _build_daily_candidates(
        ctx=ctx,
        day=end_date,
        symbols=batch,
        market_cap_map=market_cap_map,
        min_market_cap=RISK_CONFIG["min_market_cap"],
        assume_large_if_missing=ctx is None,
    )

    heats = calculate_theme_heat(candidates)
    assign_candidate_themes(candidates, heats)
    results = evaluate_daily_candidates(candidates, market, min_score=score_buy_threshold)
    results = results[:int(RISK_CONFIG["max_new_positions_per_day"])]
    today = date.today()
    print(f"\n[回测] 计算 {end_date} → {today} 动态止盈止损退出 …")
    return [_with_exit(r, end_date, today) for r in results]


def print_backtest_report(results: List[StrategyResult], end_date: date) -> None:
    """打印单日回测报告。"""
    today = date.today()
    print(f"\n{'='*88}")
    print(f"  回测报告  |  决策日期: {end_date}  |  验证截止: {today}")
    print(f"  策略评分仅使用 {end_date} 及之前数据，不含未来信息")
    print(f"{'='*88}")

    if not results:
        print(f"\n  回测日期 {end_date} 无符合买入条件的标的")
        return

    buy = [r for r in results if r.suggested_pct > 0]
    watch = [r for r in results if r.suggested_pct == 0]

    if buy:
        print(f"\n  ★ 建议买入 ({len(buy)} 只)")
        print(f"  {'Symbol':<12s} {'Type':<18s} {'Score':>5s} {'买入价':>8s} {'退出价':>8s} {'收益':>8s} {'天数':>5s} {'退出':<12s} {'止损/止盈'}")
        print(f"  {'-'*88}")
        total_ret = 0.0
        win_count = 0
        for r in buy:
            total_ret += r.forward_return
            if r.forward_return > 0:
                win_count += 1
            print(
                f"  {r.symbol:<12s} {r.entry_type:<18s} {r.score:>5.1f} {r.last_price:>8.2f} {r.exit_price:>8.2f} "
                f"{r.forward_return:>+7.1f}% {r.forward_days:>5d} {r.exit_reason:<12s} "
                f"{r.stop_loss_price:.2f}/{r.take_profit_price:.2f}"
            )
            if r.risk_note:
                print(f"  {'':12s} {'':5s} {'':8s} {'':8s} {'':8s} {'':5s} {'':12s} {r.risk_note}")
        avg_ret = total_ret / len(buy) if buy else 0
        win_rate = win_count / len(buy) * 100 if buy else 0
        print(f"\n  买入组合统计: 平均收益 {avg_ret:+.1f}% | 胜率 {win_rate:.0f}% ({win_count}/{len(buy)})")

    if watch:
        print(f"\n  ○ 观察列表 ({len(watch)} 只)")
        for r in watch[:10]:
            print(f"  {r.symbol:<12s} score={r.score:.1f} return={r.forward_return:+.1f}% reason={r.reason[:30]}")

    all_ret = [r.forward_return for r in results]
    all_win = sum(1 for r in all_ret if r > 0)
    print(f"\n  全部高分标的: 平均收益 {sum(all_ret)/len(all_ret):+.1f}% | 胜率 {all_win/len(all_ret)*100:.0f}% ({all_win}/{len(all_ret)})")
    print()


def get_us_trading_days(start: date, end: date) -> List[date]:
    """返回 start~end 之间的交易日（简化：排除周六日）。"""
    days = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def build_kline_cache(max_stocks: int = 300, days: int = 120) -> None:
    """预先缓存 $7B+ 普通股和杠杆ETF的长桥日K线。"""
    import time
    from config import create_longport_config
    from longport.openapi import AdjustType, Market, Period, QuoteContext

    config = create_longport_config()
    ctx = QuoteContext(config)
    end = date.today()
    start = end - timedelta(days=days)

    print("[缓存] 获取美股列表 …")
    securities = ctx.security_list(market=Market.US, category=None)
    all_symbols: List[Tuple[str, str]] = []
    for sec in securities:
        sym = str(sec.symbol) if hasattr(sec, "symbol") else str(sec)
        if not sym.endswith(".US"):
            continue
        if any(k in sym for k in ["WARRANT", "CALL", "PUT"]):
            continue
        if sym in COOLING_POOL or sym in CRYPTO_STOCKS:
            continue
        name = str(getattr(sec, "name", "") or getattr(sec, "symbol_name", "") or "")
        all_symbols.append((sym, name))

    print("[缓存] 批量拉取静态股本 …")
    market_cap_map: Dict[str, float] = {}
    syms_only = [s for s, _ in all_symbols]
    for i in range(0, len(syms_only), 200):
        try:
            infos = ctx.static_info(syms_only[i:i + 200])
            for info in infos:
                sym = str(getattr(info, "symbol", ""))
                market_cap_map[sym] = float(getattr(info, "total_shares", 0) or 0)
        except Exception:
            continue
        time.sleep(0.2)

    min_market_cap = RISK_CONFIG["min_market_cap"]
    print("[缓存] 批量拉取实时报价做缓存预筛 …")
    quote_rows: List[Tuple[str, str, float]] = []
    for i in range(0, len(all_symbols), 200):
        batch = all_symbols[i:i + 200]
        batch_symbols = [s for s, _ in batch]
        by_name = {s: n for s, n in batch}
        try:
            quotes = ctx.quote(batch_symbols)
            for q in quotes:
                sym = str(getattr(q, "symbol", ""))
                last = float(getattr(q, "last_done", 0) or 0)
                turnover = float(getattr(q, "turnover", 0) or 0)
                shares = market_cap_map.get(sym, 0)
                if last <= 0 or turnover <= 0 or shares <= 0:
                    continue
                market_cap = shares * last
                if market_cap >= min_market_cap:
                    quote_rows.append((sym, by_name.get(sym, ""), turnover))
        except Exception as e:
            print(f"      quote批次失败 {i}-{i+len(batch_symbols)}: {e}")
            continue
        time.sleep(0.2)

    quote_rows.sort(key=lambda x: x[2], reverse=True)
    selected = [(sym, name) for sym, name, _ in quote_rows[:max_stocks]]
    required_symbols = ["QQQ.US", "SPY.US", "GDX.US", "GLD.US"]
    selected_symbols = {sym for sym, _ in selected}
    for req in required_symbols:
        if req not in selected_symbols:
            selected.append((req, req))
            selected_symbols.add(req)

    print(f"[缓存] 准备缓存 {len(selected)} 只标的（普通股+基准），范围 {start} → {end}")
    ok = 0
    fail = 0
    skipped = 0
    failures: List[Tuple[str, str]] = []

    for idx, (sym, _) in enumerate(selected, start=1):
        if not _cache_needs_refresh(sym, days):
            skipped += 1
            continue

        success = False
        last_error = ""
        for attempt in range(2):
            try:
                candles = ctx.candlesticks(
                    symbol=sym,
                    period=Period.Day,
                    count=days,
                    adjust_type=AdjustType.ForwardAdjust,
                )
                if candles:
                    _write_candle_cache(sym, list(candles))
                    ok += 1
                    success = True
                else:
                    last_error = "empty candles"
                break
            except Exception as e:
                last_error = str(e)
                if attempt == 0:
                    time.sleep(2.0)
            finally:
                time.sleep(0.2)

        if not success:
            fail += 1
            failures.append((sym, last_error[:120]))

        if idx % 20 == 0:
            print(f"      进度 {idx}/{len(selected)} ok={ok} skip={skipped} fail={fail}")
        if idx % 100 == 0:
            print("      达到100只，暂停10秒避免触发限频 …")
            time.sleep(10)

    if failures:
        print("[缓存] 失败样本（前10个）:")
        for sym, err in failures[:10]:
            print(f"      {sym}: {err}")
    print(f"[缓存] 完成 ok={ok} skip={skipped} fail={fail} dir={CACHE_DIR}")


def run_multi_backtest(
    start_date: date,
    end_date: date,
    max_stocks: int = 300,
    min_market_cap: float = 7_000_000_000,
) -> List[Tuple[date, List[StrategyResult]]]:
    """多日回测：对每个交易日独立评分选股，使用动态退出规则。"""
    trading_days = get_us_trading_days(start_date, end_date)
    if trading_days and trading_days[-1] >= end_date:
        trading_days = trading_days[:-1]

    print(f"多日回测: {start_date} → {end_date}，共 {len(trading_days)} 个交易日\n")
    ctx = _create_quote_context()
    all_symbols = _load_us_symbols(ctx)
    market_cap_map = _load_market_cap_map(ctx, all_symbols)

    if market_cap_map:
        large = [(sym, name, market_cap_map.get(sym, 0)) for sym, name in all_symbols if market_cap_map.get(sym, 0) * 50 >= min_market_cap]
        large.sort(key=lambda x: x[2], reverse=True)
        batch = [(sym, name) for sym, name, _ in large[:max_stocks]]
    else:
        batch = all_symbols[:max_stocks]

    batch_symbols = {s for s, _ in batch}
    extra_symbols = set(APPROVED_LEVERAGED_ETF) | set(DAILY_FALLBACK_ETF) | {"QQQ.US", "SPY.US", "GDX.US", "GLD.US"}
    for extra_sym in extra_symbols:
        if extra_sym not in batch_symbols:
            for sym, name in all_symbols:
                if sym == extra_sym:
                    batch.append((sym, name))
                    batch_symbols.add(sym)
                    break
    print(f"      预筛标的 {len(batch)} 只；杠杆ETF按当日成交额过滤\n")

    all_results: List[Tuple[date, List[StrategyResult]]] = []
    fuse_cooldown = 0

    for day_idx, day in enumerate(trading_days):
        print(f"[{day_idx+1}/{len(trading_days)}] {day} …", end=" ", flush=True)
        market = _market_snapshot(ctx, day)
        daily_candidates = _build_daily_candidates(
            ctx=ctx,
            day=day,
            symbols=batch,
            market_cap_map=market_cap_map,
            min_market_cap=min_market_cap,
            assume_large_if_missing=ctx is None,
        )
        heats = calculate_theme_heat(daily_candidates)
        assign_candidate_themes(daily_candidates, heats)
        if fuse_cooldown > 0:
            results = _cash_fallback_results(daily_candidates, market, day, end_date)
            fuse_cooldown -= 1
            buy = [r for r in results if r.suggested_pct > 0]
            if buy:
                day_return = sum(r.forward_return for r in buy)
                print(f"熔断冷却中,现金ETF {len(buy)} 只 (日累计{day_return:+.1f}%,剩余 {fuse_cooldown} 天)")
            else:
                print(f"熔断冷却中,现金ETF无可用前瞻数据 (剩余 {fuse_cooldown} 天)")
            all_results.append((day, results))
            continue

        selected = _select_daily_top20(daily_candidates)
        results = evaluate_daily_candidates(selected, market, min_score=65)
        results = [r for r in results if _has_forward_data(r.symbol, day, end_date)]
        results = results[:3]
        results = [_with_exit(r, day, end_date) for r in results]
        if not results:
            results = _cash_fallback_results(daily_candidates, market, day, end_date)

        buy = [r for r in results if r.suggested_pct > 0]

        if buy:
            day_return = sum(r.forward_return for r in buy)
            if day_return <= -6.0:
                fuse_cooldown = 2
                print(f"高分 {len(results)} 只, 建议买入 {len(buy)} 只 ⚠️ 日累计{day_return:+.1f}%,触发熔断2日")
            else:
                print(f"高分 {len(results)} 只, 建议买入 {len(buy)} 只 (日累计{day_return:+.1f}%)")
        else:
            print(f"高分 {len(results)} 只, 建议买入 {len(buy)} 只")

        all_results.append((day, results))

    return all_results


def _cash_fallback_results(
    candidates: List[StrategyCandidate],
    market: MarketSnapshot,
    day: date,
    end_date: date,
) -> List[StrategyResult]:
    cash_candidates = [c for c in candidates if c.symbol in CASH_FALLBACK_ETF]
    cash_candidates.sort(key=lambda c: (c.turnover, c.volume_ratio), reverse=True)
    for candidate in cash_candidates:
        results = evaluate_daily_candidates([candidate], market, min_score=65)
        results = [r for r in results if _has_forward_data(r.symbol, day, end_date)]
        if results:
            return [_with_exit(results[0], day, end_date)]
    return []


def max_drawdown(returns: List[float]) -> float:
    equity = 0.0
    peak = 0.0
    worst = 0.0
    for ret in returns:
        equity += ret
        if equity > peak:
            peak = equity
        drawdown = equity - peak
        if drawdown < worst:
            worst = drawdown
    return round(worst, 1)


def print_multi_report(all_results: List[Tuple[date, List[StrategyResult]]]) -> None:
    """打印多日回测汇总表。"""
    today = date.today()
    print(f"\n{'='*90}")
    print(f"  多日回测汇总  |  验证截止: {today}")
    print(f"  所有评分仅使用当日及之前数据，不含未来信息")
    print(f"{'='*90}")

    all_trades: List[Tuple[date, StrategyResult]] = []
    for day, results in all_results:
        for r in results:
            if r.suggested_pct > 0:
                all_trades.append((day, r))

    if not all_trades:
        print("\n  回测期间无买入建议")
        return

    print(f"\n  ★ 每日买入建议及动态退出收益（持有至 {today} 或触发退出）")
    print(f"  {'日期':<12s} {'Symbol':<12s} {'Theme':<14s} {'Type':<18s} {'Score':>5s} {'成交额':>9s} {'额比':>5s} {'买入价':>8s} {'退出价':>8s} {'收益%':>8s} {'天数':>5s} {'退出':<12s} {'原因'}")
    print(f"  {'-'*120}")

    current_day = None
    day_trades: List[Tuple[date, StrategyResult]] = []
    daily_summary: List[Tuple[date, float, int, int]] = []

    for day, r in all_trades:
        if current_day != day:
            if day_trades:
                day_ret = sum(item.forward_return for _, item in day_trades)
                day_win = sum(1 for _, item in day_trades if item.forward_return > 0)
                print(f"  {current_day}  当日合计: {day_ret:+.1f}%  胜率 {day_win}/{len(day_trades)}\n")
                daily_summary.append((current_day, day_ret, day_win, len(day_trades)))
            current_day = day
            day_trades = [(day, r)]
        else:
            day_trades.append((day, r))

        turnover_m = r.turnover / 1_000_000
        print(
            f"  {str(day):<12s} {r.symbol:<12s} {r.theme[:13]:<14s} {r.entry_type:<18s} {r.score:>5.1f} {turnover_m:>8.0f}M "
            f"{r.turnover_ratio:>4.1f}x {r.last_price:>8.2f} {r.exit_price:>8.2f} "
            f"{r.forward_return:>+7.1f}% {r.forward_days:>5d} {r.exit_reason:<12s} {r.reason[:30]}"
        )

    if day_trades:
        day_ret = sum(item.forward_return for _, item in day_trades)
        day_win = sum(1 for _, item in day_trades if item.forward_return > 0)
        print(f"  {current_day}  当日合计: {day_ret:+.1f}%  胜率 {day_win}/{len(day_trades)}\n")
        daily_summary.append((current_day, day_ret, day_win, len(day_trades)))

    print(f"  {'='*85}")
    print(f"  全周期汇总")
    print(f"  {'日期':<12s} {'推荐数':>6s} {'当日合计收益':>12s} {'胜率'}")
    print(f"  {'-'*45}")
    total_ret = 0.0
    total_wins = 0
    total_count = 0
    for day, day_ret, wins, cnt in daily_summary:
        total_ret += day_ret
        total_wins += wins
        total_count += cnt
        print(f"  {str(day):<12s} {cnt:>6d}  {day_ret:>+10.1f}%  {wins}/{cnt}")
    avg_per_trade = total_ret / total_count if total_count else 0
    daily_returns = [day_ret for _, day_ret, _, _ in daily_summary]
    mdd = max_drawdown(daily_returns)
    print(f"  总计 {total_count} 笔交易 | 累计收益 {total_ret:+.1f}% | 平均每笔 {avg_per_trade:+.1f}% | 最大回撤 {mdd:+.1f}% | 胜率 {total_wins}/{total_count}")
    print()
