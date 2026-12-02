# snapshot اجرایی منابع و Runner — 2026-12-02

> **یادداشت محدودهٔ فعلی:** بخش‌های زیر سوابق تاریخی توسعهٔ منابع و Runner هستند، نه دستور کار جاری. توسعهٔ Provider/Adapter جدید متوقف است. کار جاری فقط ممیزی و تحویل مستقل ۱۱ موتور TechnicalBrain است؛ اتصال به Genesis، Radar یا برنامهٔ اصلی تا اجازهٔ صریح انجام نمی‌شود.

آخرین کد smoke: `bfbe910edfd3d205166ebe7809399fda43956379`؛ آخرین SHA کد و تست CI‌شده: `20bd5242ad58f423699cc33b27a80bedd2de00d3`.

- CI مستقل آخرین SHA: run `46935536066`، job `143656081725`، **469 passed در 1.26s**.
- primary BTC Spot smoke: run `46935534105`، job `143656074394`؛ workflow success با وضعیت PARTIAL: 11 PASS، Bybit GEO_BLOCKED و صفر FAILED؛ BingX هم در Spot v2 اخیر و هم در probe تاریخی adapter PASS شد.
- end-to-end source fallback و Runner در همان run: **SOL و ICP هر دو PASS**؛ Bybit به‌علت CloudFront 403 رد شد؛ MEXC برای SOL و OKX برای ICP هر کدام 120 کندل بسته 1m Spot/USDT تأمین کردند.
- آخرین snapshotها: SOL NEUTRAL/5.03 با 11 موتور VALID و coverage=1.0؛ ICP LONG/6.25 با 9 موتور VALID، دو Abstain در liquidity_sweep و supply_demand و coverage=0.7333. خروجی snapshot متغیر است و ارزیابی سودآوری/احتمال برد نیست.
- fallback v1 فقط Spot/USDT و 8 provider را پوشش می‌دهد: Binance، Bybit، OKX، MEXC، KuCoin، Gate، Bitget و HTX. quoteهای USD/USDC/IRT و بازارهای مشتقه جدا می‌مانند. Gate فقط base-volume را می‌پذیرد.
- 14 adapter تاریخی همچنان در کد هستند؛ اما همه 14 عضو زنجیره fallback/Runner نیستند. BingX primary smoke اکنون PASS است، Bybit geo-blocked، LBank semantics-blocked، KCEX بدون API docs و Bit24 بدون adapter است.
- PR #11 باز، Draft و merged=false است؛ merge نکن.
- هیچ WebSocket، stream، سفارش یا اتصال به برنامه اصلی فعال نشده است.

---

# نقشه اجرا و معیار پذیرش

## مرحله ۰ — تثبیت سورس و ممیزی
- [x] شناسایی ZIP مبنا: V23.0.334_GENESIS_NEWS_BRIDGE_FIXED.zip (فقط برای بررسی و استخراج دانش؛ وابستگی اجرایی ایجاد نمی‌کند).
- [x] بازیابی و مرور فایل ۱۵‌بخشی منبع TechnicalBrain.
- [x] ثبت ایرادهای قطعی Swing و ایرادهای معماری در نسخه ارسالی.
- [ ] تطبیق کامل هر ۱۵ ماژول با نسخه ZIP و تعیین انتقال/بازنویسی/رد.
- [ ] ثبت manifest وابستگی‌ها و گزارش ممیزی کامل قابل بازتولید.
**قبولی:** هیچ ماژولی بدون بررسی کد واقعی به‌عنوان آماده معرفی نشود.


### به‌روزرسانی اجرایی BingX — 2026-12-02
- [x] بررسی read-only symbol listing: `BTC-USDT` فعال گزارش شد.
- [x] افزودن مسیر اصلی Spot v2 و مسیر پشتیبان Historical Kline فقط در پاسخ 100204، با حفظ کامل symbol/market/interval/time window و provenance endpoint.
- [x] fallback بین endpointهای هم‌صرافی و هم‌Spot؛ هیچ ترکیب کندلی بین endpointها یا venueها انجام نمی‌شود.
- [x] fixture tests برای موفقیت مسیر اصلی، fallback به مسیر تاریخی و fail-closed در صورت شکست هر دو مسیر.
- [x] primary network smoke: BingX، BTC-USDT/Spot/1m، 20 کندل؛ PASS با endpoint Spot v2.
- [x] اجرای خود BingX adapter روی پنجره 5 دقیقه‌ای BTC-USDT در 30 روز قبل: PASS، 5 کندل از Historical Kline پس از 100204 از Spot v2؛ provenance endpoint و warning fallback ثبت شد.
- [ ] پوشش گسترده چندنمادی/چندتایم‌فریمی و ارزیابی gapها/تاریخچه بلندمدت BingX؛ smoke محدود فعلی اثبات پوشش کامل نیست.

