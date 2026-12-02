# تبدیل آرشیو معاملات Bybit به داده قابل استفاده برای Storm Genesis

## مسیر داده

1. فایل آرشیو دستی Bybit با فرمت CSV یا CSV.GZ به تیک استاندارد تبدیل می‌شود.
2. تیک‌ها بر اساس زمان UTC به کندل‌های OHLC تجمیع می‌شوند.
3. حجم و تعداد کل معاملات، خرید و فروش جداگانه حفظ می‌شوند.
4. کندل‌ها با importer موجود در مخزن به جدول `genesis_ohlcv` وارد می‌شوند.
5. migration افزایشی metadata معاملات و زمان دسترسی را به همان ردیف متصل می‌کند؛ اتصال فقط با تطبیق دقیق هویت دارایی، نماد، بازه، منبع، بازار، صرافی و ارز مظنه انجام می‌شود.

## نمونه اجرا

نرمال‌سازی آرشیو خطی Bybit:

```bash
python -m backend.learning.storm_genesis_archive_adapters raw_bybit.csv.gz normalized_trades.csv --provider bybit --asset-id bitcoin --symbol BTCUSDT --quote USDT --market-type linear
```

تجمیع به کندل یک‌دقیقه‌ای:

```bash
python -m backend.learning.storm_genesis_bybit_aggregation normalized_trades.csv genesis_bybit_1m.csv --timeframe 1m --market-type linear
```

ورود به پایگاه تاریخی موجود و اتصال metadata:

```bash
python -m backend.learning.storm_genesis_import genesis_bybit_1m.csv --db data/historical/storm_genesis_history.sqlite3 --source bybit_public_trade_archive --timeframe 1m --market-type linear --venue BYBIT --quote USDT
python -m backend.learning.storm_genesis_availability_migration --db data/historical/storm_genesis_history.sqlite3 --csv genesis_bybit_1m.csv
```

## قواعد صحت داده

- زمان معاملات مشتقه در آرشیو عمومی Bybit به ثانیه با بخش اعشاری و زمان معاملات Spot به میلی‌ثانیه تبدیل می‌شود.
- ترتیب OHLC بر اساس timestamp و سپس ترتیب ردیف اصلی فایل تعیین می‌شود.
- `side` سمت taker است؛ تعداد معاملات و حجم سمت buy/sell جداگانه محاسبه می‌شوند.
- در Spot و Linear، `size/volume` با واحد `base_asset` نگهداری می‌شود.
- در Inverse، مقدار خام قرارداد با واحد `quote_contract_units` حفظ می‌شود؛ ستون‌های `volume` و `buy/sell_volume` خالی می‌مانند تا قرارداد به اشتباه به حجم دارایی پایه تبدیل نشود.
- تعداد کل معاملات باید برابر مجموع شمارش buy و sell باشد. برای واحد base نیز حجم خرید و فروش باید با مقدار quantity همان سمت سازگار باشد.
- شناسه معامله تکراری رد می‌شود. ردیف با نماد/بازار/منبع متفاوت رد می‌شود و شناسه آن نباید ردیف معتبر بعدی را آلوده کند.
- فایل خالی یا خروجی بدون کندل معتبر نمی‌تواند به‌عنوان ورود موفق metadata گزارش شود.
- `available_at` پایان کندل است و از timestamp اجرای معاملات ساخته می‌شود؛ زمان دریافت واقعی از صرافی نیست و به‌تنهایی تضمین point-in-time دقیق نمی‌دهد.
- پشتیبانی importer فعلی برای این مسیر: `1m, 5m, 15m, 1h, 1d`. تجمیع‌کننده بازه‌های بیشتری دارد، اما importer فعلی آن‌ها را نمی‌پذیرد.

## وضعیت آزمون و محدودیت

