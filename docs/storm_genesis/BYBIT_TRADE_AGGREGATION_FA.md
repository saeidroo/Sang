# تجمیع آرشیو معاملات Bybit برای Storm Genesis

## مسیر داده
1. فایل خام CSV/CSV.GZ با normalize_bybit_public_trades به تیک استاندارد تبدیل می‌شود.
2. خروجی به aggregate_bybit_trades_to_bars داده می‌شود.
3. کندل‌های OHLC همراه حجم خرید/فروش و شمارش کل، buy و sell ساخته می‌شوند.
4. خروجی فعلاً staging است و هنوز وارد SQLite، runner یا Radar نمی‌شود.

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
