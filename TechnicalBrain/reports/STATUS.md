# وضعیت اجرایی جاری مغز تکنیکال — 2026-12-02

## نسخه، تست‌ها و PR
- آخرین SHA کد smoke: `bfbe910edfd3d205166ebe7809399fda43956379`؛ آخرین SHA کد و تست CI‌شده: `20bd5242ad58f423699cc33b27a80bedd2de00d3`.
- CI مستقل آخرین SHA: run `46935536066`، job `143656081725`، **469 passed در 1.26s**؛ success.
- آخرین primary smoke و SOL/ICP end-to-end: run `46935534105`، job `143656074394`، SHA کد smoke `bfbe910...`؛ success.
- PR #11 باز، Draft و merged=false است. Merge انجام نشود.

## وضعیت آزمون عمومی providerها
آزمون جداگانه BTC/Spot/1m فقط REST عمومی read-only بود؛ بدون کلید، WebSocket یا سفارش:
- **11 PASS:** Binance، OKX، MEXC، KuCoin، Gate.io، Bitget، Kraken، Coinbase Exchange، HTX، Bitfinex و BingX.
- **1 GEO_BLOCKED:** Bybit؛ پاسخ HTTP 403 از CloudFront به‌علت منطقه Runner.
- **0 FAILED:** BingX پس از تغییر مسیر Kline به PASS رسید؛ جزئیات endpoint در بخش BingX پایین‌تر آمده است.
- Probe جداگانه adapter در همان run: پنجره 5 دقیقه‌ای BTC-USDT در 30 روز قبل، `accepted_candles=5`، `source_endpoints=["/openApi/market/his/v1/kline"]` و warning `BINGX_SPOT_V2_KLINE_100204_FALLBACK_TO_HISTORICAL_KLINE`؛ بدون credential یا معامله.
- **Nobitex:** آزمون مستقل قبلی PASS شده؛ محدود به BTCIRT UDF و orderbook.
- **LBank:** به‌علت نامشخص‌بودن رسمی معنای timestamp، smoke زنده اجرا نشده و adapter همچنان fail-closed است.

## اتصال واقعی fallback به Runner — SOL و ICP
در دو smoke واقعی با اولویت‌های متفاوت provider:
- run 46898888245: Bybit GEO_BLOCKED شد و Binance برای SOL و ICP هر کدام 120 کندل 1m Spot/USDT تأمین کرد؛ هر 11 موتور VALID و coverage=1.0 بود.
- run 46899963526: همان مسیر Bybit→Binance تکرار شد؛ خروجی snapshot هر دو SHORT بود.
- **آخرین اجرا، run `46935534105`:** پس از GEO_BLOCKED شدن Bybit، SOL از MEXC و ICP از OKX دریافت شد؛ هر دو 120 کندل بسته 1m. SOL هر 11 موتور VALID و coverage=1.0 داشت؛ ICP 9 موتور VALID و دو Abstain در `liquidity_sweep` و `supply_demand` داشت و coverage=0.7333 بود. SOL NEUTRAL و ICP LONG شد.
- خروجی آخرین snapshot: SOL برابر NEUTRAL با score=5.03 (long=4.97، short=5.03)؛ ICP برابر LONG با score=6.25 (long=6.25، short=3.75). اینها امتیاز heuristic هستند، نه احتمال برد.
- تغییر score/direction بین اجراها وابستگی خروجی به پنجره داده را نشان می‌دهد؛ این اعداد احتمال برد، توصیه معامله یا اثبات عملکرد آینده نیستند.

## معماری fallback فعلی و محدودیت‌ها
- adapters/fallback.py و source_runner.py مسیر دریافت تاریخی، fallback و Runner عادی را به هم وصل می‌کنند.
- نسخه اول fallback فقط گروه **Spot با quote دقیق USDT** را پشتیبانی می‌کند: Binance، Bybit، OKX، MEXC، KuCoin، Gate.io، Bitget و HTX.
- در آزمایش واقعی، Bybit→Binance و سپس Bybit→MEXC برای SOL و Bybit→OKX برای ICP به Runner تحویل داده شده‌اند.
- USD، USDC، IRT و مشتقات عمداً به زنجیره USDT وارد نمی‌شوند. کندل‌های venueها با هم ادغام نمی‌شوند؛ منبع برنده و تمام تلاش‌های قبلی در provenance جدا ثبت می‌شوند.
- نماد ورودی موتور canonical مانند SOLUSDT است؛ نماد provider در metadata جداست. نگاشت تایم‌فریم هر provider قبل از فراخوانی adapter انجام می‌شود.
- Gate فقط وقتی وارد fallback می‌شود که پاسخ واقعی volume_unit=base داشته باشد؛ quote-volume جایگزین base-volume نمی‌شود.

## موارد مسدود یا باقی‌مانده
- BingX: مسیر اصلی Spot v2 و fallback Historical Kline روی 100204 برقرار است. run `46935534105` هم 20 کندل اخیر BTC-USDT/1m را با Spot v2 گرفت و هم با فراخوانی خود adapter برای پنجره 30 روز قبل، 5 کندل تاریخی را از `/openApi/market/his/v1/kline` دریافت کرد؛ status=PASS و warning صریح fallback ثبت شد. برخی پنجره‌های نزدیک Historical همچنان 100204 می‌دهند.
- Bybit: تکرار آزمون از منطقه مجاز؛ خطای فعلی محدودیت جغرافیایی Runner است.
- LBank: تعیین رسمی timestamp semantics پیش از هر smoke/فعال‌سازی.
- KCEX: API رسمی OHLCV قابل اتکا پیدا نشده؛ endpoint حدسی اضافه نمی‌شود.
- Bit24: adapter مستقل هنوز پیاده‌سازی نشده.
- تکمیل cache، provenance زمانی دریافت، گزارش اختلاف بین منابع، گسترش fallback به گروه‌های quote مستقل، آزمون پوشش بلندمدت و SOL/ICP چندتایم‌فریم.
- ممیزی فرمول‌ها، walk-forward، out-of-sample و کالیبراسیون امتیاز همچنان باز است.

## مرزهای استقلال و ایمنی
- 11 موتور رأی‌دهنده و 14 adapter تاریخی در کد ثبت شده‌اند.
- تمام دریافت‌های آزمایش‌شده bounded historical REST هستند؛ هیچ stream، polling پس‌زمینه، WebSocket، کلید خصوصی، سفارش یا معامله‌ای فعال نیست.
- هیچ اتصال به TradingSignalAIPro، Genesis یا Radar ایجاد نشده است؛ اتصال به برنامه اصلی فقط با اجازه نهایی انجام می‌شود.
- نتیجه 469 تست، صحت قراردادهای تست‌شده را نشان می‌دهد، نه دقت معاملاتی یا سودآوری.

---

# گزارش وضعیت رسمی TechnicalBrain

تاریخ بازبینی: 2026-12-02
شاخه: `technicalbrain/standalone-foundation`
PR: #11 — Draft و باز، ادغام‌نشده

## وضعیت اجرایی تأییدشده

- مغز مستقل است؛ هیچ اتصال اجرایی به TradingSignalAIPro، Radar یا Storm Genesis ندارد.
- تحلیل فقط بر OHLCV تاریخی/بسته انجام می‌شود؛ دریافت provider به درخواست محدود REST است. هیچ stream، polling پس‌زمینه، WebSocket یا سفارش معاملاتی فعال نیست.
- ثبت پیش‌فرض در `src/technical_brain/registry.py` دقیقاً **۱۱ موتور** می‌سازد:
  1. Market Structure
  2. BOS / CHOCH
  3. Trend
  4. Momentum
  5. Ichimoku
  6. Volatility
  7. Volume
  8. FVG
  9. Order Block
  10. Liquidity Sweep
  11. Supply / Demand
