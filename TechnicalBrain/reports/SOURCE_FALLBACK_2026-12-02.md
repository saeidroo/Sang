# گزارش آزمون fallback تاریخی و اتصال به Runner — 2026-12-02

## شناسه و تکرارپذیری
- Repository: saeidroo/Sang
- Branch: technicalbrain/standalone-foundation
- کد اجرای end-to-end: ee968946d2343589e79251f5e844d123c184fafa
- آخرین branch snapshot مستند: aa4a15adfa3b71e27fb5406766e68ed648b3e8dd
- Unit/fixture CI روی branch snapshot: run 46899976277، job 143526570575؛ **463 passed in 1.27s**.
- Live end-to-end workflow: run 46899963526، job 143526528586؛ success.
- PR #11: open، draft، not merged.

## روش
- فقط OHLCV تاریخی از REST عمومی صرافی‌ها دریافت شد.
- Market type برابر Spot، quote دقیق USDT و timeframe برابر 1m بود.
- پنجره هر دارایی 120 دقیقه و حداقل پذیرش 80 کندل بسته بود؛ adapter منتخب 120 کندل برگرداند.
- ترتیب عمداً با Bybit آغاز شد تا failover واقعی آزمایش شود؛ API عمومی Bybit از GitHub Runner با HTTP 403/CloudFront منطقه‌ای رد شد و زنجیره به Binance رفت.
- هیچ credential، WebSocket، stream، polling پس‌زمینه، سفارش یا معامله‌ای استفاده نشد.

## نتیجه واقعی
| اجرا | SOLUSDT | ICPUSDT | تعداد کندل/موتورها |
|---|---|---|---|
| run 46898888245 | NEUTRAL، score=5.07 | LONG، score=5.34 | 120 کندل برای هر دارایی؛ 11/11 engine VALID |
| run 46899963526 | SHORT، score=5.44 | SHORT، score=5.31 | 120 کندل برای هر دارایی؛ 11/11 engine VALID |

جزئیات اجرای دوم:
- SOL: long_score=4.56، short_score=5.44، coverage=1.0.
- ICP: long_score=4.69، short_score=5.31، coverage=1.0.
- در هر دو نماد، تلاش اول Bybit با وضعیت GEO_BLOCKED و خطای HTTP 403 بود؛ تلاش دوم Binance با 120 کندل بسته و وضعیت PASS بود.
- errors و abstentions خالی بودند.

جهت در دو snapshot تغییر کرد؛ این نشان‌دهنده وابستگی خروجی به پنجره داده است. امتیازها احتمال برد، توصیه معامله یا تضمین عملکرد نیستند.

## آنچه با این آزمون ثابت شد
1. provider failure یا geo-block، درخواست را متوقف نمی‌کند؛ source manager به منبع بعدی هم‌quote/هم-market می‌رود.
2. SourceFetchResult تلاش‌های قبلی، provider انتخاب‌شده، نماد اصلی provider و بازه درخواستی را نگه می‌دارد.
3. AnalysisRequest به نماد canonical مانند SOLUSDT بازنویسی می‌شود؛ نام‌گذاری venue خاص وارد موتورهای تحلیلی نمی‌شود.
4. خروجی انتخاب‌شده واقعاً به Runner اصلی می‌رسد و تمام 11 engine اجرا می‌شوند.

## محدودیت‌های باقی‌مانده
- fallback v1 فقط Spot/USDT با Binance، Bybit، OKX، MEXC، KuCoin، Gate، Bitget و HTX را پوشش می‌دهد؛ بازارهای USD، USDC، IRT و derivatives گروه‌های مستقل لازم دارند.
- در اجرای زنده، به‌علت موفقیت Binance، adapterهای بعد از Binance برای SOL/ICP انتخاب نشدند. آزمون‌های واحد، ترتیب failover و mapping سایر providerها را با fixture پوشش می‌دهند.
- Gate فقط در حالت پاسخ base-volume مجاز است؛ quote-volume از زنجیره حذف می‌شود.
- Bybit باید از منطقه مجاز دوباره آزمایش شود. BingX همچنان API code 100204 می‌دهد. LBank تا روشن‌شدن رسمی timestamp semantics غیرفعال می‌ماند.
- این smoke بک‌تست یا ارزیابی out-of-sample نیست؛ cache، اختلاف چندمنبعی، coverage تاریخچه بلندمدت، checksum داده و walk-forward باقی است.
