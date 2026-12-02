# Market Structure Engine

Implementation: `src/technical_brain/engines/market_structure.py`

## Inputs and causality

- Uses only `SwingPoint` records confirmed by the Swing engine.
- A point is ignored unless its pivot index and confirmation index are inside the request snapshot, confirmation is at/after the pivot, and its confirmation timestamp exactly matches the candle at that index.
- Confirmation after `as_of_ms` is never used.
- FeatureContext must have the same close-timestamp sequence as the request.

## Labels

- Highs: `HH` (higher high), `LH` (lower high), `EQH` (equal high).
- Lows: `HL` (higher low), `LL` (lower low), `EQL` (equal low).
- Equality tolerance is `ATR * equal_tolerance_atr` at the newer pivot.
- Default tolerance is 0.10 ATR. If ATR is still warming up at a pivot, exact price comparison is used and a warning is emitted; the engine does not block all structure analysis.

## Directional score

Each confirmed bullish label (HH/HL) adds one point to the bullish balance; each bearish label (LH/LL) adds one to bearish balance. Scores are symmetric around 5 and clamped to 0..10:
- long strength = clamp(5 + bullish - bearish)
- short strength = clamp(5 + bearish - bullish)

These are evidence strengths, not win probabilities. The engine abstains if there is no confirmed comparison (at least two confirmed highs or two confirmed lows). Equal highs/lows are valid neutral evidence.

## Output

The engine is callable and returns the shared `EngineResult` contract, so it can be registered in the standalone runner without coupling to the main application. It also exposes detailed labels and evidence through `analyze()`.

## Known limitations

- This is the first implementation; thresholds and evidence weighting still require historical validation.
- It does not yet detect BOS/CHOCH. Those will consume confirmed structure labels in a separate engine.
- It does not use live data or place orders.
