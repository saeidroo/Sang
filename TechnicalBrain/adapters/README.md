# Adapters — Radar و Analysis

## Radar Adapter
نماد، timeframe، direction، quality score، رتبه، coverage، دلایل موافق/مخالف و هشدارهای داده را عرضه می‌کند. NEUTRAL و UNAVAILABLE صریح هستند و به LONG/SHORT یا HOLD ساختگی تبدیل نمی‌شوند.

## Analysis Adapter
همان direction و score پایه را به‌همراه ساختار، trend، momentum، volatility، liquidity، zones، evidence، abstentions و سناریوهای معتبر عرضه می‌کند.

هر دو Adapter از یک BrainResult ساخته می‌شوند. برای ورودی و decision_time یکسان، direction و score پایه باید یکسان بماند. نگاشت legacy فقط در این لایه انجام می‌شود.
