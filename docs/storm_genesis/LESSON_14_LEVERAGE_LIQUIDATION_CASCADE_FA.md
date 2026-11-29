# درس ۱۴ — اهرم، لیکوییدیشن و آبشار کاهش اجباری موقعیت‌ها
(Leverage, Liquidation & Deleveraging Cascades)

> وضعیت فعلی: **موتور فرضیهٔ آبشار چندمنبعی و تست‌های اجرایی پیاده‌سازی شده‌اند.**
> تابع: `analyze_leverage_liquidation_cascade` در `backend/learning/storm_genesis_advanced.py`.
> اتصال: `run_advanced(payload)` ← `lessons["14"]`.
> خروجی صرفاً rule-supported hypothesis است، نه اثبات علیت؛ امتیاز `null` و رأی نهایی UNKNOWN باقی می‌ماند.

## ۱. هدف و مرزبندی
این درس سازوکار اهرم، حاشیهٔ نگهداری، قیمت مرجع لیکوییدیشن و توالی کاهش اجباری موقعیت‌ها را بررسی می‌کند. سه مفهوم نباید یکی فرض شوند:
- **Leverage:** نسبت ارزش اسمی موقعیت به سرمایه/وثیقهٔ مربوط.
- **Liquidation:** کاهش یا بستن اجباری موقعیت طبق قواعد ریسک همان پلتفرم.
- **Cascade:** توالی زمانی رویدادهای اجباری که ممکن است همراه افت نقدشوندگی و اثر قیمت، موج‌های بعدی کاهش موقعیت را تشدید کند.

یک رکورد لیکوییدیشن به‌تنهایی آبشار نیست؛ افت قیمت و افزایش حجم هم رابطهٔ علّی را ثابت نمی‌کنند.

## ۲. اهرم و حاشیه
برای قرارداد خطی با تعریف ارزش اسمی مشخص:
\[
Notional=|Q|\times P\times ContractMultiplier
\]
\[
EffectiveLeverage=\frac{Notional}{Equity\;or\;MarginCapital}
\]
این رابطه را نباید بدون تعدیل به قرارداد inverse، cross-margin، چندوثیقه‌ای یا tiered تعمیم داد. Initial Margin وثیقهٔ لازم برای ایجاد/نگهداری اولیهٔ موقعیت و Maintenance Margin حداقل وثیقهٔ لازم برای ادامهٔ نگهداری طبق مقررات venue است. نرخ maintenance می‌تواند با tier و اندازهٔ موقعیت تغییر کند.

## ۳. Mark Price در برابر Last Price
در بسیاری از قراردادهای مشتقه، trigger لیکوییدیشن به Mark Price وابسته است، نه الزاماً آخرین معامله. Mark Price معمولاً با شاخص قیمت چند بازار مرجع و سازوکار basis همان پلتفرم ساخته می‌شود.
- کندل Last Price به‌تنهایی برای بازسازی trigger کافی نیست.
- Mark Price و Index Price باید با نوع، venue و timestamp مستقل ذخیره شوند.
- زمان رخداد و زمان دسترسی داده جدا باشد.
- فرمول و اجزای Mark Price باید از مستندات همان venue اخذ شود.
آستانهٔ maintenance ratio و روش partial/full liquidation مختص venue و نوع حساب است؛ عدد ۱۰۰٪ قانون عمومی تمام صرافی‌ها نیست.

## ۴. قرارداد دادهٔ رویداد لیکوییدیشن
هر رویداد آینده باید حداقل شامل این فیلدها باشد:
| فیلد | الزام |
|---|---|
| venue / instrument_id | صرافی و هویت دقیق قرارداد |
| contract_type | spot margin، linear، inverse، dated future و غیره |
| event_time / available_at | زمان رخداد و زمان دسترسی جدا |
| side | معنای مستند سمت موقعیت؛ unknown مجاز |
| quantity / unit | مقدار و واحد |
| notional / quote_currency | ارزش اسمی و ارز مظنه، فقط در صورت قابل محاسبه بودن |
| execution_price / mark_price | فقط اگر منبع واقعاً گزارش کند |
| event_id | شناسهٔ یکتا برای deduplication |
| provenance | provider، نسخه، پوشش و کیفیت داده |