آزمون یکپارچه با آرشیو مصنوعی و مطابق ساختار فایل Bybit اجرا می‌شود و تمام مسیر normalizer → aggregator → importer → SQLite → metadata migration را برای Linear و Inverse بررسی می‌کند. این آزمون، صحت قرارداد داده و اتصال کدها را ثابت می‌کند؛ جایگزین پردازش یک فایل واقعی آرشیو کامل Bybit نیست.

در حال حاضر:
- importer در مخزن Genesis نگهداری می‌شود.
- مسیر تبدیل و ذخیره‌سازی در آزمون یکپارچه قابل اجراست.
- هیچ دانلود خودکار، API زنده، WebSocket یا polling اضافه نشده است.
- هنوز ورودی Bybit به runner درس‌های Genesis، امتیاز نهایی یا Radar وصل نشده است.
- پیش از اتصال runner باید یک آرشیو واقعی انتخاب‌شده از Bybit پردازش و شمارش و حجم آن با فایل خام تطبیق داده شود.


## اتصال کنترل‌شده به ورودی درس‌های Genesis

ماژول `backend/learning/storm_genesis_history_reader.py` مسیر خواندن از همان جدول فعلی `genesis_ohlcv` را به ورودی درس‌های Genesis اضافه می‌کند؛ پایگاه‌داده یا موتور جدیدی ساخته نمی‌شود.

نمونه استفاده پس از ورود داده و اجرای migration:

```python
from backend.learning.storm_genesis_history_reader import load_historical_lesson_payload
from backend.learning.storm_genesis_consensus import run_full_genesis_evidence

loaded = load_historical_lesson_payload(
    "data/historical/storm_genesis_history.sqlite3",
    asset_id="bitcoin",
    timeframe="1m",
    observed_at_ms=OBSERVATION_TIME_UTC_MS,
    quote="USDT",
    market_type="spot",
    source="bybit_public_trade_archive",
    venue="BYBIT",
)

if loaded["status"] == "available" and loaded["lesson_execution_allowed"]:
    genesis_result = run_full_genesis_evidence(loaded["payload"])
```

قفل اجرای درس‌ها عمدی است: اگر حتی یک شکاف زمانی، ردیف نامعتبر، یا سابقهٔ فاقد metadata معتبر در مسیر انتخاب‌شده وجود داشته باشد، reader وضعیت `partial` می‌دهد و `payload=None` برمی‌گرداند. ردیف‌های خارج از زمان مشاهده حذف می‌شوند؛ هیچ کندلی ساخته یا gap پر نمی‌شود. انتخاب منبع و venue نیز جداگانه است و ردیف‌های دو منبع یا دو صرافی در یک سری زمانی ادغام نمی‌شوند.

در حال حاضر reader فقط OHLCV با واحد حجم `base_asset` از بازارهای Spot و Linear را به payload کندل‌های درس‌های 1 تا 15 نگاشت می‌کند. بازار Inverse با واحد `quote_contract_units` عمداً از این ورودی کنار گذاشته می‌شود؛ بدون مشخصات رسمی multiplier تبدیل قرارداد به دارایی پایه مجاز نیست. معامله‌های Bybit به‌تنهایی order book، عمق بازار، funding، open interest یا liquidation history تولید نمی‌کنند؛ بنابراین درس‌هایی که این شواهد مستقل را لازم دارند از این مسیر تغذیه نمی‌شوند.

`available_at` خروجی فعلی برابر پایان کندل ساخته‌شده از timestamp اجرای معامله است. این مقدار زمان دریافت واقعی از سرور صرافی نیست؛ `receive_time_available=false` حفظ می‌شود و دقت بازپخش تاریخی به همین proxy محدود است. برای اثبات point-in-time با دقت دریافت/انتشار واقعی، آرشیوی لازم است که timestamp انتشار یا دریافت هر رکورد را جداگانه نگه داشته باشد.

## مرز آزمون‌ها و وضعیت اتصال