## مرحله ۱ — قرارداد و اعتبارسنجی مستقل
- [x] تعریف Candle، EngineResult و BrainResult اولیه.
- [x] اعتبارسنجی پایه OHLCV، ترتیب، timestamp، duplicate و cutoff.
- [x] تست‌های مثبت و منفی پایه.
- [x] رد timestamp غیرصحیح، زمان بسته‌شدن نامرتب، کندل هم‌پوشان، OHLCV بولی و قیمت غیرمثبت.
- [x] تشخیص gap و interval نامنظم برای تایم‌فریم‌های ثابت s/m/h/d/w؛ انتقال هشدارها تا خروجی مغز.
- [x] پذیرش منعطف batch: حذف کندل باز/آینده و رکورد خراب به‌صورت جداگانه، مرتب‌سازی داده نامرتب، ادغام duplicateهای یکسان، حذف گروه duplicate متعارض و ثبت warning؛ داده بسته و سالم دیگر به‌خاطر یک رکورد معیوب از کل pipeline بیرون نمی‌ماند.
- [x] اجرای CI برای سیاست پذیرش منعطف؛ GitHub Actions run #116 روی commit bf476268c28c4c0c23dd5c86c09d1d24f3e40fa9: 87 passed.
- [x] تبدیل صریح ISO-8601 و datetime دارای timezone به UTC Unix milliseconds.
- [x] الزام واحد صریح برای timestamp عددی (s/ms)، رد زمان محلی مبهم و دقت زیر میلی‌ثانیه.
- [x] آداپتور آفلاین استاندارد OHLCV به timestamp normalizer متصل شد؛ timezone/واحد عددی صریح، close_time اجباری و ردیف معیوب قابل جداسازی است.
- [x] آداپتور تاریخی Binance Spot با endpoint عمومی بدون کلید API؛ mapping به Candle استاندارد، pagination، cutoff کندل بسته، retry/backoff محدود و provenance پایه.
- [x] fixture tests برای Binance: mapping، pagination، کندل باز، 429، خطای شبکه، malformed response و ورودی نامعتبر؛ CI روی commit 77455af12f24d2b7d9276753e357d04c14368395 موفق با 239 تست (run 46819609546).
- [x] آزمون واقعی محدود Binance Spot در primary smoke: BTCUSDT/1m، 5 کندل بسته، بدون credentials؛ نتیجه PASS در run 46898888245. پوشش بلندمدت در این smoke ارزیابی نشده است.
- [x] آداپتورهای Bybit، OKX، MEXC، KuCoin، Gate.io و Bitget fixture/CI و primary smoke دارند؛ به‌جز Bybit که GEO_BLOCKED است، providerهای یادشده در smoke مستقل PASS شدند. زنجیره محدود USDT-Spot به Runner متصل شده است.
- [x] adapter اختصاصی Kraken، Coinbase Exchange، HTX، Bitfinex، BingX، LBank V3 و Nobitex ساخته شده‌اند و fixture/CI-tested هستند؛ Kraken، Coinbase، HTX، Bitfinex و BingX در primary smoke آخر PASS شدند؛ Nobitex در smoke مستقل PASS شد؛ LBank به‌علت ابهام رسمی timestamp semantics هنوز live smoke نشده است.
- [ ] KCEX: مستندات رسمی OHLCV قابل اتکا پیدا نشده؛ هیچ endpoint حدسی اضافه نشود.
- [ ] Bit24: adapter مستقل هنوز پیاده‌سازی نشده است.
- [x] fallback ترتیبی و قابل‌ردیابی نسخه اول برای Spot/USDT: Binance، Bybit، OKX، MEXC، KuCoin، Gate، Bitget و HTX؛ خطای هر منبع به attempt جدا تبدیل می‌شود، source منتخب provenance دارد، و candleهای venueها با هم ادغام نمی‌شوند. Gate فقط base-volume را می‌پذیرد. واحد/quote ناسازگار وارد زنجیره نمی‌شود.
- [ ] گسترش fallback به گروه‌های quote و market جداگانه (USD/USDC/IRT و مشتقات) فقط بعد از قرارداد صریح قیمت/حجم؛ هیچ تبدیل یا cross-market fallback حدسی مجاز نیست.
- [ ] provenance کامل، symbol mapping، coverage window، cache و گزارش اختلاف قیمت/حجم/زمان بین منابع.
- [ ] اتصال CoinMarketCap و CoinGecko برای metadata/market context و داده تاریخی در حد دسترسی و محدودیت واقعی API؛ این منابع جایگزین خودکار OHLCV یک صرافی خاص نمی‌شوند.
- [ ] TradingView فقط برای نمایش/بازبینی بصری؛ نه scraping و نه منبع خودکار کندل.
- [x] fixture/CI برای adapterهای موجود اجرا شده است؛ آخرین کل مجموعه 469 passed است (run `46935536066`). primary live smoke محدود برای 11 provider PASS، یک GEO_BLOCKED و صفر FAILED دارد (run `46935534105`).
- [ ] smoke واقعی Bybit از منطقه مجاز؛ LBank فقط پس از تأیید رسمی timestamp semantics.
- [ ] آزمون تاریخچه گسترده و provenance برای همه providerهای قابل دسترس؛ smoke کوتاه جایگزین این مرحله نیست.

