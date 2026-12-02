# تجمیع آرشیو معاملات Bybit برای Storm Genesis

## مسیر داده
1. فایل خام CSV/CSV.GZ با normalize_bybit_public_trades به تیک استاندارد تبدیل می‌شود.
2. خروجی به aggregate_bybit_trades_to_bars داده می‌شود.
3. کندل‌های OHLC همراه حجم خرید/فروش و شمارش کل، buy و sell ساخته می‌شوند.
4. خروجی کندل با importer فعلی V23.0.334 وارد همان جدول genesis_ohlcv می‌شود؛ سپس migration افزوده، تعداد معاملات و تفکیک حجم/تعداد buy و sell را در همان ردیف ذخیره می‌کند. این اتصال فقط پس از تطبیق دقیق source، venue، market_type، quote و timeframe معتبر است. هنوز runner یا Radar متصل نشده است.

## نمونه اجرا
```bash
python -m backend.learning.storm_genesis_archive_adapters raw_bybit.csv.gz normalized_trades.csv --asset-id bitcoin --symbol BTCUSDT --quote USDT --market-type linear
python -m backend.learning.storm_genesis_bybit_aggregation normalized_trades.csv genesis_bybit_1m.csv --timeframe 1m --market-type linear
```

## قواعد صحت
- OHLC با ترتیب timestamp و شماره ردیف مبدأ برای زمان‌های برابر ساخته می‌شود.
- تعداد کل معاملات و تعداد buy/sell جداگانه حفظ می‌شود.
- برای spot و linear حجم با واحد base asset ثبت می‌شود.
- برای inverse مقدار خام قرارداد در total_quantity با واحد quote_contract_units حفظ می‌شود؛ volume و buy/sell_volume خالی می‌مانند تا ضریب قرارداد از مشخصات رسمی ابزار دریافت و مستقل اعتبارسنجی شود.
- trade_id تکراری رد می‌شود؛ فایل مخلوط از چند نماد/بازار/منبع پذیرفته نمی‌شود.
- available_at پایان کندل است اما فقط proxy زمان اجرای معامله است، نه زمان دریافت واقعی؛ برای ادعای point-in-time دقیق کافی نیست.
- هیچ اتصال شبکه یا live mode وجود ندارد.

## محدودیت اتصال
خروجی هنوز به genesis_ohlcv، درس‌ها یا Radar متصل نشده و تا تکمیل قرارداد ورودی موتور در staging می‌ماند.

## ورود آزمایشی به SQLite موجود
برای بازار linear یا spot و تایم‌فریم‌های پشتیبانی‌شده importer (1m، 5m، 15m، 1h، 1d):
```bash
python -m backend.learning.storm_genesis_import genesis_bybit_1m.csv --db data/historical/storm_genesis_history.sqlite3 --source bybit_public_trade_archive --timeframe 1m --market-type linear --venue BYBIT --quote USDT
python -m backend.learning.storm_genesis_availability_migration --db data/historical/storm_genesis_history.sqlite3 --csv genesis_bybit_1m.csv
```
Migration اکنون ستون‌های trade_count، available_at، availability_model، buy_volume، sell_volume، buy_quantity، sell_quantity، buy_trade_count، sell_trade_count و quantity_unit را به‌صورت افزایشی اضافه می‌کند و metadata را فقط با تطبیق دقیق کلید کندل متصل می‌کند. این مرحله هنوز به runner درس‌ها وصل نیست؛ importer فقط OHLCV را وارد می‌کند و migration داده‌های جانبی را الصاق می‌کند.
برای inverse، importer حجم خالی را به NULL تبدیل می‌کند و migration مقدار خام قرارداد و تفکیک آن را در quantity_unit/quantity fields حفظ می‌کند؛ هرگز آن را base volume نمی‌نامیم.
