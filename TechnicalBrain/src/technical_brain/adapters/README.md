# آداپتورهای داده بازار و مرز اتصال نهایی

این پوشه دو مفهوم جدا دارد و نباید با هم اشتباه شوند:

1. **آداپتور منبع داده تاریخی:** در محدوده همین مغز مستقل قابل پیاده‌سازی است تا OHLCV معتبر را از چند ارائه‌دهنده دریافت و به قرارداد استاندارد تبدیل کند.
2. **آداپتور اتصال به برنامه اصلی:** همچنان غیرفعال می‌ماند و فقط در مرحله تحویل نهایی، با اجازه صریح ساخته می‌شود.

## سیاست منابع داده

هدف، جلوگیری از توقف تحلیل به‌علت قطع‌شدن یک ارائه‌دهنده است؛ نه جمع‌کردن کورکورانه کندل‌های بازارهای متفاوت.

### اولویت دریافت OHLCV از صرافی‌ها
- گروه اصلی: Binance، Bybit، OKX، MEXC، KuCoin، Gate.io، Bitget.
- گروه پشتیبان: Kraken، Coinbase، HTX، Bitfinex، BingX، LBank، KCEX.
- بازار ایران: Nobitex و Bit24؛ فقط برای نمادها و جفت‌هایی که واقعاً در همان بازار فهرست شده‌اند.

### منابع تجمیعی و اطلاعات تکمیلی
- CoinMarketCap و CoinGecko: نگاشت دارایی، رتبه/ارزش بازار، عرضه و داده‌های تجمیعی/تاریخی مطابق محدودیت API و پلن.
- منابع مشتقه رسمی صرافی‌ها: funding، open interest، معاملات و order book فقط وقتی endpoint و زمان‌سنجی آن منبع مستند و قابل آزمون باشد.
- TradingView: نمودار و مشاهده بصری؛ منبع خودکار OHLCV یا مسیر scraping غیررسمی محسوب نمی‌شود.

## قواعد ضد توقف و ضد آلودگی داده
- خرابی/محدودیت/timeout یک منبع باید فقط همان منبع را ناموفق کند؛ منبع بعدی برای همان نماد، بازار، تایم‌فریم و بازه زمانی امتحان شود.
- هر پاسخ باید provenance داشته باشد: provider، market type، symbol mapping، timeframe، دریافت/زمان داده، بازه پوشش و خطاها.
- داده Spot، USD-M Futures، COIN-M و بازارهای محلی با هم مخلوط نمی‌شوند.
- قیمت و حجم یک صرافی را نباید با OHLCV صرافی دیگر در یک کندل واحد ادغام کرد. انتخاب منبع اصلی و مقایسه منابع دیگر جداگانه انجام می‌شود.
- اختلاف قیمت/زمان/حجم بین منابع ثبت می‌شود؛ داده ناسازگار بی‌صدا جایگزین نمی‌شود.
- fallback فقط بین منابعی انجام می‌شود که بازار، قرارداد معاملاتی و واحد/مقیاس قیمت معادل دارند؛ در غیر این صورت منبع جداگانه گزارش می‌شود.
- استثنای مهم Nobitex: برای نمادهای `*IRT`، قیمت OHLC در UDF به تومان است، ولی `lastTradePrice` اردربوک به ریال گزارش می‌شود. اختلاف ۱۰ برابری در smoke test زنده BTCIRT تأیید شد. `NobitexFetchResult.price_unit` این مقیاس را `TOMAN` مشخص می‌کند؛ هرگز این قیمت را با منبع ریالی بدون تبدیل صریح مقایسه یا fallback نکنید. حجم `v` بر حسب Base Asset است.
- کندل باز، آینده، تکراری متعارض یا خارج از بازه در لایه اعتبارسنجی موجود تعیین تکلیف می‌شود؛ خطای یک ردیف نباید batch سالم را متوقف کند.
- پاسخ‌های API cache و با محدودیت نرخ، pagination، retry محدود و backoff مدیریت می‌شوند.
- کلیدهای API فقط از محیط/secret store خوانده می‌شوند و هرگز در سورس، log یا گزارش قرار نمی‌گیرند.
- تا تکمیل adapterها و تست قرارداد هر provider، منبع «پشتیبانی‌شده» یا «فعال» اعلام نمی‌شود.

## وضعیت اجرایی فعلی — 2026-12-02 (fallback و Runner تأییدشده)

- آخرین SHA کد smoke: `bfbe910edfd3d205166ebe7809399fda43956379`؛ آخرین SHA کد و تست CI‌شده: `20bd5242ad58f423699cc33b27a80bedd2de00d3`.
- CI مستقل آخرین SHA: run `46935536066`، job `143656081725`، **469 passed در 1.26s**.
- primary BTC/Spot/1m smoke: run `46935534105`، job `143656074394`. Workflow success و provider summary برابر PARTIAL است: 11 PASS، یک GEO_BLOCKED و صفر FAILED؛ تنها Bybit GEO_BLOCKED ماند. BingX علاوه بر Spot v2 اخیر، در probe واقعی 30 روزه از Historical Kline هم PASS شد.
- end-to-end SOL/ICP در همان job success شد؛ جزئیات کامل در TechnicalBrain/reports/SOURCE_FALLBACK_2026-12-02.md ثبت شده است.

