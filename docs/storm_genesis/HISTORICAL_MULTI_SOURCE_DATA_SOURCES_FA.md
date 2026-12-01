# منابع تاریخی چندگانه برای Storm Genesis

**دامنه:** تأمین دادهٔ تاریخی برای درس‌های موجود ۱ تا ۲۰؛ بدون ساخت درس جدید، تغییر الگوریتم یا دست‌کاری نمره‌دهی.  
**حالت:** فقط تاریخچهٔ زمان‌دار و SHADOW_ONLY.

## قاعدهٔ دریافت
تمام فراخوانی‌های این لایه باید دارای start_ms، end_ms و observed_at_ms باشند. دادهٔ بعد از زمان مشاهده یا کندل باز پذیرفته نمی‌شود. هر صرافی/قرارداد در replay مستقل می‌ماند؛ کندل‌ها و حجم‌ها از چند venue با هم ترکیب نمی‌شوند. دادهٔ ناقص با وضعیت partial/insufficient باقی می‌ماند و هیچ کندل یا خبر ساختگی ساخته نمی‌شود.

## منابع قیمت و کندل
1. **Binance Vision** — آرشیوهای ماهانهٔ Spot و Futures. فایل ZIP و فایل .CHECKSUM با SHA-256 کنترل می‌شوند. timestamp دادهٔ Spot از ۱ ژانویهٔ ۲۰۲۵ ممکن است میکروثانیه باشد و نرمال‌سازی شده است. منبع اصلی replay آرشیوی.
2. **Bybit V5 Historical** — کندل‌های Spot/Linear/Inverse با بازهٔ صریح و صفحه‌بندی؛ خروجی بر اساس زمان مرتب می‌شود و کندل باز حذف می‌شود. در صورت 403 میزبان اصلی، میزبان رسمی api.bytick.com نیز با همان بازه امتحان می‌شود؛ اگر هر دو محدود بودند، منبع unavailable می‌ماند و محدودیت جغرافیایی دور زده نمی‌شود.
3. **OKX V5 History Candles** — کندل تاریخی با cursor و confirm=1؛ فقط کندل تأییدشده نگه داشته می‌شود و فیلدهای حجم با واحدهای اصلی جدا می‌مانند.

تابع fetch_historical_ohlcv_with_fallback به‌ترتیب Binance → Bybit → OKX را امتحان می‌کند. اولین منبع بدون gap داخلی انتخاب می‌شود؛ اگر هیچ‌کدام کامل نبود، بهترین نتیجهٔ تک‌منبعی با وضعیت partial برگردانده می‌شود. دادهٔ چند صرافی هیچ‌وقت مخلوط نمی‌شود.

## مشتقات، دفتر سفارش و جریان معاملات
- **Bybit V5**: Funding History و Open Interest History با محدودهٔ زمانی ثابت و cursor؛ برای Funding هر دو startTime و endTime فرستاده می‌شود. واحد OI مطابق قرارداد حفظ می‌شود: Linear برحسب دارایی پایه، Inverse برحسب دارایی مظنه.
- **CryptoHFTData**: آرشیوهای Parquet ساعتی UTC برای L2، معاملات، mark price، OI و liquidation؛ مسیر هر فایل ساعت/نماد مشخص است و SHA-256 محلی ثبت می‌شود. پوشش اولیه از ۲۸ ژوئن ۲۰۲۵ است؛ tier بدون کلید تا ۶۰ فایل در دقیقه دارد. برای خواندن Parquet به pyarrow و zstandard نیاز است. دانلود فایل به‌تنهایی اثبات کامل بودن sequence یا liquidation نیست.
- **CryptoStruct**: آرشیوهای native موجود در CI فعلی برای نمونه‌های تاریخی L2 و مشتقات؛ پوشش محدود است و نباید معادل کل تاریخچه تلقی شود.
- **Binance bookDepth** فقط عمق تجمیعی است و جایگزین L2 snapshot+delta یا spread واقعی نیست. liquidation snapshot هم الزاماً پوشش کامل بازار نیست.

