# BOS / CHOCH Engine

Implementation: `src/technical_brain/engines/bos_choch.py`

## Break rule

- A swing level is eligible only after the pivot's confirmation candle has closed.
- A bullish break requires a candle **close** above a confirmed swing high plus the configured ATR buffer.
- A bearish break requires a candle **close** below a confirmed swing low minus the configured ATR buffer.
- Wick-only crossings do not count.
- The first qualifying close after swing confirmation is recorded for each swing.
- A candle crossing multiple historical levels in the same direction contributes only the nearest broken level, preventing one price impulse from being counted repeatedly.

## Event classification

- If the break direction agrees with the latest non-neutral market-structure label available before the break candle closes, it is BOS.
- If it opposes that prior bias, it is CHOCH.
- If no prior directional label exists, the event is honestly labeled BREAKOUT; the engine does not guess BOS/CHOCH.
- Equal-high/equal-low labels do not overwrite the last directional bias.

## Normalization and fallback

- Default breakout buffer: 0.05 ATR.
- ATR is measured at the break candle.
- If ATR is unavailable/zero during warm-up, exact close comparison is used with an explicit warning rather than blocking the whole engine.

## Safety and output

- Swing formed/confirmation timestamps and StructureLabel confirmation timestamps must match the corresponding request candles.
- Future, unconfirmed or malformed swing points/labels are ignored.
- FeatureContext timestamp alignment is mandatory.
- Callable output follows the shared EngineResult contract; no event yields ABSTAIN rather than a fabricated score.

## Known limitations

- Initial implementation only; thresholds and evidence weighting require historical SOL/ICP validation and walk-forward calibration.
- It does not submit orders and does not use live market data.
