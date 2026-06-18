"""报告输出：终端表格 + CSV 文件。"""
import csv
from pathlib import Path
from typing import Any, Dict, List

REPORTS_DIR = Path(__file__).parent / "reports"


def print_report(suggestions: List[Dict[str, Any]], account: Dict[str, Any]) -> None:
    """终端打印推荐交易。"""
    na = account.get("net_assets", 0)
    cur = account.get("currency", "HKD")
    risk = account.get("risk_level", 0)
    print(f"\n{'='*70}")
    print(f"  账户资产: {na:,.2f} {cur}  |  风险等级: {risk}")
    print(f"{'='*70}")

    if not suggestions:
        print("\n  今日无符合策略建议的交易。")
        return

    buy_suggestions = [s for s in suggestions if float(s.get("suggested_pct", 0)) > 0]
    watch_only = [s for s in suggestions if float(s.get("suggested_pct", 0)) == 0]

    if buy_suggestions:
        print(f"\n  ★ 建议开仓 ({len(buy_suggestions)} 只)")
        print(f"  {'Symbol':<12s} {'Score':>6s} {'仓位%':>6s} {'金额':>10s} {'止损':>8s} {'止盈':>8s} {'原因'}")
        print(f"  {'-'*86}")
        for s in buy_suggestions:
            print(
                f"  {s['symbol']:<12s} {s['score']:>5.1f}  "
                f"{s['suggested_pct']:>5.1f}% {s['suggested_amount']:>9,.0f}  "
                f"{s.get('stop_loss_price', 0):>7.2f} {s.get('take_profit_price', 0):>8.2f}  "
                f"{s['reason'][:30]}"
            )
            if s.get("risk_note"):
                print(f"  {'':12s} {'':6s}  {'':6s} {'':10s} {'':8s} {'':8s} {s['risk_note']}")

    if watch_only and len(watch_only) <= 5:
        print(f"\n  ○ 观察列表 ({len(watch_only)} 只)")
        print(f"  {'Symbol':<12s} {'Score':>6s} {'涨跌%':>7s} {'原因'}")
        print(f"  {'-'*50}")
        for s in watch_only:
            print(f"  {s['symbol']:<12s} {s['score']:>5.1f} {s.get('change_pct', 0):>6.1f}% {s['reason'][:35]}")
    print()


def _row_from_result(s: Any) -> Dict[str, Any]:
    if isinstance(s, dict):
        return s
    return {
        "symbol": s.symbol,
        "name": s.name,
        "last_price": s.last_price,
        "change_pct": getattr(s, "change_pct", 0.0),
        "score": s.score,
        "ret_5d": s.ret_5d,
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
        "entry_type": getattr(s, "entry_type", ""),
        "max_hold_days": getattr(s, "max_hold_days", 0),
        "theme": getattr(s, "theme", ""),
        "theme_score": getattr(s, "theme_score", 0.0),
        "theme_status": getattr(s, "theme_status", ""),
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
    }


def save_report(
    suggestions: List[Dict[str, Any]],
    account: Dict[str, Any],
    scored: List[Any],
    date_str: str,
) -> None:
    """保存 CSV 和摘要到 reports/ 目录。"""
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    csv_path = REPORTS_DIR / f"{date_str}-candidates.csv"
    fieldnames = [
        "symbol", "name", "last_price", "change_pct", "score",
        "ret_5d", "ret_20d", "vol_ratio", "volume_ratio", "turnover",
        "turnover_ratio", "market_cap", "ma_alignment", "avg_amplitude",
        "suggested_pct", "suggested_amount", "entry_type", "max_hold_days", "theme", "theme_score", "theme_status", "stop_loss_pct", "stop_loss_price",
        "take_profit_pct", "take_profit_price", "exit_reason", "exit_price",
        "forward_return", "forward_days", "reason", "risk_note",
    ]
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for s in scored:
            writer.writerow(_row_from_result(s))

    txt_path = REPORTS_DIR / f"{date_str}-summary.txt"
    lines = [
        f"策略预览报告 {date_str}",
        f"账户净资产: {account.get('net_assets', 0):,.2f} {account.get('currency', 'HKD')}",
        f"建议开仓数: {len(suggestions)}",
    ]
    for s in suggestions:
        lines.append(
            f"  {s['symbol']} score={s['score']} pct={s['suggested_pct']}% "
            f"stop={s.get('stop_loss_price', 0)} take={s.get('take_profit_price', 0)} reason={s['reason']}"
        )
    txt_path.write_text("\n".join(lines), encoding="utf-8")