### fallback واقعی SOL/ICP
- تابع fetch_spot_ohlcv_with_fallback در fallback.py زنجیره محدود Spot/USDT را اجرا می‌کند؛ run_analysis_from_spot_source در source_runner.py داده منتخب را به Runner عادی تحویل می‌دهد.
- در آخرین smoke، Bybit برای هر دو نماد با HTTP 403/CloudFront و وضعیت GEO_BLOCKED رد شد؛ SOL با MEXC و ICP با OKX تأمین شدند.
- هر دارایی 120 کندل بسته 1m دریافت کرد؛ SOL هر 11 موتور VALID و coverage=1.0 داشت؛ ICP 9 موتور VALID و دو Abstain در `liquidity_sweep` و `supply_demand` داشت و coverage=0.7333 بود.
- آخرین خروجی snapshot: SOL NEUTRAL/5.03 و ICP LONG/6.25. snapshotها متغیرند و score احتمال برد نیست.
- Fixture CI مسیر failover، رد quote ناسازگار، رد Gate quote-volume، کنترل symbol/timeframe/as_of، حذف کندل خارج از پنجره و تحویل Runner را پوشش می‌دهد.

### محدوده زنجیره fallback
- providerهای مجاز در v1: Binance، Bybit، OKX، MEXC، KuCoin، Gate.io، Bitget و HTX؛ همگی فقط Spot و quote دقیق USDT.
- نمادهای USD، USDC، IRT و مشتقات به زنجیره USDT وارد نمی‌شوند؛ هر venue منبع مستقل است و کندل‌های دو صرافی هرگز merge نمی‌شوند.
- برای Gate، فقط وقتی پاسخ واقعی volume_unit=base باشد، داده پذیرفته می‌شود؛ quote-volume به جای base-volume وارد engineهای Volume نمی‌شود.
- symbol هر provider و تمام attemptها جداگانه ثبت می‌شوند؛ نماد ورودی Runner canonical مانند SOLUSDT می‌ماند.
- نگاشت تایم‌فریم provider-specific در لایه fallback انجام می‌شود؛ Runner فقط timeframe canonical را دریافت می‌کند.

### ماتریس primary smoke مستقل (BTC، Spot، 1m)
| Adapter | وضعیت شبکه | جزئیات |
|---|---|---|
| Binance | PASS | BTCUSDT؛ 5 کندل بسته |
| Bybit | GEO_BLOCKED | HTTP 403 منطقه‌ای GitHub Runner |
| OKX | PASS | BTC-USDT؛ 5 کندل بسته |
| MEXC | PASS | BTCUSDT؛ 5 کندل بسته |
| KuCoin | PASS | BTC-USDT؛ 5 کندل بسته |
| Gate.io | PASS | BTC_USDT؛ 5 کندل بسته |
| Bitget | PASS | BTCUSDT؛ 5 کندل بسته |
| Kraken | PASS | XBTUSDT؛ 5 کندل بسته |
| Coinbase Exchange | PASS | BTC-USD؛ 5 کندل بسته؛ در fallback USDT نیست |
| HTX | PASS | BTCUSDT؛ 5 کندل بسته |
| Bitfinex | PASS | tBTCUSD؛ 5 کندل بسته؛ در fallback USDT نیست |
| BingX | PASS | BTC-USDT Spot/1m؛ 20 کندل؛ مسیر Spot v2 در smoke آخر |
| Nobitex | PASS قبلی | smoke مجزای BTCIRT؛ UDF و orderbook؛ scale factor 10 |
| LBank V3 | NOT SMOKE-TESTED | timestamp semantics رسمی مبهم است |

- KCEX: مستند رسمی OHLCV قابل اتکا پیدا نشده؛ adapter ساخته نشده.
- Bit24: adapter هنوز پیاده‌سازی نشده.
- موفقیت smoke کوتاه فقط دسترسی و mapping اولیه را ثابت می‌کند؛ پوشش بلندمدت یا کیفیت پیش‌بینی را ثابت نمی‌کند.
- fallback v1 شامل هشت provider هم‌quote است؛ این به معنی اتصال تمام 14 adapter به Runner نیست.
- تمام آزمون‌ها bounded REST تاریخی، بدون credentials، WebSocket، stream یا سفارش بودند.

## آداپتور تاریخی Bybit V5 — 2026-12-02

- `bybit.py` برای endpoint رسمی `GET /v5/market/kline` اضافه شده است.
- category اجباری در فراخوانی داخلی است و بین Spot، linear و inverse تفکیک می‌شود؛ category در metadata نتیجه حفظ می‌شود.
- intervalهای ثابت دقیقه/ساعت/روز/هفته نگاشت می‌شوند؛ ماهانه به‌دلیل calendar-based بودن و عدم پشتیبانی فعلی validator از مدت ثابت رد می‌شود.
- Bybit فهرست کندل‌ها را نزولی برمی‌گرداند؛ pagination با حرکت end به `oldest_open_time - 1ms` به عقب انجام می‌شود.
- close_time از طول ثابت interval محاسبه و سپس تمام داده از مسیر `adapt_standard_rows` و `prepare_request` عبور می‌کند.
- ۱۵ تست fixture برای adapter Bybit در CI اجرا شدند. GitHub Actions run `46821189035`، job `143255063774` روی commit `f47f7e9560ecae1524ec67df89a511d9ca8b18fd` موفق شد؛ کل مجموعه **256 passed در 0.55s**. دریافت واقعی از شبکه هنوز انجام نشده و adapter به Runner متصل نیست.


