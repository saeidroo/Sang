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
