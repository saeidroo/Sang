# درس ۳۸ — تاب‌آوری نقدشوندگی پس از شوک

## هدف
اندازه‌گیری اینکه عمق بازار پس از یک شوک نقدشوندگی تا چه اندازه و در چه مدت به عمق پیش از شوک برمی‌گردد. این خروجی فقط ریسک اجرا و کیفیت نقدشوندگی را توصیف می‌کند؛ کمبود بازیابی عمق به‌تنهایی جهت قیمت را پیش‌بینی نمی‌کند.

## قرارداد ورودی
تابع: `analyze_liquidity_resilience(observations, observed_at_ms, policy)`

هر مشاهده باید شامل موارد زیر باشد:
- `source_id`، `instrument_id` و `event_id`
- `shock_time_ms`، `recovered_time_ms` و `available_at_ms`
- `pre_shock_depth` و `recovered_depth` در واحد همسان درون همان مشاهده
- `evidence_id` اختیاری؛ در صورت ارسال باید غیرخالی و یکتا باشد.

Policy شامل instrument، `available_at_ms`، `max_age_ms`، `min_shocks`، `min_recovery_ratio` و `max_recovery_time_ms` است.

## الگوریتم و کنترل کیفیت
1. ترتیب زمانی باید `shock_time <= recovered_time <= available_at <= observed_at` باشد.
2. instrument باید دقیقاً با policy یکسان باشد؛ عمق پیش از شوک باید مثبت و عمق بازیابی‌شده غیرمنفی و هر دو finite باشند.
3. تکرار زوج `(source_id,event_id)` رد می‌شود.
4. شناسهٔ evidence صریح خالی/malformed یا تکراری رد می‌شود؛ در صورت نبود شناسه، مقدار مشتق‌شده از source و event ساخته و حالت هویت evidence گزارش می‌شود. شناسهٔ مشتق‌شده اثبات اصالت منبع نیست.
5. نسبت بازیابی هر رویداد برابر `recovered_depth / pre_shock_depth` است؛ میانهٔ نسبت‌ها و مدت بازیابی گزارش می‌شود.
6. تازگی با قدیمی‌ترین زمان بازیابی در نمونه سنجیده می‌شود، نه جدیدترین رویداد؛ بنابراین یک رویداد تازه نمی‌تواند چند رویداد قدیمی را از gate عبور دهد.

## معنای خروجی
- `median_depth_recovery_ratio`: میانهٔ نسبت عمق بازیابی‌شده به عمق پیش از شوک.
- `median_recovery_time_ms`: میانهٔ مدت از زمان شوک تا بازیابی ثبت‌شده.
- `liquidity_state=poor_resilience`: نسبت بازیابی کمتر از حد policy یا زمان بازیابی بیشتر از حد تعیین‌شده است.
- حتی در وضعیت poor resilience، `stance=neutral`، `risk_context_only=true` و `directional_vote=false` است. این درس در Lesson 40 رأی جهت‌دار ندارد.
- `source_independence=not_verified`: چند source لزوماً مستقل یا دارای مالکیت متفاوت نیستند.

## تست و محدودیت
- تست‌های synthetic برای overflow نسبت عمق، تازگی قدیمی‌ترین رویداد، evidence ID خالی/تکراری و عدم رأی جهت‌دار اضافه شده‌اند.
- تست‌ها هنوز بازپخش واقعی را اثبات نمی‌کنند. بازپخش معتبر نیازمند snapshots یا L2/book data دارای زمان‌های قابل‌ردیابی برای قبل از شوک و پس از آن، تعریف ثابت عمق (مثلاً notional در فاصلهٔ مشخص از mid)، هویت venue و checksum است.
- تا پیش از آرشیو تاریخی تکرارپذیر و ارزیابی خارج از نمونه، نمرهٔ رسمی درس ثبت نمی‌شود.
- `SHADOW_ONLY`، `score=null`، `genesis_score=null`، `verdict=UNKNOWN` و سفارش واقعی غیرفعال می‌مانند.