## آداپتور تاریخی OKX V5 — 2026-12-02

- `okx.py` از endpoint عمومی `GET /api/v5/market/history-candles` استفاده می‌کند؛ از endpoint کوتاه‌تاریخچه `market/candles` استفاده نشده است.
- `market_type` اجباری است: spot، margin، swap یا futures. نماد OKX مانند `BTC-USDT` یا `BTC-USDT-SWAP` عیناً به provider ارسال می‌شود.
- پاسخ نزولی است؛ pagination با `after` و timestamp قدیمی‌ترین ردیف انجام می‌شود. limit حداکثر 100 است.
- فقط ردیف‌های confirm=1 پذیرفته می‌شوند؛ confirm=0 به‌عنوان کندل ناتمام کنار گذاشته می‌شود. حجم از فیلد vol (ستون 5) گرفته می‌شود؛ volCcy/volCcyQuote جایگزین نمی‌شوند.
- برای روز/هفته از barهای UTC صریح مانند `1Dutc` و `1Wutc` استفاده می‌شود؛ barهای ماهانه فعلاً رد می‌شوند.
- ۱۸ تست fixture اضافه شد. CI روی commit `708b1cb043c4323af25293e1d8c5c60f0f3e2fe1`: run `46821902222` و run تکراری `46821898609` هر دو موفق؛ به‌ترتیب 274 passed در 0.66s و 274 passed در 0.63s.
- محدودیت منبع: مستندات OKX اعلام می‌کند history کندل 1s فقط برای سه ماه اخیر در دسترس است؛ کد این endpoint را پشتیبانی می‌کند اما بازه‌های قدیمی‌تر 1s ممکن است از خود provider داده ندهند.
- دریافت واقعی شبکه هنوز انجام نشده و adapter به Runner وصل نیست.


## آداپتور تاریخی MEXC Spot — 2026-12-02

- `mexc.py` از endpoint عمومی `GET /api/v3/klines` استفاده می‌کند؛ فقط Spot پشتیبانی می‌شود.
- پاسخ شامل openTime، OHLC، base volume و closeTime است. pagination از startTime به سمت آخرین openTime صفحه پیش می‌رود؛ limit حداکثر 1000.
- closeTime نمونه رسمی MEXC در مرز انتهای بازه است؛ برای سازگاری با قرارداد داخلی، اگر دقیقاً برابر open+duration باشد به آخرین میلی‌ثانیه کندل تبدیل می‌شود. closeTime از قبل inclusive دست‌نخورده می‌ماند و برای normalization هشدار ثبت می‌شود.
- ۱۷ تست fixture اضافه شده‌اند. اجرای نهایی روی commit `d68d3267e1e30856b5294e7417a30847b101e2e5`: run `46822206927` با 291 passed در 0.82s و run تکراری `46822210383` با 291 passed در 0.87s.
- MEXC در مستندات برای 429، Retry-After و برای 418، محدودیت/ban IP را مشخص می‌کند؛ adapter برای 429 retry محدود می‌کند و 418 را retry نمی‌کند تا فشار روی IP افزایش نیابد.
- دریافت واقعی شبکه هنوز انجام نشده و adapter به Runner وصل نیست.


## آداپتور تاریخی KuCoin Spot — 2026-12-02

- فایل `kucoin.py` از endpoint رسمی عمومی `GET /api/v1/market/candles` استفاده می‌کند؛ فقط بازار Spot پیاده‌سازی شده است.
- فرمت نماد صریح KuCoin مانند `BTC-USDT` است؛ adapter نماد را uppercase می‌کند اما نمادهای بدون جداکننده را به‌صورت حدسی تبدیل نمی‌کند.
- پاسخ classic Spot نزولی و با ستون‌های `[time, open, close, high, low, volume, turnover]` است؛ timestamp ثانیه‌ای به UTC milliseconds تبدیل می‌شود و close_time از مدت interval ثابت به‌صورت inclusive محاسبه می‌شود.
- سقف رسمی 1500 ردیف در هر درخواست است؛ pagination با startAt ثابت و حرکت endAt به `oldest_timestamp - 1 second` انجام می‌شود. بازه تاریخی Spot طبق مستندات محدودیت کلی ندارد؛ فاصله‌های بدون معامله ممکن است اصلاً کندل نداشته باشند.
- intervalهای ثابت 1m تا 1w پیاده‌سازی شده‌اند؛ 1month عمداً رد می‌شود چون مرز ماه تقویمی مدت ثابت ندارد و validator داخلی هم ماه را پشتیبانی نمی‌کند.
- rate-limit HTTP 429 و کد API `429000` با retry/backoff محدود مدیریت می‌شوند؛ خطای شبکه و 5xx نیز retry محدود دارند.
- ۱۵ تست fixture برای schema mapping، timestamp/close boundary، pagination، cutoff، malformed rows، پاسخ نامعتبر، 429 HTTP/API، 5xx، client error، network retry، empty data و ورودی نامعتبر اضافه شده‌اند.
- GitHub Actions run `46826205330`، job `143271787487`، commit `7b8d0f0c07ce39b86f52aca22e58f02be95948a9`: **موفق — 306 passed در 0.57s**.
- تست واقعی شبکه KuCoin انجام نشده و adapter به Runner متصل نیست؛ fixture/CI موفق به‌معنی live-tested بودن یا صحت کامل پوشش تاریخچه نیست.


