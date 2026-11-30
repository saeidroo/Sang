# Lesson 3 — Return & Historical Risk Audit

Date: 2026-11-30
Repository: saeidroo/Sang, branch: main
Source reviewed: `backend/learning/storm_genesis_foundation.py`, `analyze_return_risk`
Related tests: `tests/test_storm_genesis_foundation.py`

## Scope inspected
- Positive finite close prices and exact timestamp count.
- Strict timestamp ordering, expected interval spacing, and point-in-time cutoff.
- Simple returns, cumulative log return, sample volatility, downside deviation.
- Maximum drawdown from the ordered return path.
- Historical VaR/CVaR tail calculation and numeric overflow handling.
- Explicit non-trading output (`score=None`, `trade_instruction=None`).

## Confirmed safeguards
- Missing expected interval or observation time is rejected.
- Future timestamps and irregular spacing are rejected.
- Non-positive/non-finite closes and return ratio overflow/underflow are rejected.
- Cumulative return overflow is represented as null with a numeric warning.
- No score or trade instruction is produced.
- Output explicitly states that costs, funding, slippage and execution are excluded.

## Defect found — status overstates completeness
When the sample count meets `min_returns`, the function currently returns `status="available"` even if one or more key calculations have failed and been set to null with entries in `numeric_warnings`. For example, cumulative return can be outside float range while the result still claims `available`. This makes the status insufficiently conservative for downstream quality gates.

## Required correction
- Return `partial` when the minimum sample size is met but any required metric is unavailable or `numeric_warnings` is non-empty.
- Preserve `insufficient_data` when the sample count is below the configured minimum.
- Keep the numerical values and warnings; do not fabricate replacements.
- Add regression tests for cumulative-return overflow and any unavailable risk statistic.
- Verify that the central Genesis runner and Lesson 25/35/40 gates do not promote a partial Lesson 3 result to a ready vote.

## Verification boundary
This is a source-code audit finding, not a completed patch. No Lesson 3 code change or CI pass is claimed in this record. Lesson 3 remains **AUDIT FINDING OPEN / SHADOW_ONLY** until the correction, regression tests, and runner-level gate tests are committed and CI passes. Historical risk metrics remain descriptive and do not account for trading costs, funding, slippage, or execution.


## Patch committed — verification pending
Commits:
- Code: `db8edef212ee00fc18028270f5ccde8d28262c92`
- Regression tests: `b28f620535676a78129d1f89581944616b55ea01`

Changes:
- Lesson 3 now reports `partial` if any required risk metric is unavailable or any numeric warning is present, even when the return sample reaches the configured minimum.
- Downside deviation is checked for finiteness; an out-of-range result is nulled and recorded as a warning.
- The compounded-return overflow regression now expects `partial`, not `available`.
- Added a regression assertion that partial results never produce a score or trade instruction.
- The existing `run_foundation` aggregate gate only treats lesson states `available`, `ok`, and `not_supplied` as complete; `partial` therefore keeps execution status from becoming available.

Verification:
- Source and test changes are committed on `main`.
- GitHub combined status query currently returned no status entries for the test commit; a green CI run has **not** been verified yet.
- Do not mark Lesson 3 complete until the relevant test workflow passes and the aggregate-gate regression is verified.

Current state: **PATCHED / CI-PENDING / SHADOW_ONLY**.


## Runner-level regression added
- Added `test_foundation_execution_gate_blocks_partial_lesson_3_risk_metrics`.
- Fixture uses finite adjacent price ratios whose compounded return exceeds the float range.
- Expected behavior: Lesson 3 is `partial`, aggregate `execution_status` is `partial`, score remains null, and real orders remain disabled.
- Test commit: `6be01ab559675fc743267e5cfbd47fb3d1f0ced5`.

CI verification was queried for this commit. The GitHub connector returned no workflow runs and no status entries, so execution of the new test is not independently verified here. Lesson 3 remains **PATCHED / RUNNER-TEST-ADDED / CI-UNVERIFIED / SHADOW_ONLY**.


### Runner-test fixture correction
A follow-up review caught that the newly added runner-level test initially placed its final candle close one interval after the observation timestamp. That would make the fixture invalid for point-in-time normalization and would test the wrong gate. The candle timestamps were corrected so the three candles are contiguous and the final close equals `observed_at_ms`.
- Correction commit: `3a3a5c19cf07f4622081c88331129b7e6a625f5f`.
- The test still requires execution in CI or a local test environment; it is not claimed as passing.


### Aggregate-gate test isolation
A second review found that the runner-level regression could pass because other lessons (especially the short volume baseline / swing sample) were partial, even if the Lesson 3 gate were broken. The test now stubs Lessons 2, 4, and 5 as available and asserts those statuses explicitly; Lesson 3 is the only partial lesson in the fixture. This isolates the exact fail-closed condition under test.
- Test isolation commit: `e187be5df3e54bcce1d6ee4299dd14096574231a`.
- CI and local execution remain unverified.


### Dedicated CI workflow added
- Added `.github/workflows/storm-genesis-foundation-tests.yml`.
- Runs the complete `tests/test_storm_genesis_foundation.py` suite on pushes to `main` and pull requests when the foundation source/test files or workflow change.
- Uses Python 3.11 and installs pytest before running the suite.
- Workflow commit: `b19e93eb5d90a980b60cfb4562a1b6ee0fc93fe7`.
- Immediate status/run lookup returned no check entries or workflow runs. This means CI has been configured but is **not yet proven to have executed**; do not treat it as green.


### Historical sample regression added
- Added `test_lesson_3_historical_btc_may_2021_selloff_sample` using the published daily UTC BTC/USD closes for 1–31 May 2021.
- Provenance: OpenBitcoin May 2021 historical price calendar (daily UTC OHLC table): https://openbitcoin.com/price/2021/05
- The test supplies 31 daily closes / 30 close-to-close returns, verifies strict daily timestamp spacing and point-in-time boundary, and checks the historical path metrics:
  - First close: 57,852 USD; final close: 37,341 USD.
  - Cumulative close-to-close return: approximately -35.4543%.
  - Maximum peak-to-trough drawdown within the supplied sample: approximately 41.2868%.
- This is a deterministic historical regression for Lesson 3's close-return/risk calculations, not a strategy backtest, not an exchange-feed integration test, and not evidence of predictive performance.
- The test deliberately uses `min_returns=2` to exercise the math with the historical sample; this is a test threshold, not a production calibration recommendation.
- Test commit: `6c5d0f737adac7c606749013f7f30364412fb5ac`; cleanup commit: `97927a34135c3cf5f98fbfb1f6277618a0c8f06c`.
- Actual CI execution still needs a completed GitHub Actions run; code/test presence alone is not a pass.
