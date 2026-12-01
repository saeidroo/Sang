# Engines

این پوشه محل موتورهای مستقل است. هر موتور باید:
- داده را فقط از AnalysisRequest معتبر دریافت کند.
- نسخه و نام پایدار داشته باشد.
- خروجی EngineResult بدهد.
- امتیاز LONG و SHORT را مستقل و در بازه 0 تا 10 تولید کند.
- در نبود داده کافی ABSTAIN کند و در خطای واقعی ERROR بدهد.
- evidence و زمان قابل ردیابی ثبت کند.

**فعلاً هیچ موتور معاملاتی در این پوشه پیاده‌سازی یا ثبت نشده است.** موتورهای بعدی به‌ترتیب Structure/Swing، BOS/CHOCH، Trend، Momentum، Volatility، Volume، Ichimoku، Liquidity، FVG، Order Block و Supply/Demand ساخته و جداگانه تست می‌شوند.
