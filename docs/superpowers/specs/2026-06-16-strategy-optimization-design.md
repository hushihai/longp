# Strategy Optimization Design

## Goal

Unify the live scan and backtest strategy so both use the same candidate filters, scoring logic, position sizing, and exit rules. The first optimization pass prioritizes reliability, balanced performance, and risk control over increasing trade count.

## Scope

This design covers:

- A shared strategy pipeline for live scan and backtests.
- Unified liquidity, market-cap, turnover, market-regime, and ETF-direction filters.
- Existing momentum/volume/MA/volatility scoring preserved as the base scoring model.
- Dynamic stop-loss and take-profit levels based on recent volatility.
- Report output that shows why a trade was selected and how it should be risk-managed.

This design does not include automatic order placement or scheduled automation.

## Architecture

The strategy will be split into four layers.

### Data layer

The data layer retrieves raw inputs:

- US security list.
- Live quotes for scan mode.
- Daily K-line data from LongPort or local cache.
- Static share data for market-cap estimates.
- Account snapshot and current positions for live risk checks.

Live scan and backtest differ only by data source and decision date. Strategy decisions should not be duplicated between modes.

### Strategy layer

The strategy layer owns candidate construction, filters, metrics, scoring, and ranking. It should expose shared functions such as:

- Build candidates for a decision date.
- Compute return, moving-average, volume, turnover, and volatility metrics.
- Apply trade eligibility filters.
- Score candidates.
- Select top trade ideas.

The same functions will be used by `main.py scan`, `main.py backtest`, and `main.py multi`.

### Risk and exit layer

The risk layer owns:

- Max new positions per day.
- Max total positions.
- Max single-position allocation.
- Lower allocation caps for leveraged ETFs.
- Dynamic stop-loss and take-profit levels.
- Backtest exit simulation using those same stop/take-profit levels.

Live reports will show stop-loss and take-profit prices. Backtests will use those exact rules to compute exit price, exit reason, return, and holding days.

### Presentation layer

`main.py` should remain a command entry point. `reporter.py` should format terminal and CSV/TXT reports without making strategy decisions.

## Unified candidate filters

### Ordinary stocks

A stock candidate must pass:

- Price at least `$1`.
- Estimated market cap at least `$7B`.
- Daily turnover at least `$100M`.
- Turnover ratio at least `1.3x` versus recent average.
- Turnover ratio no more than `8x` to avoid extreme anomalies.
- Not in the cooling pool.
- Market regime allows stock entries: `QQQ` or `SPY` must be bullish.

### Leveraged ETFs

A leveraged ETF candidate must pass:

- Price at least `$1`.
- Daily turnover at least `$100M`.
- Turnover ratio at least `1.2x` versus recent average.
- Turnover ratio no more than `8x`.
- Not in the cooling pool.
- Direction filter allows the ETF.

Initial disabled inverse ETFs remain:

- `SQQQ.US`
- `SOXS.US`
- `DUST.US`

### ETF direction filters

- Nasdaq long leveraged ETFs require `QQQ` bullish.
- Nasdaq inverse ETFs require `QQQ` bearish, though the initial inverse ETF disabled list still excludes the known inverse names above.
- Gold long leveraged ETFs require `GDX` bullish; if unavailable, use `GLD` bullish.
- Gold inverse ETFs require `GDX` bearish; if unavailable, use `GLD` bearish.
- Sector long leveraged ETFs require `SPY` not bearish.

## Scoring

The first pass keeps the existing scoring model:

- 5-day return: 20 points.
- 20-day return: 20 points.
- Volume ratio: 20 points.
- Moving-average alignment: 20 points.
- Daily amplitude: 10 points.
- Preference pool bonus: 10 points.

The score remains capped to `0..100`.

The current inverted-U behavior is preserved:

- Moderate positive 5-day and 20-day returns are rewarded.
- Extremely stretched 5-day or 20-day returns are penalized.
- Moderate volume expansion is rewarded.
- Extreme volume spikes are penalized.
- Moderate amplitude is rewarded.
- Excessive amplitude is penalized.

The unified score output should include:

