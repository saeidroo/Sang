# Lesson 3 — Return & Historical Risk Audit

Date: 2026-11-30
Repository: `saeidroo/Sang`, branch: `main`
Implementation: `backend/learning/storm_genesis_foundation.py` — `analyze_return_risk`
Tests: `tests/test_storm_genesis_foundation.py`

## Scope inspected
- Positive finite close prices and exact timestamp count.
- Strict timestamp ordering, expected interval spacing, and point-in-time cutoff.
- Simple returns, cumulative log return, sample volatility, downside deviation.
- Maximum drawdown from the ordered return path.
- Historical VaR/CVaR tail calculation and numeric overflow handling.
- Explicit non-trading output (`score=None`, `trade_instruction=None`).
- Aggregate execution gate in `run_foundation`.

## Defect found and corrected
The original implementation could report `available` when a required metric was null because of numeric overflow. This could overstate the completeness of the risk evidence.

Correction:
- Required metrics are cumulative return, mean return, volatility, downside deviation, historical VaR and historical CVaR.
- `available` is returned only when all required metrics are finite and there are no numeric warnings.
- If the minimum sample count is met but any required metric is unavailable, status is `partial`.
- Below the minimum sample count, status remains `insufficient_data`.
- Downside deviation is checked for finiteness and is nulled with a warning if it is outside the float range.
- The `run_foundation` aggregate gate does not promote a partial lesson to aggregate `available`.

Key implementation/test commits:
- Code correction: `db8edef212ee00fc18028270f5ccde8d28262c92`
- Numeric regression tests: `b28f620535676a78129d1f89581944616b55ea01`
- Isolated runner gate regression: `e187be5df3e54bcce1d6ee4299dd14096574231a`
- Historical BTC close-series test: `6c5d0f737adac7c606749013f7f30364412fb5ac`
- Test cleanup: `97927a34135c3cf5f98fbfb1f6277618a0c8f06c`

## Historical sample test
The deterministic regression test uses 31 published daily BTC/USD closes for 1–31 May 2021 from the OpenBitcoin historical calendar:
https://openbitcoin.com/price/2021/05

Verified assertions include 30 close-to-close returns, strictly increasing daily timestamps, exact daily spacing, point-in-time cutoff, cumulative return approximately -35.4543%, and sample maximum drawdown approximately 41.2868%. It asserts that no score or trade instruction is produced.

This is a close-series calculation test only. It is not an OHLCV ingestion test, an exchange-feed integration test, a strategy backtest, or evidence of predictive performance. The test uses `min_returns=2` to exercise the calculation; this is not a production calibration.

## Verification — passed
GitHub Actions run: `46371644577`
- Workflow: Storm Genesis Foundation Tests
- Commit tested: `97927a34135c3cf5f98fbfb1f6277618a0c8f06c`
- Result: `completed / success`
- Test command: `python -m pytest tests/test_storm_genesis_foundation.py -q`
- Result: **113 passed in 0.23s**
- The successful run includes the isolated partial-Lesson-3 aggregate-gate regression and the historical BTC close-series test.

The workflow ran against commit `97927a3`, which contains the current Lesson 3 code and tests. The later documentation-only commit does not change the tested source or tests.