CI اکنون سه سطح را آزمایش می‌کند:
- آزمون ساختار نرمال‌سازی آرشیو Spot، Linear و Inverse و CLI مبدل.
- آزمون کامل مصنوعی آرشیو → کندل → importer → SQLite → migration → history reader.
- اجرای موتور واقعی `run_full_genesis_evidence` با payload ساخته‌شده از تاریخچهٔ مصنوعی Spot و بررسی قفل‌های `SHADOW_ONLY`، `genesis_score=null`، `verdict=UNKNOWN`، غیرفعال بودن سفارش واقعی و عدم تغییر Radar.

این آزمون‌ها قرارداد اتصال کدها را اثبات می‌کنند، نه سازگاری یک فایل واقعی آرشیو Bybit. هنوز یک فایل واقعی انتخاب‌شده از آرشیو Bybit در این محیط پردازش نشده است. همچنین این پل، مدل نظارت‌شدهٔ قدیمی V23.0.332 را تغییر نمی‌دهد؛ آن مدل سیاست فیلتر تاریخی خودش را دارد و باید جداگانه بررسی شود، نه اینکه quote یا نوع بازار آن بی‌صدا تغییر کند.


Reader در بخش point-in-time فقط سه مدل زمانی شناخته‌شدهٔ کندل را می‌پذیرد: `candle_close_utc`، `exchange_candle_close_timestamp` و `bar_close_from_execution_timestamp_proxy`. صرف داشتن یک عدد timestamp یا نوشتن یک برچسب دلخواه برای اثبات زمان دسترسی کافی نیست. نقص metadata در همان stream انتخاب‌شده باعث `partial` و `payload=None` می‌شود؛ نقص یک stream دیگر، stream سالم انتخاب‌شده را بی‌دلیل متوقف نمی‌کند.


## اعتبارسنجی آرشیو واقعی Bybit با GitHub Actions

برای اینکه آزمون فقط به fixture مصنوعی محدود نماند، workflow دستی زیر اضافه شده است:

`.github/workflows/bybit-real-archive-validation.yml`

مراحل اجرا در GitHub:
1. وارد تب Actions مخزن شوید.
2. workflow با نام `Bybit real historical archive validation` را انتخاب کنید.
3. `Run workflow` را بزنید.
4. نوع بازار، نماد، quote، شناسهٔ دارایی و تاریخ UTC را مشخص کنید.
5. برای نخستین اجرا، نمونهٔ پیش‌فرض BTCUSDT Spot در تاریخ 2025-06-02 مناسب است.

این workflow فقط یک فایل روزانهٔ آرشیوی را از مسیر عمومی Bybit دریافت می‌کند؛ هیچ API زنده، WebSocket یا polling ندارد. پس از بررسی gzip و SHA-256، همان فایل را از نرمال‌ساز، تجمیع‌کننده، Importer، migration، کنترل یکپارچگی SQLite و history reader عبور می‌دهد. اگر تاریخچه پیوسته و معتبر باشد، موتور واقعی Genesis نیز با قفل Shadow-only اجرا می‌شود. اگر شکاف یا metadata ناقص وجود داشته باشد، reader اجازهٔ اجرای درس‌ها را نمی‌دهد و گزارش علت را ثبت می‌کند؛ این حالت نباید به‌عنوان آزمون موفق موتور گزارش شود.

Artifact خروجی شامل فایل خام آرشیو، CSV نرمال‌شده، کندل‌ها، SQLite و گزارش JSON است و ۱۴ روز در GitHub Actions نگه داشته می‌شود. workflow فقط با اجرای دستی شروع می‌شود و در هر اجرا فقط یک نماد و یک روز را پردازش می‌کند.

اسکریپت اجرایی:
`scripts/validate_bybit_archive_e2e.py`

گزارش نهایی `bybit-genesis-e2e-report.json` تعداد معاملات خام، معاملات پذیرفته/ردشده، تعداد کندل‌ها، جمع خرید/فروش، واحد حجم، وضعیت SQLite، شکاف‌های تاریخی و وضعیت اجرای Genesis را جداگانه ثبت می‌کند.
