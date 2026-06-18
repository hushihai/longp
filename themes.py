from dataclasses import dataclass
from typing import Dict, List, Sequence

from strategy import StrategyCandidate, calc_ma

THEMES: Dict[str, List[str]] = {
    "semiconductor": ["SMH.US", "SOXX.US", "NVDA.US", "AVGO.US", "MRVL.US", "MU.US", "KLAC.US", "LRCX.US", "AMAT.US", "DRAM.US", "SOXL.US"],
    "gold_miners": ["GLD.US", "GDX.US", "GDXU.US", "NUGT.US", "JNUG.US"],
    "crypto": ["IBIT.US", "COIN.US", "MSTR.US", "MARA.US", "RIOT.US"],
    "ai_power": ["CEG.US", "GEV.US", "VST.US", "OKLO.US"],
    "software_cloud": ["IGV.US", "ORCL.US", "PLTR.US", "CRM.US", "SNOW.US"],
    "banks": ["XLF.US", "JPM.US", "BAC.US", "GS.US", "MS.US"],
}

SYMBOL_TO_THEME: Dict[str, str] = {
    symbol: theme for theme, symbols in THEMES.items() for symbol in symbols
}


@dataclass
class ThemeHeat:
    name: str
    score: float
    status: str
    avg_ret_1d: float
    avg_ret_5d: float
    avg_turnover_ratio: float
    up_ratio: float
    breakout_count: int


def _ret(closes: Sequence[float], days: int) -> float:
    if len(closes) <= days or closes[-days - 1] <= 0:
        return 0.0
    return (closes[-1] - closes[-days - 1]) / closes[-days - 1] * 100


def _theme_status(score: float) -> str:
    if score >= 70:
        return "hot"
    if score >= 45:
        return "warm"
    return "cold"


def calculate_theme_heat(candidates: Sequence[StrategyCandidate]) -> Dict[str, ThemeHeat]:
    by_symbol = {c.symbol: c for c in candidates}
    heats: Dict[str, ThemeHeat] = {}
    for theme, symbols in THEMES.items():
        members = [by_symbol[s] for s in symbols if s in by_symbol]
        if not members:
            continue
        ret_1d = [_ret(c.closes, 1) for c in members]
        ret_5d = [_ret(c.closes, 5) for c in members]
        turnover = [c.turnover_ratio for c in members]
        up_count = sum(1 for r in ret_1d if r > 0)
        breakout_count = 0
        for c, r1 in zip(members, ret_1d):
            ma5 = calc_ma(c.closes, 5)
            if r1 >= 3 and c.turnover_ratio >= 1.5 and ma5 and c.closes[-1] > ma5:
                breakout_count += 1
        avg_ret_1d = sum(ret_1d) / len(ret_1d)
        avg_ret_5d = sum(ret_5d) / len(ret_5d)
        avg_turnover = sum(turnover) / len(turnover)
        up_ratio = up_count / len(members)
        score = 0.0
        score += min(max(avg_ret_1d, 0) * 8, 25)
        score += min(max(avg_ret_5d, 0) * 3, 20)
        score += min(max(avg_turnover - 1, 0) * 18, 25)
        score += up_ratio * 15
        score += min(breakout_count * 5, 15)
        heats[theme] = ThemeHeat(
            name=theme,
            score=round(score, 1),
            status=_theme_status(score),
            avg_ret_1d=round(avg_ret_1d, 2),
            avg_ret_5d=round(avg_ret_5d, 2),
            avg_turnover_ratio=round(avg_turnover, 2),
            up_ratio=round(up_ratio, 2),
            breakout_count=breakout_count,
        )
    return heats


def assign_candidate_themes(candidates: Sequence[StrategyCandidate], heats: Dict[str, ThemeHeat]) -> None:
    for candidate in candidates:
        theme = SYMBOL_TO_THEME.get(candidate.symbol, "")
        candidate.theme = theme
        if theme and theme in heats:
            heat = heats[theme]
            candidate.theme_score = heat.score
            candidate.theme_status = heat.status
        else:
            candidate.theme_score = 0.0
            candidate.theme_status = "cold"