**قید:** فاز فعلی فقط دریافت تاریخی/آفلاین است؛ هیچ WebSocket زنده، سفارش یا اتصال به برنامه اصلی فعال نمی‌شود.
**قبولی:** ورودی خراب یا باز جدا شود و علت ثبت گردد؛ داده سالم باقی‌مانده تحلیل شود؛ داده آینده وارد تحلیل نشود؛ فقط وقتی هیچ کندل بسته و سالمی نماند کل درخواست متوقف شود.

## مرحله ۲ — نرمال‌سازی و context مشترک
- [x] simple/log returns، rolling return volatility و relative volume با baseline فقط از N کندل قبلی؛ warm-up و timestamp alignment صریح.
- [x] True Range و Wilder ATR با هم‌ترازی timestamp و warm-up صریح.
- [ ] lineage و cache مشترک و تزریق context به مصرف‌کنندگان مربوط.
**قبولی:** scale invariance و فرمول‌های نسخه‌دار.

## مرحله ۳ — موتورهای پایه
- [x] Swing pivot detection اولیه با زمان تشکیل و زمان تأیید جداگانه؛ هنوز در فاز سخت‌سازی است.
- [x] Swing: مرز confirmation نامتقارن، outside-bar دوگانه، عدم بازنویسی pivotهای تأییدشده با داده آینده و ورودی خراب.
- [ ] Swing: property-based گسترده؛ integration contract اولیه با Market Structure برقرار و CI شده است.
- [x] Market Structure اولیه: HH/HL/LH/LL/EQH/EQL، ATR tolerance، temporal/context alignment و EngineResult؛ run #157 با 105 تست موفق.
- [ ] Market Structure: کالیبراسیون و آزمون تاریخی SOL/ICP هنوز باقی است.
- [x] BOS / CHOCH اولیه: close-confirmation پس از Swing confirmation، طبقه‌بندی با bias قبلی، ATR buffer/fallback، جلوگیری از double-count و temporal alignment؛ run #177 با 119 تست موفق.
- [ ] BOS / CHOCH: کالیبراسیون و آزمون تاریخی SOL/ICP هنوز باقی است.
- [x] Trend و Momentum: EMA fast/slow و شیب‌ها، RSI Wilder + ROC؛ خروجی متقارن، abstention در warm-up و EngineResult مستقل؛ CI کل مجموعه تا ۱۹۲ تست موفق است، کالیبراسیون تاریخی باز است
- [x] Ichimoku اولیه: Tenkan/Kijun، ابر قابل‌مشاهده با جابه‌جایی زمانی صحیح، Chikou، شواهد جزئی در warm-up؛ CI کل مجموعه موفق است، کالیبراسیون تاریخی باز است
- [x] Volatility و Volume اولیه: ATR regime با baseline قبلی و جهت‌گیری فقط با return همسو؛ signed-volume flow با relative-volume اختیاری؛ CI کل مجموعه موفق است، کالیبراسیون تاریخی باز است
**قبولی:** هر موتور LONG/SHORT متقارن، evidence، abstention و تست ضد نشت داشته باشد. Swing detector به‌تنهایی رأی جهت‌دار نمی‌دهد.

## مرحله ۴ — موتورهای نقدینگی و نواحی
- [x] FVG اولیه: سه‌کندلی، زمان تأیید و چرخه touch/fill/invalidation فقط بعد از تشکیل؛ تماس دقیق با مرز ناحیه نیز touch شمرده می‌شود؛ تست‌های مرزی اضافه و CI run #344 با ۱۹۵ تست موفق است
- [x] Order Block اولیه: آخرین کندل مخالف پیش از displacement تأییدشده، ATR/fallback و چرخه touch/mitigation/invalidation؛ CI کل مجموعه تا ۱۹۲ تست موفق است
- [x] Liquidity Sweep اولیه: sweep wick فراتر از Swing تأییدشده + close برگشتی؛ ATR buffer/fallback و جلوگیری از double-count؛ CI کل مجموعه تا ۱۹۲ تست موفق است
- [x] Supply / Demand اولیه: ناحیه از کندل Swing تأییدشده و retest/mitigation فقط پس از confirmation؛ CI کل مجموعه تا ۱۹۲ تست موفق است
**قبولی:** تشخیص تشکیل، تأیید، mitigation و retest فقط با اطلاعات در دسترس همان زمان.

