# گزارش وضعیت رسمی TechnicalBrain

تاریخ بازبینی: 2026-12-01
شاخه: `technicalbrain/standalone-foundation`
PR: #11 — Draft و باز، ادغام‌نشده

## وضعیت اجرایی تأییدشده

- مغز مستقل است؛ هیچ اتصال اجرایی به TradingSignalAIPro، Radar یا Storm Genesis ندارد.
- ورودی فعلی فقط OHLCV تاریخی/آفلاین است؛ شبکه، داده زنده و سفارش معاملاتی فعال نیست.
- ثبت پیش‌فرض در `src/technical_brain/registry.py` دقیقاً **۱۱ موتور** می‌سازد:
  1. Market Structure
  2. BOS / CHOCH
  3. Trend
  4. Momentum
  5. Ichimoku
  6. Volatility
  7. Volume
  8. FVG
  9. Order Block
  10. Liquidity Sweep
  11. Supply / Demand
- Swing موتور رأی‌دهنده مستقل نیست؛ ابزار ساختاری مورد استفاده چند موتور است.
- Runner، آماده‌سازی منعطف batch، تجمیع LONG/SHORT و گزارش abstention/error پیاده‌سازی شده‌اند.
- MTF، Scenario، Scenario Outcome Monitor و Historical Evaluation Framework پیاده‌سازی شده‌اند؛ MTF و Scenario در default registry به‌عنوان موتور دوازدهم اضافه نشده‌اند و ورودی مستقل/صریح دارند.

## آخرین آزمون نرم‌افزاری

GitHub Actions run #344 در 2026-12-01 UTC — آخرین اجرای تأییدشده برای اصلاح FVG

- GitHub Actions run #318: **موفق — ۱۹۲ تست عبور کرده‌اند**. لینک: https://github.com/saeidroo/Sang/actions/runs/46756618749
- پس از اصلاح FVG، run #344 روی commit `cf04ed8b8eefccfb3e667c0384dba7288181bb9a` موفق شد: **۱۹۵ تست عبور کرده‌اند**. لینک: https://github.com/saeidroo/Sang/actions/runs/46759712810
- اصلاح FVG: تماس دقیق قیمت با مرز ناحیه اکنون touch محسوب می‌شود؛ لمس مرز به‌تنهایی fill محسوب نمی‌شود. دو تست رگرسیون bullish و bearish اضافه شد.
- اصلاح ارزیاب تاریخی: سیگنال صادرشده در close کندل خروج دیگر بی‌دلیل حذف نمی‌شود؛ ورود آن از open کندل بعدی است و با معامله قبلی هم‌پوشانی ندارد.
- اصلاح پایش سناریو: اگر زمان ساخت سناریو از as_of داده پایش جلوتر باشد، به‌جای ACTIVE گمراه‌کننده، ERROR با علت صریح برمی‌گردد. تست رگرسیون اضافه شد و run #335 روی commit `fc82eebbdf136ec1b2671ce4cb2568e3c154d7e6` با **۱۹۳ تست موفق** پایان یافت. لینک: https://github.com/saeidroo/Sang/actions/runs/46758609268
- کد موتور ارزیابی تاریخی نیز در run #316 با ۱۹۲ تست موفق پوشش داده شده بود.
- این نتیجه فقط صحت قراردادها و رفتارهای تست‌شده نرم‌افزار را نشان می‌دهد؛ دقت پیش‌بینی یا سودآوری بازار را ثابت نمی‌کند.

## اجزای پیاده‌سازی‌شده

- قراردادهای Candle، AnalysisRequest، EngineResult و BrainResult.
- اعتبارسنجی OHLCV، timestamp، duplicate، overlap، gap و cutoff.
- آماده‌سازی منعطف: حفظ ردیف‌های سالم، جداسازی ردیف خراب/باز/آینده، مرتب‌سازی و هشداردهی.
- تبدیل timestamp صریح به UTC milliseconds و آداپتور استاندارد OHLCV آفلاین.
- True Range، Wilder ATR، Feature Context و Swing causal detector.
- ۱۱ موتور ثبت‌شده در فهرست بالا با تست‌های واحد و سازگاری runner.
- تجمیع امتیاز با سقف گروهی اولیه، امتیاز مستقل LONG/SHORT و coverage.
- MTF با cutoff زمانی، ساخت سناریو و invalidation ساختاری.
- پایش نتیجه سناریو با وضعیت‌های ACTIVE، INVALIDATED، TARGET_REACHED، EXPIRED و AMBIGUOUS.
- ارزیاب تاریخی با prefix-only signal generation، ورود از open کندل بعد، خروج در افق ثابت، هزینه دوطرفه، عدم هم‌پوشانی و SHA-256 ورودی.

