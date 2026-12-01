# گزارش وضعیت توسعه مستقل TechnicalBrain

تاریخ: 2026-12-01

## آخرین تغییر — BOS / CHOCH (تأییدشده با CI)
- موتور `engines/bos_choch.py` شکست ساختاری را فقط با close کندل و بعد از تأیید Swing می‌سنجد؛ عبور wick-only رأی نمی‌گیرد.
- شکست هم‌جهت با آخرین bias معتبر ساختار BOS و شکست خلاف آن CHOCH است؛ اگر bias قبلی موجود نباشد، BREAKOUT گزارش می‌شود.
- ATR buffer پیش‌فرض 0.05 ATR است؛ در warm-up یا ATR صفر، مقایسه دقیق همراه warning انجام می‌شود.
- timestamp تشکیل/تأیید Swing و timestamp تأیید StructureLabel با کندل متناظر تطبیق داده می‌شوند؛ برچسب نامعتبر/آینده نادیده گرفته می‌شود.
- اگر یک کندل چند سطح هم‌جهت را بشکند، فقط نزدیک‌ترین سطح به‌عنوان شاهد نگه داشته می‌شود تا یک حرکت چندبار شمرده نشود.
- تست‌های BOS، CHOCH، BREAKOUT، wick-only، شکست پیش از confirmation، ATR buffer، fallback، alignment، deduplication و end-to-end با Swing/MarketStructure واقعی اضافه شدند.
- GitHub Actions run #177 روی commit `358e71a0645116820d7930d38fc2d35372c830cf`: **success — 119 passed**.
- لینک CI: https://github.com/saeidroo/Sang/actions/runs/46740313211

## زیرساخت داده تأییدشده
- پذیرش منعطف batch: کندل باز/آینده و ردیف خراب جدا می‌شوند؛ داده نامرتب مرتب می‌شود؛ duplicateهای یکسان ادغام و duplicateهای متعارض/هم‌پوشان حذف می‌شوند؛ gap هشدار می‌گیرد.
- آداپتور آفلاین استاندارد OHLCV با timezone-aware ISO-8601/datetime و واحد صریح timestamp عددی s/ms.
- close_time از timeframe حدس زده نمی‌شود؛ هیچ شبکه، صرافی، داده زنده یا اتصال به برنامه اصلی وجود ندارد.
- UTC timestamp normalizer، True Range/Wilder ATR، Shared Feature Context و Swing causal detector پیاده‌سازی شده‌اند.
- آداپتور OHLCV و پذیرش منعطف قبلاً در run #135 با **94 passed** تأیید شدند.

## کارهای باز
- اتصال source adapterها به timestamp normalizer و تعریف مرز کندل از منبع واقعی.
- lineage/cache و تزریق Feature Context به موتورهای مصرف‌کننده.
- Market Structure و BOS/CHOCH؛ سپس Trend/Momentum و سایر موتورها.
- SOL/ICP تاریخی، walk-forward و out-of-sample.
- هیچ موتور directional production هنوز کامل نیست؛ امتیاز نهایی LONG/SHORT هنوز آماده استفاده معاملاتی نیست.

## محدودیت‌های ثابت
- TechnicalBrain مستقل است و به TradingSignalAIPro، Radar یا Genesis در زمان اجرا متصل نیست.
- فعلاً فقط داده تاریخی/آفلاین؛ بدون داده زنده و بدون سفارش.
- PR #11 Draft می‌ماند و بدون اجازه صریح merge نمی‌شود.

---

## انجام‌شده در مراحل قبلی
- Swing detector causal و سخت‌سازی outside-bar، پنجره نامتقارن، پایداری pivotهای تأییدشده و ورودی نامعتبر.
- Shared Feature Context: simple/log returns، rolling volatility، relative volume و ATR fraction با هم‌ترازی زمانی و warm-up صریح.
- UTC timestamp normalizer با timezone و واحد عددی صریح.
- True Range و Wilder ATR با warm-up و هم‌ترازی زمانی.
- گزارش gap و هشدارهای کیفیت داده.
- ممیزی منبع ۱۵‌بخشی در `reports/SOURCE_AUDIT_15_MODULES.md`.