## مرحله ۵ — چندتایم‌فریمی و سناریو
- [x] MTF اولیه فقط از کندل‌های بسته‌شده تا as_of تایم‌فریم پایه استفاده می‌کند؛ کندل آینده/باز حذف و warning می‌گیرد؛ تایم‌فریم نامعتبر/هم‌سطح/پایین‌تر و نماد متفاوت رد می‌شود. سناریوها و invalidation چندتایم‌فریمی باز است.
- [x] سناریوهای LONG/SHORT اولیه بر پایه رأی معتبر MTF؛ قیمت مرجع از آخرین close بسته، invalidation از آخرین swing مخالفِ تأییدشده، buffer مبتنی بر ATR و target فقط از سطح swing واقعی؛ نبود هدف ساختگی نیست.
- [x] کنترل snapshot provenance و cutoff: snapshot پایه باید دقیقاً با ورودی سناریو تطبیق کند؛ تایم‌فریم آینده/ناسازگار در حمایت سناریو شمرده نمی‌شود.
- [x] پایش تاریخی سناریو: ACTIVE / INVALIDATED / TARGET_REACHED / EXPIRED / AMBIGUOUS؛ فقط کندل‌های بسته بعد از زمان ایجاد سناریو بررسی می‌شوند.
- [x] برخورد هم‌زمان target و invalidation در یک کندل به‌صورت AMBIGUOUS ثبت می‌شود؛ ترتیب درون‌کندلی حدس زده نمی‌شود.
- [x] سناریوی با زمان ایجاد جلوتر از as_of داده پایش رد می‌شود تا snapshot قدیمی به‌اشتباه ACTIVE گزارش نشود؛ تست رگرسیون و CI run #335 با ۱۹۳ تست موفق.
- [ ] سناریوهای چندمرحله‌ای و invalidation پویا؛ آزمون تاریخی و کالیبراسیون نسبت ریسک/بازده.
**قبولی:** هم‌ترازی زمانی و عدم look-ahead.

## مرحله ۶ — تجمیع و نمره‌دهی
- [x] قرارداد تجمیع اولیه و abstention.
- [x] group caps اولیه برای structure، flow و zones؛ وزن گروهی correlation cap شده است. ماتریس correlation تجربی و calibration هنوز باز است.
- [ ] تعیین coverage threshold با داده validation.
- [ ] کنترل تضاد و calibration.
**قبولی:** تست تضاد، تک‌موتور، صفر موتور معتبر، coverage ناکافی و استقلال LONG/SHORT.

## مرحله ۷ — آزمون تاریخی واقعی
- [x] موتور ارزیابی تاریخی عمومی: فقط prefix کندل‌های موجود تا لحظه سیگنال را به مغز می‌دهد؛ ورود از open کندل بعدی و خروج در close افق ثابت.
- [x] هزینه دوطرفه fee/slippage، LONG و SHORT جداگانه، abstention، پوشش، expectancy، win rate، profit factor و drawdown توالی معاملات غیرهم‌پوشان گزارش می‌شود؛ هش SHA-256 مجموعه کندل پاک‌سازی‌شده برای تکرارپذیری ثبت می‌شود.
- [x] باگ مرزی عدم پذیرش سیگنال روی کندل خروج اصلاح شد: معامله قبلی در close همان کندل پایان می‌یابد و سیگنال تازه از open کندل بعد وارد می‌شود؛ تست رگرسیون اضافه شد و run #328/#329 هر دو ۱۹۲ تست موفق دارند.
- [x] یک smoke end-to-end تاریخی برای SOL و ICP: هر دارایی 120 کندل 1m Spot/USDT؛ مسیر Bybit GEO_BLOCKED → Binance PASS → Runner عادی، 11 موتور VALID و coverage=1.0 (run 46898888245). این صرفاً pipeline smoke است، نه بک‌تست عملکرد.
- [ ] SOL و ICP با تاریخچه گسترده، checksum و provenance کامل؛ اجرای معیارهای ارزیاب تاریخی و نتیجه واقعی بازار هنوز باز است.
- [ ] walk-forward و out-of-sample.
- [ ] LONG و SHORT جداگانه، coverage، abstention، expectancy و drawdown.
- [ ] کنترل کارمزد/لغزش در صورت وجود داده.
**قبولی:** معیارها قبل از مشاهده test set ثبت شوند.

## مرحله ۸ — Shadow و تحویل
- [ ] ثبت خروجی بدون سفارش.
- [ ] گزارش تکرارپذیری و محدودیت‌ها.
- [ ] بازبینی امنیتی و نسخه‌بندی.
- [ ] آداپتور اتصال به برنامه اصلی، فقط با اجازه صریح.
**قبولی:** مستقل قابل اجرا، مستند، تست‌شده و بدون وابستگی پنهان.

## قاعده پیشرفت
هر مرحله فقط با کد، تست موفق و گزارش بسته می‌شود. وجود پوشه یا README به معنی تکمیل موتور نیست.


## ثبت پیشرفت آداپتور Bybit V5 — 2026-12-02

- کد مستقل دریافت OHLCV تاریخی Bybit در `adapters/bybit.py` اضافه شد؛ endpoint رسمی `GET /v5/market/kline`.
- دسته بازار باید صریحاً `spot`، `linear` یا `inverse` باشد؛ هیچ fallback یا ادغام خودکار بین این دسته‌ها انجام نمی‌شود.
- نگاشت intervalهای دقیقه/ساعت/روز/هفته به timeframe ثابت داخلی انجام می‌شود؛ interval ماهانه عمداً تا پشتیبانی معتبر از کندل‌های calendar-month رد می‌شود.
- پاسخ نزولی Bybit با pagination از انتهای بازه به عقب پیمایش و سپس با normalizer مشترک مرتب/اعتبارسنجی می‌شود.
- fixture tests برای نگاشت، pagination، cutoff کندل باز، category، ردیف خراب، API error، retry شبکه/429، timeout و ورودی نامعتبر اضافه شدند.
- **وضعیت در زمان ثبت:** CI این commit هنوز اجرا/تأیید نشده است؛ این adapter را فعلاً پیاده‌سازی‌شده اما تأییدنشده در نظر بگیرید.


