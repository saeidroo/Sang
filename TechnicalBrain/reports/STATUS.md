# گزارش وضعیت توسعه مستقل TechnicalBrain

تاریخ: 2026-12-01

## آخرین تغییر — موتورهای Trend و Momentum (پیاده‌سازی اولیه؛ CI در انتظار)
- موتور Trend در `engines/trend.py`: EMA سریع/کند، فاصله EMAها، شیب هر دو EMA و موقعیت قیمت نسبت به EMA کند؛ ویژگی‌ها نسبت به قیمت نرمال می‌شوند تا به مقیاس نماد وابسته نباشند.
- موتور Momentum در `engines/momentum.py`: RSI با هموارسازی Wilder و ROC درصدی؛ بازار بدون حرکت امتیاز خنثی می‌گیرد، نه LONG یا SHORT تصادفی.
- هر دو موتور خروجی LONG/SHORT متقارن در بازه ۰ تا ۱۰، Evidence، وضعیت ABSTAIN در warm-up و رابط سازگار با runner دارند.
- هیچ موتور از کندل آینده استفاده نمی‌کند؛ ورودی خام نامرتب/دارای ردیف معیوب باید ابتدا از `run_analysis` و `prepare_request` عبور کند تا کندل‌های سالم حفظ و موارد مشکل‌دار با warning جدا شوند.
- تست‌های روند صعودی/نزولی، بازار خنثی، warm-up، scale invariance و سازگاری با runner اضافه شده‌اند.
- این نمره‌ها فعلاً heuristic و کالیبره‌نشده‌اند؛ هنوز برای تصمیم معاملاتی یا ادعای دقت/سودآوری آماده نیستند.
- GitHub Actions run #191 روی commit `d9c1b0a10bf7f7b99949dd0c8c9de99ff369b8a1`: **success — 129 passed** (کل مجموعه تست). لینک: https://github.com/saeidroo/Sang/actions/runs/46750554716

## تغییر جدید — Ichimoku (پیاده‌سازی اولیه؛ CI در انتظار)
- موتور `engines/ichimoku.py` شامل Tenkan، Kijun، ابر قابل‌مشاهده و Chikou است.
- ابر فعلی از Spanهایی خوانده می‌شود که در `t - displacement` محاسبه شده‌اند؛ Span امروز به‌اشتباه به‌عنوان ابر قابل‌مشاهده امروز مصرف نمی‌شود.
- warm-up سخت‌گیرانه نیست: هر جزء به‌محض داشتن تاریخچه لازم رأی مستقل می‌دهد؛ اجزای ناآماده warning می‌دهند و در مخرج ثابت امتیاز، رأی خیالی ایجاد نمی‌کنند.
- اگر هیچ جزء قابل‌محاسبه نباشد، موتور ABSTAIN می‌کند؛ در غیر این صورت امتیاز متقارن و evidence جزئی برمی‌گرداند.
- تست‌های partial warm-up، روند صعودی/نزولی، بازار خنثی، abstention و runner compatibility اضافه شده‌اند.
- GitHub Actions run #202 روی commit `f2fce39395f491e1920a49f66f7aa19d4a41f2a6`: **success — 135 passed**. لینک: https://github.com/saeidroo/Sang/actions/runs/46750866790

## تغییر جدید — Volatility و Volume (پیاده‌سازی اولیه؛ CI در انتظار)
- `engines/volatility.py`: ATR/close فعلی با میانگین ATR fraction کندل‌های قبلی مقایسه می‌شود؛ ATR expansion به‌تنهایی جهت LONG/SHORT نمی‌سازد و فقط در صورت هم‌جهتی بازده قیمت رأی جهت‌دار می‌دهد.
- baseline از کندل جاری استفاده نمی‌کند؛ warm-up صریح است و اگر ATR یا baseline کافی نباشد موتور فقط خودش ABSTAIN می‌کند.
- `engines/volume.py`: حجم کندل‌ها بر اساس جهت تغییر close نسبت به close قبلی علامت‌گذاری و در پنجره لغزان به signed-volume imbalance تبدیل می‌شود.
- اگر relative volume آماده نباشد، موتور Volume همچنان از جریان حجم امتیاز می‌دهد و warning ثبت می‌کند؛ فقط پنجره بدون حجم قابل استفاده نیست.
- تست‌های expansion، بازار خنثی، جهت دوطرفه، صفر بودن حجم، relative-volume warm-up و runner compatibility اضافه شده‌اند.
- GitHub Actions run #213 روی commit `2e0bab02c736ffa52ef0f48db4b8fd2b6455092c`: **success — 142 passed**. لینک: https://github.com/saeidroo/Sang/actions/runs/46751137679