- Swing موتور رأی‌دهنده مستقل نیست؛ ابزار ساختاری مورد استفاده چند موتور است.
- Runner، آماده‌سازی منعطف batch، تجمیع LONG/SHORT و گزارش abstention/error پیاده‌سازی شده‌اند.
- MTF، Scenario، Scenario Outcome Monitor و Historical Evaluation Framework پیاده‌سازی شده‌اند؛ MTF و Scenario در default registry به‌عنوان موتور دوازدهم اضافه نشده‌اند و ورودی مستقل/صریح دارند.

## تاریخچه آزمون‌های نرم‌افزاری و adapterها

موارد این بخش سوابق زمانی مراحل قبلی‌اند؛ عباراتی مانند «به Runner وصل نیست» وضعیت همان زمان را توصیف می‌کنند و با اتصال fallback محدود USDT-Spot که در snapshot ابتدای فایل ثبت شده، جایگزین شده‌اند.

- GitHub Actions run #318: **موفق — ۱۹۲ تست عبور کرده‌اند**. لینک: https://github.com/saeidroo/Sang/actions/runs/46756618749
- پس از اصلاح FVG، run #344 روی commit `cf04ed8b8eefccfb3e667c0384dba7288181bb9a` موفق شد: **۱۹۵ تست عبور کرده‌اند**. لینک: https://github.com/saeidroo/Sang/actions/runs/46759712810
- اصلاح FVG: تماس دقیق قیمت با مرز ناحیه اکنون touch محسوب می‌شود؛ لمس مرز به‌تنهایی fill محسوب نمی‌شود. دو تست رگرسیون bullish و bearish اضافه شد.
- اصلاح ارزیاب تاریخی: سیگنال صادرشده در close کندل خروج دیگر بی‌دلیل حذف نمی‌شود؛ ورود آن از open کندل بعدی است و با معامله قبلی هم‌پوشانی ندارد.
- اصلاح پایش سناریو: اگر زمان ساخت سناریو از as_of داده پایش جلوتر باشد، به‌جای ACTIVE گمراه‌کننده، ERROR با علت صریح برمی‌گردد. تست رگرسیون اضافه شد و run #335 روی commit `fc82eebbdf136ec1b2671ce4cb2568e3c154d7e6` با **۱۹۳ تست موفق** پایان یافت. لینک: https://github.com/saeidroo/Sang/actions/runs/46758609268
- کد موتور ارزیابی تاریخی نیز در run #316 با ۱۹۲ تست موفق پوشش داده شده بود.
- این نتیجه فقط صحت قراردادها و رفتارهای تست‌شده نرم‌افزار را نشان می‌دهد؛ دقت پیش‌بینی یا سودآوری بازار را ثابت نمی‌کند.

## اجزای پیاده‌سازی‌شده

- قراردادهای Candle، AnalysisRequest، EngineResult و BrainResult.
- اعتبارسنجی OHLCV، timestamp، duplicate، overlap، gap و cutoff.
- آماده‌سازی منعطف: حفظ ردیف‌های سالم، جداسازی ردیف خراب/باز/آینده، مرتب‌سازی و هشداردهی.
- تبدیل timestamp صریح به UTC milliseconds و آداپتور استاندارد OHLCV آفلاین.
- True Range، Wilder ATR، Feature Context و Swing causal detector.
- ۱۱ موتور ثبت‌شده در فهرست بالا با تست‌های واحد و سازگاری runner.
- تجمیع امتیاز با سقف گروهی اولیه، امتیاز مستقل LONG/SHORT و coverage.
- MTF با cutoff زمانی، ساخت سناریو و invalidation ساختاری.
- پایش نتیجه سناریو با وضعیت‌های ACTIVE، INVALIDATED، TARGET_REACHED، EXPIRED و AMBIGUOUS.
- ارزیاب تاریخی با prefix-only signal generation، ورود از open کندل بعد، خروج در افق ثابت، هزینه دوطرفه، عدم هم‌پوشانی و SHA-256 ورودی.

## موارد باز برای تکمیل و تحویل

1. ممیزی فرمول‌به‌فرمول تمام ۱۱ موتور و رفع هر ایراد اثبات‌شده؛ عبور تست به‌تنهایی تأیید کیفیت معاملاتی نیست.
2. تکمیل تطبیق ۱۵ ماژول منبع با ZIP مبنا و manifest قابل بازتولید.
3. lineage/cache و تزریق Feature Context مشترک به مصرف‌کنندگان مربوط.
4. property-based و تست‌های مرزی گسترده‌تر برای Swing و قراردادهای زمانی.
5. بازبینی کنترل هم‌بستگی، گروه‌بندی شواهد، coverage threshold و کالیبراسیون امتیاز.
6. اجرای ارزیابی روی داده واقعی SOL و ICP با منبع، checksum و provenance؛ هنوز نتیجه واقعی بازار ثبت نشده است.
7. walk-forward و out-of-sample و گزارش جداگانه LONG/SHORT، coverage، abstention، expectancy و drawdown.
8. Shadow logging، گزارش تکرارپذیری، بازبینی امنیتی و نسخه‌بندی.

## سیاست منابع داده چندگانه — 2026-12-02

- درخواست کاربر: مغز نباید با از دسترس خارج شدن یک منبع داده متوقف شود؛ منابع مدنظر شامل CoinMarketCap، Binance، TradingView، Nobitex، Bit24، Bybit، LBank، KCEX و MEXC است.
- سیاست منبع در `adapters/README.md` ثبت شد و معیارهای پیاده‌سازی در ROADMAP اضافه شد.
- گروه صرافی‌های OHLCV هدف: Binance، Bybit، OKX، MEXC، KuCoin، Gate.io، Bitget، Kraken، Coinbase، HTX، Bitfinex، BingX، LBank، KCEX، Nobitex و Bit24.
- CoinMarketCap و CoinGecko برای metadata/market context و داده تاریخی در محدوده مجاز API در نظر گرفته شدند؛ جایگزین OHLCV همان بازار/صرافی نیستند.
- TradingView فقط نمودار و بازبینی بصری است؛ scraping یا اتکای خودکار به endpoint غیررسمی انجام نمی‌شود.
- fallback باید فقط بین منابع هم‌ارز از نظر نماد، نوع بازار، قرارداد، تایم‌فریم و بازه زمانی باشد. داده چند صرافی در یک کندل مصنوعی ادغام نمی‌شود.
- هر منبع باید provenance، mapping نماد، محدوده پوشش، زمان دریافت و خطاهای خودش را ثبت کند.
- **وضعیت جاری این بند superseded شده است:** اکنون ۱۴ آداپتور تاریخی در کد موجود است؛ نتایج شبکه‌ای و محدودیت هر provider در snapshot ابتدای فایل و adapters/README.md ثبت شده است.
- مرحله بعد: پیاده‌سازی آداپتور تاریخی providerها به‌صورت مرحله‌ای، با fixture و تست timeout/rate-limit/pagination/خرابی پاسخ؛ سپس ارزیابی SOL و ICP با provenance. هیچ اتصال زنده یا اتصال به برنامه اصلی فعال نمی‌شود.

## محدودیت‌های قطعی