## نتیجه آزمون آداپتور Bybit V5 — 2026-12-02

- GitHub Actions run `46821189035`، job `143255063774` روی commit شاخه `f47f7e9560ecae1524ec67df89a511d9ca8b18fd` موفق شد: **256 passed in 0.55s**.
- در اجرای نخست، 2 assertion از 256 تست به‌دلیل انتظار نادرست تست‌ها نسبت به قرارداد validator شکست خوردند؛ هر دو assertion اصلاح شدند و اجرای بعدی کامل سبز شد. رفتار production code برای این دو مورد تغییر نکرد.
- آداپتور Bybit اکنون از نظر fixture/unit tests تأیید شده است؛ تست شبکه واقعی، provenance شبکه‌ای و اتصال به Runner همچنان باز هستند.


## ثبت آداپتور تاریخی OKX V5 — 2026-12-02

- فایل `src/technical_brain/adapters/okx.py` برای endpoint عمومی `GET /api/v5/market/history-candles` اضافه شد.
- instrument type در ورودی اجباری است و فقط `spot`، `margin`، `swap` یا `futures` می‌پذیرد؛ داده بازارهای مختلف خودکار مخلوط نمی‌شوند.
- پاسخ OKX شامل timestamp، OHLC، volume و confirm است؛ فقط ردیف‌های `confirm=1` به normalizer مشترک می‌رسند. ردیف ناقص/تأییدنشده حذف و هشدار می‌گیرد.
- صفحه‌بندی نزولی با پارامتر `after` و cursor بر اساس قدیمی‌ترین timestamp انجام می‌شود. cursor غیرپیش‌رونده خطا می‌دهد.
- تایم‌فریم‌های روزانه/هفتگی با پسوند UTC صریح درخواست می‌شوند تا کندل UTC+8 ناخواسته با UTC مخلوط نشود. ماهانه پشتیبانی نمی‌شود چون validator فقط مدت ثابت را می‌پذیرد.
- ۱۸ تست fixture اضافه شد؛ شامل pagination، confirm، cutoff، market type، UTC bars، malformed row، API/HTTP rate limit، retry، timeout و cursor stall.
- اجرای نخست ۲۷۳ تست موفق و یک assertion نامناسب داشت؛ assertion اصلاح شد، نه منطق adapter.
- GitHub Actions run `46821902222` job `143257422731`: **274 passed in 0.66s**؛ run تکراری `46821898609` job `143257412196`: **274 passed in 0.63s**. هر دو روی commit `708b1cb043c4323af25293e1d8c5c60f0f3e2fe1` موفق شدند.
- fixture CI موفق است؛ تست واقعی شبکه، اتصال به Runner و provenance کامل هنوز انجام نشده‌اند.


## ثبت آداپتور تاریخی MEXC Spot — 2026-12-02

- فایل `src/technical_brain/adapters/mexc.py` برای endpoint عمومی `GET /api/v3/klines` اضافه شد؛ بازار فقط Spot است و هیچ دسته بازار دیگری به‌اشتباه پذیرفته نمی‌شود.
- symbol و interval طبق قرارداد رسمی MEXC ارسال می‌شوند؛ پاسخ آرایه‌ای با openTime، OHLC، volume و closeTime به قرارداد داخلی تبدیل می‌شود.
- pagination صعودی با startTime بعد از آخرین openTime انجام می‌شود؛ هر صفحه محدود به بازه درخواستی و سقف 1000 ردیف است.
- نکته مهم زمان‌بندی: نمونه رسمی MEXC closeTime را در مرز انتهای بازه نشان می‌دهد (open + duration)، در حالی که validator داخلی close_time را به‌صورت آخرین میلی‌ثانیه کندل نیاز دارد. adapter این مرز را فقط در حالت دقیقاً برابر open+duration به open+duration-1 تبدیل و warning ثبت می‌کند؛ close time از قبل inclusive بدون تغییر می‌ماند.
- ۱۷ تست fixture پوشش‌دهنده mapping، pagination، cutoff، close-time boundary، malformed rows، 429/418/5xx/network retry، timeout و ورودی نامعتبر اضافه شدند.
- اجرای اول 288 passed و دو assertion تست نامتناسب داشت؛ بازه زمانی fixture pagination و انتظار پیام خطای transport اصلاح شدند. سپس ممیزی نمونه رسمی closeTime یک ایراد واقعی مرزی را آشکار کرد و اصلاح کد همراه دو تست اضافه شد.
- GitHub Actions run `46822206927` job `143258437196`: **291 passed در 0.82s**؛ اجرای تکراری run `46822210383` job `143258447940`: **291 passed در 0.87s**؛ هر دو روی commit `d68d3267e1e30856b5294e7417a30847b101e2e5` موفق شدند.
- fixture CI موفق است؛ تست واقعی شبکه، اتصال به Runner و fallback هنوز باز هستند.