## کارهای باز
- تأیید CI روی commit جدید و اصلاح هر شکست.
- اتصال source adapterها به timestamp normalizer و تعریف مرز کندل از منبع واقعی.
- lineage/cache و تزریق Feature Context به موتورهای مصرف‌کننده.
- Market Structure و BOS/CHOCH؛ سپس Trend/Momentum و سایر موتورها.
- SOL/ICP تاریخی، walk-forward و out-of-sample.
- هیچ موتور directional production هنوز کامل نیست؛ امتیاز نهایی LONG/SHORT هنوز آماده استفاده معاملاتی نیست.

## محدودیت‌های ثابت
- TechnicalBrain مستقل است و به TradingSignalAIPro، Radar یا Genesis در زمان اجرا متصل نیست.
- فعلاً فقط داده تاریخی/آفلاین؛ بدون داده زنده و بدون سفارش.
- PR #11 Draft می‌ماند و بدون اجازه صریح merge نمی‌شود.

---

# گزارش وضعیت توسعه مستقل TechnicalBrain

تاریخ: 2026-12-01

## انجام‌شده
- Swing edge tests پس از اصلاح fixture نامعتبر خارج‌برگشتی؛ outside-bar دارای OHLC معتبر، پنجره نامتقارن، پایداری causal و مجموعه کندل None تست شدند.
- اجرای GitHub Actions run شماره 86 روی commit `aabd4ee2e6ef1275cdebf0987ac55e1d853be897`: **success — 80 passed**.
- Swing hardening: خطای candle collection نامعتبر دیگر باعث crash در محاسبه available_candles نمی‌شود.
- تست outside-bar که هم‌زمان swing high و low می‌سازد، پنجره نامتقارن تأیید، پایداری pivotهای تأییدشده پس از افزودن آینده و مجموعه کندل None اضافه شد.
- Shared Feature Context در `engines/context.py`: simple return، log return، rolling standard deviation از log return، relative volume و ATR fraction.
- Relative Volume از میانگین N کندل قبلی محاسبه می‌شود و حجم کندل جاری وارد baseline خودش نمی‌شود؛ baseline صفر به‌جای عدد جعلی None و warning می‌دهد.
- تمام feature arrayها با close timestamp کندل هم‌ترازند؛ warm-up با None است و هیچ feature در t از کندل آینده استفاده نمی‌کند.
- آزمون‌های عدم look-ahead، scale invariance، warm-up، zero-volume baseline و gap-warning propagation اضافه شد.
- GitHub Actions run شماره 75 روی commit `f976f917f7ad3f060f99b711ab16e95d489c6d47`: **success — 76 passed** (نسخه پیش از hardening نهایی Swing).
- ابزار مستقل timestamp normalization در `timestamp.py`: ISO-8601 دارای Z/offset و datetime آگاه از timezone را به UTC epoch milliseconds تبدیل می‌کند.
- timestamp عددی فقط با `numeric_unit=s|ms` پذیرفته می‌شود؛ زمان بدون timezone، عدد مبهم، bool، float و دقت زیر میلی‌ثانیه رد می‌شوند.
- تست‌های UTC/offset equivalence، datetime aware/naive، واحد ثانیه/میلی‌ثانیه و ورودی‌های نامعتبر اضافه شد.
- GitHub Actions run شماره 65 روی commit `86defd4243619830f389e52ea0d87e56e9003ea8`: **success — 62 passed**.
- تشخیص gap بر اساس فاصله open-time در تایم‌فریم‌های ثابت ثانیه/دقیقه/ساعت/روز/هفته؛ gap و interval کوتاه/نامنظم به‌صورت warning گزارش می‌شود.
- هشدارهای کیفیت داده از validator به Swing، Normalization و BrainResult نهایی منتقل می‌شوند؛ gap پنهان یا بی‌صدا اصلاح نمی‌شود.
- تایم‌فریم تقویمی ماهانه مثل `1M` عمداً با 30 روز تقریب زده نمی‌شود و هشدار unsupported می‌دهد.
- اجرای ایزوله آخرین مجموعه تست بازسازی‌شده: **46 passed**.
- GitHub Actions run شماره 58 روی commit `b8ea7e71b9df4a11a6bf6a90d5ec968b1db3ba01`: **success — 46 passed**.
- CI آخرین commit شاخه اکنون تأیید شده است؛ لینک اجرا: https://github.com/saeidroo/Sang/actions/runs/46734409864.
- سخت‌سازی validate_request: timestamp باید integer واقعی باشد؛ open/close time باید مرتب باشد؛ کندل‌های هم‌پوشان، OHLCV بولی، قیمت غیرمثبت و رکورد ناقص رد می‌شوند.
- 39 تست در بازسازی ایزوله فعلی (شامل Swing، scoring، runner، normalization و validation سخت‌گیرانه) موفق شدند.
- موتور مستقل نرمال‌سازی True Range / Wilder ATR در `engines/normalization.py`.
- هم‌ترازی خروجی‌ها با close timestamp هر کندل؛ warm-up با `None` و وضعیت ABSTAIN، نه مقدار صفر.
- محاسبه ATR با seed میانگین TRهای اولیه و سپس هموارسازی Wilder؛ ATR/close به‌عنوان ویژگی بدون‌بُعد.
- کنترل دوره ATR، داده آینده/باز، قیمت غیرمثبت و آزمون عدم look-ahead.
- 13 تست اختصاصی نرمال‌سازی در اجرای ایزوله موفق شدند.
- اسکلت مستقل Python و قراردادهای اولیه در شاخه اختصاصی.
- Swing detector اولیه با ثبت زمان تشکیل و زمان تأیید pivot.
- سیاست strict extrema برای حذف plateauهای مبهم.
- کنترل اعتبار ورودی با validate_request پیش از استخراج pivot.
- 8 تست اختصاصی Swing؛ اجرا در محیط ایزوله: **8 passed**.
- کل مجموعه تست فعلی پروژه (9 تست پایه + 8 تست Swing) با بازسازی فایل‌های ثبت‌شده در GitHub در محیط ایزوله اجرا شد: **17 passed**.
- این اجرای محلی/ایزوله جایگزین CI نیست.

