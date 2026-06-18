# Project Instructions

- Work quickly after the user confirms a strategy direction; avoid long plans/specs unless explicitly requested.
- Use TDD for strategy changes: write focused tests first, confirm they fail, implement, then report test and backtest results.
- Final replies should be concise and result-focused: what changed, tests run, backtest/live-scan result, and next risk issue if any.
- This trading strategy should be driven primarily by market data: price action, volume, turnover, theme/sector strength, and broad participation.
- News/events are auxiliary only: use them for explanation or risk filtering, not as a buy trigger, because public news is often late.
- Strategy universe should be US-only for ordinary stocks; ignore HK/CN stocks unless the user explicitly asks otherwise.
- Ordinary stocks should avoid pump/manipulation risk with hard liquidity filters: market cap, price, daily turnover, and 20-day average turnover.
- ETF/leveraged ETF candidates should use explicit whitelists and separate risk controls, not ordinary-stock market-cap rules.
- Keep local K-line cache sufficiently broad for backtesting, but respect request-rate limits when expanding cache.
