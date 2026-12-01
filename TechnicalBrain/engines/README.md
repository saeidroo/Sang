# Engines — تحلیل‌گرهای تخصصی

هر Engine یک مسئله محدود را حل می‌کند، دو سمت LONG/SHORT را می‌سنجد و در نبود شواهد کافی abstain می‌کند. هیچ Engine نمره نهایی Radar را نمی‌سازد.

## ساختار ماژول‌ها
- structure: swing، HH/HL/LH/LL، BOS، CHOCH.
- trend: EMA/SMA، Ichimoku، ADX و پایداری روند.
- momentum: RSI، MACD، Stochastic، شتاب و واگرایی.
- volatility: ATR، نوسان و regime.
- volume: relative volume، VWAP و volume profile در صورت کفایت داده.
- liquidity: equal highs/lows، sweep و reclaim.
- patterns: FVG، Order Block، Supply/Demand و الگوهای کندلی.
- multitimeframe: هم‌جهتی و تعارض تایم‌فریم‌ها.
- scenarios: entry، invalidation، stop و targets؛ جدا از score جهت‌دار.

## قرارداد هر Engine
شناسه/نسخه، warm-up، ورودی validated snapshot، status، دو strength مستقل، evidence با زمان مشاهده و تأیید، کندل‌های منبع، تست مثبت/منفی/مرزی و no-look-ahead.

## چندبارشماری
Engineهای هم‌خانواده رأی کاملاً مستقل نیستند. evidence group و سقف وزن در Scoring باید هم‌بستگی را کنترل کند.
