# درس ۲۲ — سلامت قیمت بین صرافی‌ها و تشخیص واگرایی بازار

وضعیت این تحویل: کد مقایسهٔ cross-venue، دریافت تاریخچهٔ L2 چندمنبعی، replay دفتر سفارش و آزمون BTCUSDT به شاخهٔ ممیزی اضافه شده‌اند. پذیرش نهایی فقط پس از موفقیت GitHub Actions و مشاهدهٔ حداقل دو venue قابل replay انجام می‌شود.

## ۱. نقش درس ۲۲

این درس بررسی می‌کند که مظنهٔ یک ابزار یکسان در چند صرافی مستقل، در یک برش زمانی هم‌زمان، از نظر قیمت میانی، spread و (برای مشتقه) mark/index سازگار است یا خیر.

این درس سیگنال مستقل جهت قیمت یا اثبات امکان آربیتراژ تولید نمی‌کند. خروجی آن evidence مربوط به سلامت/ریسک قیمت است که به اجماع Genesis تحویل می‌شود.

## ۲. هویت بازار و ورودی الزامی

هر snapshot باید این فیلدها را داشته باشد:
- venue_id، instrument_id و quote_currency؛
- instrument_type؛
- source_id؛
- timestamp_ms و available_at_ms؛
- bid و ask مثبت و متناهی؛
- settlement_currency برای مشتقه؛
- contract_id برای قرارداد سررسیددار.

هویت مقایسه شامل instrument، quote، instrument_type، settlement currency و contract ID است. BTCUSDT Spot هرگز با BTCUSDT Perpetual مقایسه نمی‌شود. قراردادهای سررسید متفاوت نیز یک ابزار واحد محسوب نمی‌شوند.

### تفاوت Spot و مشتقه

برای Spot، mark_price و index_price وجود ندارند و الزامی نیستند؛ در خروجی mark_index_required=false و mark_index_coverage=0 ثبت می‌شود.

برای Perpetual و Futures، mark_price و index_price باید از همان venue و همان برش زمانی بیایند. نبود آن‌ها در هر venue لازم باعث abstain/partial می‌شود؛ این داده‌ها از قیمت Spot حدس زده نمی‌شوند.

## ۳. محاسبات

- mid = bid + (ask - bid) / 2؛
- spread_bps = (ask - bid) / mid × 10,000؛
- mid_dispersion_bps = (maximum mid - minimum mid) / median mid × 10,000؛
- mark_index_deviation_bps = absolute(mark - index) / index × 10,000.

کنترل‌ها:
- حداقل تعداد venueها؛
- حداکثر سن هر snapshot؛
- حداکثر اختلاف timestamp بین venueها؛
- محدودیت dispersion و spread؛
- mark/index فقط در بازار مشتقه؛
- duplicate venue به‌صورت case-insensitive؛
- rejected/future/stale rowها به‌جای نادیده‌گرفتن به partial و unknown منتهی می‌شوند.

ردیف نامعتبر، timestamp آینده، تعارض هویت یا overflow هرگز با مقدار جایگزین پر نمی‌شود.

## ۴. منابع داده و مسیر جایگزین

تابع دریافت:
backend/learning/storm_genesis_historical_sources.py
- fetch_historical_cross_venue_orderbooks(...)

برای اولین پذیرش تاریخی BTCUSDT Spot، چهار venue در مسیر درخواست قرار گرفته‌اند:
1. Binance Spot — فایل تاریخی hourly orderbook؛
2. Bybit Spot — فایل تاریخی hourly orderbook؛
3. OKX Spot — فایل با شناسهٔ venue-specific مانند BTC-USDT؛
4. Bitget Spot — فایل تاریخی hourly orderbook.

هر venue به‌صورت مستقل دانلود می‌شود. خطای یک منبع مانع تلاش برای منابع بعدی نیست. فایل هر venue SHA-256 محلی، byte length، source_id، نماد فایل اصلی و شناسهٔ venue را دارد. حداقل دو venue باید با موفقیت replay شوند تا Lesson 22 بتواند available شود.

### محدودیت پوشش و زمان

CryptoHFTData دادهٔ تاریخی را به‌صورت فایل‌های Parquet ساعتی ارائه می‌کند. پوشش اولیهٔ چند venue از ۲۸ ژوئن ۲۰۲۵ آغاز شده و آغاز پوشش هر exchange/symbol می‌تواند متفاوت باشد. این مجموعه یک بازار کامل و بدون gap را تضمین نمی‌کند. فایل دانلودشده به‌تنهایی اثبات کامل بودن دفتر سفارش نیست.

دادهٔ تاریخی این آزمون از تاریخ ۲ سپتامبر ۲۰۲۶، ساعت ۱۲:۰۰ تا ۱۳:۰۰ UTC است. این داده پس از بسته‌شدن ساعت دانلود می‌شود و replay در ساعت ۱۳:۰۰ UTC انجام می‌گیرد. دادهٔ زنده، WebSocket، polling یا سفارش واقعی در این درس فعال نیست.

## ۵. بازسازی دفتر سفارش و قواعد sequence