### وضعیت تکمیل adapterها تا 2026-12-02
- [x] Binance Spot — کد و fixture/CI
- [x] Bybit V5 — Spot/linear/inverse در adapter، کد و fixture/CI
- [x] OKX V5 — spot/margin/swap/futures در adapter، کد و fixture/CI
- [x] MEXC Spot — کد و fixture/CI
- [x] KuCoin Spot — کد و fixture/CI؛ run `46826205330`: 306 passed در 0.57s
- [x] Gate.io Spot — کد و fixture/CI؛ run `46826736101`: 323 passed در 0.91s
- [x] Bitget Spot — کد و fixture/CI؛ run `46827331910`: 341 passed در 0.68s
- [x] Kraken Spot OHLC — کد و fixture/CI؛ run `46827977487`: 356 passed در 0.66s؛ محدود به 720 کندل اخیر
- [x] Coinbase Exchange Spot — کد و fixture/CI؛ run `46828419337`: 372 passed در 0.72s؛ حداکثر 300 کندل در هر درخواست
- [x] HTX Spot Kline — کد و fixture/CI؛ run `46828947332`: 389 passed در 1.06s؛ حداکثر 2000 کندل اخیر
- [ ] منابع بعدی
- [ ] Network smoke test کنترل‌شده برای providerهای پیاده‌سازی‌شده؛ هنوز برای هیچ‌یک ثبت نشده است.


### ثبت Gate.io Spot — 2026-12-02
- [x] پیاده‌سازی endpoint عمومی `GET /api/v4/spot/candlesticks`؛ فقط Spot، symbol قالب `BASE_QUOTE`.
- [x] Pagination زمانی با `from/to` به‌جای `limit`؛ رعایت سقف 1000 نقطه و جلوگیری از هم‌پوشانی پنجره‌ها.
- [x] تشخیص تفاوت شکل پاسخ Gate برای quote volume و base volume؛ واحد در نتیجه adapter ثبت و اختلاط واحدها در یک پاسخ رد می‌شود.
- [x] حذف closed=false، cutoff کندل باز، retry محدود 429/5xx/network و جداسازی ردیف معیوب.
- [x] ۱۷ fixture test؛ GitHub Actions run `46826736101`، job `143273555923`: **323 passed in 0.91s** روی commit `4146708fd7374d77dc193291af496b3297561c43`.
- [ ] network smoke test، اتصال به Runner و fallback بین providerها همچنان باز هستند.


### ثبت Bitget Spot — 2026-12-02
- [x] پیاده‌سازی endpoint تاریخچه `GET /api/v3/market/history-candles`؛ category ثابت SPOT و OHLCV با base volume.
- [x] رعایت limit حداکثر 100 ردیف و بازه حداکثر 90 روز برای هر درخواست؛ دسترسی به تاریخچه قدیمی با درخواست‌های بازه‌ای پیوسته.
- [x] مدیریت exclusive start/end، پاسخ احتمالی اضافه در مرز endTime، cutoff، ردیف خراب و پنجره خالی.
- [x] ۱۸ fixture test؛ GitHub Actions run `46827331910`، job `143275523069`: **341 passed in 0.68s** روی commit `e903b6ceaaa4cdbf913b25def4a25bb97048cb93`.
- [ ] network smoke test، اتصال به Runner و fallback بین providerها همچنان باز هستند.


### ثبت Kraken Spot OHLC — 2026-12-02
- [x] پیاده‌سازی endpoint عمومی `GET /0/public/OHLC` و نگاشت pair صریح، intervalهای رسمی و schema هشت‌ستونی.
- [x] حذف اجباری آخرین ردیف چون طبق مستندات Kraken کندل جاری و commit‌نشده است.
- [x] تشخیص پنجره قدیمی‌تر از 720 ورودی و رد آن با خطای روشن؛ از ارائه تاریخچه ناقص به‌عنوان داده کامل جلوگیری می‌شود.
- [x] retry محدود HTTP 429، 5xx، network و JSON rate-limit؛ ۱۵ fixture test.
- [x] GitHub Actions run `46827977487`، job `143277701493`: **356 passed در 0.66s** روی commit `9a5ac2e514a06e1d70736c7c2bf8bc6ac8f78b2f`.
- [ ] Kraken Trades-to-OHLC برای تاریخچه قدیمی، network smoke test، اتصال به Runner و fallback بین providerها هنوز انجام نشده‌اند.


### ثبت Coinbase Exchange Spot — 2026-12-02
- [x] پیاده‌سازی endpoint عمومی `GET /products/{product_id}/candles` با product id صریح BASE-QUOTE.
- [x] نگاشت schema خاص Coinbase: `[time, low, high, open, close, volume]`؛ زمان ثانیه‌ای و close_time محاسبه‌شده از granularity ثابت.
- [x] pagination با پنجره‌های متوالی حداکثر 300 bucket؛ empty window باعث توقف نمی‌شود؛ max_pages guard از دریافت ناخواسته بازه بسیار بزرگ جلوگیری می‌کند.
- [x] فیلتر ردیف‌های قبل از start/خارج از صفحه، cutoff کندل باز و عدم ساخت candle مصنوعی برای بازه‌های بدون معامله.
- [x] ۱۶ fixture test؛ GitHub Actions run `46828419337`، job `143279164436`: **372 passed در 0.72s** روی commit `437825fa9a10c39b1008b185d2246794885d6932`.
- [ ] network smoke test، اتصال به Runner و fallback بین providerها همچنان باز هستند.


