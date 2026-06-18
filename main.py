"""策略预览、回测和模拟盘自动交易入口。"""
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

BEIJING_TZ = ZoneInfo("Asia/Shanghai")


def is_us_regular_market_hours(now: datetime) -> bool:
    beijing_now = now.astimezone(BEIJING_TZ) if now.tzinfo else now
    hm = beijing_now.hour * 100 + beijing_now.minute
    return 2130 <= hm or hm < 400


def cmd_scan():
    from scanner import scan_strategy_candidates
    from scorer import score_candidates
    from portfolio import get_account_snapshot
    from risk import apply_risk
    from reporter import print_report, save_report
    from strategy import result_to_dict

    today = datetime.now().strftime("%Y-%m-%d")
    print(f"\n{'='*60}")
    print(f"  短线强波动轮动策略预览  {today}")
    print(f"{'='*60}\n")
    print("[1/5] 扫描全美股 …")

    candidates = scan_strategy_candidates()
    print(f"      扫描完成，候选 {len(candidates)} 只")

    print("[2/5] 评分 …")
    scored = score_candidates(candidates)
    print(f"      评分完成，有效评分 {len(scored)} 只")

    print("[3/5] 读取账户 …")
    account = get_account_snapshot()
    print(f"      净资产 {account['net_assets']} {account['currency']}")

    print("[4/5] 风控过滤 …")
    risked = apply_risk(scored, account)
    suggestions = [result_to_dict(s, account.get("net_assets", 0)) for s in risked]
    scored_rows = [result_to_dict(s, account.get("net_assets", 0)) for s in scored]
    if suggestions:
        print(f"      风控后建议交易 {len(suggestions)} 只")
    else:
        print("      今日无符合建议的交易")

    print("[5/5] 生成报告 …")
    print_report(suggestions, account)
    save_report(suggestions, account, scored_rows, today)
    print(f"\n      报告已保存到 reports/{today}-candidates.csv")
    print(f"      摘要已保存到 reports/{today}-summary.txt")