در درس ۹ فعلی فقط `timestamp_ms`، `quantity` مثبت، `unit` و `side` عمومی حفظ می‌شوند. side به long/short محدود نشده، event_id وجود ندارد، notional ساخته نمی‌شود و deduplication انجام نمی‌شود. این schema برای تحلیل آبشار کافی نیست.

## ۵. سنجه‌های طراحی‌شده
### ۵.۱ ارزش اسمی لیکوییدیشن در پنجره
\[
L_t=\sum_{i:\;t-W<event_i\le t}Notional_i
\]
فقط وقتی مجاز است که notionalها واحد quote، قرارداد و معنای سازگار داشته باشند. جمع quantity دارایی‌ها یا قراردادهای ناهمگون ممنوع است.

### ۵.۲ تفکیک سمت
\[
L^{long}_t=\sum Notional_i[side_i=long],\qquad
L^{short}_t=\sum Notional_i[side_i=short]
\]
اگر معنای side در مستندات provider روشن نیست، باید unknown بماند؛ از جهت کندل حدس نزن.

### ۵.۳ سهم لیکوییدیشن از گردش معاملات
\[
LiquidationShare_t=\frac{L_t}{TradedNotional_t}
\]
صورت و مخرج باید از نظر venue، instrument، quote currency و پنجره هم‌تراز باشند. این نسبت شاخص شدت نسبی است، نه سهم قطعی از کل معاملات؛ feed لیکوییدیشن ممکن است ناقص باشد.

### ۵.۴ تغییر Open Interest
\[
\Delta OI_t=OI_t-OI_{t-1},\qquad
OIChangePct_t=\frac{OI_t-OI_{t-1}}{OI_{t-1}}\times100
\]
OI باید برای همان قرارداد، venue، واحد و روش ارزش‌گذاری مقایسه شود. افت OI به‌تنهایی اثبات لیکوییدیشن نیست؛ بستن داوطلبانه، سررسید، انتقال قرارداد و تغییر ارزش‌گذاری نیز می‌توانند دخیل باشند.

## ۶. منطق پیشنهادی تشخیص آبشار — هنوز پیاده‌سازی نشده
فرضیهٔ cascade فقط با هم‌زمانی چند شاهد مستقل قابل بررسی است:
1. افزایش رویدادهای لیکوییدیشن معتبر نسبت به baseline هم‌قرارداد و هم‌ساعت؛
2. افت OI هم‌زمان یا پس از رویدادها، با واحد و قرارداد ثابت؛
3. حرکت Mark Price و افزایش نوسان؛
4. گسترش spread و کاهش عمق دفتر؛
5. افزایش price impact/slippage برای اندازهٔ سفارش ثابت؛
6. تداوم چندمرحله‌ای و ترجیحاً تأیید در venue مستقل.

برای ناهنجاری می‌توان در آینده از Robust Z استفاده کرد:
\[
RobustZ_t=\frac{x_t-Median(x_{t-W:t-1})}{1.4826\times MAD(x_{t-W:t-1})}
\]
اگر MAD صفر، baseline ناکافی یا پنجره نامعتبر است، خروجی unavailable باشد. هیچ threshold قطعی در این سند انتخاب نمی‌شود؛ آستانه‌ها نیازمند دادهٔ تاریخی و آزمون OOS هستند. حتی خروجی `CONFIRMED_BY_RULES` در آینده به معنی عبور از قواعد ثبت‌شده است، نه اثبات علت اقتصادی.

## ۷. ممیزی سورس V23.0.334
### تابع واقعی `analyze_derivatives_context`
فایل: `backend/learning/storm_genesis_context.py`
- ورودی: funding، open_interest، liquidations، observed_at_ms و max_age_ms (پیش‌فرض ۳۰۰۰۰۰ میلی‌ثانیه).
- timestamp آینده و رکوردهای قدیمی‌تر از حد مجاز حذف می‌شوند.
- آخرین funding و OI معتبر به همراه مقدار، unit و timestamp حفظ می‌شود.
- liquidationهای دارای quantity مثبت، unit و timestamp معتبر/تازه در خروجی نگه داشته می‌شوند.
- خروجی صریح `open_interest_direction="not_inferable_from_oi_alone"` و `score=None` دارد.

