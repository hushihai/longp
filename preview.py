"""生成交易预览建议。"""
from typing import Any, Dict, List
from scorer import ScoredCandidate


def generate_suggestions(
    scored: List[ScoredCandidate],
    account: Dict[str, Any],
) -> List[Dict[str, Any]]:
    net_assets = float(account.get("net_assets", 0))
    results: List[Dict[str, Any]] = []
    for sc in scored:
        amount = round(net_assets * sc.suggested_pct / 100, 2)
        results.append({
            "symbol": sc.symbol,
            "name": sc.name,
            "last_price": sc.last_price,
            "change_pct": sc.change_pct,
            "score": sc.score,
            "ret_5d": sc.ret_5d,
            "ret_20d": sc.ret_20d,
            "vol_ratio": sc.vol_ratio,
            "ma_alignment": sc.ma_alignment,
            "score_detail": sc.score_detail,
            "suggested_pct": sc.suggested_pct,
            "suggested_amount": amount,
            "reason": sc.reason,
            "risk_note": sc.risk_note,
        })
    return results