- ۱۹۵ تست موفق به معنی ۱۹۵ معامله موفق یا اثبات سودآوری نیست.
- نمره فعلی heuristic و کالیبره‌نشده است؛ احتمال برد محسوب نمی‌شود.
- تا وقتی داده واقعی و آزمون out-of-sample نگذشته، مغز برای استفاده معاملاتی تأیید نشده است.
- هیچ قابلیت یا موتور جدیدی در این مرحله اضافه نمی‌شود؛ فقط ممیزی، اصلاح، تست و مستندسازی کد موجود انجام می‌شود.
- اتصال به برنامه اصلی فقط در انتهای کار و با اجازه صریح انجام می‌شود.
- PR #11 بدون اجازه صریح merge نمی‌شود.

## معیار بستن کار

هر مورد فقط وقتی کامل محسوب می‌شود که کد موجود بررسی شده باشد، تست مرتبط عبور کند و گزارش قابل بازبینی داشته باشد. وجود فایل یا عبور CI به‌تنهایی معیار تحویل نهایی نیست.


## ممیزی اخیر امتیازدهی و ساختار

- فایل‌های `scoring.py`، `registry.py`، `runner.py` و قراردادهای خروجی بازبینی شدند.
- دسته‌بندی پیش‌فرض ۱۱ موتور بررسی شد: Structure (Market Structure/BOS/Trend/Ichimoku)، Flow (Momentum/Volume)، Zones (FVG/Order Block/Supply-Demand) و شواهد مستقل Volatility و Liquidity.
- منطق سقف گروهی، coverage، حذف abstention از میانگین، اعتبارسنجی score/weight و تقارن محاسبه LONG/SHORT بررسی شد.
- در این بازبینی، ایراد قطعی در فرمول تجمیع فعلی اثبات نشد؛ بنابراین برای جلوگیری از تغییر بی‌دلیل، `scoring.py` دست‌کاری نشد.
- تست‌های موجود Market Structure و BOS/CHOCH شامل تأیید زمانی swing، رد شکست صرفاً wick، فیلتر ATR و جلوگیری از دوباره‌شماری شکست چند سطح در یک کندل هستند.
- مورد باز برای بررسی بعدی: اثر ماندگاری زمانی رویدادهای Liquidity Sweep و BOS بر امتیاز فعلی؛ پیش از تغییر باید با تعریف رفتار مورد انتظار و آزمون تاریخی تعیین تکلیف شود.


## اصلاح تازگی شواهد Liquidity Sweep