def cmd_auto():
    """模拟盘自动扫描+下单，供定时任务调用。"""
    from scanner import scan_strategy_candidates
    from scorer import score_candidates
    from portfolio import (
        evaluate_position_exits,
        get_account_snapshot,
        get_active_auto_buy_orders,
        get_current_positions,
        get_today_auto_sell_symbols,
        get_today_orders,
        latest_auto_buy_rules,
        place_paper_buy_order,
        place_paper_sell_order,
    )
    from risk import apply_risk
    from strategy import (
        BENCHMARK_SYMBOLS, MarketSnapshot, classify_entry, entry_timing_filter_reason,
        filter_reason, result_to_dict, calc_ma,
    )

    now = datetime.now().astimezone()
    beijing_now = now.astimezone(BEIJING_TZ)
    ts = beijing_now.strftime("%H:%M:%S")

    # 仅美股盘中交易 (美东 9:30-16:00 = 北京时间 21:30-04:00)
    if not is_us_regular_market_hours(now):
        # 非盘中静默，只在整点附近打印一次
        if beijing_now.minute < 3:
            print(f"[{ts}] auto 非美股盘中，跳过扫描")
        return
    today = beijing_now.strftime("%Y-%m-%d")

    positions = get_current_positions()
    if positions:
        try:
            from longport.openapi import QuoteContext
            from config import create_longport_config
            quote_ctx = QuoteContext(create_longport_config())
            symbols = [p["symbol"] for p in positions]
            quotes = {str(q.symbol): float(getattr(q, "last_done", 0) or 0) for q in quote_ctx.quote(symbols)}
        except Exception as exc:
            quotes = {}
            print(f"[{ts}] 持仓止盈止损检查失败: {str(exc)[:120]}")
        exits = evaluate_position_exits(
            positions,
            quotes,
            latest_auto_buy_rules(),
            get_today_auto_sell_symbols(beijing_now),
        )
        for e in exits:
            order = place_paper_sell_order(
                symbol=e["symbol"],
                quantity=e["quantity"],
                price=e["last_price"],
                exit_reason=e["exit_reason"],
                stop_loss_price=e["stop_loss"],
                take_profit_price=e["take_profit"],
                metadata={
                    "cost_price": e["cost_price"],
                    "pnl_pct": e["pnl_pct"],
                    "source_order_id": e["source_order_id"],
                },
            )
            if order and order.get("status") == "submitted":
                print(f"[{ts}] ★★★ 卖出 {e['symbol']} reason={e['exit_reason']} qty={order['quantity']} "
                      f"last={e['last_price']:.2f} pnl={e['pnl_pct']:+.2f}%")
            elif order and order.get("status") == "error":
                print(f"[{ts}] ✗ {e['symbol']} 卖出失败: {order.get('error', 'unknown')[:80]}")

    candidates = scan_strategy_candidates()
    if not candidates:
        print(f"[{ts}] auto 扫描无候选")
        return

    # 市场状态诊断
    by_sym = {c.symbol: c for c in candidates}
    market_states = {}
    for s in BENCHMARK_SYMBOLS:
        if s in by_sym:
            from strategy import market_ma_state
            st = market_ma_state(by_sym[s].closes)
            market_states[s] = st
            qqq_close = by_sym[s].closes[-1] if by_sym[s].closes else 0
            print(f"[{ts}] 大盘 {s}: {st} (last={qqq_close:.2f})")

    # 主题热度
    from themes import calculate_theme_heat, assign_candidate_themes
    heats = calculate_theme_heat(candidates)
    hot_themes = [(h.name, h.score, h.status) for h in heats.values() if h.status == "hot"]
    warm_themes = [(h.name, h.score, h.status) for h in heats.values() if h.status == "warm"]
    if hot_themes:
        print(f"[{ts}] 热门板块: {', '.join(f'{n}({s:.0f})' for n,s,_ in hot_themes)}")
    if warm_themes:
        print(f"[{ts}] 温暖板块: {', '.join(f'{n}({s:.0f})' for n,s,_ in warm_themes)}")

    # 逐候选过滤诊断
    assign_candidate_themes(candidates, heats)
    market = MarketSnapshot(market_states)
    filter_stats = {}
    near_miss: list = []

    for c in candidates:
        if c.symbol in BENCHMARK_SYMBOLS:
            continue
        reason = filter_reason(c, market)
        if reason:
            filter_stats[reason] = filter_stats.get(reason, 0) + 1
            # 收集接近通过的候选 (大市值 + 足够成交额)
            if c.market_cap >= 20_000_000_000 and c.turnover >= 500_000_000 and reason == "stock_entry_blocked":
                entry = classify_entry(c, market)
                timing = entry_timing_filter_reason(c)
                closes = c.closes
                current = closes[-1]
                ret_1d = (current - closes[-2]) / closes[-2] * 100 if closes[-2] > 0 else 0
                ret_20d = (current - closes[-21]) / closes[-21] * 100 if len(closes) >= 21 and closes[-21] > 0 else 0
                ma5 = calc_ma(closes, 5)
                ma5_dist = (current - ma5) / ma5 * 100 if ma5 and ma5 > 0 else 0
                near_miss.append((c.symbol, ret_1d, ret_20d, ma5_dist, c.turnover_ratio, timing))

    print(f"[{ts}] 候选: {len(candidates)}只, 过滤统计: {filter_stats}")

    # 打印5只最接近通过的标的
    near_miss.sort(key=lambda x: (x[2] if 5 <= x[2] <= 50 else -999, x[1]), reverse=True)
    if near_miss:
        print(f"[{ts}] 接近通过 (ret20d/ma5_dist/timing):")
        for sym, r1, r20, ma5d, tr, timing in near_miss[:5]:
            print(f"[{ts}]   {sym}: ret1d={r1:.1f}% ret20d={r20:.1f}% ma5_dist={ma5d:.1f}% turnover_ratio={tr:.2f} timing={timing}")

    scored = score_candidates(candidates)
    if not scored:
        print(f"[{ts}] 评分: 无结果 (策略条件不满足)")
        return

    print(f"[{ts}] 评分通过: {len(scored)}只")
    for s in scored[:5]:
        print(f"[{ts}]   {s.symbol} score={s.score} entry={s.entry_type} theme={s.theme}({s.theme_status}) pct={s.suggested_pct}%")

    account = get_account_snapshot()
    net_assets = account.get("net_assets", 0)
    if net_assets <= 0:
        print(f"[{ts}] 账户资产为0，跳过")
        return

    positions = get_current_positions()
    held = {p["symbol"] for p in positions}
    active_orders = get_active_auto_buy_orders()
    today_orders = get_today_orders(beijing_now)
    local_submitted = [o for o in today_orders if o.get("status") == "submitted"]
    active_symbols = {o["symbol"] for o in active_orders}
    ordered_today = active_symbols | {o["symbol"] for o in local_submitted if o["symbol"] in active_symbols}
    pct_by_symbol = {o["symbol"]: float(o.get("pct", 0) or 0) for o in local_submitted}
    used_new_pct = sum(pct_by_symbol.get(o["symbol"], 0.0) for o in active_orders)
    used_new_count = len(active_symbols)
    risked = apply_risk(scored, account, held, len(positions), used_new_pct, used_new_count)
    if not risked:
        print(f"[{ts}] 风控后无建议")
        return

    print(f"[{ts}] 账户: net_assets={net_assets:.2f} buy_power={float(account.get('buy_power', 0) or 0):.2f} currency={account.get('currency', '')}")
    print(f"[{ts}] 风控预算: active_auto_orders={used_new_count} used_new_pct={used_new_pct:.1f}%")
    if held:
        print(f"[{ts}] 当前持仓: {', '.join(held)}")
    if active_orders:
        active_desc = ", ".join(f"{o['symbol']}({o['status']})" for o in active_orders)
        print(f"[{ts}] 活跃自动买单: {active_desc}")
    if ordered_today:
        print(f"[{ts}] 今日有效自动买单: {', '.join(ordered_today)}")

    placed = 0
    for r in risked:
        if r.suggested_pct <= 0:
            continue
        if r.symbol in held:
            print(f"[{ts}] 跳过 {r.symbol} (已持仓)")
            continue
        if r.symbol in ordered_today:
            print(f"[{ts}] 跳过 {r.symbol} (今日已下单)")
            continue
        order = place_paper_buy_order(
            symbol=r.symbol,
            price=r.last_price,
            suggested_pct=r.suggested_pct,
            net_assets=net_assets,
            entry_type=r.entry_type,
            stop_loss_price=r.stop_loss_price,
            take_profit_price=r.take_profit_price,
            metadata={
                "score": r.score,
                "score_detail": r.score_detail,
                "ret_5d": r.ret_5d,
                "ret_20d": r.ret_20d,
                "turnover": r.turnover,
                "turnover_ratio": r.turnover_ratio,
                "volume_ratio": r.volume_ratio,
                "market_cap": r.market_cap,
                "ma_alignment": r.ma_alignment,
                "avg_amplitude": r.avg_amplitude,
                "theme": r.theme,
                "theme_score": r.theme_score,
                "theme_status": r.theme_status,
                "reason": r.reason,
                "risk_note": r.risk_note,
                "net_assets": net_assets,
                "buy_power": float(account.get("buy_power", 0) or 0),
                "used_new_pct_before_order": used_new_pct,
                "used_new_count_before_order": used_new_count,
            },
        )
        if order and order.get("status") == "submitted":
            placed += 1
            used_new_pct += r.suggested_pct
            used_new_count += 1
            print(f"[{ts}] ★★★ 下单 {r.symbol} qty={order['quantity']} pct={r.suggested_pct}% "
                  f"score={r.score} entry={r.entry_type} theme={r.theme} "
                  f"stop={r.stop_loss_price:.2f} take={r.take_profit_price:.2f}")
        elif order and order.get("status") == "error":
            print(f"[{ts}] ✗ {r.symbol} 下单失败: {order.get('error', 'unknown')[:80]}")

    print(f"[{ts}] 完成 scan={len(candidates)} scored={len(scored)} risked={len(risked)} placed={placed}")


