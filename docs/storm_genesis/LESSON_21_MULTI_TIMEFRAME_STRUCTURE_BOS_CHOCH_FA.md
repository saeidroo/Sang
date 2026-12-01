# درس ۲۱ — ساختار چندتایم‌فریمی، شکست ساختار و تغییر کاراکتر

وضعیت این دور: کد و اتصال runner بازبینی و تکمیل شد؛ آزمون fixtureهای چندتایم‌فریمی به‌روزرسانی شد؛ آزمون آرشیو واقعی BTCUSDT به GitHub Actions افزوده شد و نتیجهٔ نهایی آن پس از اجرای CI ثبت خواهد شد.

## ۱. قرارداد کد و خروجی

کد تحلیل:
- backend/learning/storm_genesis_research.py
- تابع analyze_multi_timeframe_structure(...)
- تابع runner: run_lessons_21_to_24(...)

ورودی هر تایم‌فریم باید شامل این اطلاعات باشد:
- timeframe_id و interval_ms منطبق؛
- instrument_id، quote_currency، venue_id و instrument_type؛
- source_id؛
- observed_at_ms و available_at_ms؛
- availability_semantics صریح؛
- کندل‌های بسته‌شده با OHLCV و زمان باز/بسته و زمان در دسترس شدن.

تایم‌فریم‌های با interval یکسان، حتی اگر نامشان متفاوت باشد (مثل 1h و 60m)، دو بازهٔ مستقل محسوب نمی‌شوند. ترکیب Spot با Perpetual یا ترکیب Venueهای متفاوت در یک بستهٔ ساختار ممنوع است.

## ۲. اصلاحات کد در این مرحله

- هویت هر تایم‌فریم اکنون venue و نوع ابزار را نیز کنترل می‌کند؛ BTCUSDT Spot با BTCUSDT Perpetual یک بازار واحد فرض نمی‌شود.
- اگر metadata منبع، بازار یا semantics زمان در دسترس بودن مفقود باشد، درس دادهٔ معتبر اعلام نمی‌کند.
- برای هر Swing High/Low علاوه بر زمان خود Pivot، زمان تأیید Pivot (confirmed_at_ms) ثبت می‌شود؛ این زمان پس از بسته‌شدن right bars است.
- BOS/CHoCH فقط از Pivot تأییدشده و کندل بسته‌شده استخراج می‌شود.
- gap، کندل باز/آینده، زمان نامعتبر یا timeframe تکراری باعث partial/invalid می‌شود؛ هیچ کندلی برای پرکردن شکاف ساخته نمی‌شود.
- جهت بازار (market_bias) از سمت نامزد (candidate_side) جداست. بدون long/short صریح، stance جهت‌دار ساخته نمی‌شود.

## ۳. منابع داده و مسیر جایگزین

تابع جدید fetch_historical_multi_timeframe_structure(...) در
backend/learning/storm_genesis_historical_sources.py

منابع قابل تلاش برای کندل تاریخی:
1. **Binance Vision** — آرشیو ماهانهٔ Spot یا USD-M Futures همراه SHA-256 sidecar رسمی؛
2. **Bybit V5** — endpoint تاریخچه با start/end صریح و صفحه‌بندی؛
3. **OKX V5** — تاریخچهٔ کندل‌های تأییدشده با instrument ID مشخص.

قانون مهم: برای ساخت یک بستهٔ چندتایم‌فریمی، همهٔ تایم‌فریم‌ها از یک provider/venue انتخاب می‌شوند. اگر یک تایم‌فریم از Binance در دسترس نباشد، کل بسته برای Bybit دوباره امتحان می‌شود؛ 15m از یک صرافی با 1h از صرافی دیگر مخلوط نمی‌شود. اگر هیچ provider بستهٔ کامل ندهد، بهترین بستهٔ تک‌منبعی با وضعیت partial برمی‌گردد و رأی معتبر تولید نمی‌شود.

نگاشت intervalهای ثابت از 1m تا 1w ثبت شده است. ماه تقویمی 1M به علت طول متغیر پشتیبانی نمی‌شود.

### محدودیت timestamp آرشیو