کد:
backend/learning/storm_genesis_orderbook_replay.py
- replay_cross_venue_orderbook_file(...)

در این مرحله replay واقعی برای چهار Spot venue پیاده‌سازی شده است:
- Binance Spot: پیوند U/u؛ اولین delta باید lastUpdateId + 1 را پوشش دهد.
- Bybit Spot: پیوند u به u قبلی؛ seq بین نمادها cross-sequence است و به‌جای u استفاده نمی‌شود.
- OKX Spot: prevSeqId باید با seq قبلی برابر باشد؛ seq می‌تواند پس از maintenance rollback کند.
- Bitget Spot: pseq باید برابر seq قبلی باشد؛ مقدار seq لازم نیست دقیقاً یک واحد افزایش یابد.

تمام پیام‌ها به ترتیب ذخیره‌شده در Parquet پردازش می‌شوند؛ بر اساس event time مرتب‌سازی مجدد نمی‌شوند. دفتر سفارش بدون snapshot معتبر seed نمی‌شود. شکاف sequence، پیام malformed، دفتر crossed یا زمان دریافت آینده باعث می‌شود نتیجه available نباشد. پس از gap، quote قبلی نباید به‌عنوان وضعیت تازه معرفی شود.

محدودیت اعتماد: SHA-256 در این adapter برای تشخیص تغییر bytes در مسیر محلی ثبت می‌شود؛ این hash امضای رمزنگاری‌شدهٔ provider یا اثبات authenticity ناشر نیست. پوشش L2 نیز L3 یا نیت سفارش‌دهنده را اثبات نمی‌کند.

## ۶. اتصال به مغز Genesis و درس‌های دیگر

اتصال به runner موجود است:
- payload درس ۲۲ در research_payload.lesson_22_payload.snapshots و policy قرار می‌گیرد؛
- run_full_genesis_evidence، runner پژوهشی run_lessons_21_to_24 را اجرا می‌کند؛
- Lesson 22 در lesson_21_to_24.lessons["22"] ظاهر می‌شود؛
- source_ids، evidence_ids و timestamp در consensus.lesson_statuses["22"] نگهداری می‌شوند؛
- Lesson 25 و هماهنگ‌کننده‌های بعدی این شواهد را می‌بینند؛
- Lesson 22 حق تغییر ترتیب/رتبه/تعداد Radar یا صدور سفارش ندارد.

## ۷. نمره‌دهی

Lesson 22 stance evidence تولید می‌کند:
- supports: قیمت‌های چند venue در محدودهٔ policy هستند؛
- contradicts: شواهد معتبر dislocation یا spread/mark-index stress را نشان می‌دهند؛
- unknown: پوشش، زمان، هویت یا صحت sequence کافی نیست.

این درس در حال حاضر score عددی بازار ۱ تا ۱۰ تولید نمی‌کند. برای تبدیل کیفیت cross-venue به نمرهٔ عددی باید فرمول، دامنه، threshold و اعتبارسنجی مستقل تعریف شود؛ نمرهٔ ساختگی صادر نمی‌شود. خروجی numeric فعلی null است و genesis_score نیز تا زمانی که scoreهای قابل قبول و دروازهٔ calibration/OOS فراهم نباشند null می‌ماند.

## ۸. آزمون پذیرش

آزمون‌ها:
- tests/test_storm_genesis_research.py — هویت بازار، mark/index، stale/future، spread، dispersion و conflict؛
- tests/test_storm_genesis_historical_sources.py — fallback و ثبت provenance فایل‌های ساعتی؛
- tests/test_storm_genesis_orderbook_replay.py — snapshot/delta replay و sequence tests برای Binance، Bybit، OKX و Bitget؛
- tests/test_storm_genesis_lesson22_historical.py — دانلود و replay واقعی BTCUSDT، سپس اتصال به full Genesis runner و consensus registry.

Workflow:
.github/workflows/storm-genesis-lesson22-cross-venue-historical.yml

معیار قبولی real replay:
- حداقل دو venue مستقل؛
- هر دفتر با snapshot و native sequence پیوسته؛
- زمان event و available point-in-time؛
- هویت Spot یکسان و quote یکسان؛
- نتیجهٔ Lesson22 در registry دارای status=available، time_valid و source identity معتبر؛
- SHADOW_ONLY، بدون Radar mutation و بدون real orders؛
- numeric market score ساختگی تولید نشود.

## ۹. وضعیت نهایی

- [x] تعریف هویت مقایسه و جداسازی Spot/Perpetual/dated futures در analyzer
- [x] الزام mark/index فقط برای مشتقه
- [x] دریافت چندمنبعی BTCUSDT Spot از Binance، Bybit، OKX و Bitget
- [x] replay native sequence برای چهار venue فوق
- [x] تست‌های synthetic snapshot/delta و fail-closed gap
- [x] اتصال Lesson22 به registry اجماع Genesis
- [ ] اجرای نهایی CI و real archive replay روی commit نهایی
- [ ] ثبت curriculum implementation grade بعد از CI موفق
- [ ] score عددی بازار: عمداً فعال نشده؛ نیازمند فرمول اعتبارسنجی‌شده و تست خارج از نمونه