## تغییر جدید — FVG و Order Block (پیاده‌سازی اولیه؛ CI در انتظار)
- `engines/fvg.py`: تشخیص سه‌کندلی FVG صعودی/نزولی با حداقل فاصله نسبی قیمت؛ هر ناحیه زمان تشکیل/تأیید دارد.
- lifecycle هر FVG فقط از کندل بعد از کندل تأیید بررسی می‌شود؛ اولین touch، full fill و close invalidation ثبت می‌شوند. کندل‌های قبل از تشکیل در lifecycle دخالت ندارند.
- `engines/order_block.py`: آخرین کندل مخالف پیش از displacement تأییدشده انتخاب می‌شود؛ threshold با ATR و در warm-up با fallback نسبی قیمت محاسبه می‌شود.
- lifecycle هر OB از کندل بعد از confirmation شروع می‌شود؛ touch، mitigation و invalidation جداگانه ثبت می‌شوند.
- هر دو موتور برای zoneهای فعال Evidence و امتیاز متقارن می‌دهند؛ اگر zone فعال باقی نماند، ABSTAIN می‌کنند.
- تست‌های bullish/bearish، چرخه عمر، جلوگیری از نگاه به قبل از confirmation، fallback و runner compatibility اضافه شده‌اند.
- GitHub Actions run #226 روی commit `4aca0e12961a65f296aaa2c06b64f8369b1c24fc`: **success — 154 passed**. لینک: https://github.com/saeidroo/Sang/actions/runs/46751618918

## تغییر جدید — Liquidity Sweep و Supply/Demand (پیاده‌سازی اولیه؛ CI در انتظار)
- `engines/liquidity.py`: فقط Swing تأییدشده منبع سطح نقدینگی است؛ sweep زمانی معتبر است که wick از سطح عبور کند و close دوباره داخل سطح برگردد. عبور wick بدون reclaim رأی نمی‌گیرد.
- ATR buffer در صورت دسترس استفاده می‌شود؛ در warm-up مقایسه دقیق با warning انجام می‌شود. برای یک کندل و یک جهت، چند سطح شکسته‌شده چندبار شمرده نمی‌شوند.
- `engines/supply_demand.py`: demand از محدوده کندل Swing Low و supply از محدوده کندل Swing High ساخته می‌شود؛ timestamp تشکیل و تأیید نگه داشته می‌شود.
- retest/mitigation فقط از کندل بعد از Swing confirmation بررسی می‌شود؛ لمس قبل از تأیید نمی‌تواند zone را مصرف کند.
- تست‌های sweep صعودی/نزولی، wick-only بدون reclaim، تأیید زمانی، retest و runner compatibility اضافه شده‌اند.
- GitHub Actions run #237 روی commit `a5a38a82b8496158a0a613c88f15694e9faaceed`: **success — 161 passed**. لینک: https://github.com/saeidroo/Sang/actions/runs/46751947854

## یکپارچه‌سازی داخلی مغز و نمره‌دهی گروهی (CI در انتظار)
- `registry.py` فهرست پیش‌فرض ۱۱ موتور مستقل را می‌سازد؛ هر اجرای تحلیل instance تازه دریافت می‌کند.
- `run_analysis(request)` اکنون registry پیش‌فرض را اجرا می‌کند؛ ارسال صریح `engines=[]` همچنان راه خاموش‌کردن همه موتور‌ها برای تست است.
- `scoring.py` موتورهای هم‌بسته را در گروه‌های structure، flow و zones با سقف وزن گروهی تجمیع می‌کند؛ سایر موتورها گروه مستقل دارند.
- coverage نیز پس از group cap محاسبه می‌شود و abstention در همان گروه سهم coverage را کاهش می‌دهد؛ abstain به صفر امتیاز تبدیل نمی‌شود.
- وزن، score و پارامترهای threshold از نظر عددی/finite بررسی می‌شوند؛ وزن bool یا غیرعددی معتبر نیست.
- تست‌های group cap، abstention coverage، وزن نامعتبر و اجرای registry پیش‌فرض اضافه شده‌اند.
- GitHub Actions run #253 روی commit `28974b7024471745ceacfb6d1653b229579c7b49`: **success — 165 passed**. لینک: https://github.com/saeidroo/Sang/actions/runs/46752471214

