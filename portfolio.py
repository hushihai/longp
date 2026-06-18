"""账户资产、持仓查询和模拟盘下单。"""
import json
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from typing import Any, Dict, Iterable, List, Optional

from longport.openapi import OrderSide, OrderType, TimeInForceType, TradeContext

from config import create_longport_config

ORDERS_LOG = Path(__file__).parent / "reports" / "auto_orders.jsonl"
BEIJING_TZ = ZoneInfo("Asia/Shanghai")


def get_account_snapshot(currency: str = "USD") -> Dict[str, Any]:
    config = create_longport_config()
    ctx = TradeContext(config)
    try:
        balances = ctx.account_balance(currency=currency)
    except Exception:
        return {"net_assets": 0.0, "currency": currency, "buy_power": 0.0}
    acc = balances[0] if balances else None
    if acc is None:
        return {"net_assets": 0.0, "currency": currency, "buy_power": 0.0}

    return {
        "net_assets": float(getattr(acc, "net_assets", 0)),
        "buy_power": float(getattr(acc, "buy_power", 0)),
        "total_cash": float(getattr(acc, "total_cash", 0)),
        "currency": str(getattr(acc, "currency", currency)),
        "risk_level": int(getattr(acc, "risk_level", 0) or 0),
    }


def get_current_positions() -> List[Dict[str, Any]]:
    config = create_longport_config()
    ctx = TradeContext(config)
    try:
        resp = ctx.stock_positions()
        channels = getattr(resp, "channels", [])
    except Exception:
        return []

    positions: list = []
    for ch in channels:
        for pos in getattr(ch, "positions", []):
            sym = str(getattr(pos, "symbol", ""))
            if len(sym) > 10:
                continue
            positions.append({
                "symbol": sym,
                "name": str(getattr(pos, "symbol_name", "")),
                "quantity": float(getattr(pos, "quantity", 0)),
                "available_quantity": float(getattr(pos, "available_quantity", 0)),
                "cost_price": float(getattr(pos, "cost_price", 0)),
                "currency": str(getattr(pos, "currency", "USD")),
            })
    return positions


def _enum_name(value: Any) -> str:
    text = str(value)
    return text.split(".")[-1]


def active_auto_buy_orders(orders: Iterable[object]) -> List[Dict[str, Any]]:
    active: List[Dict[str, Any]] = []
    for order in orders:
        side = _enum_name(getattr(order, "side", ""))
        status = _enum_name(getattr(order, "status", ""))
        remark = str(getattr(order, "remark", "") or "")
        if side != "Buy" or remark != "auto-strategy" or status in {"Canceled", "Rejected", "Expired"}:
            continue
        active.append({
            "order_id": str(getattr(order, "order_id", "")),
            "symbol": str(getattr(order, "symbol", "")),
            "status": status,
            "quantity": float(getattr(order, "quantity", 0) or 0),
            "executed_quantity": float(getattr(order, "executed_quantity", 0) or 0),
            "price": float(getattr(order, "price", 0) or 0),
            "submitted_at": str(getattr(order, "submitted_at", "")),
        })
    return active


def get_active_auto_buy_orders() -> List[Dict[str, Any]]:
    config = create_longport_config()
    ctx = TradeContext(config)
    try:
        orders = ctx.today_orders()
        sync_order_log_statuses(orders)
        return active_auto_buy_orders(orders)
    except Exception:
        return []


def latest_auto_buy_rules() -> Dict[str, Dict[str, Any]]:
    """Return the latest filled/submitted auto buy stop/take rules by symbol."""
    if not ORDERS_LOG.exists():
        return {}
    rules: Dict[str, Dict[str, Any]] = {}
    for line in ORDERS_LOG.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("action") != "buy":
            continue
        if row.get("status") not in {"submitted", "Filled", "FilledStatus", "PartiallyFilled"}:
            continue
        symbol = str(row.get("symbol", ""))
        stop_loss = float(row.get("stop_loss", 0) or 0)
        take_profit = float(row.get("take_profit", 0) or 0)
        if not symbol or (stop_loss <= 0 and take_profit <= 0):
            continue
        rules[symbol] = row
    return rules


def get_today_auto_sell_symbols(now: Optional[datetime] = None) -> set:
    return {
        str(order.get("symbol", ""))
        for order in get_today_orders(now)
        if order.get("action") == "sell" and order.get("status") in {"submitted", "Filled", "PartiallyFilled"}
    }


def evaluate_position_exits(
    positions: Iterable[Dict[str, Any]],
    last_prices: Dict[str, float],
    rules: Dict[str, Dict[str, Any]],
    already_sold: Optional[set] = None,
) -> List[Dict[str, Any]]:
    exits: List[Dict[str, Any]] = []
    sold = already_sold or set()
    for pos in positions:
        symbol = str(pos.get("symbol", ""))
        if not symbol or symbol in sold:
            continue
        rule = rules.get(symbol)
        if not rule:
            continue
        last_price = float(last_prices.get(symbol, 0) or 0)
        if last_price <= 0:
            continue
        stop_loss = float(rule.get("stop_loss", 0) or 0)
        take_profit = float(rule.get("take_profit", 0) or 0)
        exit_reason = ""
        if stop_loss > 0 and last_price <= stop_loss:
            exit_reason = "stop_loss"
        elif take_profit > 0 and last_price >= take_profit:
            exit_reason = "take_profit"
        if not exit_reason:
            continue
        quantity = float(pos.get("available_quantity", pos.get("quantity", 0)) or 0)
        if quantity <= 0:
            continue
        cost_price = float(pos.get("cost_price", 0) or 0)
        exits.append({
            "symbol": symbol,
            "quantity": quantity,
            "last_price": last_price,
            "cost_price": cost_price,
            "pnl_pct": round((last_price - cost_price) / cost_price * 100, 2) if cost_price > 0 else 0.0,
            "exit_reason": exit_reason,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "source_order_id": str(rule.get("order_id", "")),
        })
    return exits