## آداپتور تاریخی Gate.io Spot — 2026-12-02

- `gate.py` از endpoint عمومی Gate API v4 یعنی `GET /spot/candlesticks` استفاده می‌کند؛ بازار پیاده‌سازی‌شده فقط Spot است و نماد با قالب صریح `BTC_USDT` ارسال می‌شود.
- سقف رسمی هر درخواست 1000 نقطه است. چون پارامتر `limit` با `from/to` ناسازگار است، adapter از پنجره‌های زمانی غیرهم‌پوشان با `from` و `to` استفاده می‌کند؛ پنجره‌ها طوری محدود می‌شوند که سقف تعداد نقاط رعایت شود.
- intervalهای ثابت 1s، 10s، 1m، 5m، 15m، 30m، 1h، 4h، 8h، 1d و 7d پشتیبانی می‌شوند. 30d عمداً رد می‌شود چون در Gate به ماه تقویمی اشاره دارد و مدت ثابت نیست.
- schema رسمی Gate در مورد volume دو شکل مستند دارد: پاسخ نمونه 7 ستونی با quote volume و closed flag؛ schema توصیفی همچنین base volume را پیش از closed flag نشان می‌دهد. adapter واحد volume را از ساختار واقعی ردیف تشخیص می‌دهد، در نتیجه quote و base volume در یک پاسخ مخلوط نمی‌شوند؛ واحد در `GateFetchResult.volume_unit` صریحاً ثبت می‌شود.
- ردیف‌های دارای closed=false حذف می‌شوند؛ برای شکل‌هایی که closed flag ندارند، cutoff زمانی مشترک مانع ورود کندل باز/آینده می‌شود. close_time از مدت interval ثابت و به‌صورت آخرین میلی‌ثانیه محاسبه می‌شود.
- retry محدود برای HTTP 429، خطای 5xx و خطای شبکه وجود دارد؛ خطاهای client غیرقابل retry هستند.
- ۱۷ تست fixture برای schema mapping، volume-unit variants، pagination، closed flag، cutoff، malformed rows، mixed units، HTTP retry، network، empty response و ورودی نامعتبر اضافه شده‌اند.
- GitHub Actions run `46826736101`، job `143273555923`، commit `4146708fd7374d77dc193291af496b3297561c43`: **موفق — 323 passed در 0.91s**.
- دو اجرای اولیه fixture به‌علت فرض نادرست در تست مرز پنجره pagination و cutoff هفت‌روزه شکست خوردند؛ assertions/fixtureها با رفتار زمان‌بندی واقعی validator هماهنگ شدند. یک اجرای بعدی نیز cutoff کندل صفحه دوم را در fixture اصلاح کرد؛ منطق adapter برای سبز کردن تست‌ها دور زده نشد.
- تست واقعی شبکه Gate.io هنوز انجام نشده و adapter به Runner متصل نیست.
- مرجع رسمی: https://www.gate.com/docs/developers/apiv4/en/spot/ (بخش Market K-line chart).


## آداپتور تاریخی Bitget Spot — 2026-12-02

- `bitget.py` از endpoint رسمی تاریخچه `GET /api/v3/market/history-candles` استفاده می‌کند؛ category به‌صورت ثابت `SPOT` است و قراردادهای Futures/Margin وارد این adapter نمی‌شوند.
- symbol طبق قالب Bitget مانند `BTCUSDT` ارسال می‌شود؛ نمادهای دارای جداکننده به‌صورت حدسی تبدیل نمی‌شوند.
- پاسخ رسمی هفت ستون دارد: timestamp میلی‌ثانیه، open، high، low، close، base volume و quote turnover؛ فقط base volume به فیلد volume استاندارد منتقل می‌شود.
- limit endpoint تاریخی حداکثر 100 ردیف و حداکثر پنجره هر درخواست 90 روز است. pagination با پنجره‌های زمانی، `startTime/endTime` و رعایت exclusive boundary انجام می‌شود؛ پاسخ اضافی احتمالی نزدیک endTime فقط پس از فیلتر بازه پذیرفته می‌شود.
- مستندات هشدار می‌دهد که عبور endTime از مرز کندل حتی به‌اندازه 1ms ممکن است یک بازه اضافی به پاسخ اضافه کند؛ adapter ردیف‌های خارج از پنجره دقیق را حذف و هشدار می‌دهد.
- intervalهای ثابت 1m، 3m، 5m، 15m، 30m، 1h، 4h، 6h، 12h و 1d پیاده‌سازی شده‌اند. ماهانه و هفتگی فعلاً پشتیبانی نمی‌شوند.
- اگر یک پنجره تاریخی خالی باشد، pagination تا انتهای بازه ادامه پیدا می‌کند؛ این موضوع برای نمادهایی که بعدتر فهرست شده‌اند مهم است و باعث نمی‌شود اولین پنجره خالی کل تاریخچه را قطع کند.
- retry محدود برای HTTP 429، 5xx و خطای شبکه؛ خطاهای client بدون retry.
- ۱۸ تست fixture برای schema، base volume، mapping تایم‌فریم، pagination، limit=1، empty-window continuation، 90-day request cap، cutoff، malformed rows، پاسخ نامعتبر، retry و ورودی نامعتبر اضافه شدند.
- GitHub Actions run `46827331910`، job `143275523069`، commit `e903b6ceaaa4cdbf913b25def4a25bb97048cb93`: **موفق — 341 passed در 0.68s**.
- تست واقعی شبکه Bitget انجام نشده و adapter به Runner متصل نیست.
- مرجع رسمی: https://www.bitget.com/docs/catalog/market/market-data (بخش Get Kline/Candlestick History).


