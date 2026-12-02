# Storm Genesis — Offline OHLCV archive adapters

این مرحله دو ورودی آرشیوی رایگان را به CSV استاندارد و قابل ممیزی تبدیل می‌کند:
- Kraken OHLCVT (فایل CSV بدون header یا ZIP)
- Binance Vision klines (CSV بدون header یا ZIP)

## Kraken

فرمت رسمی هر ردیف هفت ستون است:
timestamp, open, high, low, close, volume, trades

نمونه اجرا:

```bash
python -m backend.learning.storm_genesis_archive_adapters Kraken_XBTUSD_1.csv normalized_kraken.csv --asset-id bitcoin --symbol XBTUSD --quote USD --timeframe 1m
```

برای ZIP دارای چند CSV باید عضو درست را صریحاً تعیین کرد:

```bash
python -m backend.learning.storm_genesis_archive_adapters Kraken_OHLCVT.zip normalized_kraken.csv --asset-id bitcoin --symbol XBTUSD --quote USD --timeframe 1m --zip-member XBTUSD_1.csv
```

## Binance Vision

تابع پایتونی:
- normalize_binance_vision_klines(...)

ستون‌های ۱۲گانهٔ Kline خوانده می‌شوند. timestampهای ثانیه، میلی‌ثانیه و میکروثانیه بر اساس اندازهٔ مقدار تشخیص داده می‌شوند. market_type باید صریحاً spot، linear یا inverse باشد.

نمونه:

```python
from backend.learning.storm_genesis_archive_adapters import normalize_binance_vision_klines

report = normalize_binance_vision_klines(
    "BTCUSDT-1m.zip",
    "normalized_binance.csv",
    asset_id="bitcoin",
    symbol="BTCUSDT",
    quote="USDT",
    timeframe="1m",
    market_type="spot",
)
```

## تضمین‌های داده

- هیچ درخواست شبکه، polling یا اتصال زنده انجام نمی‌شود؛ فایل آرشیو باید از قبل توسط اپراتور تهیه شده باشد.
- شناسه دارایی، نماد، quote، بازار و تایم‌فریم باید صریح باشند؛ adapter حدس نمی‌زند.
- کندل تکراری، OHLC نامعتبر، حجم منفی، timestamp نامنطبق و ساختار CSV اشتباه رد می‌شوند.
- فاصله‌های بدون معاملهٔ Kraken حفظ می‌شوند و کندل مصنوعی ساخته نمی‌شود.
- هر ردیف خروجی دارای available_at و availability_model است.
- برای Kraken، زمان دسترسی محافظه‌کارانه برابر پایان بازهٔ کندل است.
- برای Binance، زمان دسترسی از close_time فایل و دقت timestamp همان فایل محاسبه می‌شود.
- برای هر خروجی یک manifest شامل SHA-256 ورودی/خروجی، پوشش زمانی، شمارندهٔ رد/قبول و مدل زمان دسترسی ساخته می‌شود.

## محدودیت اتصال به پایگاه داده

این adapterها CSV استاندارد و manifest می‌سازند؛ به‌تنهایی چیزی را به SQLite یا اجرای Genesis وارد نمی‌کنند. نسخهٔ importer موجود در ZIP برنامهٔ V23.0.334 ستون‌های available_at و availability_model را در جدول OHLCV ذخیره نمی‌کند. بنابراین تا زمان مهاجرت schema و importer، این CSVها باید در مرحلهٔ staging بمانند و نباید به‌عنوان دادهٔ point-in-time کامل برای replay بدون نشت زمانی استفاده شوند.

## تست

```bash
python -m pytest -q tests/test_storm_genesis_free_sources.py tests/test_storm_genesis_archive_adapters.py
```

نتیجهٔ CI باید قبل از اعلام قبولی تست‌ها بررسی شود.
