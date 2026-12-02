# Shared feature context

All arrays are aligned to the input candle close timestamp at the same index.

- Simple return: `close[t] / close[t-1] - 1`.
- Log return: `ln(close[t] / close[t-1])`.
- Rolling return volatility: population standard deviation of the latest N log returns, ending at t; requires N complete returns.
- Relative volume: `volume[t] / mean(volume[t-N:t])`; the current candle is excluded from its own baseline.
- ATR fraction: Wilder ATR divided by close, sourced from the normalization engine.
- Warm-up is represented by `None`, not zero.
- Zero historical volume baseline leaves relative volume unavailable and emits a warning.
- No feature at t reads any candle after t.
- This is a feature extractor only; it does not vote LONG/SHORT.