## تغییر جدید — Multi-Timeframe alignment (پیاده‌سازی اولیه؛ CI در انتظار)
- `mtf.py` یک base timeframe و چند higher timeframe را جداگانه با registry مستقل تحلیل می‌کند.
- هر higher timeframe به cutoff برابر کمینه `base.as_of_ms` و snapshot خود منبع محدود می‌شود؛ کندل‌های باز/آینده حذف و تعدادشان warning می‌شود.
- timeframe نامعتبر، تایم‌فریم هم‌سطح/پایین‌تر، نماد متفاوت، duplicate timeframe و snapshot بدون کندل بسته با warning جداگانه کنار گذاشته می‌شوند؛ خطای یک higher timeframe کل درخواست را مسموم نمی‌کند.
- رأی نهایی فقط از snapshotهایی می‌آید که هر دو long_score و short_score معتبر دارند؛ حداقل دو timeframe معتبر لازم است و coverage شفاف گزارش می‌شود.
- خروجی قابلیت تبدیل به EngineResult دارد، اما به‌صورت خودکار به default registry اضافه نشده؛ ورودی چندتایم‌فریمی باید صریحاً به آن داده شود.
- تست‌های cutoff زمانی، حذف 25 کندل آینده، رد timeframe پایین‌تر/نماد متفاوت، abstention و قرارداد EngineResult اضافه شده‌اند.
- GitHub Actions run #267 روی commit `744d159ec0669dffd94fbe2e5e2fbd748ef936ac`: **success — 170 passed**. لینک: https://github.com/saeidroo/Sang/actions/runs/46752898059

## تغییر جدید — Scenario & Structural Invalidation (CI در انتظار)
- `scenario.py` فقط پس از رأی VALID و جهت قطعی LONG/SHORT از MTF سناریو می‌سازد؛ NEUTRAL/UNAVAILABLE به abstain منتهی می‌شود.
- entry reference آخرین close بسته است؛ سفارش یا دستور معامله صادر نمی‌شود.
- invalidation از آخرین swing مخالفِ تأییدشده می‌آید؛ buffer اختیاری ATR است. اگر ATR آماده نباشد مقایسه دقیق با warning انجام می‌شود.
- target فقط از swing تأییدشده واقعی در سمت هدف انتخاب می‌شود؛ اگر سطحی موجود نباشد target و R/R خالی می‌مانند و سطح ساختگی تولید نمی‌شود.
- snapshot پایه باید با ورودی سناریو از نظر symbol/timeframe/as_of/candles یکسان باشد؛ snapshotهای آینده یا ناسازگار در حمایت زمانی حساب نمی‌شوند.
- تست LONG/SHORT، neutral abstention، snapshot mismatch، future timeframe، نبود swing و پذیرش candle batch معیوب با حفظ داده سالم اضافه شده است.
- GitHub Actions run #282 روی commit `e338488e425b679349dab213573cac9bc176fa01`: **success — 177 passed**. لینک: https://github.com/saeidroo/Sang/actions/runs/46755599895

## تغییر جدید — Scenario Outcome Monitor (CI در انتظار)
- `TechnicalScenario` اکنون symbol، timeframe و زمان ایجاد سناریو را نگه می‌دارد.
- `scenario_monitor.py` فقط کندل‌های بسته‌شده بعد از `created_at_ms` را ارزیابی می‌کند.
- وضعیت‌ها: ACTIVE، INVALIDATED، TARGET_REACHED، EXPIRED و AMBIGUOUS.
- اگر target و invalidation در یک کندل لمس شوند، نتیجه AMBIGUOUS است؛ چون OHLC ترتیب درون‌کندلی را نشان نمی‌دهد.
- expiry پس از تعداد کندل قابل‌تنظیم رخ می‌دهد و کندل‌های بعد از پنجره expiry برای تصمیم قبلی دیده نمی‌شوند.
- قبل از پایش، symbol/timeframe، قیمت‌ها، جهت target/invalidation و فاصله ریسک اعتبارسنجی می‌شوند.
- تست‌های LONG/SHORT، target، invalidation، ambiguity، expiry، active، market mismatch و حذف کندل آینده اضافه شده‌اند. CI این مرحله هنوز دریافت نشده است.

