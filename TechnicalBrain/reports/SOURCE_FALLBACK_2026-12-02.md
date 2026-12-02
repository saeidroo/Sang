# گزارش آزمون fallback تاریخی و اتصال به Runner — 2026-12-02

## شناسه و تکرارپذیری
- Repository: saeidroo/Sang
- Branch: technicalbrain/standalone-foundation
- SHA: ee968946d2343589e79251f5e844d123c184fafa
- Unit/fixture CI: run 46898888326, job 143522687282; **463 passed in 1.26s**.
- Live end-to-end workflow: run 46898888245, job 143522687197; success.
- PR #11: open, draft, not merged.

## روش
- فقط OHLCV تاریخی از REST عمومی صرافی‌ها دریافت شد.
- Market type برابر Spot، quote دقیق USDT و timeframe برابر 1m بود.
- پنجره هر دارایی 120 دقیقه و حداقل پذیرش 80 کندل بسته بود؛ adapterهای منتخب 120 کندل برگرداندند.
- ترتیب عمداً با Bybit آغاز شد تا failover واقعی آزمایش شود؛ API عمومی Bybit از GitHub Runner با HTTP 403/CloudFront منطقه‌ای رد شد و زنجیره به Binance رفت.
- هیچ credential، WebSocket، stream، polling پس‌زمینه، سفارش یا معامله‌ای استفاده نشد.

## نتیجه واقعی
| دارایی | تلاش اول | منبع منتخب | کندل بسته | نتیجه Runner |
|---|---|---|---:|---|
| SOLUSDT | Bybit: GEO_BLOCKED | Binance Spot | 120 | PASS |
| ICPUSDT | Bybit: GEO_BLOCKED | Binance Spot | 120 | PASS |

هر دو Runner run:
- هر 11 engine وضعیت VALID داشتند.
- coverage برابر 1.0 بود.
- errors و abstentions خالی بودند.
- SOL: direction=NEUTRAL، score=5.07، long_score=5.07، short_score=4.93.
- ICP: direction=LONG، score=5.34، long_score=5.34، short_score=4.66.

این خروجی‌ها فقط snapshot همان پنجره‌اند؛ به‌معنی احتمال برد، توصیه معامله یا تأیید سودآوری نیستند.

## آنچه با این آزمون ثابت شد
1. provider failure یا geo-block، درخواست را متوقف نمی‌کند؛ source manager به منبع بعدی هم‌quote/هم-market می‌رود.
2. SourceFetchResult تلاش‌های قبلی، provider انتخاب‌شده، نماد اصلی provider و بازه درخواستی را نگه می‌دارد.
3. AnalysisRequest به نماد canonical مانند SOLUSDT بازنویسی می‌شود؛ نام‌گذاری venue خاص وارد موتورهای تحلیلی نمی‌شود.
4. خروجی انتخاب‌شده واقعاً به Runner اصلی می‌رسد و تمام 11 engine اجرا می‌شوند.

## محدودیت‌های باقی‌مانده
- fallback v1 فقط Spot/USDT با Binance، Bybit، OKX، MEXC، KuCoin، Gate، Bitget و HTX را پوشش می‌دهد؛ بازارهای USD، USDC، IRT و derivatives گروه‌های مستقل لازم دارند.
- در این اجرای زنده، به‌علت موفقیت Binance، adapterهای بعد از Binance برای SOL/ICP انتخاب نشدند. آزمون‌های واحد، ترتیب failover و mapping سایر providerها را با fixture پوشش می‌دهند.
- Gate فقط در حالت پاسخ base-volume مجاز است؛ quote-volume از زنجیره حذف می‌شود.
- Bybit باید از منطقه مجاز دوباره آزمایش شود. BingX همچنان API code 100204 می‌دهد. LBank تا روشن‌شدن رسمی timestamp semantics غیرفعال می‌ماند.
- این smoke بک‌تست یا ارزیابی out-of-sample نیست؛ cache، اختلاف چندمنبعی، coverage تاریخچه بلندمدت، checksum داده و walk-forward باقی است.
