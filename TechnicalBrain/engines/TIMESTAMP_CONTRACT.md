# Timestamp normalization contract

- Canonical internal representation: UTC Unix epoch milliseconds.
- ISO-8601 strings must include an explicit UTC marker or numeric offset.
- Aware Python datetimes are accepted and converted to UTC.
- Naive datetimes/strings are rejected; the machine's local timezone is never assumed.
- Integer timestamps require an explicit `numeric_unit="s"` or `numeric_unit="ms"`.
- Floored/truncated fractional timestamps and floating-point timestamps are rejected.
- Booleans are rejected even though Python treats bool as a subclass of int.
- This utility normalizes instants only; it does not infer exchange candle boundaries or repair missing candles.
- Source adapters must normalize timestamps before constructing `Candle` / `AnalysisRequest`.