محدودیت‌ها:
- OI delta، درصد تغییر OI و z-score محاسبه نمی‌شود.
- funding فقط آخرین نرخ را نگه می‌دارد.
- liquidationها تجمیع، deduplicate یا به notional تبدیل نمی‌شوند.
- side به long/short محدود و اعتبارسنجی نمی‌شود.
- venue، symbol، contract، quote currency و سازگاری unit میان منابع تطبیق داده نمی‌شوند.
- توالی زمانی رویدادها و ارتباط آن با Mark Price، OI و عمق دفتر تحلیل نمی‌شود.

### Runner واقعی `run_context`
این runner درس‌های ۶ تا ۱۰ را اجرا می‌کند و درس ۹ را از ورودی funding، open_interest و liquidations تغذیه می‌کند. تابع یا کلید اختصاصی درس ۱۴، موتور cascade یا تحلیل deleveraging در runner وجود ندارد.

## ۸. تست‌های موجود و وضعیت اجرا
در `tests/test_storm_genesis_context.py` سه تست درس ۹ شناسایی شدند:
- `test_derivatives_preserve_units_and_no_oi_direction`
- `test_derivatives_exclude_future_observations`
- `test_derivatives_do_not_assume_funding_is_policy_rate`

این تست‌ها حفظ unit، حذف دادهٔ آینده و عدم تعبیر funding به‌عنوان نرخ سیاستی را بررسی می‌کنند؛ در این فایل تستی برای cascade، OI delta، deduplication، notional یا تفکیک معتبر long/short شناسایی نشد. **تست‌ها فقط شناسایی شده‌اند و اجرا نشده‌اند.**

## ۹. تست‌های الزامی توسعه
1. deduplication بر اساس event_id و رفتار صریح در نبود آن؛
2. رد رویداد آینده، stale، ناقص، منفی و unit نامعلوم؛
3. عدم جمع notional بین قراردادها و quote currencyهای ناهمگون؛
4. حفظ side=unknown و جلوگیری از حدس long/short؛
5. OI delta فقط روی snapshot هم‌قرارداد و هم‌واحد؛
6. افت OI به‌تنهایی cascade یا liquidation تلقی نشود؛
7. یک burst یا افت قیمت منفرد cascade محسوب نشود؛
8. بررسی persistence و جلوگیری از دوباره‌شماری پنجره‌های هم‌پوشان؛
9. هم‌ترازی event_time و available_at برای جلوگیری از look-ahead؛
10. سنجش پوشش ناقص و تأخیر provider؛
11. هم‌ترازی Mark Price، depth و spread بدون اختلاط venue؛
12. خروجی read-only، score=null و بدون تغییر Radar.

## ۱۰. اتصال به درس‌های قبلی
- درس ۸: جریان معاملات تهاجمی؛ معادل liquidation نیست.
- درس ۹: funding، OI و رکوردهای liquidation خام.
- درس ۱۳: spread، depth، impact و فشار نقدشوندگی.
- درس ۱۴: توالی deleveraging؛ باید شواهد مستقل درس‌های ۸، ۹ و ۱۳ را هم‌زمان کند.
یک رویداد قیمت یا liquidation نباید در چند درس به‌عنوان چند شاهد مستقل دوباره‌شماری شود.

## ۱۱. ایمنی و چک‌لیست
- فقط sidecar تحلیلی و `SHADOW_ONLY`؛ هیچ سفارش یا پیشنهاد اهرم تولید نمی‌شود.
- عضویت، ترتیب و رتبهٔ Radar تغییر نمی‌کند.
- تا قبل از schema معتبر، پوشش تاریخی، کالیبراسیون و آزمون OOS، score ۱ تا ۱۰ برابر null می‌ماند.
- [x] کد واقعی درس ۹ و runner ممیزی شد.
- [x] تفاوت liquidation event و cascade ثبت شد.
- [x] تست‌های موجود شناسایی شدند؛ اجرای آن‌ها ادعا نمی‌شود.
- [x] نبود موتور cascade ثبت شد.
- [ ] schema کامل liquidation و provenance.
- [ ] OI change، تجمیع و deduplication.
- [ ] baseline مقاوم و معیار persistence.
- [ ] اتصال به Mark Price و شواهد نقدشوندگی.
- [ ] تست اختصاصی و اجرای واقعی.
- [ ] اعتبارسنجی تاریخی و OOS.