## آداپتور Kraken Spot OHLC — 2026-12-02

- `kraken.py` از endpoint عمومی رسمی `GET /0/public/OHLC` استفاده می‌کند؛ فقط بازار Spot است و pair به‌صورت صریح مانند `XBTUSD` یا `BTC/USD` ارسال می‌شود.
- schema ردیف Kraken برابر است با `time, open, high, low, close, vwap, volume, count`. زمان ثانیه‌ای به UTC milliseconds تبدیل می‌شود؛ فیلد volume ستون 6 است، نه VWAP یا count.
- تایم‌فریم‌های رسمی پشتیبانی‌شده: 1m، 5m، 15m، 30m، 1h، 4h، 1d، 1w و 15d.
- **محدودیت بنیادی منبع:** Kraken صریحاً اعلام می‌کند endpoint OHLC حداکثر 720 ورودی اخیر را برمی‌گرداند و حتی با تغییر `since` نمی‌توان OHLC قدیمی‌تر از این افق را بازیابی کرد. آخرین ردیف نیز همیشه کندل جاری و commit‌نشده است.
- adapter آخرین ردیف را همیشه حذف می‌کند. اگر قدیمی‌ترین ردیف پاسخ بعد از start درخواستی باشد، کل درخواست با `KRAKEN_HISTORY_WINDOW_UNAVAILABLE_720_LIMIT` رد می‌شود تا تاریخچه ناقص به‌اشتباه کامل جلوه نکند. این adapter برای آرشیو چندساله یا backfill قدیمی مناسب نیست؛ در آینده می‌توان endpoint Trades را به‌عنوان یک adapter جداگانه برای ساخت کندل از معاملات بررسی کرد.
- retry محدود برای HTTP 429، 5xx، خطای شبکه و پیام rate-limit در پاسخ JSON؛ خطاهای client بدون retry. Kraken توصیه می‌کند درخواست‌های عمومی OHLC با فاصله حدود یک ثانیه یا کمتر از یک درخواست در ثانیه ارسال شوند؛ زمان‌بندی چندنمادی باید در caller/orchestrator اعمال شود.
- ۱۵ تست fixture برای schema/volume، حذف کندل جاری، افق 720 ردیفی، cutoff، interval mapping، malformed rows، API errors، rate-limit retry، HTTP/network retry و ورودی نامعتبر اضافه شدند.
- GitHub Actions run `46827977487`، job `143277701493`، commit `9a5ac2e514a06e1d70736c7c2bf8bc6ac8f78b2f`: **موفق — 356 passed در 0.66s**.
- تست واقعی شبکه Kraken انجام نشده؛ adapter به Runner متصل نیست.
- مرجع رسمی: https://docs.kraken.com/api-reference/market-data/get-ohlc-data و https://support.kraken.com/articles/advanced-api-faq (محدودیت 720 و راهکار Trades برای تاریخچه گسترده‌تر).


## آداپتور تاریخی Coinbase Exchange Spot — 2026-12-02

