# گزارش پیاده‌سازی درس ۱ Storm Genesis — V23.0.334

## عنوان
`MARKET_STRUCTURE_AND_EXCHANGE_MICROSTRUCTURE`

## ممیزی پیش از کدنویسی
در سورس V23.0.334 قابلیت‌های متعددی از ریزساختار از قبل وجود داشتند: دریافت و نگهداری order book در Binance/Bybit، محاسبه spread و depth، trade-flow، cross-venue sequence، freshness checks و evidence coverage. بنابراین این تحویل آن اجزا را دوباره‌نویسی نمی‌کند و هیچ تغییر رفتاری در Scout/Radar نمی‌دهد.

## فایل جدید
`backend/learning/storm_genesis_market_structure.py`

ماژول pure و بدون شبکه برای استانداردسازی مشاهدهٔ یک instrument:
- هویت مستقل شامل venue، symbol، instrument type، base، quote، settlement و contract id.
- جداسازی Spot، Linear Perpetual، Inverse Perpetual و Dated Future.
- اعتبارسنجی timestamp، stale/future order book، book خالی و locked/crossed book.
- پاک‌سازی level نامعتبر و تجمیع قیمت تکراری همراه شمارش داده ردشده.
- محاسبه best bid/ask، mid، spread bps، microprice، microprice edge، quote depth و depth imbalance.
- محاسبه buy/sell quote notional و taker imbalance از سمت تهاجمی گزارش‌شده توسط venue.
- داده مفقود یا نامعتبر با مقدار ساختگی جایگزین نمی‌شود.

## ایمنی و معماری
- هیچ درخواست REST/WebSocket یا شبکه آغاز نمی‌کند.
- `score=null`, `score_contribution=0`, `entry_ready=false`, `real_orders_enabled=false`.
- به Scout/Radar متصل نشده و نمی‌تواند membership، ترتیب، score یا تعداد candidateها را تغییر دهد.
- مدل پایه ۱۳ ویژگی OHLC بدون تغییر است؛ این خروجی برای Extended Model آینده نگهداری می‌شود.
- خروجی توصیفی است، نه پیش‌بینی جهت یا اثبات علیت.

## آزمون
۹ آزمون اختصاصی جدید. مجموع آزمون متمرکز با regressionهای مرتبط: **۳۰ passed** در ۶ فایل. `py_compile` موفق بود.

اجرای کل مجموعه در این محیط کامل نشد: ۱۰ فایل قدیمی هنگام collection به علت نبود Flask متوقف شدند؛ اجرای گسترده با کنارگذاشتن آن فایل‌ها نیز به محدودیت زمان محیط خورد. بنابراین ادعای pass شدن کل suite نداریم.

## وضعیت تحویل
پیاده‌سازی اجرایی و تست‌شدهٔ قرارداد داده و ویژگی‌های درس ۱ است؛ هنوز در مدل Genesis یا مسیر ارزیابی candidateها مصرف نمی‌شود. اتصال آینده منوط به Extended Feature Contract و تست عدم‌تداخل با Radar است.
