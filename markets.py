"""静态市场数据 — 无需联网即可导入。"""
from typing import Dict, List, Set

# 历史盈利较好的标的，选股时加分
PREFERENCE_POOL: Set[str] = {
    "KORU.US", "INTW.US", "GDXU.US", "RKLX.US", "SNXX.US",
    "NBIS.US", "DRAM.US", "SQQQ.US", "CWVX.US", "XE.US", "MU.US",
}

# 历史亏损不作为永久黑名单；风险用当下量价和品类规则控制
COOLING_POOL: Set[str] = set()

# 币股/加密概念股不参与本策略
CRYPTO_STOCKS: Set[str] = {
    "COIN.US", "MSTR.US", "MARA.US", "RIOT.US", "CLSK.US",
    "IREN.US", "WULF.US", "HUT.US", "BTBT.US", "BITF.US",
    "CORZ.US", "CIFR.US", "HIVE.US", "BTDR.US", "CAN.US",
}

# 允许交易的正向杠杆ETF白名单；反向杠杆默认不买
APPROVED_LEVERAGED_ETF: Set[str] = {
    "TQQQ.US", "SOXL.US", "DRAM.US", "GDXU.US", "LABU.US", "NAIL.US",
    "SQQQ.US", "SOXS.US",
}

# 已知杠杆/反向 ETF，风控时降仓
LEVERAGED_ETF: Set[str] = APPROVED_LEVERAGED_ETF | {
    "KORU.US", "SQQQ.US", "SOXS.US", "CONL.US", "YINN.US",
    "FNGU.US", "JNUG.US", "NUGT.US", "DUST.US",
}

# 每日交易兜底 ETF：仅在没有主信号时小仓位使用
DAILY_FALLBACK_ETF: Set[str] = {
    "SGOV.US", "BIL.US", "BOXX.US", "TLT.US", "GLD.US", "QQQ.US", "SPY.US",
}

CASH_FALLBACK_ETF: Set[str] = {
    "SGOV.US", "BIL.US", "BOXX.US",
}

DEFENSIVE_FALLBACK_ETF: Set[str] = {
    "SGOV.US", "BIL.US", "BOXX.US", "TLT.US", "GLD.US",
}

# 美股市场代码（长桥 security_list market 参数）
MARKET_US = "US"

# 评分配置
SCORE_CONFIG: Dict[str, int] = {
    "weight_5d_return": 25,
    "weight_20d_return": 20,
    "weight_volume": 20,
    "weight_ma_alignment": 20,
    "weight_volatility": 15,
}

# 风控配置
RISK_CONFIG: Dict[str, float] = {
    "max_new_positions_per_day": 3,
    "max_total_positions": 5,
    "max_position_pct": 25.0,
    "max_leveraged_position_pct": 15.0,
    "min_price": 5.0,
    "min_kline_days": 30,
    "score_buy_threshold": 75,
    "score_watch_threshold": 65,
    "suggested_total_new_pct": 60.0,
    "min_market_cap": 20_000_000_000,
    "min_stock_turnover": 500_000_000,
    "min_avg_turnover_20d": 200_000_000,
    "min_etf_turnover": 100_000_000,
    "min_stock_turnover_ratio": 1.25,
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
    "max_stock_ma5_distance_pct": 4.5,
    "max_leveraged_ma5_distance_pct": 6.5,
    "max_accelerating_1d_return_pct": 2.0,
    "max_up_days_in_last_5": 3,
}
