# درس ۳۸ — تاب‌آوری نقدشوندگی پس از شوک

## هدف
اندازه‌گیری اینکه عمق بازار پس از یک شوک نقدشوندگی تا چه اندازه و در چه مدت به عمق پیش از شوک برمی‌گردد. خروجی فقط ریسک اجرا و کیفیت نقدشوندگی را توصیف می‌کند؛ افت بازیابی عمق به‌تنهایی جهت قیمت را پیش‌بینی نمی‌کند.

## قرارداد ورودی
تابع: `analyze_liquidity_resilience(observations, observed_at_ms, policy)`

هر مشاهده شامل:
- `source_id`، `instrument_id` و `event_id`
- `shock_time_ms`، `recovered_time_ms` و `available_at_ms`
- `pre_shock_depth` و `recovered_depth` در واحد همسان درون همان مشاهده
- `evidence_id` اختیاری؛ در صورت ارسال باید غیرخالی و یکتا باشد.

Policy شامل instrument، `available_at_ms`، `max_age_ms`، `min_shocks`، `min_recovery_ratio` و `max_recovery_time_ms` است.

## الگوریتم و کنترل کیفیت
1. ترتیب زمانی باید `shock_time <= recovered_time <= available_at <= observed_at` باشد.
2. instrument باید دقیقاً با policy یکسان باشد؛ عمق پیش از شوک مثبت و عمق بازیابی‌شده غیرمنفی و هر دو finite باشند.
3. تکرار زوج `(source_id,event_id)` رد می‌شود.
4. evidence ID صریح خالی/malformed یا تکراری رد می‌شود؛ اگر شناسه ارسال نشود، ID مشتق‌شده از source و event ساخته می‌شود. ID مشتق‌شده گواه اصالت منبع نیست.
5. نسبت بازیابی هر رویداد برابر `recovered_depth / pre_shock_depth` است؛ میانهٔ نسبت‌ها و مدت بازیابی گزارش می‌شود.
6. freshness بر اساس قدیمی‌ترین زمان بازیابی در نمونه کنترل می‌شود؛ یک رویداد تازه نمی‌تواند چند رویداد قدیمی را از gate عبور دهد.

## معنای خروجی
- `median_depth_recovery_ratio`: میانهٔ نسبت عمق بازیابی‌شده به عمق پیش از شوک.
- `median_recovery_time_ms`: میانهٔ مدت از زمان شوک تا بازیابی ثبت‌شده.
- `liquidity_state=poor_resilience`: نسبت بازیابی کمتر از حد policy یا زمان بازیابی بیشتر از حد تعیین‌شده است.
- حتی در وضعیت poor resilience، `stance=neutral`، `risk_context_only=true` و `directional_vote=false` است. Lesson 38 از حوزه‌های رأی‌دهندهٔ Lesson 40 حذف شده است.
- `source_independence=not_verified`: چند source لزوماً مستقل یا دارای مالکیت متفاوت نیستند.

## مسیر بازپخش تاریخی
برای Lesson 38 مسیر دادهٔ مناسب، آرشیو order-book است، نه فقط OHLC یا حجم معاملات. Tardis برای Deribit دادهٔ incremental L2 و snapshotهای book را مستند کرده است؛ در L2 باید snapshot اولیه و updateها به‌ترتیب بازسازی شوند، و عمق با واحد/فاصلهٔ ثابت از mid (مثلاً quote-notional در 50 bps) محاسبه شود. قبل/بعد شوک باید از همان venue و همان تعریف depth باشد. فایل‌های snapshot/L2 و provenance/checksum باید قبل از اعلام replay ذخیره شوند.

- [مستندات schema و روش بازسازی order book](https://docs.tardis.dev/downloadable-csv-files/data-types.md#incremental_book_l2)
- [مستندات book_snapshot_25](https://docs.tardis.dev/downloadable-csv-files/data-types.md#book_snapshot_25)
- [دانلود CSV تاریخی](https://docs.tardis.dev/downloadable-csv-files/overview.md)

هنوز دادهٔ خام L2 یا snapshot دریافت و checksum آن ثبت نشده است؛ بنابراین replay تاریخی Lesson 38 اجرا نشده است. برای جلوگیری از سوگیری، تعریف شوک و پنجرهٔ قبل/بعد باید پیش از مشاهدهٔ نتایج ثابت شود.

## تست و وضعیت
- تست‌های synthetic برای recovery ratio overflow، freshness قدیمی‌ترین رویداد، evidence ID خراب/تکراری، runner integration و عدم رأی جهت‌دار اضافه شده‌اند.
- CI روی commit `d006972269088df383948255c62ce2cc6615853e`: **639 passed, 24 skipped**؛ ZIP Audit موفق. Runner نیز Lesson 38 را به‌عنوان risk-only دریافت می‌کند.
- تست نرم‌افزاری به‌تنهایی اثبات اعتبار بازار یا پیش‌بینی‌پذیری نیست. نمرهٔ رسمی Lesson 38 تا replay واقعی، کنترل provenance و ارزیابی خارج از نمونه ثبت نمی‌شود.
- `SHADOW_ONLY`، `score=null`، `genesis_score=null`، `verdict=UNKNOWN` و سفارش واقعی غیرفعال باقی می‌مانند.
