# Contracts — مدل‌های رسمی

تنها منبع حقیقت مدل‌های ورودی/خروجی این پوشه است.

## Candle
timestamp_ms (UTC epoch milliseconds)، open/high/low/close مثبت و finite، volume غیرمنفی و finite. quote_volume/trade_count/source در صورت پشتیبانی منبع، اختیاری و صریح‌اند.

## AnalysisRequest
symbol، exchange/source، timeframe، decision_time_ms، candles، داده تایم‌فریم‌های بالاتر و allow_partial_candle (پیش‌فرض false). هر batch فقط یک نماد و یک تایم‌فریم پایه دارد.

## Evidence
evidence_id، engine_id، category/code، direction، strength (۰..۱)، observed_at_ms، confirmed_at_ms، شناسه کندل/زمان مبنا، توضیح و در صورت کاربرد expiry/invalidation.

## EngineResult
engine_id/version، status، long_strength و short_strength (هر دو برای VALID الزامی)، evidence، abstain_reason، error_code و diagnostics/warmup.

## BrainResult
symbol، timeframe، decision_time، direction (LONG/SHORT/NEUTRAL/UNAVAILABLE)، long_quality، short_quality، quality_score یا null، coverage_ratio، valid_engine_count، engine_statuses، evidence، warnings، versions و input_fingerprint.

## قواعد
- NaN/Infinity ممنوع.
- score داخلی ۰..۱؛ کیفیت نمایشی ۱..۱۰.
- null یعنی غیرقابل محاسبه؛ صفر یعنی اندازه‌گیری معتبر با مقدار صفر.
- NEUTRAL با UNAVAILABLE متفاوت است.
- ABSTAIN باید دلیل روشن داشته باشد.
- legacy mapping فقط در Adapter انجام می‌شود.