def sync_order_log_statuses(orders: Iterable[object]) -> None:
    if not ORDERS_LOG.exists():
        return
    by_id = {str(getattr(order, "order_id", "")): order for order in orders}
    updated: List[Dict[str, Any]] = []
    changed = False
    for line in ORDERS_LOG.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        order = by_id.get(str(row.get("order_id", "")))
        if order is not None:
            status = _enum_name(getattr(order, "status", ""))
            if status and row.get("status") != status:
                row["status"] = status
                row["executed_quantity"] = float(getattr(order, "executed_quantity", 0) or 0)
                row["broker_price"] = float(getattr(order, "price", 0) or 0)
                row["broker_status_synced"] = True
                row["status_synced_at"] = datetime.now().isoformat()
                changed = True
        updated.append(row)
    if changed:
        ORDERS_LOG.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in updated) + "\n", encoding="utf-8")


def place_paper_buy_order(
    symbol: str,
    price: float,
    suggested_pct: float,
    net_assets: float,
    entry_type: str = "",
    stop_loss_price: float = 0.0,
    take_profit_price: float = 0.0,
    metadata: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """模拟盘买入下单。返回订单信息或 None。"""
    if suggested_pct <= 0 or net_assets <= 0 or price <= 0:
        return None

    config = create_longport_config()
    ctx = TradeContext(config)

    amount = net_assets * suggested_pct / 100
    quantity = max(1, int(amount / price))

    try:
        resp = ctx.submit_order(
            symbol=symbol,
            order_type=OrderType.MO,
            side=OrderSide.Buy,
            submitted_quantity=quantity,
            time_in_force=TimeInForceType.Day,
            remark="auto-strategy",
        )
    except Exception as exc:
        order = {
            "ts": datetime.now().isoformat(),
            "symbol": symbol,
            "action": "buy",
            "status": "error",
            "quantity": quantity,
            "price": price,
            "pct": suggested_pct,
            "entry_type": entry_type,
            "stop_loss": stop_loss_price,
            "take_profit": take_profit_price,
            "error": str(exc)[:200],
        }
        if metadata:
            order.update(metadata)
        _log_order(order)
        return order

    order = {
        "ts": datetime.now().isoformat(),
        "symbol": symbol,
        "action": "buy",
        "status": "submitted",
        "order_id": str(getattr(resp, "order_id", "")),
        "quantity": quantity,
        "price": price,
        "pct": suggested_pct,
        "entry_type": entry_type,
        "stop_loss": stop_loss_price,
        "take_profit": take_profit_price,
    }
    if metadata:
        order.update(metadata)
    _log_order(order)
    return order


def place_paper_sell_order(
    symbol: str,
    quantity: float,
    price: float,
    exit_reason: str,
    stop_loss_price: float = 0.0,
    take_profit_price: float = 0.0,
    metadata: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """模拟盘卖出下单。返回订单信息或 None。"""
    sell_qty = int(quantity)
    if sell_qty <= 0 or price <= 0:
        return None

    config = create_longport_config()
    ctx = TradeContext(config)

    try:
        resp = ctx.submit_order(
            symbol=symbol,
            order_type=OrderType.MO,
            side=OrderSide.Sell,
            submitted_quantity=sell_qty,
            time_in_force=TimeInForceType.Day,
            remark="auto-strategy-exit",
        )
    except Exception as exc:
        order = {
            "ts": datetime.now().isoformat(),
            "symbol": symbol,
            "action": "sell",
            "status": "error",
            "quantity": sell_qty,
            "price": price,
            "exit_reason": exit_reason,
            "stop_loss": stop_loss_price,
            "take_profit": take_profit_price,
            "error": str(exc)[:200],
        }
        if metadata:
            order.update(metadata)
        _log_order(order)
        return order

    order = {
        "ts": datetime.now().isoformat(),
        "symbol": symbol,
        "action": "sell",
        "status": "submitted",
        "order_id": str(getattr(resp, "order_id", "")),
        "quantity": sell_qty,
        "price": price,
        "exit_reason": exit_reason,
        "stop_loss": stop_loss_price,
        "take_profit": take_profit_price,
    }
    if metadata:
        order.update(metadata)
    _log_order(order)
    return order


def _log_order(order: Dict[str, Any]) -> None:
    ORDERS_LOG.parent.mkdir(parents=True, exist_ok=True)
    with ORDERS_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(order, ensure_ascii=False) + "\n")


def _beijing_date(value: datetime) -> str:
    dt = value.astimezone(BEIJING_TZ) if value.tzinfo else value.replace(tzinfo=BEIJING_TZ)
    return dt.strftime("%Y-%m-%d")


def get_today_orders(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """读取北京时间交易日内已提交的订单。"""
    if not ORDERS_LOG.exists():
        return []
    today = _beijing_date(now or datetime.now().astimezone())
    orders = []
    for line in ORDERS_LOG.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            o = json.loads(line)
            raw_ts = o.get("ts", "")
            if not raw_ts:
                continue
            order_dt = datetime.fromisoformat(raw_ts)
            if _beijing_date(order_dt) == today:
                orders.append(o)
        except (json.JSONDecodeError, ValueError):
            continue
    return orders