## تغییر جدید — Historical Evaluation Framework (CI در انتظار)
- `historical_eval.py` روی داده تاریخی پاک‌سازی‌شده، در هر نقطه فقط prefix تا آخرین کندل بسته را به `run_analysis` می‌دهد؛ بنابراین کندل‌های بعدی هنگام تولید سیگنال قابل مشاهده نیستند.
- ورود در open کندل بعدی و خروج در close افق ثابت انجام می‌شود؛ معاملات هم‌پوشان مجاز نیستند تا نمونه‌ها مستقل‌تر باشند.
- هزینه fee و slippage برای هر دو سمت ورود/خروج کسر می‌شود.
- LONG/SHORT، تعداد candidateها، abstention/neutral/unavailable، coverage، win rate، average net return/expectancy، profit factor و max drawdown توالی معاملات گزارش می‌شوند.
- SHA-256 سری کندل‌های پاک‌سازی‌شده برای شناسایی دقیق ورودی گزارش می‌شود؛ هیچ نتیجه‌ای بدون دیتاست واقعی و provenance معتبر به SOL/ICP نسبت داده نمی‌شود.
- تست‌های جلوگیری از look-ahead، ورود/خروج، هزینه، abstention، عدم هم‌پوشانی، hash تکرارپذیر و اعتبارسنجی config اضافه شده‌اند.
- GitHub Actions run #316 روی commit `c96c9841b1840775b8746de404d6ceb98933b4f0`: **success — 192 passed**. لینک: https://github.com/saeidroo/Sang/actions/runs/46756532000
- اجرای اول 191 passed و یک failure داشت که فقط انتظار اشتباه تست درباره تعداد معاملات غیرهم‌پوشان بود؛ تست اصلاح شد و اجرای بعدی 192/192 سبز شد.

## آخرین CI تأییدشده
- Run #213، commit `2e0bab02c736ffa52ef0f48db4b8fd2b6455092c`: **success — 142 passed**؛ شامل Trend، Momentum، Ichimoku، Volatility و Volume.
- لینک: https://github.com/saeidroo/Sang/actions/runs/46751137679

## CIهای مراحل قبلی
- آخرین CI تأییدشده پیش از Trend/Momentum
- GitHub Actions run #177، commit `358e71a0645116820d7930d38fc2d35372c830cf`: **success — 119 passed**.
- لینک: https://github.com/saeidroo/Sang/actions/runs/46740313211
- این نتیجه فقط کد پیش از افزودن Trend/Momentum را پوشش می‌دهد.

## زیرساخت داده و موتورهای قبلی
- پذیرش منعطف batch: کندل باز/آینده و ردیف خراب جدا می‌شوند؛ داده نامرتب مرتب می‌شود؛ duplicateهای یکسان ادغام و duplicateهای متعارض/هم‌پوشان حذف می‌شوند؛ gap هشدار می‌گیرد.
- آداپتور آفلاین استاندارد OHLCV با timezone-aware ISO-8601/datetime و واحد صریح timestamp عددی s/ms.
- close_time از timeframe حدس زده نمی‌شود؛ هیچ شبکه، صرافی، داده زنده یا اتصال به برنامه اصلی وجود ندارد.
- UTC timestamp normalizer، True Range/Wilder ATR، Shared Feature Context و Swing causal detector پیاده‌سازی شده‌اند.
- Market Structure و BOS/CHOCH نسخه اولیه پیاده‌سازی شده‌اند؛ کالیبراسیون تاریخی SOL/ICP هنوز انجام نشده است.

## کارهای باز
- اجرای CI و اصلاح هر شکست در Trend/Momentum.
- Ichimoku، سپس Volatility و Volume.
- lineage/cache و تزریق Feature Context به موتورهای مصرف‌کننده.
- property-based گسترده Swing و کالیبراسیون Market Structure/BOS/CHOCH/Trend/Momentum.
- FVG، Order Block، Liquidity Sweep و Supply/Demand.
- SOL/ICP تاریخی، walk-forward و out-of-sample.
- score aggregation نهایی با group caps، کنترل هم‌بستگی، coverage و calibration.
- هیچ موتور directional کالیبره‌شده و تأییدشده برای استفاده معاملاتی وجود ندارد.

## محدودیت‌های ثابت
- TechnicalBrain مستقل است و به TradingSignalAIPro، Radar یا Genesis در زمان اجرا متصل نیست.
- فعلاً فقط داده تاریخی/آفلاین؛ بدون داده زنده و بدون سفارش.
- PR #11 Draft می‌ماند و بدون اجازه صریح merge نمی‌شود.
