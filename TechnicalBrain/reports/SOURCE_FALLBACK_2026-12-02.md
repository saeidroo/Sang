# گزارش آزمون fallback تاریخی و اتصال به Runner — 2026-12-02

## شناسه و تکرارپذیری
- Repository: saeidroo/Sang
- Branch: technicalbrain/standalone-foundation
- کد اجرای end-to-end: 9e88e41a9ed76e792251e08c6d6efc3c0715ebac
- CI: run 46901405452، job 143531700491؛ **463 passed in 0.69s**.
- Live end-to-end workflow: run 46901405536، job 143531701455؛ success.
- PR #11: open، draft، not merged.

## روش
- فقط OHLCV تاریخی از REST عمومی صرافی‌ها دریافت شد.
- Market type برابر Spot، quote دقیق USDT و timeframe برابر 1m بود.
- پنجره هر دارایی 120 دقیقه و حداقل پذیرش 80 کندل بسته بود؛ adapterهای منتخب 120 کندل برگرداندند.
- ترتیب عمداً برای هر دارایی متفاوت شد تا بعد از Bybit، دو exchange دیگر در عمل انتخاب شوند:
  - SOL: Bybit → MEXC → Binance → ...
  - ICP: Bybit → OKX → Binance → ...
- Bybit از GitHub Runner با HTTP 403/CloudFront منطقه‌ای رد شد؛ زنجیره برای SOL به MEXC و برای ICP به OKX رفت.
- هیچ credential، WebSocket، stream، polling پس‌زمینه، سفارش یا معامله‌ای استفاده نشد.

## نتیجه واقعی آخرین اجرا
| دارایی | تلاش اول | منبع منتخب | کندل بسته | نتیجه Runner |
|---|---|---|---:|---|
| SOLUSDT | Bybit: GEO_BLOCKED | MEXC Spot | 120 | PASS |
| ICPUSDT | Bybit: GEO_BLOCKED | OKX Spot | 120 | PASS |

- هر 11 engine برای هر دو asset وضعیت VALID داشتند.
- coverage برابر 1.0؛ errors و abstentions خالی.
- SOL: direction=SHORT، score=5.58، long_score=4.42، short_score=5.58.
- ICP: direction=SHORT، score=5.70، long_score=4.30، short_score=5.70.

## آزمون‌های تکراری قبلی
| اجرا | SOLUSDT | ICPUSDT | fallback |
|---|---|---|---|
| run 46898888245 | NEUTRAL، 5.07 | LONG، 5.34 | Bybit GEO_BLOCKED → Binance |
| run 46899963526 | SHORT، 5.44 | SHORT، 5.31 | Bybit GEO_BLOCKED → Binance |
| run 46901405536 | SHORT، 5.58 | SHORT، 5.70 | Bybit GEO_BLOCKED → MEXC برای SOL، OKX برای ICP |

تغییر جهت و score بین snapshotها به پنجره داده حساس است. این اعداد احتمال برد، توصیه معامله یا تضمین عملکرد نیستند.

## آنچه با این آزمون ثابت شد
1. provider failure یا geo-block، درخواست را متوقف نمی‌کند؛ source manager به منبع بعدی هم‌quote و هم-market می‌رود.
2. دو provider متفاوت غیر از Binance (MEXC و OKX) واقعاً OHLCV تأمین کردند و داده آن‌ها وارد Runner عادی شد.
3. SourceFetchResult تلاش‌های قبلی، provider انتخاب‌شده، نماد اصلی provider و بازه درخواستی را نگه می‌دارد.
4. AnalysisRequest به نماد canonical مانند SOLUSDT بازنویسی می‌شود؛ نام‌گذاری venue خاص وارد موتورهای تحلیلی نمی‌شود.
5. هر 11 engine پس از انتخاب منبع اجرا شدند و coverage کامل داشتند.

## محدودیت‌های باقی‌مانده
- fallback v1 فقط Spot/USDT با Binance، Bybit، OKX، MEXC، KuCoin، Gate، Bitget و HTX را پوشش می‌دهد؛ بازارهای USD، USDC، IRT و derivatives گروه‌های مستقل لازم دارند.
- در این اجرای زنده، بعد از رد Bybit فقط MEXC و OKX برای SOL/ICP انتخاب شدند؛ providerهای باقی‌مانده زنجیره هنوز در این دو درخواست end-to-end انتخاب نشده‌اند. Fixture CI ترتیب و نگاشت آن‌ها را پوشش می‌دهد.
- Gate فقط در حالت پاسخ base-volume مجاز است؛ quote-volume از زنجیره حذف می‌شود.
- Bybit باید از منطقه مجاز دوباره آزمایش شود. BingX همچنان API code 100204 می‌دهد. LBank تا روشن‌شدن رسمی timestamp semantics غیرفعال می‌ماند.
- این smoke بک‌تست یا ارزیابی out-of-sample نیست؛ cache، اختلاف چندمنبعی، coverage تاریخچه بلندمدت، checksum داده و walk-forward باقی است.
