# Normalization engine: True Range and Wilder ATR

## Contract
- Input is a validated, closed-candle `AnalysisRequest`.
- Every output index corresponds to the same input candle and its close timestamp.
- True Range uses `max(high-low, abs(high-prev_close), abs(low-prev_close))`; the first candle uses `high-low`.
- Wilder ATR is seeded with the arithmetic mean of the first N True Range values, then updated recursively: `ATR[t] = (ATR[t-1] * (N-1) + TR[t]) / N`.
- Before the seed is available, ATR and ATR/close are `None`, never zero.
- ATR/close is a dimensionless scale-normalized volatility feature. It is not translation-invariant because its denominator is price.
- No value at index t reads any candle after t.

## Status behavior
- `VALID`: the full requested ATR warm-up is available.
- `ABSTAIN`: candles are valid but fewer than N are available.
- `ERROR`: invalid period, invalid request, or non-positive price.

## Boundaries
This module extracts context only. It does not vote LONG/SHORT and is not a trading signal.


## Time-gap diagnostics
- Fixed-duration timeframes `Ns`, `Nm`, `Nh`, `Nd`, and `Nw` are checked using candle open-time deltas.
- Missing intervals and irregular spacing are warnings, not silently repaired and not automatically converted into a directional vote.
- Warnings are propagated through Swing, normalization and the final BrainResult.
- Calendar-month intervals (for example `1M`) are deliberately not approximated as 30 days; they return `TIMEFRAME_GAP_CHECK_UNSUPPORTED`.
- Timestamps are Unix milliseconds; timezone conversion is outside this validator. The caller must normalize source timestamps to UTC epoch milliseconds before building the request.
