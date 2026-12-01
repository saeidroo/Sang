# نقشه مرحله‌بندی و معیار تحویل

هر مرحله فقط با تست، گزارش و معیار قبولی بسته می‌شود.

## مرحله ۰ — تثبیت منبع و ممیزی
- استخراج و فهرست محتوای ZIP کامل V23.0.334.
- تطبیق کدهای قبلی با فایل‌های واقعی.
- شناسایی قرارداد Candle، Radar، Analysis، importها و dependencies.
- گزارش باگ قطعی، ریسک و موارد ناشناخته.
**قبولی:** manifest، گزارش ممیزی و مرزبندی سورس کامل/نمونه ناقص.

## مرحله ۱ — قرارداد مرکزی
- Candle، AnalysisRequest، ValidationReport، Evidence، EngineResult، BrainResult.
- Enum جهت، وضعیت و severity.
- نوع زمان، تایم‌فریم، محدوده اعداد و serialization.
**قبولی:** تست مثبت/منفی و قرارداد واحد برای تمام Engineها.

## مرحله ۲ — Data Validation
- OHLCV، timestamp، ترتیب، duplicate، gap، کندل باز و future cutoff.
- حداقل تاریخچه و هم‌ترازی MTF.
**قبولی:** داده نامعتبر رد شود و هیچ future candle وارد نشود.

## مرحله ۳ — Normalization و Feature Context
- بازده، TR/ATR، فاصله نرمال‌شده، relative volume و volatility.
- warm-up، lineage و cache مشترک.
**قبولی:** آزمون scale invariance و فرمول نسخه‌دار.

## مرحله ۴ — Engineها به ترتیب
۱ ساختار و Swing/BOS/CHOCH؛ ۲ روند؛ ۳ مومنتوم؛ ۴ نوسان؛ ۵ حجم؛ ۶ نقدینگی؛ ۷ الگوها/FVG/OB/Supply-Demand؛ ۸ چندتایم‌فریمی؛ ۹ سناریوها.
**قبولی:** LONG و SHORT مستقل، evidence، warm-up، abstention و تست ضد نشت برای هر Engine.

## مرحله ۵ — Scoring
- تجمیع دو سمت، group caps، coverage، اختلاف نظر و abstention.
- جداکردن quality score از احتمال برد.
**قبولی:** آزمون سناریوهای تضاد، تک‌Engine، صفر Engine معتبر و coverage ناکافی.

## مرحله ۶ — Orchestration و Adapterها
- اجرای واحد و snapshot مشترک.
- اتصال Radar و Analysis بدون محاسبه دوباره.
**قبولی:** direction و score پایه هر دو صفحه برای ورودی/زمان یکسان برابر باشد.

## مرحله ۷ — آزمون تاریخی
- walk-forward، out-of-sample و کنترل نشت.
- گزارش LONG/SHORT جدا، coverage، abstention، expectancy و drawdown.
- تست SOL و ICP با داده واقعی تاریخی.
**قبولی:** معیارهای عددی قبل از مشاهده test set ثبت شوند؛ ضعف یک سمت با سمت دیگر پنهان نشود.

## مرحله ۸ — Shadow-only
ثبت و پایش بدون سفارش واقعی. داده زنده فقط بعد از پایان پروژه و تأیید صریح جداگانه بررسی می‌شود.

## وضعیت فعلی
- [x] ایجاد فضای کاری TechnicalBrain
- [x] ایجاد شاخه معماری
- [x] ثبت کامل ساختار و تعریف اجزا
- [ ] بستن ممیزی مرحله ۰
- [ ] پیاده‌سازی قرارداد و تست مرحله ۱
