# گزارش آزمون fallback تاریخی و اتصال به Runner — 2026-12-02

## شناسه و تکرارپذیری
- Repository: saeidroo/Sang
- Branch: technicalbrain/standalone-foundation
- آخرین SHA کد smoke: `bfbe910edfd3d205166ebe7809399fda43956379`؛ آخرین SHA کد و تست CI‌شده: `20bd5242ad58f423699cc33b27a80bedd2de00d3`
- CI: run `46935536066`، job `143656081725`؛ **469 passed in 1.26s**.
- Live end-to-end workflow: run `46935534105`، job `143656074394`؛ success.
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

- SOL: هر 11 engine وضعیت VALID، coverage=1.0، errors/abstentions خالی.
- ICP: 9 engine وضعیت VALID و دو موتور `liquidity_sweep` و `supply_demand` abstain کردند (`NO_CONFIRMED_LIQUIDITY_SWEEP` و `NO_UNMITIGATED_SUPPLY_DEMAND_ZONE`)؛ coverage=0.7333؛ errors خالی.
- SOL: direction=NEUTRAL، score=5.03، long_score=4.97، short_score=5.03.
- ICP: direction=LONG، score=6.25، long_score=6.25، short_score=3.75.

## آزمون‌های تکراری قبلی
| اجرا | SOLUSDT | ICPUSDT | fallback |
|---|---|---|---|
| run 46898888245 | NEUTRAL، 5.07 | LONG، 5.34 | Bybit GEO_BLOCKED → Binance |
| run 46899963526 | SHORT، 5.44 | SHORT، 5.31 | Bybit GEO_BLOCKED → Binance |
| run 46901405536 | SHORT، 5.58 | SHORT، 5.70 | Bybit GEO_BLOCKED → MEXC برای SOL، OKX برای ICP |
| run 46935170100 | NEUTRAL، 5.13 | NEUTRAL، 5.23 | Bybit GEO_BLOCKED → MEXC برای SOL، OKX برای ICP |
| run 46935534105 | NEUTRAL، 5.03 | LONG، 6.25 | Bybit GEO_BLOCKED → MEXC برای SOL، OKX برای ICP |

تغییر جهت و score بین snapshotها به پنجره داده حساس است. این اعداد احتمال برد، توصیه معامله یا تضمین عملکرد نیستند.


## وضعیت مستقل BingX در همان روز
- Primary BTC/Spot/1m smoke: run `46935534105`، job `143656074394`، SHA کد smoke `bfbe910edfd3d205166ebe7809399fda43956379`.
- BingX موفق شد 20 کندل بسته BTC-USDT را از endpoint عمومی `/openApi/spot/v2/market/kline` دریافت کند؛ `source_endpoints` در خروجی smoke همین مسیر را ثبت کرد. همان job فراخوانی واقعی adapter را روی یک پنجره پنج‌دقیقه‌ای 30 روز قبل اجرا کرد و 5 کندل را از `/openApi/market/his/v1/kline` گرفت؛ status=PASS و warning صریح تغییر مسیر ثبت شد.
- Adapter ابتدا Spot v2 را امتحان می‌کند و تنها در پاسخ API code `100204` به `/openApi/market/his/v1/kline` منتقل می‌شود. در این انتقال symbol/Spot/interval/start/end/limit ثابت می‌ماند؛ داده‌های دو endpoint با هم merge نمی‌شوند.
- Diagnostics محدود نشان داد Spot v2 برای بازه‌های اخیر و تا دو روز قبل داده داد اما queryهای 30/365 روزه را با سقف 7 روز رد کرد؛ Historical endpoint برای 2، 7، 30 و 365 روز داده داد، ولی برخی پنجره‌های نزدیک را با 100204 رد کرد. مرجع رسمی BingX مسیر Historical را در بخش legacy قرار می‌دهد و برای مسیرهای legacy بازبینی جداگانه mapping نسبت به API جاری را لازم می‌داند؛ پس این route فعلاً fallback محدود و live-tested است و پوشش عمومی آن هنوز باید گسترش و بازبینی شود.
- Primary smoke مجموعاً 11 PASS، یک GEO_BLOCKED (Bybit) و صفر FAILED داشت؛ overall=PARTIAL فقط به‌خاطر Bybit.
- کلید API، WebSocket، سفارش و معامله‌ای استفاده نشد.

## آنچه با این آزمون ثابت شد
1. provider failure یا geo-block، درخواست را متوقف نمی‌کند؛ source manager به منبع بعدی هم‌quote و هم-market می‌رود.
2. دو provider متفاوت غیر از Binance (MEXC و OKX) واقعاً OHLCV تأمین کردند و داده آن‌ها وارد Runner عادی شد.
3. SourceFetchResult تلاش‌های قبلی، provider انتخاب‌شده، نماد اصلی provider و بازه درخواستی را نگه می‌دارد.
4. AnalysisRequest به نماد canonical مانند SOLUSDT بازنویسی می‌شود؛ نام‌گذاری venue خاص وارد موتورهای تحلیلی نمی‌شود.
5. برای SOL هر 11 engine معتبر شدند؛ در ICP دو engine به‌صورت مستقل abstain کردند و موتورهای باقی‌مانده ادامه دادند، coverage=0.7333 و نتیجه LONG قابل گزارش شد.

## محدودیت‌های باقی‌مانده
- fallback v1 فقط Spot/USDT با Binance، Bybit، OKX، MEXC، KuCoin، Gate، Bitget و HTX را پوشش می‌دهد؛ بازارهای USD، USDC، IRT و derivatives گروه‌های مستقل لازم دارند.
- در این اجرای زنده، بعد از رد Bybit فقط MEXC و OKX برای SOL/ICP انتخاب شدند؛ providerهای باقی‌مانده زنجیره هنوز در این دو درخواست end-to-end انتخاب نشده‌اند. Fixture CI ترتیب و نگاشت آن‌ها را پوشش می‌دهد.
- Gate فقط در حالت پاسخ base-volume مجاز است؛ quote-volume از زنجیره حذف می‌شود.
- Bybit باید از منطقه مجاز دوباره آزمایش شود. BingX در primary smoke جدید PASS شد: Spot v2 مسیر اول با 20 کندل BTC-USDT/1m؛ fallback تاریخی فقط برای 100204 و با همان query parameters فعال است. LBank تا روشن‌شدن رسمی timestamp semantics غیرفعال می‌ماند.
- این smoke بک‌تست یا ارزیابی out-of-sample نیست؛ cache، اختلاف چندمنبعی، coverage تاریخچه بلندمدت، checksum داده و walk-forward باقی است.