در Binance، زمان close آرشیو inclusive است و پیش از ورود به درس به مرز exclusive تبدیل می‌شود. در آرشیو تاریخی، زمان واقعی اولین انتشار/دریافت هر کندل در دسترس نیست؛ بنابراین این adapter برای replay از bar_close_time_proxy استفاده می‌کند. این فرض در خروجی آشکار است و نباید با receipt timestamp واقعی اشتباه گرفته شود. برای دادهٔ زندهٔ آینده باید adapter مقدار واقعی provider-observed را ارائه کند؛ در وضعیت فعلی دادهٔ زنده فعال نیست.

## ۴. اتصال به مغز Genesis

اتصال برقرار است:
- build_genesis_historical_payload(..., research_payload=...) اکنون بستهٔ درس ۲۱ را بدون بازنویسی یا حدس‌زدن به payload اصلی اضافه می‌کند.
- replay_genesis_historical_payload(...) همان run_full_genesis_evidence را اجرا می‌کند.
- خروجی درس ۲۱ در lesson_21_to_24.lessons["21"] قرار می‌گیرد.
- نتیجه با source_ids، evidence_ids و timestamp به registry تجمیع شواهد درس ۲۵ می‌رسد.
- Lesson 21 به‌تنهایی حق تغییر Radar، صدور سفارش یا فعال‌کردن معامله ندارد.

## ۵. نمره‌دهی

درس ۲۱ در نسخهٔ فعلی **شاهد جهت‌دار** تولید می‌کند:
- market_bias: bullish / bearish / neutral / unknown
- stance: supports / contradicts / neutral / unknown

اما score عددی ۱ تا ۱۰ تولید نمی‌کند. تبدیل stance به ۲، ۵، ۸ یا هر عدد دیگر بدون تعریف شدت، کالیبراسیون و آزمون خارج از نمونه ساختگی خواهد بود. خروجی stance به اجماع سایر درس‌ها متصل است، ولی نمرهٔ نهایی Genesis تا وقتی درس‌های نمره‌دار دادهٔ عددی معتبر ندهند و دروازه‌های کالیبراسیون/Walk-forward پاس نشوند، null و verdict برابر UNKNOWN می‌ماند. نمرهٔ کیفیت پیاده‌سازی درس نیز با نمرهٔ بازار BTC/SOL/ICP متفاوت است.

## ۶. آزمون پذیرش با یک ارز واقعی

آزمون مستقل تاریخی برای BTCUSDT در GitHub Actions افزوده شد:
- منبع: Binance Spot monthly archives با checksum رسمی؛
- تاریخ داده: مارس ۲۰۲۴؛
- برش تصمیم: ۱ آوریل ۲۰۲۴، ساعت ۰۰:۰۰ UTC؛
- تایم‌فریم‌ها: 15m، 1h و 4h؛
- مسیر آزمون: archive → Lesson 21 → full Genesis runner → consensus registry.

معیار قبولی:
- هر سه timeframe معتبر و بدون gap داخلی؛
- همهٔ کندل‌ها بسته و در زمان برش قابل استفاده؛
- source identity و provenance در registry حفظ شود؛
- Lesson 21 در registry درس ۲۵ با time_valid=True ثبت شود؛
- score ساختگی تولید نشود؛
- SHADOW_ONLY، عدم تغییر Radar و منع سفارش واقعی برقرار بمانند.

فایل تست:
tests/test_storm_genesis_lesson21_historical.py

Workflow:
.github/workflows/storm-genesis-lesson21-multitimeframe-historical.yml

## ۷. وضعیت نهایی این دور

- [x] بازبینی تابع و قرارداد ورودی Lesson 21
- [x] کنترل venue و instrument type
- [x] ثبت زمان تأیید Pivot و قاعدهٔ right bars
- [x] fallback سه منبع تاریخی بدون ترکیب venueها
- [x] تبدیل close-time inclusive به exclusive
- [x] bridge به payload builder و runner اصلی
- [x] تست‌های unit برای هویت بازار، semantics زمان، fallback و pivot confirmation
- [x] تست تاریخی واقعی BTCUSDT به CI اضافه شد
- [ ] نتیجهٔ CI تاریخی این نسخه و رفع خطاهای احتمالی
- [ ] grade کیفیت پیاده‌سازی درس پس از دریافت همهٔ نتایج واقعی CI
- [ ] score عددی بازار: هنوز فعال نیست؛ نیازمند تعریف و اعتبارسنجی مستقل است

هیچ دادهٔ زنده، WebSocket، polling یا سفارش واقعی در این مرحله فعال نشده است.