- `coinbase.py` از endpoint عمومی بدون کلید `GET /products/{product_id}/candles` روی دامنه Exchange استفاده می‌کند؛ product id با قالب صریح `BTC-USD` ارسال می‌شود.
- schema رسمی پاسخ `[time, low, high, open, close, volume]` است؛ ترتیب low/high/open متفاوت از بسیاری از providerهاست و در mapping صریح رعایت شده است.
- granularityهای رسمی: 60، 300، 900، 3600، 21600 و 86400 ثانیه؛ تایم‌فریم‌های 1m، 5m، 15m، 1h، 6h و 1d.
- سقف رسمی 300 candle در هر درخواست است. adapter تاریخچه را با پنجره‌های زمانی متوالی و inclusive می‌گیرد؛ پنجره خالی/کوتاه به‌علت نبود معامله باعث توقف pagination نمی‌شود. پاسخ‌های خارج از محدوده دقیق فیلتر می‌شوند و سقف 300 کنترل می‌شود.
- مستندات Coinbase می‌گوید ممکن است برخی کندل‌ها قبل از start در پاسخ باشند؛ adapter آن‌ها را خارج از بازه اعلام‌شده کنار می‌گذارد. کندل باز/آینده نیز در validator مشترک حذف می‌شود.
- تاریخچه ممکن است ناقص باشد چون برای intervalهایی که معامله‌ای انجام نشده candle منتشر نمی‌شود؛ این gapها به‌صورت مصنوعی با حجم صفر پر نمی‌شوند.
- retry محدود برای HTTP 429، 5xx و خطای شبکه؛ خطاهای client بدون retry. سقف عمومی مستند Exchange برابر 10 درخواست در ثانیه به‌ازای IP (burst تا 15) است؛ caller/orchestrator باید نرخ درخواست‌های چندنمادی را کنترل کند. Coinbase هشدار می‌دهد endpoint تاریخی برای polling پرتکرار طراحی نشده است.
- ۱۶ تست fixture برای schema mapping، ترتیب ستون‌ها، pagination، empty windows، preceding rows، cutoff، interval mapping، سقف 300، max-pages guard، malformed rows، retry و ورودی نامعتبر اضافه شدند.
- GitHub Actions run `46828419337`، job `143279164436`، commit `437825fa9a10c39b1008b185d2246794885d6932`: **موفق — 372 passed در 0.72s**.
- تست واقعی شبکه Coinbase انجام نشده؛ adapter به Runner متصل نیست.
- مرجع رسمی: https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-candles و https://docs.cdp.coinbase.com/exchange/rest-api/rate-limits.


## آداپتور HTX Spot Kline — 2026-12-02

- `htx.py` از endpoint عمومی بدون احراز هویت `GET /market/history/kline` روی `api.huobi.pro` استفاده می‌کند؛ بازار فقط Spot است و symbol مانند `btcusdt` به lowercase ارسال می‌شود، در حالی که symbol استاندارد خروجی uppercase است.
- پاسخ object-based است: `id` (Unix seconds)، OHLC، `amount`، `vol` و `count`. طبق مستندات، `amount` حجم Base و `vol` ارزش معامله به Quote است؛ adapter فقط `amount` را به volume داخلی نگاشت می‌کند.
- periodهای ثابت پیاده‌سازی‌شده: 1min، 5min، 15min، 30min، 60min، 4hour، 1day و 1week. 1mon و 1year رد می‌شوند چون طول تقویمی ثابت ندارند.
- endpoint پارامتر سفارشی start/end ندارد؛ `size` تعداد کندل‌های اخیر را تعیین می‌کند و سقف رسمی آن 2000 است. اگر oldest row پاسخ از start درخواستی جدیدتر باشد، درخواست با `HTX_HISTORY_WINDOW_UNAVAILABLE_2000_LIMIT` رد می‌شود تا تاریخچه ناقص به‌عنوان کامل مصرف نشود.
- **مهم برای هم‌ترازی زمانی:** مستندات HTX تصریح می‌کند کندل‌های روزانه بر اساس نیمه‌شب Singapore (GMT+8) شروع می‌شوند. timestamp `id` به‌عنوان Unix epoch ثانیه‌ای بدون افزودن/کاستن دستی 8 ساعت تبدیل می‌شود؛ برای 1d/1w هشدار timezone در provenance نتیجه ثبت می‌شود. این کندل‌ها نباید بی‌بررسی با daily/weekly UTC صرافی دیگر ادغام شوند.
- retry محدود برای HTTP 429، 5xx، خطای شبکه و خطای JSON rate-limit؛ خطاهای client بدون retry. محدودیت عمومی Market Data طبق مستندات 10 درخواست در ثانیه به‌ازای IP است؛ caller باید نرخ درخواست‌ها را مدیریت کند.
- ۱۷ تست fixture برای mapping، base-vs-quote volume، latest-2000 coverage guard، period mapping، Singapore boundary warning، malformed rows، cutoff، API/HTTP/network retry و ورودی نامعتبر اضافه شدند.
- GitHub Actions run `46828947332`، job `143280936682`، commit `57eae6255afef82918268882d91c8a8de4080586`: **موفق — 389 passed در 1.06s**.
- تست واقعی شبکه HTX انجام نشده؛ adapter به Runner متصل نیست.
- مرجع رسمی: https://docs.trade.newhuotech.com/docs/spot/v1/en/ (Get Klines, API Access, Rate Limiting Rule).


## آداپتور Bitfinex Spot Candles — 2026-12-02