## ۱۲. منابع
1. OKX, *Forced Liquidation FAQ*؛ maintenance margin ratio، Mark Price و partial/full liquidation. قواعد مختص OKX است: https://www.okx.com/en-gb/help/forced-liquidation-faq
2. OKX, *How does liquidation work in futures trading?*؛ نقش Mark Price و کاهش موقعیت پیش از بستن کامل: https://www.okx.com/en-eu/help/frequently-issues-of-contracts-for-compulsory-liquidation
3. Lim (2026), *Anatomy of a Crypto Cascade: Minute-Level Evidence from the October 2025 Crash*؛ working paper رویدادمحور دربارهٔ futures، mark price، حجم و spread: https://ssrn.com/abstract=6579278
4. Lim (2026), *Two-Regime Liquidity Recovery After a Perpetual Futures Liquidation Cascade*؛ working paper دربارهٔ تفاوت بازیابی spread و depth پس از شوک: https://ssrn.com/abstract=6636998
5. Brunnermeier & Pedersen (2009), *Market Liquidity and Funding Liquidity*, Review of Financial Studies؛ چارچوب نظری پیوند funding liquidity و market liquidity: https://doi.org/10.1093/rfs/hhn098



## پیاده‌سازی اجرایی درس ۱۴ — ۲۹ نوامبر ۲۰۲۶

تابع جدید `analyze_leverage_liquidation_cascade` در `backend/learning/storm_genesis_advanced.py` یک فرضیهٔ چندمنبعی می‌سازد، نه ادعای علت‌ومعلول.

برای محاسبه، feed رویداد liquidation باید metadata تکمیل پوشش داشته باشد: `is_complete=True`، `coverage_start_ms` که کل پنجره‌های baseline را پوشش دهد، `available_at_ms` و source معتبر. فقدان این metadata اجازه نمی‌دهد نبود رویداد به صفر تبدیل شود.

سه جزء مستقل طبق policy صریح caller بررسی می‌شوند:
1. burst ارزش اسمی liquidation با Robust Z نسبت به پنجره‌های کامل قبلی؛ MAD صفر یا baseline ناکافی یعنی unavailable.
2. افت درصدی OI فقط بین snapshotهای هم‌ابزار و هم‌واحد؛ OI جهت Long/Short را به‌تنهایی نشان نمی‌دهد.
3. گسترش spread و کاهش depth نسبت به snapshotهای قبلی همان instrument و quote currency.

فقط وقتی هر سه جزء قابل محاسبه و شرط‌های policy برقرار باشند، خروجی `rule_supported_cascade_hypothesis` می‌دهد. این عبارت صرفاً عبور از قواعد تنظیم‌شده است؛ `causality_proven=False` همواره باقی می‌ماند. رویدادهای تکراری با event_id یکسان deduplicate و شناسه‌های متعارض کنار گذاشته می‌شوند.

**محدودیت‌ها:** trigger واقعی liquidation، Mark Price اختصاصی venue، maintenance margin tier، funding/liquidation notional بین قراردادها و تأیید مستقل چندصرافی هنوز کامل نیستند. هیچ حد آستانهٔ جهانی برای همهٔ venueها فرض نشده است.



### کنترل تکمیلی کامل‌بودن feed و هم‌ترازی رویدادها
- هر liquidation event باید `event_id` یکتا، `source` منطبق با feed اعلام‌شده، instrument درست و unit برابر quote currency هدف داشته باشد.
- `available_at_ms` نباید قبل از `timestamp_ms` باشد. رکورد آینده، source mismatch، هویت اشتباه، شناسهٔ متعارض یا شناسهٔ مفقود، ادعای کامل‌بودن feed را باطل می‌کند.
- event ID تکراریِ همسان یک‌بار شمرده می‌شود؛ ID متعارض به‌طور کامل حذف می‌شود و feed برای محاسبهٔ burst دیگر complete محسوب نمی‌شود.
- OI و snapshot نقدشوندگی به بازهٔ زمانی baseline + پنجرهٔ رخداد محدود شده‌اند؛ OI قدیمی خارج از پنجره نمی‌تواند تغییر چندروزه را به‌عنوان افت هم‌زمان با cascade جا بزند.
- rejection counters در خروجی حفظ می‌شوند تا نامعتبر بودن feed پنهان نشود.

تست‌های افزوده‌شده، شناسهٔ مفقود، source mismatch، OI خارج از lookback و availability نامعتبر را بررسی می‌کنند.