## موارد باز برای تکمیل و تحویل

1. ممیزی فرمول‌به‌فرمول تمام ۱۱ موتور و رفع هر ایراد اثبات‌شده؛ عبور تست به‌تنهایی تأیید کیفیت معاملاتی نیست.
2. تکمیل تطبیق ۱۵ ماژول منبع با ZIP مبنا و manifest قابل بازتولید.
3. lineage/cache و تزریق Feature Context مشترک به مصرف‌کنندگان مربوط.
4. property-based و تست‌های مرزی گسترده‌تر برای Swing و قراردادهای زمانی.
5. بازبینی کنترل هم‌بستگی، گروه‌بندی شواهد، coverage threshold و کالیبراسیون امتیاز.
6. اجرای ارزیابی روی داده واقعی SOL و ICP با منبع، checksum و provenance؛ هنوز نتیجه واقعی بازار ثبت نشده است.
7. walk-forward و out-of-sample و گزارش جداگانه LONG/SHORT، coverage، abstention، expectancy و drawdown.
8. Shadow logging، گزارش تکرارپذیری، بازبینی امنیتی و نسخه‌بندی.

## محدودیت‌های قطعی

- ۱۹۵ تست موفق به معنی ۱۹۵ معامله موفق یا اثبات سودآوری نیست.
- نمره فعلی heuristic و کالیبره‌نشده است؛ احتمال برد محسوب نمی‌شود.
- تا وقتی داده واقعی و آزمون out-of-sample نگذشته، مغز برای استفاده معاملاتی تأیید نشده است.
- هیچ قابلیت یا موتور جدیدی در این مرحله اضافه نمی‌شود؛ فقط ممیزی، اصلاح، تست و مستندسازی کد موجود انجام می‌شود.
- اتصال به برنامه اصلی فقط در انتهای کار و با اجازه صریح انجام می‌شود.
- PR #11 بدون اجازه صریح merge نمی‌شود.

## معیار بستن کار

هر مورد فقط وقتی کامل محسوب می‌شود که کد موجود بررسی شده باشد، تست مرتبط عبور کند و گزارش قابل بازبینی داشته باشد. وجود فایل یا عبور CI به‌تنهایی معیار تحویل نهایی نیست.


## ممیزی اخیر امتیازدهی و ساختار

- فایل‌های `scoring.py`، `registry.py`، `runner.py` و قراردادهای خروجی بازبینی شدند.
- دسته‌بندی پیش‌فرض ۱۱ موتور بررسی شد: Structure (Market Structure/BOS/Trend/Ichimoku)، Flow (Momentum/Volume)، Zones (FVG/Order Block/Supply-Demand) و شواهد مستقل Volatility و Liquidity.
- منطق سقف گروهی، coverage، حذف abstention از میانگین، اعتبارسنجی score/weight و تقارن محاسبه LONG/SHORT بررسی شد.
- در این بازبینی، ایراد قطعی در فرمول تجمیع فعلی اثبات نشد؛ بنابراین برای جلوگیری از تغییر بی‌دلیل، `scoring.py` دست‌کاری نشد.
- تست‌های موجود Market Structure و BOS/CHOCH شامل تأیید زمانی swing، رد شکست صرفاً wick، فیلتر ATR و جلوگیری از دوباره‌شماری شکست چند سطح در یک کندل هستند.
- مورد باز برای بررسی بعدی: اثر ماندگاری زمانی رویدادهای Liquidity Sweep و BOS بر امتیاز فعلی؛ پیش از تغییر باید با تعریف رفتار مورد انتظار و آزمون تاریخی تعیین تکلیف شود.