- Score and score details.
- 5-day return.
- 20-day return.
- Volume ratio.
- Turnover.
- Turnover ratio.
- Moving-average state.
- Average recent amplitude.
- Suggested position percent.
- Stop-loss percent and price.
- Take-profit percent and price.
- Selection reason.
- Risk note.
- Filter reason for excluded candidates when useful for debugging.

## Position sizing

Initial sizing follows the existing model:

- Score `>= 85`: ordinary stock `10%`, leveraged ETF `8%`.
- Score `>= 75`: ordinary stock `8%`, leveraged ETF `5%`.
- Score `>= 65`: watch-only unless later explicitly promoted.
- Score `< 65`: excluded.

Risk caps remain:

- At most `3` new positions per day.
- At most `5` total positions.
- At most `10%` per ordinary position.
- At most `8%` per leveraged ETF position.
- At most `25%` total new allocation per day.

Existing holdings are skipped for new-entry suggestions in scan mode.

## Dynamic stop-loss and take-profit

Use recent average daily amplitude to set dynamic exit levels.

Average daily amplitude is calculated over the most recent 20 K-lines using:

```text
(high - low) / previous_close
```

### Ordinary stocks

- Stop-loss percent: `max(3%, 0.8 * avg_amplitude)`.
- Take-profit percent: `max(6%, 1.6 * avg_amplitude)`.
- Stop-loss cap: `8%`.
- Take-profit cap: `18%`.

### Leveraged ETFs

- Stop-loss percent: `max(4%, 0.9 * avg_amplitude)`.
- Take-profit percent: `max(8%, 1.8 * avg_amplitude)`.
- Stop-loss cap: `10%`.
- Take-profit cap: `25%`.

### Backtest exit simulation

For each selected trade:

- Start checking exits from the next trading day after the decision date.
- If the same candle hits both stop-loss and take-profit, count it as stop-loss for conservative reporting.
- If stop-loss is hit, exit at the stop-loss price.
- If take-profit is hit, exit at the take-profit price.
- If neither is hit, hold through the backtest end date and exit at the last close.

Exit result fields:

- Exit reason: `stop_loss`, `take_profit`, `hold`, `no_forward_data`, or `same_day`.
- Exit price.
- Forward return.
- Forward days.

## Command behavior

### `python main.py scan`

The scan command should:

1. Build live candidates with the unified pipeline.
2. Apply strategy filters and scoring.
3. Apply account-aware risk limits.
4. Print and save reports.

The current object/dict mismatch must be fixed so non-empty suggestions do not fail report rendering.

### `python main.py backtest YYYY-MM-DD [max_stocks]`

The single-date backtest should:

1. Build candidates as of the decision date with no future data.
2. Select trades using the unified pipeline.
3. Simulate exits using dynamic stop-loss/take-profit.
4. Print selected trades and aggregate results.

The current `_get_forward_return()` unpacking mismatch must be fixed or removed by routing through the unified exit simulator.

### `python main.py multi YYYY-MM-DD [max_stocks]`

The multi-day backtest should:

1. Iterate trading days.
2. Build candidates for each decision date with no future data.
3. Select up to 3 trades per day.
4. Avoid duplicate symbols across the period unless explicitly changed later.
5. Simulate exits using the unified dynamic exit rules.
6. Print daily and full-period summaries.

## Testing and verification

Add lightweight tests or script-level checks for:

- Scoring behavior around threshold boundaries.
- Ordinary stock versus leveraged ETF filtering.
- Market-regime and ETF-direction filters.
- Dynamic stop-loss/take-profit calculation.
- Conservative same-day stop/take-profit collision behavior.
- Report conversion for non-empty suggestions.

Verification commands should include, where data and credentials allow:

- `python main.py backtest <recent-date> <small-sample>`
- `python main.py multi <recent-date> <small-sample>`
- `python main.py scan`

If LongPort live access is unavailable, cached K-line data should still be enough to verify the strategy core and backtest paths.

## Constraints and non-goals

- No automatic order placement.
- No scheduled automation in this pass.
- No unrelated cleanup outside files touched by the shared strategy pipeline.
- No overfitting-first parameter sweep before the live and backtest logic are unified.
- The project is not currently a git repository, so the spec cannot be committed unless a repository is initialized separately.