- `bitfinex.py` از endpoint عمومی REST v2 یعنی `GET /v2/candles/trade:{timeframe}:{symbol}/hist` استفاده می‌کند؛ فقط Trading Pairهای Spot با پیشوند صریح `t` پذیرفته می‌شوند. Funding و مشتقات عمداً رد می‌شوند.
- schema پاسخ `[MTS, OPEN, CLOSE, HIGH, LOW, VOLUME]` است؛ MTS میلی‌ثانیه Unix و volume مقدار Base است. mapping به OHLCV داخلی صریح است.
- تایم‌فریم‌های ثابت 1m، 5m، 15m، 30m، 1h، 3h، 6h، 12h، 1D، 1W و 14D پشتیبانی می‌شوند؛ 1M به‌دلیل طول تقویمی متغیر در قرارداد ثابت فعلی پذیرفته نمی‌شود.
- سقف endpoint برابر 10,000 ردیف و rate limit رسمی 30 درخواست در دقیقه است. adapter درخواست‌ها را با فاصله حداقل 2.1 ثانیه pace می‌کند و بازه‌های بزرگ را با start/end متوالی و inclusive پیمایش می‌کند؛ صفحه خالی pagination را متوقف نمی‌کند.
- اصلاح ممیزی: ورودی symbol ابتدا به uppercase کامل تبدیل می‌شد و سپس regex با پیشوند lowercase `t` تطبیق می‌کرد؛ همین باگ باعث رد تمام symbolهای معتبر شده بود. نرمال‌سازی اکنون پیشوند `t` را حفظ و بخش pair را uppercase می‌کند.
- اصلاح دوم: پاسخ JSON حاوی `ERR_RATE_LIMIT` قبلاً می‌توانست حلقه بیرونی را بدون سقف retry تکرار کند. اکنون به خطای retryable محدودشده تبدیل می‌شود.
- ۱۱ تست اختصاصی fixture؛ CI روی SHA `55295ab1f6de3e60b731c9871ef059e03d5d7d12`، run `46845862596`، job `143337840606`: **400 passed در 0.82s**.
- این نتیجه fixture/unit test است؛ network smoke test واقعی و اتصال به Runner هنوز انجام نشده‌اند.
- مرجع رسمی: https://docs.bitfinex.com/reference/rest-public-candles و https://docs.bitfinex.com/docs/requirements-and-limitations.


## آداپتور BingX Spot Historical Kline — 2026-12-02

- `bingx.py` ابتدا از endpoint عمومی Spot v2 یعنی `GET /openApi/spot/v2/market/kline` استفاده می‌کند؛ در صورت API code `100204` فقط به endpoint عمومی Historical یعنی `GET /openApi/market/his/v1/kline` می‌رود. هر دو مسیر Spot-only و بدون API key هستند.
- ورودی symbol به‌شکل صریح `BASE-QUOTE` است. تایم‌فریم‌های ثابت 1m تا 1w (به‌همراه 3d) پشتیبانی می‌شوند؛ 1M تقویمی به‌دلیل duration متغیر رد می‌شود.
- schema پاسخ: `[openTime, open, high, low, close, baseVolume, closeTime, quoteVolume]`. زمان‌ها میلی‌ثانیه‌اند؛ فقط Base Volume به قرارداد داخلی منتقل و closeTime رسمی حفظ می‌شود.
- سقف endpoint تاریخی 500 ردیف است. pagination با پنجره‌های candle-aligned انجام می‌شود، از صفحه خالی عبور می‌کند و `max_pages` جلوی تحویل تاریخچه ناقص را می‌گیرد. weekly boundary بر اساس دوشنبه 00:00 UTC هم‌تراز می‌شود.
- pacing محافظه‌کارانه حداقل 1.05 ثانیه بین درخواست‌هاست؛ خطاهای HTTP 429/5xx/network و API codeهای retryable با retry محدود مدیریت می‌شوند. کدهای client غیرقابل retry هستند.
- تست‌های fixture اختصاصی شامل schema، interval، weekly alignment، pagination خالی، cutoff، malformed rows، API/HTTP/network، rate limit، max-pages guard و fallback هم‌پنجره بین Spot v2 و Historical؛ همچنین fail-closed در صورت شکست هر دو مسیر.
- آخرین CI کل TechnicalBrain پس از افزودن probe زنده historical adapter: SHA `20bd5242ad58f423699cc33b27a80bedd2de00d3`، run `46935536066`، job `143656081725`: **469 passed در 1.26s**.
- شبکه به‌صورت محدود smoke شده است: run `46935534105`، job `143656074394`؛ BTC-USDT/Spot/1m، 20 کندل با endpoint `/openApi/spot/v2/market/kline` و علاوه بر آن 5 کندل در پنجره 30 روز قبل با endpoint `/openApi/market/his/v1/kline` پس از خطای 100204 از Spot v2. این فقط دسترسی و mapping محدود را اثبات می‌کند؛ پوشش همه نمادها/تایم‌فریم‌ها و کیفیت سیگنال را ثابت نمی‌کند.

- راهبرد route با تکیه بر live diagnostics اضافه شد: Spot v2 برای بازه نزدیک؛ Historical Kline برای backfillهایی که Spot v2 با سقف هفت‌روزه رد می‌کند. در diagnostics، Historical برای پنجره‌های 2، 7، 30 و 365 روز داده برگرداند؛ بعضی پنجره‌های نزدیک با 100204 پاسخ دادند. مرجع رسمی BingX مسیر Historical را در بخش legacy می‌آورد و تصریح می‌کند mapping مسیرهای legacy باید جداگانه با API جاری بازبینی شود؛ بنابراین این مسیر فعلاً فقط fallback محدود و live-tested است، نه تضمین پوشش کامل همه بازارها و تایم‌فریم‌ها.
- فیلد `BingXFetchResult.source_endpoints` endpoint واقعی منتخب را ثبت می‌کند؛ `warnings` نیز fallback را آشکار می‌سازد. پارامترهای درخواست در fallback ثابت‌اند و هیچ merge یا تغییر واحد داده انجام نمی‌شود.
- منابع: BingX OpenAPI skills در مخزن رسمی BingX-API (Historical Klines) و اطلاعیه رسمی محدودیت نرخ بازار: https://github.com/BingX-API/api-ai-skills/blob/main/skills/spot-market/api-reference.md و https://bingx.com/en/support/articles/31103871611289.