### ثبت HTX Spot Kline — 2026-12-02
- [x] پیاده‌سازی endpoint عمومی `GET /market/history/kline`؛ Spot-only، query symbol lowercase و output symbol canonical uppercase.
- [x] نگاشت `amount` به Base Volume؛ `vol` به‌عنوان quote turnover استفاده نمی‌شود.
- [x] رعایت سقف 2000 ردیف؛ چون endpoint start/end دلخواه ندارد، اگر پنجره درخواستی بیرون از oldest available باشد رد می‌شود.
- [x] ثبت هشدار Singapore timezone برای daily/weekly؛ تبدیل id ثانیه‌ای به epoch ms بدون جابه‌جایی دستی +8h.
- [x] ۱۷ fixture test؛ GitHub Actions run `46828947332`، job `143280936682`: **389 passed در 1.06s** روی commit `57eae6255afef82918268882d91c8a8de4080586`.
- [ ] network smoke test، اتصال به Runner و fallback بین providerها همچنان باز هستند.


### ثبت Bitfinex Spot Candles — 2026-12-02
- [x] پیاده‌سازی REST v2 historical candles با market type صریح Spot و رد funding/derivatives.
- [x] نگاشت MTS میلی‌ثانیه‌ای و schema رسمی OHLCV؛ تایم‌فریم‌های ثابت تا 14D.
- [x] pagination پنجره‌ای حداکثر 10,000 ردیف، ادامه از صفحه خالی، pacing حداقل 2.1 ثانیه و retry محدود HTTP/JSON rate-limit.
- [x] اصلاح symbol normalization و جلوگیری از retry نامحدود پاسخ JSON rate-limit.
- [x] ۱۱ تست اختصاصی؛ CI run `46845862596`، job `143337840606`: **400 passed در 0.82s** روی SHA `55295ab1f6de3e60b731c9871ef059e03d5d7d12`.
- [ ] network smoke test، اتصال به Runner و fallback بین providerها همچنان باز هستند.


### ثبت BingX Spot Historical Kline — 2026-12-02
- [x] پیاده‌سازی endpoint عمومی تاریخی `/openApi/market/his/v1/kline`؛ Spot-only و بدون credential.
- [x] نگاشت 8 ستونی پاسخ؛ حفظ closeTime رسمی و انتقال Base Volume، نه quote turnover.
- [x] محدودیت 500 ردیف، pagination هم‌تراز با مرز کندل، ادامه در صفحه خالی و guard برای max_pages.
- [x] retry محدود HTTP/API rate limit و خطای شبکه؛ weekly boundary با دوشنبه UTC.
- [x] ۱۰ تست اختصاصی؛ CI run `46846289848`، job `143339315580`: **411 passed در 1.09s** روی SHA `cc58c8c38f52633fb607773a81136d077d21374f`.
- [ ] network smoke test، اتصال به Runner و fallback بین providerها همچنان باز هستند.


### ثبت LBank V3 Spot Historical Kline — 2026-12-02
- [x] آداپتور مستقل POST V3 با category صریح Spot و symbol قالب base_quote.
- [x] نگاشت timestamp میلی‌ثانیه‌ای و OHLC؛ qty به‌عنوان Base Volume و amount صرفاً turnover.
- [x] timestamp semantics اجباری و fail-closed؛ چون مستندات رسمی مشخص نکرده‌اند timestamp زمان open است یا close.
- [x] intervalهای ثابت intraday، سقف 1000 ردیف، pagination پنجره‌ای، empty-page continuation، cutoff و retry محدود.
- [x] ۱۱ تست اختصاصی؛ CI run `46846942686`، job `143341527608`: **423 passed در 0.64s** روی SHA `8bd126914e63eb53b54dbb62296ea4e8a48feb4f`.
- [ ] تأیید timestamp semantics با public network response، network smoke test، اتصال به Runner و fallback end-to-end.


### بررسی اولیه KCEX — 2026-12-02
- [ ] آداپتور KCEX عمداً شروع نشد: در منابع رسمی عمومی KCEX، endpoint مشخص OHLCV، schema timestamp/volume، pagination و rate limit قابل تأیید پیدا نشد.
- [ ] نتیجه جست‌وجوی یک دامنه ثالث با مسیرهای مشابه API به‌عنوان مستند رسمی KCEX پذیرفته نشد؛ قبل از کدنویسی باید مالکیت دامنه/مستندات و قرارداد واقعی endpoint از منبع رسمی KCEX تأیید شود.
- [ ] تا زمان تأیید، هیچ endpoint حدسی، scraping وب‌سایت یا تقلید از API صرافی دیگر به‌عنوان KCEX اضافه نمی‌شود.