def cmd_backtest():
    from datetime import date
    from backtest import run_backtest, print_backtest_report

    if len(sys.argv) < 3:
        print("用法: python main.py backtest YYYY-MM-DD [max_stocks]")
        print("示例: python main.py backtest 2026-06-02")
        print("示例: python main.py backtest 2026-06-02 300")
        return

    end_date = date.fromisoformat(sys.argv[2])
    max_stocks = int(sys.argv[3]) if len(sys.argv) >= 4 else 500

    print(f"\n{'='*60}")
    print(f"  历史回测模式  |  决策日: {end_date}")
    print(f"  评分仅使用 {end_date} 及之前的数据")
    print(f"{'='*60}\n")

    results = run_backtest(end_date=end_date, max_stocks=max_stocks)
    print_backtest_report(results, end_date)


def cmd_multi():
    from datetime import date
    from backtest import run_multi_backtest, print_multi_report

    if len(sys.argv) < 3:
        print("用法: python main.py multi YYYY-MM-DD [max_stocks]")
        print("示例: python main.py multi 2026-06-02      从6月2日回测至今")
        print("示例: python main.py multi 2026-06-02 300  预筛300只普通股，再按当日成交额Top20回测")
        return

    start_date = date.fromisoformat(sys.argv[2])
    end_date = date.today()
    max_stocks = int(sys.argv[3]) if len(sys.argv) >= 4 else 500

    print(f"\n{'='*60}")
    print(f"  多日回测模式  |  {start_date} → {end_date}")
    print(f"  评分仅使用当日及之前数据，不含未来信息")
    print(f"{'='*60}\n")

    results = run_multi_backtest(start_date, end_date, max_stocks=max_stocks)
    print_multi_report(results)


def cmd_cache():
    from backtest import build_kline_cache

    max_stocks = int(sys.argv[2]) if len(sys.argv) >= 3 else 300
    days = int(sys.argv[3]) if len(sys.argv) >= 4 else 120
    print(f"\n{'='*60}")
    print(f"  长桥K线缓存  |  max_stocks={max_stocks}, days={days}")
    print(f"{'='*60}\n")
    build_kline_cache(max_stocks=max_stocks, days=days)


def main():
    if len(sys.argv) < 2:
        print("用法: python main.py <command>")
        print("  scan                    实时扫描选股")
        print("  auto                    模拟盘自动扫描+下单")
        print("  backtest YYYY-MM-DD     历史回测（无未来数据）")
        print("  multi YYYY-MM-DD        多日回测汇总")
        print("  cache [max_stocks] [days] 预缓存长桥K线")
        sys.exit(1)
    cmd = sys.argv[1]
    if cmd == "scan":
        cmd_scan()
    elif cmd == "auto":
        cmd_auto()
    elif cmd == "backtest":
        cmd_backtest()
    elif cmd == "multi":
        cmd_multi()
    elif cmd == "cache":
        cmd_cache()
    else:
        print(f"未知命令: {cmd}")
        sys.exit(1)


if __name__ == "__main__":
    main()