## Remaining work — Lesson 3 stays open
1. Retrieve an exchange-origin historical BTCUSDT daily OHLCV archive (prefer Binance's official public-data archive), verify its published checksum, and preserve the raw source/provenance.
2. Add a fixture from the actual OHLCV rows and pass it through `normalize_ohlcv` and `run_foundation`; do not synthesize missing OHLCV fields from the close-only calendar.
3. Verify the full runner's Lesson 3 status and fail-closed aggregate behavior on that historical input without stubbing other lessons.
4. Downstream propagation has now been inspected and regression-tested: Lesson 25 excludes a partial Lesson 3 from available risk-domain coverage; Lesson 30 blocks its integration gate; and an end-to-end `run_full_genesis_evidence` test confirms Lesson 35 and Lesson 40 remain not-ready / `ABSTAIN`.

## Safety boundary
Lesson 3 is a descriptive historical-risk component only. It does not account for trading costs, funding, slippage, liquidity impact or execution. It does not generate a directional signal, score, or trade instruction. Genesis remains **SHADOW_ONLY / NOT TRADE-READY**; this audit does not authorize live trading.


## Downstream fail-closed verification — passed
The consensus adapter passes the Lesson 1–5 result through without rewriting Lesson 3's status. The Lesson 25 evidence aggregator records `partial` Lesson 3 as partial (not available) and excludes it from the risk-domain available coverage. The Lesson 30 coordinator includes Lesson 3 in `unavailable_lessons` and blocks its integration gate. The Lesson 35 and Lesson 40 coordinators also treat partial upstream evidence as incomplete and abstain.

Regression coverage added:
- `test_partial_lesson_3_is_excluded_from_lesson25_risk_domain_coverage`
- `test_partial_lesson_3_blocks_lesson30_integration_gate`
- `test_partial_lesson_3_stays_blocked_through_full_genesis_coordinators`

Commit: `97006a7ba0e1d0450cc30c08fa83c26169fbb3a3` (two targeted tests), followed by `38effff9417d7c860ab16069aa8f1a90253cdfa7` (full-pipeline regression).

GitHub Actions run: `46371957326`
- Workflow: Storm Genesis Tests
- Commit tested: `38effff9417d7c860ab16069aa8f1a90253cdfa7`
- Result: `completed / success`
- Result line: **388 passed in 0.97s**

The earlier dedicated foundation run `46371644577` also passed **113 tests**, including the historical BTC close-series regression and foundation-level aggregate gate test.

## Remaining blocker
The exchange-origin OHLCV sample has not yet been downloaded and checksum-verified. Binance's official public archive documents daily/monthly kline files containing OHLC, base volume, close time, quote volume, trade count and taker-buy volume:
https://github.com/binance/binance-public-data
Archive pattern for the required sample:
`https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-2021-05.zip`
The archive URL/pattern was identified, but the archive and checksum were not retrieved in this session. Do not claim an exchange-origin OHLCV test has passed.


## اصل قطعی کاربر دربارهٔ منابع داده
تا پایان ساخت و ممیزی کل Genesis، تمام بررسی‌ها و تست‌های درس ۳ و سایر درس‌ها فقط با تاریخچهٔ واقعی/آرشیوشده و fixtureهای برچسب‌خورده انجام می‌شود. هیچ اتصال زنده، API جاری، WebSocket، stream یا polling در مرحلهٔ فعلی اجرا یا اضافه نمی‌شود. درگاه زنده به بعد از تکمیل پروژه و فعال‌سازی برنامه موکول است. برای ادامهٔ همین درس، مرحلهٔ بعدی دریافت آرشیو تاریخی OHLCV بایننس و تست آن در مسیر normalizer و runner است؛ این کار اتصال زنده محسوب نمی‌شود. مرجع الزام سراسری: `docs/storm_genesis/DATA_SOURCE_POLICY_FA.md`.


## Exchange-origin historical OHLCV verification — passed
A full historical Binance Spot BTCUSDT daily archive for May 2021 was downloaded in the dedicated GitHub Actions job from the official public archive:
`BTCUSDT-1d-2021-05.zip`

The workflow also downloaded the archive's companion `.CHECKSUM` file and verified it using `sha256sum -c`; the log reported:
`BTCUSDT-1d-2021-05.zip: OK`

The regression test reads the 12-column Spot kline CSV from the ZIP (without fabricating fields), maps OHLC, base volume, quote volume, trade count and taker-buy base volume, then:
- verifies exactly 31 daily rows covering 2021-05-01 through 2021-05-31;
- normalizes Binance's inclusive close timestamp to the engine's exclusive close boundary;
- verifies all 31 bars accepted, no gaps, and no malformed/invalid OHLCV rows;
- passes the same historical bars through `run_foundation`;
- confirms Lesson 3 returns 30 returns with verified spacing and point-in-time cutoff;
- confirms score remains null and real orders remain disabled.

GitHub Actions verification:
- Run: `46372437278`
- Commit: `c6a97653d5480d1e18bcb9e05f4a0fe1d5055d69`
- Result: `completed / success`
- Dedicated foundation suite: **114 passed in 0.28s**
- Archive download and checksum step: **success**
- Full Genesis suite on source/test commit `b0a9b2d266c0a82e960129f7bb3219536810ae9b`: `completed / success`.

This is now an exchange-origin **historical OHLCV** integration regression. It is not a strategy backtest, a prediction-quality evaluation, or a live-feed test. No live API, WebSocket or polling is used by this work.