### ثبت Nobitex Spot UDF Historical OHLCV — 2026-12-02
- [x] آداپتور مستقل `GET /market/udf/history` با symbol صریح Spot، resolution و from/to ثانیه‌ای.
- [x] نگاشت آرایه‌های موازی t/o/h/l/c/v؛ close_time دقیق میلی‌ثانیه‌ای از timestamp شروع و duration ثابت.
- [x] صفحه‌بندی page-based با سقف 500 کندل، no_data طبیعی، اعتبارسنجی طول آرایه‌ها و max_pages guard.
- [x] cutoff کندل باز، جداسازی row معیوب، retry محدود و عدم ساخت کندل مصنوعی.
- [x] guard محافظه‌کارانه برای درخواست intraday قبل از 2022-03-21 UTC؛ مستندات فقط می‌گویند minute history از آغاز 1401 موجود است و timestamp دقیق UTC را مشخص نمی‌کنند.
- [x] 17 تست اختصاصی؛ CI SHA `12b0a6852953fcb655acea6093c84b8c223bc71a`، PR run `46847888670`، job `143344740774`: **440 passed در 1.11s**.
- [ ] network smoke test واقعی، اتصال به Runner و provenance/fallback end-to-end همچنان باز هستند.

### بازبینی مجدد KCEX رسمی — 2026-12-02
- [x] دامنه رسمی موردنظر KCEX با نتایج رسمی فعلی `kcex.com` شناسایی شد؛ مستندات عمومی رسمی OHLCV/REST قابل تأیید پیدا نشد.
- [x] مخزن `kkcex/api-docs` با دامنه `kkcex.com` و آخرین به‌روزرسانی 2022، متعلق به نام/دامنه متفاوت KKCex است؛ برای KCEX استفاده نمی‌شود.
- [ ] adapter KCEX تا انتشار/تأیید endpoint رسمی و قرارداد timestamp/pagination/rate limit مسدود می‌ماند؛ هیچ endpoint حدسی یا scraping اضافه نمی‌شود.


### بررسی Bit24 — 2026-12-02
- [ ] مستندات رسمی عمومی Bit24 برای OHLCV، endpoint تاریخچه، schema زمان/حجم، pagination و rate limit در منابع رسمی قابل تأیید پیدا نشد.
- [ ] یک پروژه ثالث غیررسمی ادعا می‌کند Bit24 کندل ارائه می‌دهد، اما endpointهای استخراج‌شده/غیررسمی آن به‌عنوان قرارداد رسمی پذیرفته نمی‌شوند.
- [ ] تا زمان انتشار یا تأیید مستقیم مستندات/API از خود Bit24، adapter ساخته نمی‌شود؛ از scraping سایت یا حدس‌زدن endpoint استفاده نخواهد شد.


### Smoke test شبکه‌ای واقعی Nobitex و اصلاح واحد قیمت — 2026-12-02
- [x] اسکریپت کنترل‌شده read-only برای دریافت آخرین کندل 1m از UDF و قیمت آخرین معامله از اردربوک BTCIRT اضافه شد؛ دو GET عمومی، بدون credential، WebSocket یا سفارش.
- [x] اجرای واقعی موفق: run `46849850172`، job `143351455446`، SHA `5cab0a7cceecaf57dc44ee0d52b2a1cfbd7547d9`. آخرین کندل 45 ثانیه عمر داشت؛ نسبت orderbook/UDF برابر 10.0.
- [x] اختلاف مقیاس شناسایی و تأیید شد: UDF در BTCIRT تومان، اردربوک ریال. `NobitexFetchResult` اکنون `price_unit=TOMAN` و `volume_unit=BASE_ASSET` را ارائه می‌دهد؛ هیچ تبدیل پنهانی انجام نمی‌شود.
- [x] تست‌های parser و classifier برای پاسخ معتبر، no_data، آرایه نامتوازن، timestamp نامعتبر/کهنه/آینده، OHLC/volume ناسالم و طبقه‌بندی واحد اضافه شدند.
- [x] CI روی SHA کد `5cab0a7cceecaf57dc44ee0d52b2a1cfbd7547d9`: run `46849850230`، job `143351456133`: **451 passed در 1.05s**.
- [ ] smoke test سایر providerها، بررسی واحد قیمت سایر نمادهای Nobitex، اتصال adapter به Runner و fallback/provenance end-to-end همچنان باز هستند. این smoke test فقط یک snapshot محدود BTCIRT را ثابت می‌کند.


### Smoke test شبکه‌ای Binance / Bybit / OKX — 2026-12-02
- [x] اسکریپت probe از توابع adapter واقعی استفاده می‌کند و برای Spot BTC/USDT، تایم‌فریم 1m، پنجره کوتاه و حداکثر چند صفحه درخواست می‌فرستد.
- [x] Binance: چهار کندل بسته معتبر از دو صفحه؛ PASS.
- [x] OKX: چهار کندل بسته معتبر از دو صفحه؛ PASS.
- [x] Bybit: HTTP 403 با پیام مسدودبودن CloudFront از منطقه Runner؛ GEO_BLOCKED، نه PASS و نه خطای schema/fixture.
- [x] workflow run `46850447272`، job `143353485813`، SHA `3b3261e12f6401524751c3d9242906ebd2799646`: دو provider موفق، یک provider جغرافیایی مسدود، صفر خطای داده در دو provider موفق.
- [ ] آزمون Bybit از runner/منطقه مجاز و سپس ادامه smoke test برای providerهای باقی‌مانده.