## CI
- GitHub Actions run شماره 28 برای commit `396ef06763b4d83241161d082de41f121cb3a6cc` با نتیجه **success**؛ اجرای واقعی `pytest`: **30 passed** (نسخه ATR پیش از سخت‌سازی نهایی validation).
- پس از سخت‌سازی validation، اجرای ایزوله بازسازی‌شده از فایل‌های شاخه: **39 passed**.
- GitHub Actions run شماره 86 روی commit `aabd4ee2e6ef1275cdebf0987ac55e1d853be897`: **success — 80 passed**؛ آخرین کد اجرایی و تست‌ها سبز هستند.

## یافته‌های ممیزی منبع ۱۵‌بخشی
گزارش تفصیلی در `reports/SOURCE_AUDIT_15_MODULES.md` ثبت شده است.
نواقص قطعی مهم:
- دو امضای تابع Swing در متن منبع از نظر نحوی خراب‌اند.
- Swing High فاقد index است.
- زمان تشکیل/تأیید pivot جدا نیست.
- FVG filled کل تاریخچه، از جمله کندل‌های پیش از تشکیل را می‌بیند.
- OB retest کندل‌های پیش از تشکیل را نیز بررسی می‌کند.
- Liquidity sweep فقط عبور high/low را می‌سنجد و close برگشتی را نمی‌خواهد.
- Ichimoku warm-up را در مسیر analyze اعمال نمی‌کند و رأی bearish متقارن ندارد.
- Facade قدیمی short_score ثابت 20 دارد.
- Radar response ناقص است و main.py قطع‌شده است.

## محدودیت‌های فعلی
- Swing فقط استخراج‌کننده pivot است و هنوز به رأی‌دهنده جهت‌دار تبدیل نشده؛ این تصمیم عمدی است.
- property-based گسترده و integration contract Swing با Market Structure هنوز باقی است.
- Context مشترک ساخته شده، اما هنوز به‌صورت dependency injection به Swing و موتورهای directional آینده متصل نشده است.
- timestamp normalizer آماده است؛ source adapter واقعی هنوز آن را فراخوانی نمی‌کند.
- هیچ موتور directional production هنوز کامل نشده است؛ Context فقط feature استخراج می‌کند و LONG/SHORT رأی نمی‌دهد.
- تست SOL/ICP تاریخی واقعی، walk-forward و OOS انجام نشده است.
- هیچ داده زنده، سفارش یا اتصال به برنامه اصلی وجود ندارد.

## پذیرش مرحله
- نرمال‌سازی TR/ATR: پیاده‌سازی اولیه و CI با 30 تست موفق؛ بازبینی مستقل فرمول/لبه‌ها و اتصال context به موتورهای بعدی همچنان باز است.
- مرحله Swing فقط پس از تست‌های تکمیلی و integration با Structure پذیرفته خواهد شد.