- ممیزی نشان داد امتیاز Liquidity Sweep قبلاً هر sweep تأییدشده در کل تاریخچه ورودی را با رأی کامل می‌شمرد؛ سن رویداد در امتیاز اثر نداشت.
- اصلاح حداقلی: قدرت هر رویداد اکنون با ضریب تازگی `1 / (1 + age_candles / 50)` تعدیل می‌شود و در قدرت sweep ضرب می‌شود.
- سن رویداد و ضریب تازگی در metadata شواهد ثبت می‌شوند؛ تشخیص sweep و تعریف رویداد تغییر نکرده است.
- آزمون رگرسیون افزوده شد: همان sweep با افزودن ۱۰۰ کندل بعدی باید امتیاز LONG کمتری از حالت تازه داشته باشد.
- GitHub Actions روی PR merge commit شامل این تغییر: **۱۹۵ تست موفق** (run #356، job تست موفق؛ 0.31s).
- Push workflow برای commit نهایی نیز در حال اجرا بود؛ نتیجه نهایی آن جداگانه بررسی می‌شود.


## تکمیل ممیزی چرخه عمر Supply/Demand و Liquidity Sweep

- Liquidity Sweep: رویدادهای قدیمی دیگر با قدرت کامل رأی نمی‌دهند؛ تازگی و قدرت sweep هر دو در وزن شواهد دخالت دارند.
- Supply/Demand: یک ایراد چرخه عمر پیدا شد؛ اسکن پس از اولین mitigation متوقف می‌شد و شکست نهایی بعدی zone ثبت نمی‌شد.
- اصلاح حداقلی: ثبت mitigation حفظ شد، اما اسکن ادامه می‌یابد تا close-through بعدی نیز در `invalidated_at_index` ثبت شود.
- آزمون رگرسیون برای توالی «تأیید zone ← لمس/mitigation ← بسته‌شدن بعدی بیرون zone» اضافه شد.
- تأیید GitHub Actions روی commit آزمون Supply/Demand: **۱۹۷ تست موفق در ۰٫۵۹ ثانیه** (run #363، push).
- تأیید قبلی recency اصلاح Liquidity Sweep: **۱۹۶ تست موفق در ۰٫۵۱ ثانیه** (run #358، push).


## اجرای مرحله اول آداپتور Binance — 2026-12-02

- فایل جدید adapters/binance.py: دریافت تاریخی کندل Spot از endpoint عمومی Binance با استفاده از کتابخانه استاندارد Python و بدون API key.
- قرارداد خروجی: AnalysisRequest/Candle استاندارد؛ provider=binance و market_type=spot همراه symbol، timeframe، بازه درخواستی، تعداد ردیف، تعداد صفحه، warning و error در نتیجه آداپتور.
- کنترل‌ها: تایم‌فریم‌های رسمی پشتیبانی‌شده، symbol normalization، UTC milliseconds، start/end محدود، pagination با cursor بر اساس آخرین open time، حذف کندل باز/آینده از طریق cutoff مشترک، retry محدود برای 429/5xx و خطای شبکه، توقف امن روی پاسخ ناقص/نامعتبر.
- تست‌های جدید: ۱۱ fixture test برای mapping، pagination، cutoff کندل باز، retry 429، پایان retry، خطای شبکه، ردیف malformed، پاسخ غیرلیستی و ورودی نامعتبر.
- آخرین CI برای commit 77455af12f24d2b7d9276753e357d04c14368395: run 46819609546، job 143249753857، موفق؛ 239 passed در 0.59s.
- CI قبلی پیش از adapter روی commit bea82fde2d5a794b7e53730c49c47b6cbd0ae20f: 228 passed در 0.50s.
- هنوز انجام نشده: تست شبکه واقعی adapter با endpoint Binance، تست timeout مستقل با transport واقعی، ثبت داده واقعی SOL/ICP، fallback به provider دوم، cache، مقایسه بین‌منبعی و آداپتورهای Bybit/OKX/MEXC/KuCoin/Gate/Bitget و منابع ایرانی.
- هیچ WebSocket، stream زنده، سفارش، Genesis/Radar integration یا اتصال به برنامه اصلی فعال نشده است. PR #11 همچنان باز و ادغام‌نشده است.


## نتیجه نهایی CI آداپتور Binance — 2026-12-02

- اصلاحات آخر `binance.py`: شمارش `received_rows` اکنون تمام ردیف‌های برگشتی provider را شامل می‌شود، حتی ردیف‌های malformed؛ اعتبارسنجی timeout و backoff نیز ورودی‌های non-finite، غیرعددی و bool را رد می‌کند.
- دو تست جدید: `test_received_row_count_includes_malformed_provider_rows` و `test_non_finite_retry_timing_parameters_are_rejected`.
- Commit شاخه شامل تغییرات: `3b56a0edaa7d53c95927162d04d4972370592c24`.
- GitHub Actions run `46820042298`، job `143251207026`: **موفق**؛ لاگ همان job صریحاً `241 passed in 0.84s` را نشان می‌دهد.
- workflow مربوط به PR #11 کد شاخه را همراه base در merge commit آزمایشی `c16de3d092a2a6854b3f0393b7560758fa3169e4` تست کرده است؛ این SHA merge آزمایشی است، نه commit شاخه.
- این CI fixture/unit tests را تأیید می‌کند؛ اتصال شبکه واقعی Binance همچنان تست نشده و adapter هنوز به Runner وصل نیست.


## پیاده‌سازی اولیه آداپتور Bybit — در انتظار CI

- فایل `src/technical_brain/adapters/bybit.py` و تست‌های `tests/test_bybit_adapter.py` اضافه شده‌اند؛ آداپتور در `adapters/__init__.py` export شده است.
- endpoint رسمی: `GET /v5/market/kline`. categoryهای `spot`، `linear` و `inverse` صریح و مجزا هستند.
- intervalهای ثابت دقیقه/ساعت/روز/هفته به timeframe داخلی تبدیل می‌شوند؛ interval ماهانه فعلاً رد می‌شود تا close boundary ماه تقویمی به‌اشتباه به‌صورت مدت ثابت محاسبه نشود.
- چون API کندل‌ها را نزولی برمی‌گرداند، pagination از end بازه به عقب حرکت می‌کند؛ close_time با مدت interval محاسبه و داده از normalizer/validator مشترک عبور می‌کند.
- fixture tests پوشش‌دهنده mapping، نزولی بودن پاسخ، pagination، cutoff، تفکیک category، malformed rows، API error، retry، timeout و ورودی نامعتبر هستند.
- هنوز **CI تأیید نشده** و هیچ تست شبکه واقعی انجام نشده؛ کد به Runner و برنامه اصلی متصل نیست.


## نتیجه CI آداپتور Bybit V5 — 2026-12-02

- CI نخست روی commit `a4803bfbc1031d6eacb215bcb1191880843a06e9` دو assertion تست را رد کرد: تست cutoff انتظار کد خطای نادرست داشت و تست transport سفارشی پیام خطای نامتناسب را assert می‌کرد. مجموع همان اجرا: 254 passed، 2 failed.
- فقط انتظارهای تست با رفتار واقعی قرارداد مشترک هماهنگ شدند؛ منطق adapter برای پنهان‌کردن شکست‌ها تغییر نکرد.
- اجرای اصلاح‌شده GitHub Actions run `46821189035`، job `143255063774`، commit `f47f7e9560ecae1524ec67df89a511d9ca8b18fd`: **موفق — 256 passed در 0.55s**.
- نتیجه این CI فقط fixture/unit tests را تأیید می‌کند. هیچ درخواست واقعی شبکه به Bybit انجام نشده و adapter به Runner وصل نیست.
- آداپتور Binance نیز در CI قبلی run `46820042298` با **241 passed در 0.84s** تأیید شده بود.


## نتیجه CI آداپتور OKX V5 — 2026-12-02

- آداپتور جدید: `src/technical_brain/adapters/okx.py`; تست‌ها: `tests/test_okx_adapter.py`; export در `adapters/__init__.py`.
- endpoint: `GET /api/v5/market/history-candles`. نوع بازار ورودی اجباری و مستقل است: spot، margin، swap یا futures.
- فقط کندل‌های confirm=1 وارد OHLCV می‌شوند. پاسخ‌ها با after و cursor timestamp قدیمی‌ترین ردیف به عقب پیمایش می‌شوند.
- barهای روزانه/هفتگی UTC صریح انتخاب می‌شوند؛ ماهانه به‌دلیل عدم پشتیبانی validator از مدت ثابت رد شده است.
- اجرای اول: 273 passed، یک assertion اشتباه در تست cursor pagination؛ کد adapter تغییر لازم نداشت. تست اصلاح شد تا stall در صفحه دوم تشخیص داده شود.
- CI نهایی روی commit شاخه `708b1cb043c4323af25293e1d8c5c60f0f3e2fe1`:
  - run `46821902222`، job `143257422731`: **موفق — 274 passed در 0.66s**.
  - run `46821898609`، job `143257412196`: **موفق — 274 passed در 0.63s**.
- این نتیجه fixture/unit tests است؛ هیچ درخواست واقعی شبکه OKX اجرا نشده، adapter به Runner متصل نیست و fallback بین providerها هنوز وجود ندارد.
- Binance و Bybit نیز همچنان فقط fixture/CI-tested هستند؛ اتصال واقعی هر سه provider باید در مرحله network smoke test کنترل‌شده انجام شود.


## نتیجه CI آداپتور MEXC Spot — 2026-12-02

- آداپتور: `src/technical_brain/adapters/mexc.py`; تست‌ها: `tests/test_mexc_adapter.py`; export در `adapters/__init__.py`.
- endpoint رسمی: `GET /api/v3/klines`; Spot-only، pagination صعودی و limit حداکثر 1000.
- اصلاح مهم closeTime: مثال رسمی MEXC timestamp بسته‌شدن را در مرز انتهای کندل نشان می‌دهد. برای جلوگیری از overlap با کندل بعدی، فقط در حالت closeTime برابر open+duration به open+duration-1 تبدیل می‌شود. حالت از قبل inclusive حفظ می‌شود. دو تست مرزی اضافه شد.
- اجرای اول: 288 passed و دو تست شکست‌خورده به‌علت fixture/assertion نامتناسب؛ سپس تست‌ها اصلاح شدند.
- CI نهایی روی commit `d68d3267e1e30856b5294e7417a30847b101e2e5`:
  - run `46822206927`، job `143258437196`: **موفق — 291 passed در 0.82s**.
  - run `46822210383`، job `143258447940`: **موفق — 291 passed در 0.87s**.
- این نتیجه fixture/unit tests است؛ دریافت واقعی شبکه MEXC، اتصال به Runner و fallback بین providerها هنوز انجام نشده‌اند.


## نتیجه CI آداپتور تاریخی KuCoin Spot — 2026-12-02

- فایل `src/technical_brain/adapters/kucoin.py` و تست `tests/test_kucoin_adapter.py` اضافه شدند؛ export عمومی در `adapters/__init__.py` برقرار است.
- endpoint: `GET /api/v1/market/candles`، بدون API key؛ فقط Spot و نمادهای قالب `BASE-QUOTE`.
- schema پاسخ به‌صورت دقیق نگاشت شده: زمان ثانیه‌ای، open، close، high، low و base volume. تبدیل timestamp به میلی‌ثانیه و close_time inclusive با duration ثابت انجام می‌شود.
- pagination نزولی است؛ startAt ثابت و endAt با قدیمی‌ترین timestamp صفحه منهای یک ثانیه به عقب می‌رود. سقف رسمی endpoint برابر 1500 ردیف است. کندل‌های بدون tick ممکن است در پاسخ وجود نداشته باشند و نباید به‌صورت مصنوعی ساخته شوند.
- retry محدود برای HTTP 429، API code `429000`، 5xx و خطای شبکه پیاده‌سازی شده؛ خطاهای client غیرقابل retry هستند.
- ۱۵ تست fixture برای schema mapping، pagination، cutoff، close boundary، malformed rows، response envelope، rate limit، retry، network، empty response و ورودی نامعتبر اضافه شد.
- GitHub Actions run `46826205330`، job `143271787487` روی commit `7b8d0f0c07ce39b86f52aca22e58f02be95948a9`: **موفق — 306 passed در 0.57s**.
- تغییرات مستندات پس از این CI در commitهای `647f150da50688751578c11379176517b392fabb` و `aeffbbbee5c1d46b9371e8fbd5b2cd2346260363` ثبت شدند؛ اجرای CI روی SHA نهایی مستندات هنوز باید بررسی شود.
- هیچ network smoke test واقعی KuCoin، اتصال به Runner، fallback بین providerها یا اتصال به برنامه اصلی انجام نشده است. PR #11 همچنان Draft، باز و ادغام‌نشده باقی می‌ماند.


## نتیجه CI آداپتور تاریخی Gate.io Spot — 2026-12-02

- فایل `src/technical_brain/adapters/gate.py`، تست `tests/test_gate_adapter.py` و export عمومی در `adapters/__init__.py` اضافه شدند.
- endpoint رسمی عمومی: `GET https://api.gateio.ws/api/v4/spot/candlesticks`؛ نماد Gate مانند `BTC_USDT` و فقط Spot پشتیبانی می‌شود.
- محدودیت API: حداکثر 1000 نقطه؛ پارامتر limit با from/to متعارض است. بنابراین pagination با پنجره‌های زمانی متوالی و غیرهم‌پوشان از طریق from/to انجام می‌شود.
- intervalهای ثابت 1s، 10s، 1m، 5m، 15m، 30m، 1h، 4h، 8h، 1d و 7d پشتیبانی می‌شوند؛ 30d رد می‌شود چون ماه تقویمی است.
- نکته داده‌ای مهم: مستندات رسمی Gate در نمونه پاسخ، quote volume و closed flag را نشان می‌دهد، اما schema توصیفی شکل دیگری با base volume هم ارائه می‌کند. adapter هر دو شکل را تشخیص می‌دهد و `volume_unit` را در GateFetchResult ثبت می‌کند؛ اگر واحد volume در یک batch مخلوط شود، نتیجه رد می‌شود تا indicatorهای حجم بر داده ناهمگون محاسبه نشوند.
- closed=false کنار گذاشته می‌شود؛ اگر flag موجود نباشد، cutoff مشترک close_time را کنترل می‌کند. داده از normalizer/validator استاندارد عبور می‌کند.
- retry محدود برای HTTP 429، 5xx و خطای شبکه؛ خطاهای client بدون retry.
- ۱۷ تست fixture برای mapping، هر دو ساختار volume، pagination، cutoff، closed flag، malformed rows، اختلاط volume unit، retry، network و ورودی نامعتبر اضافه شد.
- دو CI نخست روی assertionهای تست شکست خوردند: پنجره pagination در تست به‌اشتباه 59 ثانیه فرض شده بود و تست هفت‌روزه as_of را پیش از بسته‌شدن کندل قرار داده بود. پس از اصلاح fixtureها، اجرای بعدی یک cutoff دیگر را در تست pagination آشکار کرد و آن نیز اصلاح شد؛ هیچ فیلتر validator یا منطق production برای پنهان‌کردن این شکست‌ها شل نشد.
- GitHub Actions run `46826736101`، job `143273555923`، commit `4146708fd7374d77dc193291af496b3297561c43`: **موفق — 323 passed در 0.91s**.
- تست واقعی شبکه Gate.io انجام نشده؛ adapter هنوز به Runner وصل نیست و fallback چندمنبعی پیاده‌سازی نشده است.


## نتیجه CI آداپتور تاریخی Bitget Spot — 2026-12-02

- فایل `src/technical_brain/adapters/bitget.py`، تست `tests/test_bitget_adapter.py` و export عمومی در `adapters/__init__.py` اضافه شدند.
- endpoint رسمی تاریخچه: `GET https://api.bitget.com/api/v3/market/history-candles`؛ category صریح `SPOT`، symbol مانند `BTCUSDT` و intervalهای ثابت 1m تا 1d.
- پاسخ: timestamp میلی‌ثانیه، OHLC و base volume در ستون 5؛ quote turnover به‌عنوان volume استفاده نمی‌شود.
- محدودیت endpoint تاریخی: حداکثر 100 ردیف و 90 روز برای هر query. تاریخچه قدیمی‌تر با چند درخواست بازه‌ای پوشش داده می‌شود؛ هر درخواست جداگانه زیر سقف 90 روز نگه داشته می‌شود.
- مستندات Bitget هشدار می‌دهد endTime حتی با عبور 1ms از مرز کندل ممکن است یک interval اضافه برگرداند؛ adapter ردیف‌های خارج از محدوده دقیق صفحه را حذف و warning می‌دهد.
- pagination در پنجره خالی متوقف نمی‌شود؛ تا انتهای بازه ادامه می‌یابد تا نمادهایی که بعدتر لیست شده‌اند از دست نروند. حد limit=1 و مرز 90 روز هم fixture-tested شده‌اند.
- ۱۸ تست fixture اضافه شدند: schema/base volume، interval mapping، pagination، limit=1، extra rows، empty-window continuation، 90-day cap، cutoff، malformed rows، response envelope، retry 429/5xx/network و ورودی نامعتبر.
- در اجرای اولیه تست‌ها، fixtureهای cutoff برای 4h، رفتار تکرار transport در تست over-limit و انتظار تعداد صفحات در مرز 90 روز با رفتار کد/validator هم‌خوان نبودند؛ تست‌ها دقیق شدند. منطق production برای سبز کردن تست‌ها شل نشد.
- GitHub Actions run `46827331910`، job `143275523069`، commit `e903b6ceaaa4cdbf913b25def4a25bb97048cb93`: **موفق — 341 passed در 0.68s**.
- تست واقعی شبکه Bitget هنوز انجام نشده؛ adapter به Runner وصل نیست و fallback چندمنبعی وجود ندارد.


## نتیجه CI آداپتور Kraken Spot OHLC — 2026-12-02

- فایل `src/technical_brain/adapters/kraken.py`، تست `tests/test_kraken_adapter.py` و export عمومی در `adapters/__init__.py` اضافه شدند.
- endpoint رسمی عمومی: `GET https://api.kraken.com/0/public/OHLC`؛ pair باید صریح باشد (مانند `XBTUSD` یا `BTC/USD`) و market_type فقط Spot است.
- schema رسمی 8 ستون دارد: time، OHLC، VWAP، volume و count. فقط ستون volume (index 6) به قرارداد داخلی منتقل می‌شود؛ VWAP به‌جای close یا volume اشتباه گرفته نمی‌شود.
- intervalهای رسمی پیاده‌سازی‌شده: 1، 5، 15، 30، 60، 240، 1440، 10080 و 21600 دقیقه.
- محدودیت مهم و غیرقابل دورزدن API: حداکثر 720 ورودی اخیر را می‌دهد؛ آخرین ردیف همواره کندل جاری و commit‌نشده است و همیشه حذف می‌شود. پارامتر since برای incremental update است، اما داده قدیمی‌تر از افق 720 ردیف را قابل بازیابی نمی‌کند.
- اگر oldest row پاسخ از start درخواستی جدیدتر باشد، adapter کل درخواست را با `KRAKEN_HISTORY_WINDOW_UNAVAILABLE_720_LIMIT` رد می‌کند؛ داده ناقص به‌عنوان تاریخچه کامل تحویل Runner نمی‌شود. برای تاریخچه چندساله باید endpoint Trades و ساخت کندل از معاملات به‌صورت adapter جداگانه طراحی شود.
- retry محدود برای HTTP 429، 5xx، خطای شبکه و JSON rate-limit؛ خطاهای client بدون retry. محدودیت عمومی Kraken برای OHLC حدود یک درخواست در ثانیه است؛ caller/orchestrator باید pacing بین درخواست‌های نمادها را رعایت کند.
- ۱۵ fixture test: schema و base volume، حذف آخرین کندل باز، افق 720، بازه درخواستی، interval mapping، پاسخ مبهم/نامعتبر، rate-limit JSON، HTTP 429/5xx، client error، network retry، malformed rows و ورودی نامعتبر.
- اولین CI روی commit `2308953c1870264b9a90936d39dcdb8056fdf8c9` با 1 failure و 355 passed شکست خورد؛ تست pair format فرض کرده بود پسوند PERP نامعتبر است اما regex آن را می‌پذیرفت. پس از محدودکردن قرارداد pair به نام‌های ساده Kraken یا display pair با slash، CI نهایی موفق شد.
- GitHub Actions run `46827977487`، job `143277701493`، commit `9a5ac2e514a06e1d70736c7c2bf8bc6ac8f78b2f`: **356 passed در 0.66s**.
- تست واقعی شبکه Kraken انجام نشده؛ adapter به Runner وصل نیست و هیچ اتصال زنده یا معامله‌ای فعال نیست.
- مرجع رسمی: `https://docs.kraken.com/api-reference/market-data/get-ohlc-data` و `https://support.kraken.com/articles/advanced-api-faq`.


## نتیجه CI آداپتور Coinbase Exchange Spot — 2026-12-02

- فایل `src/technical_brain/adapters/coinbase.py`، تست `tests/test_coinbase_adapter.py` و export عمومی در `adapters/__init__.py` اضافه شدند.
- endpoint رسمی public Exchange: `GET https://api.exchange.coinbase.com/products/{product_id}/candles`؛ بدون API key و فقط بازار Spot؛ product id مانند `BTC-USD`.
- schema شش‌ستونی `[time, low, high, open, close, volume]` است؛ mapping صریح ترتیب متفاوت low/high/open را به قرارداد استاندارد تبدیل می‌کند.
- granularityهای رسمی 60، 300، 900، 3600، 21600 و 86400 ثانیه‌اند؛ تایم‌فریم‌های 1m، 5m، 15m، 1h، 6h و 1d.
- سقف رسمی 300 کندل در هر درخواست رعایت می‌شود. پنجره‌ها بر اساس زمان و به‌صورت متوالی درخواست می‌شوند؛ کوتاه/خالی بودن صفحه به‌دلیل نبود معامله pagination را متوقف نمی‌کند. `max_pages=1000` پیش‌فرض و قابل تنظیم است؛ در صورت رسیدن به سقف، هیچ درخواست ناقصی تحویل داده نمی‌شود.
- Coinbase اعلام می‌کند برخی کندل‌ها ممکن است پیش از start باشند؛ adapter آن‌ها را خارج از بازه حذف می‌کند. interval بدون معامله در پاسخ وجود ندارد و عمداً کندل صفرحجم ساخته نمی‌شود.
- retry محدود HTTP 429، 5xx و network؛ خطای client بدون retry. Public rate limit مستند: 10 req/s per IP، burst تا 15؛ caller/orchestrator باید آن را رعایت کند و endpoint تاریخی برای polling پرتکرار مناسب نیست.
- ۱۶ fixture test: schema mapping، preceding bucket، pagination، empty page، interval mapping، max 300، max_pages، cutoff، malformed rows، HTTP retry، network و ورودی نامعتبر.
- CI نخست روی commit `3453a57fd835dc65f9c96c6e00edf6f5ad9aab5d` با 2 failure و 370 passed شکست خورد؛ fixtureهای pagination دو کندل را با زمان as_of ناسازگار شمرده بودند (آخرین کندل در آن زمان هنوز باز بود). انتظار تست‌ها اصلاح شد و cutoff تولیدی بدون تغییر ماند.
- GitHub Actions run `46828419337`، job `143279164436`، commit `437825fa9a10c39b1008b185d2246794885d6932`: **372 passed در 0.72s**.
- تست واقعی شبکه Coinbase انجام نشده؛ adapter به Runner متصل نیست و fallback هنوز وجود ندارد.
- مرجع رسمی: `https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-candles` و `https://docs.cdp.coinbase.com/exchange/rest-api/rate-limits`.


## نتیجه CI آداپتور HTX Spot Kline — 2026-12-02

- فایل `src/technical_brain/adapters/htx.py`، تست `tests/test_htx_adapter.py` و export عمومی در `adapters/__init__.py` اضافه شدند.
- endpoint عمومی: `GET https://api.huobi.pro/market/history/kline`؛ بدون API key و فقط Spot. symbol در query lowercase و در AnalysisRequest uppercase نگهداری می‌شود.
- response fields: id (Unix seconds)، OHLC، amount (base volume)، vol (quote turnover)، count. فقط amount به volume داخلی منتقل می‌شود.
- periodهای ثابت: 1min، 5min، 15min، 30min، 60min، 4hour، 1day و 1week. دوره‌های calendar-based ماهانه/سالانه رد می‌شوند.
- endpoint start/end سفارشی ندارد؛ size فقط latest-N را انتخاب می‌کند و حداکثر 2000 است. adapter oldest available row را با start درخواستی مقایسه می‌کند و در صورت پوشش ناکافی با `HTX_HISTORY_WINDOW_UNAVAILABLE_2000_LIMIT` رد می‌کند.
- timezone حساس: مستندات HTX می‌گوید daily candles بر مبنای Singapore midnight (GMT+8) شروع می‌شوند. id ثانیه‌ای به epoch ms تبدیل می‌شود بدون جابه‌جایی دستی timezone؛ هشدار provenance برای daily/weekly ثبت می‌شود تا کندل‌های این منبع با daily/weekly UTC سایر providerها بی‌بررسی مخلوط نشوند.
- retry محدود HTTP 429، 5xx، network و JSON rate-limit؛ خطاهای client بدون retry. عمومی Market Data طبق مستندات 10 درخواست در ثانیه/IP.
- ۱۷ fixture test برای schema، Base-vs-Quote volume، 2000-row history guard، period mapping، timezone warning، cutoff، malformed rows، API/HTTP/network retry و ورودی نامعتبر.
- اجرای اولیه روی commit `5415b96638b1b31f34a591cfe205dcc7c0d5096b` یک failure داشت: تست انتظار داشت size عددی به رشته تبدیل شود؛ request builder آن را به‌صورت integer نگه می‌دارد و urllib هنگام ساخت query آن را encode می‌کند. پس از اصلاح assertion، ممیزی یک ایراد واقعی regex آشکار کرد: symbol پیش از validation به uppercase تبدیل می‌شد اما regex lowercase بود. regex با قرارداد normalized output هماهنگ شد و تست‌های تمام مسیر دوباره اجرا شدند.
- GitHub Actions run `46828947332`، job `143280936682`، commit `57eae6255afef82918268882d91c8a8de4080586`: **389 passed در 1.06s**.
- تست واقعی شبکه HTX انجام نشده؛ adapter به Runner متصل نیست و fallback هنوز ساخته نشده است.
- مرجع رسمی: `https://docs.trade.newhuotech.com/docs/spot/v1/en/` (Get Klines، Rate Limiting Rule و Singapore-time boundaries).


## نتیجه ممیزی و CI آداپتور Bitfinex Spot — 2026-12-02

- فایل `src/technical_brain/adapters/bitfinex.py` و تست `tests/test_bitfinex_adapter.py` ثبت شده‌اند؛ export عمومی در `adapters/__init__.py` برقرار است.
- endpoint رسمی: `GET https://api-pub.bitfinex.com/v2/candles/trade:{timeframe}:{symbol}/hist`. فقط trading pairهای Spot با prefix `t` پذیرفته می‌شوند؛ funding و derivatives در این adapter جدا نگه داشته شده‌اند.
- پاسخ رسمی `[MTS, OPEN, CLOSE, HIGH, LOW, VOLUME]` است؛ MTS بر حسب Unix milliseconds و volume از نوع Base است. 1M تقویمی به‌دلیل عدم انطباق با duration ثابت داخلی رد می‌شود.
- سقف رسمی 10,000 ردیف در هر درخواست و rate limit endpoint برابر 30 درخواست در دقیقه است. pacing پیش‌فرض 2.1 ثانیه، pagination با start/end inclusive و ادامه در صفحه خالی پیاده‌سازی شده است.
- اولین CI پس از افزودن adapter روی merge SHA `e3e141fa52ed49d7d21d0ff7c9997094c543a517` شکست داشت: 10 تست اختصاصی به‌علت باگ واقعی نرمال‌سازی symbol (uppercase شدن prefix `t`) fail شدند؛ مجموع 389 تست قبلی پاس شدند.
- پس از اصلاح prefix و تبدیل پاسخ JSON حاوی `ERR_RATE_LIMIT` به retry محدود، CI بعدی 3 failure داشت که همگی به fixtureهای نادرست مربوط بودند: end timestamp در API inclusive است، candle دوم در زمان as_of هنوز باز بود، و fixture سقف صفحه بیش از limit ردیف برمی‌گرداند. fixtureها اصلاح شدند؛ منطق تولیدی برای سبز کردن تست‌ها شل نشد.
- CI نهایی روی SHA `55295ab1f6de3e60b731c9871ef059e03d5d7d12`: run `46845862596`، job `143337840606`: **موفق — 400 passed در 0.82s**.
- فقط fixture/unit tests تأیید شده‌اند؛ هیچ درخواست واقعی شبکه Bitfinex اجرا نشده و adapter به Runner متصل نیست. fallback چندمنبعی و provenance end-to-end همچنان باز هستند.
- مرجع رسمی: `https://docs.bitfinex.com/reference/rest-public-candles` و `https://docs.bitfinex.com/docs/requirements-and-limitations`.



## افزوده ممیزی BingX — آخرین smoke شبکه‌ای
- Adapter ابتدا از endpoint رسمی Spot v2 یعنی `GET /openApi/spot/v2/market/kline` استفاده می‌کند.
- فقط اگر همین endpoint کد `100204` برگرداند، با همان symbol، Spot market، interval، start/end و limit به endpoint Historical یعنی `GET /openApi/market/his/v1/kline` می‌رود؛ داده دو endpoint با هم ادغام نمی‌شود.
- schema هر دو مسیر در مستند رسمی BingX یکسان است؛ Base Volume و closeTime صریح حفظ می‌شوند. مسیر موفق در `BingXFetchResult.source_endpoints` ثبت می‌شود.
- Snapshot قبلی BTC-USDT/Spot/1m در run `46935170100`: BingX PASS، 20 کندل از `/openApi/spot/v2/market/kline`. در اجرای جدیدتر، run `46935534105`، علاوه بر این مسیر، فراخوانی خود adapter برای پنجره 30 روز قبل 5 کندل از `/openApi/market/his/v1/kline` گرفت؛ 11 PASS، یک GEO_BLOCKED و صفر FAILED، overall PARTIAL به‌علت Bybit.
- Diagnostics کنترل‌شده نشان داد Spot v2 پنجره‌های جدید و تا 2 روز قبل را پاسخ می‌دهد، اما queryهای 30 و 365 روزه را با خطای سقف هفت‌روزه رد می‌کند؛ Historical route برای 2، 7، 30 و 365 روز داده برگرداند، ولی پاسخ برخی پنجره‌های نزدیک/24h به‌صورت متغیر 100204 داشت. Historical Kline در مرجع BingX به‌عنوان مسیر historical/legacy مستند شده و خود مرجع هشدار می‌دهد مسیرهای legacy به تطبیق جداگانه با مستندات جاری نیاز دارند؛ به همین دلیل این مسیر فقط به‌عنوان fallback محدود به 100204 نگه داشته شد و باید برای نمادها/بازه‌های دیگر جداگانه smoke شود.
- این smokeها بررسی محدود چند پنجره BTC-USDT هستند، نه اثبات پوشش کامل تمام نمادها و تایم‌فریم‌ها.

## نتیجه پیاده‌سازی و CI آداپتور BingX Spot Historical Kline — 2026-12-02

- فایل `src/technical_brain/adapters/bingx.py` و تست `tests/test_bingx_adapter.py` اضافه شدند؛ export عمومی در `adapters/__init__.py` برقرار است.
- endpoint عمومی تاریخی: `GET https://open-api.bingx.com/openApi/market/his/v1/kline`. بازار فقط Spot است و هیچ credential یا API خصوصی استفاده نمی‌شود.
- schema پاسخ `[openTime, open, high, low, close, baseVolume, closeTime, quoteVolume]` است؛ timestampها میلی‌ثانیه‌اند، closeTime واقعی provider حفظ می‌شود و فقط baseVolume به قرارداد داخلی می‌رود.
- سقف مستند endpoint تاریخی 500 ردیف است. pagination با بازه‌های هم‌اندازه duration و cursorهای هم‌تراز با open کندل انجام می‌شود؛ صفحه خالی باعث توقف نمی‌شود. max_pages در صورت پوشش ناکافی کل درخواست را fail می‌کند.
- اصلاح ممیزی pagination: نسخه اول cursor را با `page_end + 1ms` جلو می‌برد و صفحه بعدی را از مرز نامنطبق با open کندل شروع می‌کرد؛ fixture آشکار کرد یک بازه اضافه ایجاد می‌شود. cursor به `cursor + limit * duration` تغییر کرد تا پنجره‌ها candle-aligned باقی بمانند.
- weekly boundary با دوشنبه 00:00 UTC هم‌تراز است. تایم‌فریم ماهانه به‌دلیل calendar duration متغیر رد می‌شود.
- retry محدود برای HTTP 429، 5xx، network و API codeهای retryable (100410/100500) برقرار است؛ خطاهای client بدون retry. pacing محافظه‌کارانه 1.05 ثانیه بین درخواست‌هاست.
- CI اولیه روی SHA `2d1a4a8f83cace5511cef993e63a3324a605128b`: **410 passed، 1 failed**؛ شکست، ناهماهنگی fixture با مرز پنجره pagination را نشان داد. پس از اصلاح cursor و fixture، CI روی SHA `cc58c8c38f52633fb607773a81136d077d21374f`، run `46846289848`، job `143339315580`: **موفق — 411 passed در 1.09s**.
- وضعیت تاریخی هنگام ثبت اولیه این بخش: فقط fixture/unit tests تأیید شده بود. این snapshot با آزمون‌های بعدی superseded شد: در run `46935534105`، primary smoke واقعی BingX و probe تاریخی خود adapter هر دو PASS شدند؛ روش و محدودیت‌های فعلی در افزوده ممیزی بالای این گزارش ثبت شده‌اند.
- منابع: مخزن رسمی BingX-API برای Historical Klines و اطلاعیه رسمی BingX درباره rate limit بازار: `https://github.com/BingX-API/api-ai-skills/blob/main/skills/spot-market/api-reference.md` و `https://bingx.com/en/support/articles/31103871611289`.


## نتیجه پیاده‌سازی و CI آداپتور LBank V3 Spot — 2026-12-02

- فایل `src/technical_brain/adapters/lbank.py` و تست `tests/test_lbank_adapter.py` اضافه شدند؛ exports در `adapters/__init__.py` به‌روزرسانی شد.
- endpoint رسمی عمومی: `POST https://openapi.lbank.com/api/v3/market/kline`؛ category صریح `spot`، symbol در قالب `base_quote` و سقف مستند 1000 ردیف.
- پاسخ `data.list` شامل timestamp(ms)، OHLC، qty و amount است. qty حجم Base است و amount turnover؛ adapter فقط qty را به حجم داخلی نگاشت می‌کند.
- مستندات رسمی timestamp را فقط به‌صورت ms معرفی کرده و مرز open/close را مشخص نمی‌کنند. به همین دلیل ورودی `timestamp_semantics="open"` اجباری است و بدون آن adapter fail-closed می‌شود. این تأیید قراردادی caller است، نه ادعای مستندبودن این semantics.
- برای جلوگیری از حدس timezone، فعلاً فقط intervalهای ثابت intraday از 1m تا 12h فعال‌اند؛ 1d/1w و تقویمی‌ها رد می‌شوند.
- pagination پنجره‌ای، empty-page continuation، max_pages guard، validation پاسخ، cutoff کندل باز و retry محدود اضافه شده‌اند.
- CI روی SHA `8bd126914e63eb53b54dbb62296ea4e8a48feb4f`: run `46846942686`، job `143341527608`: **موفق — 423 passed در 0.64s**.
- فقط fixture/unit tests تأیید شده‌اند؛ هنوز network smoke test واقعی انجام نشده، timestamp convention با پاسخ زنده تطبیق داده نشده و adapter به Runner وصل نیست.
- مرجع رسمی: `https://www.lbank.com/apidocs/api-reference/market-data/get-klines/` و `https://www.lbank.com/apidocs/api-reference/market-data/`.


## نتیجه پیاده‌سازی و ممیزی آداپتور Nobitex Spot UDF — 2026-12-02

- فایل `src/technical_brain/adapters/nobitex.py` و تست `tests/test_nobitex_adapter.py` اضافه شدند؛ export عمومی در `adapters/__init__.py` برقرار است.
- endpoint عمومی مستندشده: `GET https://apiv2.nobitex.ir/market/udf/history`. ورودی‌ها شامل `symbol`، `resolution`، `from` و `to` بر حسب Unix seconds و `page` هستند.
- پاسخ TradingView UDF دارای آرایه‌های موازی `t/o/h/l/c/v` است. `t` زمان شروع کندل بر حسب ثانیه و `v` حجم Base Asset است؛ زمان close در ms با duration تایم‌فریم محاسبه می‌شود.
- **واحد قیمت کشف و با داده واقعی تأیید شد:** در `BTCIRT`، قیمت کندل UDF بر حسب تومان است، درحالی‌که `lastTradePrice` اردربوک بر حسب ریال است. دو درخواست GET عمومی در یک smoke run، با کندل 1m به‌روز (45 ثانیه عمر)، نسبت `orderbook/UDF = 10.0` را نشان دادند. `NobitexFetchResult.price_unit` اکنون برای نمادهای IRT برابر `TOMAN` و `volume_unit` برابر `BASE_ASSET` است؛ هیچ تبدیل پنهانی انجام نمی‌شود. برای سایر quote assetها واحد قیمت به‌صورت `QUOTE_ASSET_NATIVE` باقی می‌ماند تا مستقل تأیید شوند.
- سقف رسمی 500 کندل در هر صفحه است؛ pagination با شماره صفحه انجام می‌شود. `no_data` به‌عنوان پاسخ طبیعی بدون کندل در نظر گرفته می‌شود؛ طول نامساوی آرایه‌ها رد می‌شود تا OHLCV بین ستون‌ها جابه‌جا نشود.
- بازار این adapter فقط Spot نوبیتکس است. نمادها به‌صورت دقیق مانند `BTCIRT` یا `BTCUSDT` ارسال می‌شوند و با Spot صرافی‌های دیگر یا quote currency متفاوت ادغام نمی‌شوند.
- Resolutionهای پشتیبانی‌شده: 1، 5، 15، 30 دقیقه؛ 1، 3، 4، 6، 12 ساعت؛ D، 2D و 3D. برای daily multi-day به‌علت مشخص‌نبودن timezone مرز روز در مستندات، warning provenance ثبت می‌شود.
- مستندات رسمی اعلام می‌کند کندل‌های دقیقه‌ای از آغاز سال 1401 موجودند؛ timestamp دقیق UTC برای آن کف مشخص نشده. برای جلوگیری از ادعای پوشش ناقص، adapter به‌صورت محافظه‌کارانه درخواست‌های intraday با start پیش از `2022-03-21T00:00:00Z` را رد می‌کند. Daily و بالاتر از این guard مستثنا هستند.
- retry محدود برای HTTP 429/5xx/network، اعتبارسنجی envelope، جداسازی row معیوب، cutoff کندل باز و max_pages guard اضافه شده‌اند. rate limit اختصاصی این endpoint در مستند بررسی‌شده مشخص نبود؛ عددی به‌عنوان limit رسمی ادعا نشده است.
- CI پس از افزودن probe و متادیتای واحد قیمت روی SHA `5cab0a7cceecaf57dc44ee0d52b2a1cfbd7547d9`: run `46849850230`، job `143351456133`: **موفق — 451 passed در 1.05s**.
- Live smoke test روی همان SHA: run `46849850172`، job `143351455446`: **موفق — 2 درخواست عمومی read-only، نسبت قیمت 10.0، مقیاس UDF=TOMAN و orderbook=RIAL**.
- درخواست واقعی شبکه فقط برای BTCIRT و دو endpoint مشخص‌شده انجام شد؛ سایر نمادها/تایم‌فریم‌ها و سایر providerها network-tested نیستند. آداپتور Nobitex همچنان به Runner وصل نشده است.
- منابع رسمی: `https://apidocs.nobitex.ir/` و مخزن رسمی مستندات `https://github.com/nobitex/docs-api` (بخش Market Data / OHLC UDF History).


## Smoke test کنترل‌شده Binance / Bybit / OKX — 2026-12-02

- اسکریپت `scripts/primary_exchange_live_smoke.py` از خود آداپتورهای واقعی موجود در پکیج استفاده می‌کند و برای هر منبع فقط درخواست‌های محدود Spot تاریخی BTC/USDT با تایم‌فریم 1m اجرا می‌کند؛ WebSocket و credential استفاده نمی‌شوند.
- GitHub Actions run `46850447272`، job `143353485813`، SHA `3b3261e12f6401524751c3d9242906ebd2799646`: **workflow موفق با نتیجه PARTIAL**.
- Binance Spot: PASS؛ 4 کندل بسته، 2 صفحه، آخرین کندل با عمر 18.48 ثانیه.
- OKX Spot: PASS؛ 4 کندل بسته، 2 صفحه، آخرین کندل با عمر 18.48 ثانیه.
- Bybit Spot: GEO_BLOCKED؛ endpoint عمومی HTTP 403 برگرداند و متن CloudFront اعلام کرد دسترسی از کشور Runner مسدود است. این شکست adapter/fixture نیست و نباید به‌عنوان شبکه‌تست موفق Bybit ثبت شود.
- مجموع: 2 provider شبکه‌تست موفق، 1 provider مسدود جغرافیایی، 0 خطای داده/adapter در دو provider موفق. برای Bybit باید از runner/منطقه مجاز دوباره آزمون شود.
- این smoke test فقط یک snapshot کوتاه BTCUSDT را تأیید می‌کند؛ پوشش تاریخچه کامل، همه نمادها، تایم‌فریم‌ها و fallback چندمنبعی هنوز تأیید نشده است.