## آداپتور LBank V3 Spot Historical Kline — 2026-12-02

- `lbank.py` از endpoint عمومی V3 یعنی `POST https://openapi.lbank.com/api/v3/market/kline` استفاده می‌کند؛ category صریحاً `spot` است و هیچ credential ارسال نمی‌شود.
- نماد ورودی با قالب `base_quote` و حروف کوچک است؛ خروجی canonical به شکل BASEQUOTE نگهداری می‌شود. هیچ بازار linear/futures از این adapter عبور نمی‌کند.
- schema پاسخ رسمی: `data.list[]` با `timestamp` میلی‌ثانیه‌ای، OHLC، `qty` و `amount`. فقط `qty` به‌عنوان Base Volume استفاده می‌شود؛ `amount` turnover است.
- نکته حیاتی: مستندات V3 فقط timestamp را تعریف می‌کنند و صریحاً نمی‌گویند زمان بازشدن کندل است یا بسته‌شدن آن. بنابراین adapter بدون `timestamp_semantics="open"` fail-closed می‌کند؛ caller باید این قرارداد را آگاهانه تأیید کند. هیچ timestamp convention بی‌مدرکی حدس زده نمی‌شود.
- فعلاً فقط intervalهای ثابت intraday از 1m تا 12h فعال‌اند. 1d/1w و intervalهای ماهانه/فصلی عمداً تا روشن‌شدن timezone/boundary semantics پشتیبانی نمی‌شوند.
- سقف مستند 1000 ردیف، pagination پنجره‌ای candle-aligned، ادامه از صفحه خالی، max_pages guard، cutoff کندل باز و retry محدود HTTP/API/network پیاده‌سازی شده‌اند. rate limit مستند 10 درخواست بر ثانیه/IP است.
- ۱۱ تست fixture اختصاصی برای schema، Base Volume، timestamp confirmation، interval mapping، pagination، empty page، errors، retries، cutoff و max_pages.
- CI روی SHA `8bd126914e63eb53b54dbb62296ea4e8a48feb4f`، run `46846942686`، job `143341527608`: **423 passed در 0.64s**.
- فقط fixture/unit tests تأیید شده‌اند؛ timestamp semantics واقعی هنوز با live public response تطبیق داده نشده، network smoke test و اتصال به Runner انجام نشده‌اند.
- منابع رسمی: https://www.lbank.com/apidocs/api-reference/market-data/get-klines/ و https://www.lbank.com/apidocs/api-reference/market-data/.


## تأیید شبکه‌ای کنترل‌شده Nobitex — 2026-12-02

- اسکریپت `scripts/nobitex_live_smoke.py` فقط دو درخواست عمومی GET اجرا می‌کند: آخرین کندل 1m از UDF برای `BTCIRT` و endpoint عمومی `/v3/orderbook/BTCIRT`. هیچ کلید API، WebSocket، حساب کاربری یا سفارش معاملاتی استفاده نمی‌شود.
- run `46849850172`، job `143351455446`، روی SHA `5cab0a7cceecaf57dc44ee0d52b2a1cfbd7547d9`: **موفق**؛ کندل آخر 45 ثانیه عمر داشت و نسبت `orderbook lastTradePrice / UDF close = 10.0` بود.
- نتیجه: UDF در این بازار تومان و اردربوک ریال است. این نسبت در `NobitexFetchResult` به metadata واحد قیمت منتقل شده است؛ قیمت‌ها خودکار ضرب/تقسیم نمی‌شوند.
- این یک smoke test محدود برای BTCIRT و دو endpoint در یک لحظه است؛ صحت تمام تاریخچه، همه نمادها و همه resolutionها را ثابت نمی‌کند. آداپتور همچنان به Runner وصل نشده است.


## Smoke test واقعی سه provider اصلی — 2026-12-02

- اسکریپت `scripts/primary_exchange_live_smoke.py` از `fetch_binance_spot_ohlcv`، `fetch_bybit_ohlcv` و `fetch_okx_history_ohlcv` واقعی استفاده می‌کند؛ Spot، BTC/USDT، 1m، پنجره پنج‌دقیقه‌ای و limit کوچک.
- Binance و OKX در GitHub Actions هر دو چهار کندل بسته معتبر دریافت کردند؛ هرکدام دو صفحه و آخرین کندل با عمر 18.48 ثانیه.
- Bybit از محیط GitHub Actions با HTTP 403 و پیام CloudFront country block شد. این نتیجه محدودیت منطقه‌ای Runner است؛ adapter همچنان fixture-tested است اما live-tested نیست.
- run `46850447272` / job `143353485813` / SHA `3b3261e12f6401524751c3d9242906ebd2799646`: دو PASS، یک GEO_BLOCKED، صفر FAIL در داده‌های پذیرفته‌شده.
- نتیجه smoke فقط یک بررسی کوتاه endpoint است و اثبات کیفیت تاریخی یا پوشش کامل نیست. هیچ adapter هنوز به Runner اصلی تحلیل متصل نشده است.