## خبر و اقتصاد کلان
- **GDELT**: آرشیوهای تاریخی رویداد و GKG برای کشف/پژوهش خبر. دادهٔ خام آن هنوز به‌تنهایی ورودی رأی‌دهی درس ۱۶ نیست؛ باید event_id، source group مستقل، ارتباط تأییدشده با دارایی، زمان انتشار/دسترسی، جهت اثر و شدت از منبع قابل ممیزی استخراج شود.
- **FRED/ALFRED**: سری‌های کلان با vintage تاریخی؛ adapter موجود fetch_fred_alfred_vintage مقدار شناخته‌شده در تاریخ مشخص را می‌گیرد تا دادهٔ بازنگری‌شدهٔ آینده وارد گذشته نشود. کلید API رایگان را باید خود کاربر فراهم کند.
- **Sentiment اجتماعی و برنامهٔ unlock/supply**: هنوز منبع خودکارِ قابل ممیزی در این تغییر متصل نشده است. درس ۱۷ و ۱۸ در نبود source groups مستقل، bot/author metadata یا برنامهٔ عرضهٔ معتبر باید abstain کنند؛ خبر یا headline جای schedule تأییدشده نیست.

## اتصال به موتور موجود
build_genesis_historical_payload دادهٔ کندل یک venue را برای runnerهای Foundation/Context/Advanced آماده می‌کند و evidence اختیاری درس‌های بعدی را جدا می‌گیرد. replay_genesis_historical_payload فقط run_full_genesis_evidence فعلی را فراخوانی می‌کند. این لایه نمره، رأی یا جهت معامله تولید نمی‌کند و قواعد فعلی را تغییر نمی‌دهد.

### وضعیت درس‌ها و دادهٔ موردنیاز
- ۱ تا ۷: metadata ابزار + کندل بسته OHLCV و تاریخچهٔ کافی؛ fallback سه صرافی.
- ۸: trades و L2 با snapshot/checkpoint، delta/sequence و زمان دریافت/صرافی.
- ۹: Funding، OI، liquidation و metadata قرارداد/واحد.
- ۱۰: universe تاریخی همان روز و روز قبل؛ نبود constituent کامل یعنی abstain.
- ۱۱ تا ۱۲: بازده benchmark هم‌زمان و شواهد regime؛ دادهٔ ناهماهنگ زمانی partial است.
- ۱۳ تا ۱۴: چند snapshot عمق/نقدینگی و liquidation/OI هم‌زمان؛ فید نمونه‌ای کامل فرض نمی‌شود.
- ۱۵: chronology، فاصلهٔ کندل، زمان بسته‌شدن، منبع و checksum/availability.
- ۱۶: رویداد خبری ساختاریافته با زمان انتشار/دسترسی و تأیید چند منبع مستقل.
- ۱۷ تا ۱۸: دادهٔ sentiment و unlock فقط با provenance و زمان/واحد معتبر؛ فعلاً اتصال خودکار تأییدشده ندارند.
- ۱۹: L2 زمان‌دار، سطوح bid/ask، notional و کارمزد برای برآورد فرضی هزینهٔ اجرا؛ هیچ سفارشی فرستاده نمی‌شود.
- ۲۰: checkpoint هماهنگی درس‌های قبل است، رأی مستقل نیست.

## آزمون‌ها
اجرای آفلاین:
~~~bash
python -m pytest -q tests/test_storm_genesis_historical_sources.py
~~~

Workflow مستقل CI، replay ثابت ETHUSDT/ETH-USDT در بازهٔ بستهٔ **۱ تا ۳۱ مارس ۲۰۲۴ UTC** را از Binance Vision، Bybit و OKX امتحان می‌کند. این آزمون از endpointهای تاریخچه استفاده می‌کند، نه ticker یا دادهٔ جاری.

## مستندات رسمی
- Binance Public Data: https://github.com/binance/binance-public-data
- Bybit Kline: https://bybit-exchange.github.io/docs/v5/market/kline
- Bybit Funding History: https://bybit-exchange.github.io/docs/v5/market/history-fund-rate
- Bybit Open Interest History: https://bybit-exchange.github.io/docs/v5/market/open-interest
- OKX Historical Data: https://www.okx.com/historical-data
- OKX API: https://my.okx.com/docs-v5/en/
- CryptoHFTData: https://www.cryptohftdata.com/docs/rest-introduction
- GDELT archives: https://gdeltproject.org/data.html
- FRED/ALFRED vintage observations: https://fred.stlouisfed.org/docs/api/fred/series_observations.html
