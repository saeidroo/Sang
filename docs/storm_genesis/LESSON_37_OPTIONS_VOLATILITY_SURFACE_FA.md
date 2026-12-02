# درس ۳۷ — سطح نوسان ضمنی اختیار معامله

## هدف
اندازه‌گیری وضعیت مشاهده‌شدهٔ نوسان ضمنی در قراردادهای اختیار معامله، با تمرکز بر اختلاف Put/Call در دلتا نزدیک ۲۵ و تغییر نوسان ضمنی بین سررسیدها. خروجی توصیف سطح اختیار است؛ نه پیش‌بینی قیمت، جهت بازار یا احتمال سود.

## تابع و قرارداد ورودی
تابع: `analyze_options_volatility_surface(observations, observed_at_ms, policy)`

هر ردیف شامل:
- `source_id` و `instrument_id`
- `option_type`: فقط `call|put`
- `snapshot_time_ms` و `available_at_ms`
- `expiry_time_ms`
- `delta`: دلتا علامت‌دار؛ Call مثبت و Put منفی
- `implied_vol_pct`: نوسان ضمنی در واحد درصد، نه اعشار
- `evidence_id` اختیاری؛ اگر ارسال شود باید معتبر و یکتا باشد.

Policy شامل instrument، زمان دسترسی، `max_age_ms`، حداقل source و tenor، حداکثر skew و inversion است. `max_25d_delta_distance` به‌صورت پیش‌فرض 0.05 است و قابل تنظیم در بازهٔ 0 تا 0.25 است. `max_snapshot_skew_ms` فاصلهٔ زمانی مجاز بین snapshot جفت Call/Put است و در صورت حذف، برابر `max_age_ms` خواهد بود.

## الگوریتم
1. ردیف‌ها از نظر نوع قرارداد، instrument، علامت دلتا، زمان snapshot/availability و سررسید آینده اعتبارسنجی می‌شوند.
2. شناسه‌های evidence خالی/نامعتبر و تکراری باعث `invalid_data` می‌شوند. شناسهٔ مشتق‌شده با حالت identity در خروجی گزارش می‌شود.
3. برای هر سررسید، نزدیک‌ترین Call و Put به |delta|=0.25 انتخاب می‌شود؛ اگر فاصله از حد policy بیشتر باشد، آن tenor واجد شرایط نیست.
4. زمان snapshot جفت انتخاب‌شده کنترل می‌شود؛ اختلاف بیش از حد مجاز کل ورودی را رد می‌کند.
5. freshness بر اساس قدیمی‌ترین snapshot ورودی سنجیده می‌شود، نه جدیدترین snapshot.
6. فقط منابعی در شمارش source قرار می‌گیرند که واقعاً در جفت‌های 25-delta معتبر استفاده شده‌اند.
7. Put/Call skew از اختلاف IV درصدی Put و Call محاسبه می‌شود. ساختار زمانی Call IV بین کوتاه‌ترین و بلندترین سررسید گزارش می‌شود.

## معنای خروجی
- `median_put_call_skew_pct`: میانهٔ اختلاف IV درصدی Put منهای Call.
- `front_back_call_iv_inversion_pct`: IV کوتاه‌ترین سررسید منهای IV بلندترین سررسید؛ مقدار مثبت بالاتر بودن IV کوتاه‌مدت را نشان می‌دهد.
- عبور از آستانه فقط در `options_state=surface_stress` ثبت می‌شود؛ `stance=neutral`، `risk_context_only=true` و `directional_vote=false` است. این درس در coordinator هیچ رأی جهت‌داری ندارد.
- `source_independence=not_verified`: چند source لزوماً مستقل نیستند.
- در نبود پوشش/تازگی/tenor کافی، وضعیت partial و بدون رأی معتبر است.

## تست و وضعیت
- تست‌های جفت Call/Put، چند سررسید، IV غیرمتناهی، evidence ID نامعتبر/تکراری/مشتق‌شده، اتصال Runner، freshness قدیمی‌ترین ورودی، فاصلهٔ دلتا از 25 و اختلاف timestamp جفت اضافه شدند.
- CI روی commit `807dc261c7e6bd0fad4588d3d4c39b426e14cdab`: **633 passed, 24 skipped**.
- ZIP Audit روی همان commit موفق شد.
- تست‌ها synthetic هستند و اثبات‌کنندهٔ دقت بازار نیستند. بازپخش تاریخی واقعی با آرشیو option chain معتبر، قراردادهای هم‌زمان، timestamp قابل ردیابی و checksum هنوز لازم است.
- امتیاز درس، نمرهٔ Genesis و verdict معاملاتی همچنان null/UNKNOWN هستند؛ `SHADOW_ONLY` و عدم سفارش واقعی حفظ می‌شوند.


## اصلاح ممیزی معنایی — ۲ دسامبر ۲۰۲۶

- ممیزی مسیر coordinator نشان داد که مقدار قبلی `stance=contradicts` با وجود توضیح «بدون پیش‌بینی جهت» می‌توانست توسط Lesson 40 به‌عنوان رأی حوزه‌ای شمرده شود. این تناقض معنایی اصلاح شد.
- Lesson 37 اکنون همیشه `stance=neutral` و `directional_vote=false` می‌دهد؛ عبور از آستانه فقط در `options_state=surface_stress` باقی می‌ماند و `risk_context_only=true` ثبت می‌شود.
- Lesson 37 از نگاشت حوزه‌های رأی‌دهندهٔ Lesson 40 حذف شد؛ بنابراین فشار skew یا ساختار زمانی IV نمی‌تواند به‌تنهایی یا غیرمستقیم رأی LONG/SHORT ایجاد کند.
- این اصلاح جهت‌گیری جدید یا feature تازه نیست؛ اصلاح ناسازگاری معنایی خروجی موجود است. نیاز به اجرای CI و تست رگرسیون coordinator دارد.
