# آرشیو آموزش Storm Genesis — تا پایان درس ۳۸

> **هدف:** حفظ پیوستگی آموزش و تصمیم‌های پروژه در گفتگوهای بعدی.  
> **وضعیت:** سند آموزشی/طراحی مفهومی؛ درج نام یک مغز یا ماژول به معنی پیاده‌سازی یا آموزش واقعی آن نیست.  
> **نسخه مبنا:** `V23.0.334` — این نسخه نباید افزایش یابد.

## ۱) قوانین ثابت پروژه

- نسخه مبنا `V23.0.334` ثابت بماند.
- تمام مدل‌ها و آزمایش‌های جدید `SHADOW_ONLY` هستند؛ سفارش واقعی ممنوع.
- وزن ۳۵٪ Radar تا پیش از آموزش مجدد، اعتبارسنجی، بررسی سازگاری و تست کامل متصل نشود.
- مدل پایه ۱۳ ویژگی بدون تغییر بماند؛ ویژگی‌های تازه فقط در مدل Extended مستقل آزمایش شوند.
- هیچ دانلود، آموزش، ممیزی یا اتصالی را انجام‌شده اعلام نکن مگر واقعاً اجرا و راستی‌آزمایی شده باشد.
- داده نامعلوم باید `UNKNOWN` بماند؛ حدس جای داده را نگیرد.
- حجم، قیمت، جریان ناخالص، جریان خالص، ورود سرمایه جدید، OI و عرضه استیبل‌کوین مفاهیم جدا هستند.
- داده‌های آینده نباید وارد ویژگی‌های زمان تصمیم شوند.
- دارایی‌های حذف‌شده، شکست‌خورده و delisted در تاریخچه حفظ شوند تا Survivorship Bias رخ ندهد.
- داده صرافی‌ها/جفت‌ها را کورکورانه ادغام نکن؛ `venue`, `exchange`, `market_type`, `quote`, source و provenance حفظ شوند.
- USD، USDT و USDC بدون نرخ تبدیل و provenance معتبر یکسان فرض نشوند.
- کندل ساختگی برای پرکردن gap تولید نشود.

## ۲) وضعیت دیتابیس موجود طبق ممیزی قبلی

- فایل: `candles.sqlite3`
- ۳۹۰٬۵۴۶ کندل، ۱۹ نماد.
- بازه: ۲۰۲۲-۰۴-۲۹ تا ۲۰۲۶-۱۱-۲۷.
- تایم‌فریم‌ها: 5m، 15m، 1h، 4h.
- قیمت نامعتبر گزارش نشده؛ ۱۲ کندل حجم صفر داشته‌اند.
- برای آموزش چرخه کل بازار کافی نیست: پوشش ۲۰۱۵–۲۰۲۱، Top 100 تاریخی، دارایی‌های delisted، داده جریان سرمایه، ETF، مشتقات، order book، on-chain و macro به‌صورت جامع موجود نیست.
- نتیجه: فقط بعضی آزمون‌های محدود OHLCV ممکن‌اند؛ آموزش واقعی مدل چرخه کل بازار یا حافظه تاریخی Top 100 انجام‌شده محسوب نمی‌شود.

## ۳) مدل پایه گزارش‌شده

مدل `storm-genesis-historical-v2` با StandardScaler و LogisticRegression گزارش شده است:
- `class_weight=balanced`, `C=0.25`, `max_iter=2000`, `random_state=42`.
- ۱۳ ویژگی پایه:
  `ret_1, ret_3, ret_6, ret_12, ret_24, range_pct, body_pct, upper_wick_pct, lower_wick_pct, volatility_12, volatility_24, trend_efficiency_12, close_location`.
- برچسب‌ها: آستانه حرکت ۰٫۶۰٪ به‌علاوه هزینه ۰٫۲۰٪؛ مثبت برای حداقل +۰٫۸٪، منفی برای حداکثر -۰٫۸٪، و در غیر این صورت خنثی.
- پنجره ورودی ۲۴ کندل پیوسته؛ تقسیم زمانی ۷۰/۳۰ همراه purge.
- نتایج قبلی روی دیتابیس محدود balanced accuracy حدود ۰٫۳۴۵ تا ۰٫۳۸۷ در برابر baseline حدود ۰٫۳۳۳۳ گزارش شده‌اند؛ این نتایج مقدماتی‌اند و آمادگی عملیاتی را ثابت نمی‌کنند.

## ۴) مرور تاریخی بازار ۲۰۱۵ تا ۲۰۲۵

### ۲۰۱۵
- BTC از حدود ۳۱۴ دلار در ابتدای سال به حدود ۴۳۱ دلار در پایان سال رسید.
- نمونه قیمت ابتدای سال: BTC حدود ۳۱۴٫۲۵، XRP حدود ۰٫۰۲۴۳۹، LTC حدود ۲٫۶۹۹ دلار؛ پایان سال: BTC حدود ۴۳۰٫۵۷، ETH حدود ۰٫۹۳۳۵، XRP حدود ۰٫۰۰۶۰۴ و LTC حدود ۳٫۴۸ دلار.
- درس: رشد BTC به معنی رشد همه آلت‌کوین‌ها نیست؛ پروژه‌های شکست‌خورده باید در تاریخچه باقی بمانند.

### ۲۰۱۶
- هاوینگ ۹ ژوئیه، بلاک ۴۲۰٬۰۰۰؛ پاداش ۲۵ به ۱۲٫۵ BTC کاهش یافت.
- هک DAO و فورک اتریوم در ۲۰ ژوئیه؛ ETH و ETC از تاریخ فورک هویت مستقل دارند و نباید برای ETC تاریخچه مستقل ساختگی قبل از فورک ساخت.
- مفاهیم: `MARKET_REGIME`, `CROSS_ASSET_RELATIONSHIP`, `EVENT_DRIVEN_MARKET_BEHAVIOR`, `SECURITY_AND_TRUST_SHOCK`, `RELATIVE_STRENGTH_EXPANSION`, `ASSET_LIFECYCLE_INTELLIGENCE`.

### ۲۰۱۷
- ارزش بازار کل از حدود ۱۷ میلیارد دلار ابتدای سال به حدود ۶۱۲ میلیارد دلار پایان سال رسید؛ BTC تقریباً از ۹۶۳ به ۱۳٬۸۵۰ دلار و ETH از حدود ۸ به ۷۴۱ دلار رسید.
- ICOها، راه‌اندازی Binance، فورک BCH، ممنوعیت ICO چین و قراردادهای آتی BTC ساختار بازار را تغییر دادند.
- حجم گزارش‌شده بعضی صرافی‌ها با سیاست‌های بدون کارمزد یا معاملات ساختگی مخدوش بود.
- مغزها: `EXCHANGE_ECOSYSTEM_EXPOSURE`, `PUMP_ORIGIN_CLASSIFIER`, `VOLUME_INTEGRITY_BRAIN`, `BUBBLE_DETECTION_BRAIN`.

### ۲۰۱۸
- بازار وارد افت شدید پس از اوج دسامبر ۲۰۱۷ شد؛ BTC از حوالی ۱۹٫۵ هزار دلار تا محدوده چند هزار دلار پایین آمد.
- Coincheck، BitConnect، بحران ICO، همبستگی بالای آلت‌کوین‌ها با BTC و جنگ هش BCH/BSV از رخدادهای مهم بودند.
- افت قیمت را از شکست پروژه جدا کن: `HEALTHY`, `WEAKENING`, `ILLIQUID`, `ABANDONED`, `DELISTED`, `FAILED`, `UNKNOWN`.
- مغزها: `MARKET_CONTAGION_BRAIN`, `CROSS_ASSET_DEPENDENCY_BRAIN`, `CAPITAL_FLOW_PRESSURE_BRAIN`, `ASSET_FAILURE_PREDICTION_BRAIN`, `HASHRATE_COMPETITION`.

### ۲۰۱۹
- BTC حدود ۳٬۷۰۰ دلار ابتدای سال تا حدود ۷٬۲۰۰ دلار پایان سال رشد کرد، اما بسیاری از آلت‌کوین‌ها ضعیف‌تر بودند.
- BTC dominance در دوره‌هایی بالا رفت؛ دامیننس با سهم واقعی معاملات یا جریان سرمایه یکسان نیست.
- شایعه خرید بزرگ در آوریل علت تأییدشده حرکت نبود: `OBSERVED_EVENT` را از `CONFIRMED_CAUSE` جدا کن.
- پرونده wash trading نشان داد حجم گزارش‌شده می‌تواند گمراه‌کننده باشد.
- مغزها: `DOWNSIDE_RESILIENCE`, `EXPECTATION_VS_REALITY_BRAIN`, `LEADERSHIP_PERSISTENCE_BRAIN`, `MARKET_BREADTH_AND_CORRELATION_BRAIN`, `VOLUME_AUTHENTICITY_BRAIN`, `CAPITAL_ROTATION_BRAIN`.

### ۲۰۲۰
- سقوط ۱۲–۱۳ مارس و کاهش اهرم؛ ورود دارایی به صرافی الزاماً فروش نیست.
- سیاست پولی اضطراری فدرال رزرو، DeFi Summer، هاوینگ ۱۱ مه و رشد استیبل‌کوین‌ها مهم بودند.
- مغزها: `LEVERAGE_RISK_BRAIN`, `LIQUIDATION_CASCADE_BRAIN`, `EXCHANGE_FLOW_INTELLIGENCE`, `CRISIS_CORRELATION_BRAIN`, `MACRO_LIQUIDITY_BRAIN`, `SECTOR_ROTATION_BRAIN`, `SUPPLY_DEMAND_BRAIN`, `STABLECOIN_LIQUIDITY_BRAIN`.

### ۲۰۲۱
- چرخه چندبخشی DeFi، NFT، Gaming، Meme و توکن‌های اکوسیستم؛ رهبری بازار میان BTC، ETH و آلت‌ها جابه‌جا شد.
- سقوط مه با لیکوییدیشن اهرمی همراه شد؛ محدودیت استخراج چین باعث افت هش‌ریت و مهاجرت ماینرها شد.
- رشد ارزش بازار همراه افت حجم در برخی دوره‌ها نمونه واگرایی قیمت/حجم بود.
- مغزها: `MARKET_LEADERSHIP_ROTATION_BRAIN`, `LEVERAGE_CASCADE_DETECTION`, `MINER_NETWORK_STRESS`, `PRICE_VOLUME_DIVERGENCE_BRAIN`, `MULTI_SECTOR_INTELLIGENCE`, `SPECULATIVE_HYPE_DETECTION`.

### اواخر ۲۰۲۱ تا ۲۰۲۲
- تغییر سیاست پولی و افزایش بازده اوراق فشار بر دارایی‌های پرریسک را افزایش داد.
- فروپاشی Terra/UST نشان داد استیبل‌کوین الگوریتمی، وثیقه و حلقه بازخورد می‌توانند ریسک سیستمی بسازند.
- 3AC، Celsius، Voyager، BlockFi و FTX ضعف‌های طرف مقابل، اهرم پنهان، تمرکز وثیقه و جداسازی دارایی مشتری را آشکار کردند.
- Liquidity Crisis با Solvency Crisis فرق دارد؛ Proof of Reserves بدون بدهی‌ها کافی نیست.
- مغزها: `MACRO_REGIME_TRANSITION_BRAIN`, `STABLECOIN_DEPEG_RISK_BRAIN`, `FINANCIAL_CONTAGION_GRAPH_BRAIN`, `COUNTERPARTY_RISK`, `EXCHANGE_SOLVENCY_INTELLIGENCE`, `CUSTODY_SEPARATION_CHECK`.

### ۲۰۲۳
- بازیابی پس از FTX؛ شکست SVB در مارس باعث نگرانی درباره ذخایر USDC و depeg موقت شد.
- Shanghai/Capella برداشت استیکینگ ETH را ممکن کرد؛ برداشت الزاماً فروش نیست.
- پرونده‌های SEC علیه Binance و Coinbase ادعاهای حقوقی بودند، نه حکم نهایی.
- انتظار ETF، بازیابی SOL و چرخش سرمایه به بخش‌های مختلف بازار مهم بودند.
- مغزها: `RECOVERY_AUTHENTICITY_BRAIN`, `STABLECOIN_DEPEG_EARLY_WARNING`, `BANKING_CONTAGION_BRAIN`, `STAKING_UNLOCK_PRESSURE_BRAIN`, `ETF_EXPECTATION_AND_REAL_FLOW_BRAIN`, `CAPITAL_ROTATION_BRAIN`.

### ۲۰۲۴
- ETFهای Spot BTC در ژانویه تأیید شدند؛ حجم معاملات ETF با جریان خالص و AUM متفاوت است.
- هاوینگ ۲۰ آوریل پاداش را از ۶٫۲۵ به ۳٫۱۲۵ BTC کاهش داد؛ نصف‌شدن عرضه جدید به معنی دو برابر شدن قطعی قیمت نیست.
- ETFهای Spot ETH در ژوئیه معامله شدند؛ تقاضای BTC و ETH باید جدا مدل شود.
- تنش کلان اوت، انتخابات آمریکا، رشد XRP، فعالیت Meme Coinهای Solana و چرخش سرمایه مهم بودند.
- مغزها: `ETF_NET_FLOW_INTELLIGENCE`, `HALVING_SUPPLY_INTELLIGENCE`, `MINER_REVENUE_STRESS`, `GLOBAL_MACRO_STRESS_BRAIN`, `CAPITAL_ORIGIN_CLASSIFIER`, `MEMECOIN_LIFECYCLE_INTELLIGENCE`.

### ۲۰۲۵
- سیاست‌گذاری آمریکا و ذخیره BTC لزوماً خرید فوری بازار آزاد نبودند.
- ارتقای Pectra اتریوم ویژگی‌های فنی شبکه را تغییر داد؛ ارتقای فناوری الزاماً تقاضای فوری توکن ایجاد نمی‌کند.
- قانون GENIUS چارچوب پرداخت استیبل‌کوین را تغییر داد.
- عرضه استیبل‌کوین و حجم مشتقات می‌توانند رشد کنند، درحالی‌که ارزش کل بازار افت می‌کند.
- شوک اهرمی ۱۰ اکتبر برای تفکیک شوک برون‌زا از تشدید درون‌زای اهرم مهم است.
- مغزها: `POLICY_TO_CAPITAL_FLOW_BRAIN`, `SOVEREIGN_DIGITAL_ASSET_FLOW_BRAIN`, `NETWORK_FUNDAMENTALS_TO_MARKET_BRAIN`, `STABLECOIN_LIQUIDITY_INTELLIGENCE_V2`, `INSTITUTIONAL_TREASURY_FLOW_BRAIN`, `SYSTEMIC_LEVERAGE_COLLAPSE_BRAIN`.

## ۵) خلاصه درس‌های ۲۱ تا ۳۸

### درس ۲۱ — پامپ، دامپ و چرخه
- `PUMP_ORIGIN_CLASSIFIER`: organic demand، news-driven، liquidity shock و suspicious pattern را تفکیک کند؛ مشکوک بودن اثبات دستکاری نیست.
- `PUMP_AND_DUMP_RISK_BRAIN`: قیمت، حجم، نقدشوندگی، فعالیت اجتماعی و توزیع کیف‌پول.
- آزمون‌ها باید شامل دارایی‌های شکست‌خورده، تاریخچه کامل universe و عملکرد پس از هزینه باشند.

### درس ۲۲ — حافظه تاریخی
- چهار لایه: `EVENT_MEMORY`, `MARKET_BEHAVIOR_MEMORY`, `MARKET_CYCLE_MEMORY`, `OUTCOME_MEMORY`.
- Snapshot بازار و دارایی باید timestamp و provenance داشته باشد.
- شباهت آماری، ساختاری و توالی زمانی جدا هستند؛ شباهت گذشته تضمین آینده نیست.
- `HISTORICAL_MEMORY_DECAY_BRAIN` حافظه کوتاه‌مدت، میان‌مدت و بلندمدت را مدیریت کند.
- `OUT_OF_DISTRIBUTION_DETECTION_BRAIN`: `KNOWN_PATTERN`, `PARTIALLY_KNOWN_PATTERN`, `NOVEL_PATTERN`, `INSUFFICIENT_DATA`.

### درس ۲۳ — روابط پیشرو/پیرو
- Correlation هم‌حرکتی است و جهت یا علیت را ثابت نمی‌کند.
- Lead-Lag یعنی گذشته یک دارایی به پیش‌بینی دیگری کمک کند؛ Granger causality علیت واقعی را اثبات نمی‌کند.
- BTC، ETH، بازار، بخش، نقدینگی و macro باید به‌عنوان عوامل مشترک کنترل شوند.
- برای ۱۰۰۰ دارایی حدود ۴۹۹٬۵۰۰ جفت وجود دارد؛ Multiple Testing و FDR لازم است.
- شبکه پویا نقش‌های `INFORMATION_LEADER`, `LIQUIDITY_LEADER`, `VOLATILITY_TRANSMITTER`, `SHOCK_RECEIVER` را جدا کند.

### درس ۲۴ — SMART_MONEY_FLOW_BRAIN
- Trading Volume، Gross Flow، Net Flow و New Capital یکسان نیستند.
- Exchange inflow الزاماً فروش نیست؛ stablecoin issuance الزاماً خرید نیست؛ OI معادل پول نقد ورودی نیست.
- مسیرها: exchange، stablecoin، institutional/ETF، derivatives و on-chain.
- اجزای مهم: `FLOW_AUTHENTICITY_BRAIN`, `FLOW_PERSISTENCE_BRAIN`, `FLOW_TO_PRICE_IMPACT_BRAIN`, `CAPITAL_FLOW_CONFLICT_DETECTOR`.

### درس ۲۵ — انباشت و توزیع
- Wyckoff فازهای A تا E را توصیف می‌کند، اما این برچسب‌ها فرضیه‌اند.
- `OFI=(BuyVolume-SellVolume)/(BuyVolume+SellVolume)`.
- `OBI=(BidDepth-AskDepth)/(BidDepth+AskDepth)`؛ سفارش‌های نمایش‌داده‌شده ممکن است لغو شوند.
- تشخیص جذب، انباشت و توزیع واقعی به معاملات، aggressor side، عمق، اثر قیمت و پایداری نیاز دارد.
- OHLCV فقط proxy محدود است.

### درس ۲۶ — رفتار سفارش‌های بزرگ
- Parent order ممکن است به child orders شکسته شود؛ TWAP، VWAP، iceberg و smart routing الگوهای اجرایی‌اند.
- بدون شناسه parent نمی‌توان سفارش نهادی را قطعی شناخت.
- `ICEBERG_LIKE_REPLENISHMENT` فقط الگوی مشابه است، نه اثبات iceberg نهادی.
- یک سفارش بزرگ لغوشده به‌تنهایی spoofing نیست؛ الگوی تکراری، زمان‌بندی و اثر لازم است.

### درس ۲۷ — شکار نقدینگی و تله‌ها
- نواحی نقدینگی بالای سقف‌ها، زیر کف‌ها، equal highs/lows و اعداد رند تخمینی‌اند؛ محل دقیق stopها از OHLCV معلوم نیست.
- `BUY_SIDE_LIQUIDITY_SWEEP` و `SELL_SIDE_LIQUIDITY_SWEEP` عبور از نواحی احتمالی‌اند، نه اثبات دستکاری.
- Stop-loss cascade با liquidation cascade متفاوت است؛ افت OI به‌تنهایی اثبات liquidation نیست.
- بررسی نیازمند قیمت، زمان ماندگاری، حجم، OI، funding، liquidation feed، reclaim و تأیید چندصرافی است.

### درس ۲۸ — MARKET_EVENT_CAUSALITY_BRAIN
- توالی رخدادها و زنجیره علت احتمالی را بازسازی کند.
- Correlation با Causality یکی نیست؛ محرک اولیه را از عوامل تشدیدکننده جدا کن.
- timestamp خبر، رخداد و واکنش بازار باید مستقل باشند.

### درس ۲۹ — انتقال رژیم و چرخه
- رژیم‌ها ممکن است ناگهانی، تدریجی یا تکرارشونده تغییر کنند.
- تعریف رژیم در هر زمان فقط با اطلاعات در دسترس همان لحظه انجام شود.

### درس ۳۰ — MODEL_CONCEPT_DRIFT_AND_ADAPTATION_BRAIN
- Covariate Shift، Label Shift، Real Concept Drift، Feature/Schema Drift و Cross-Asset Relationship Drift متفاوت‌اند.
- drift می‌تواند abrupt، gradual، recurrent یا compound باشد.
- ADWIN، Page-Hinkley، CUSUM، KS، PSI و MMD ابزارهای ممکن با محدودیت‌اند.
- روند: detect → verify → diagnose → adapt → validate؛ Champion/Challenger و catastrophic forgetting guard لازم‌اند.
- ۱۳ ویژگی پایه ثابت؛ ویژگی‌های تازه در Extended جدا.

### درس ۳۱ — PREDICTION_RELIABILITY_AND_CONFIDENCE_BRAIN
- Probability، Confidence، Reliability و Uncertainty متفاوت‌اند.
- Aleatoric uncertainty از ذات بازار و Epistemic از محدودیت دانش مدل است.
- معیارها: Brier، Log Loss، ECE، Maximum Calibration Error؛ هیچ معیار واحد کافی نیست.
- احتمال جهت با سودآوری فرق دارد؛ Expected Value باید هزینه و slippage را لحاظ کند.
- مدل باید امکان abstain داشته باشد؛ Coverage و Selective Risk گزارش شوند.
- Reliability برداری از calibration، عملکرد تاریخی، کیفیت داده، regime match، OOD، توافق مدل‌ها و label maturity باشد.

### درس ۳۲ — PRE-MOVE_OPPORTUNITY_DISCOVERY_BRAIN
- کشف نامزد حرکت بزرگ پیش از حرکت، نه پیش‌بینی قطعی.
- نشانه‌ها: early buying pressure، quiet accumulation، relative strength، volume anomaly و volatility compression.
- حجم بالا می‌تواند فروش، wash trading یا رویداد باشد؛ جهت را نشان نمی‌دهد.
- فرصت بر اساس بردار شواهد رتبه‌بندی شود، نه وزن‌های حدسی.
- دیتابیس ۱۹ نمادی فقط proxyهای محدود OHLCV دارد.

### درس ۳۳ — MARKET_MOVE_ONSET_PREDICTION_BRAIN
- دقت جهت و زمان‌بندی جدا هستند.
- Time-to-Event/Survival Analysis و right censoring برای زمان رخداد.
- Hazard احتمال رخداد در بازه بعدی مشروط به رخ ندادن قبلی است.
- Triple Barrier اولین مرز لمس‌شده را برچسب می‌زند، نه لزوماً زمان دقیق onset.
- چرخه فرصت: WATCHLIST → PREPARATION → CONFIRMATION → MOVE_IN_PROGRESS → COMPLETED/INVALIDATED → EXPIRED/ARCHIVED.

### درس ۳۴ — BREAKOUT_CONFIRMATION_AND_MOVE_VALIDATION_BRAIN
- شکست تلاش‌شده، تأیید قیمت، retest، شکست پایدار و شکست ناموفق جدا هستند.
- پنج لایه: قیمت، حجم، نقدشوندگی، orderflow و تأیید بازار.
- کندل ناقص نباید شکست نهایی اعلام شود.
- حالت‌ها: `NO_BREAKOUT`, `BREAKOUT_ATTEMPT`, `PRICE_CONFIRMED`, `AWAITING_RETEST`, `RETEST_CONFIRMED`, `BREAKOUT_CONFIRMED`, `WEAKENING`, `FALSE_BREAKOUT`, `INVALIDATED`, `UNKNOWN`.

### درس ۳۵ — TREND_CONTINUATION_AND_MOVE_EXHAUSTION_BRAIN
- ادامه سالم، تضعیف، فرسودگی و برگشت روند تفکیک شوند.
- `ER_n=abs(P_t-P_{t-n})/sum(abs(P_i-P_{i-1}))`; نزدیک ۱ حرکت مستقیم‌تر است، نزدیک صفر نوسانی‌تر.
- واگرایی قیمت/حجم هشدار است، نه اثبات پایان روند.
- فرسودگی خریدار/فروشنده و توزیع احتمالی نیازمند معاملات و orderbook هستند.
- احتمال ادامه، فرسودگی و برگشت باید جداگانه کالیبره شوند.

### درس ۳۶ — CORRECTION_VS_REVERSAL_INTELLIGENCE
- Pullback، Correction، Reversal و Counter-trend rally متفاوت‌اند.
- عمق اصلاح نسبت به موج قبلی و ATR نرمال شود؛ فیبوناچی آستانه قطعی نیست.
- HH/HL در برابر LH/LL، شکست حمایت، retest و reclaim بررسی شوند.
- تایم‌فریم‌ها مستقل گزارش شوند؛ افت ۱۵ دقیقه‌ای لزوماً روند روزانه را معکوس نمی‌کند.
- وضعیت‌ها: `HEALTHY_PULLBACK`, `DEEP_BUT_VALID_CORRECTION`, `TIME_BASED_CONSOLIDATION`, `CORRECTION_UNDER_STRESS`, `POSSIBLE_TREND_REVERSAL`, `REVERSAL_CONFIRMED`, `UNKNOWN`.

### درس ۳۷ — RECOVERY_AUTHENTICITY_AND_DEAD_CAT_BOUNCE_BRAIN
- `DEAD_CAT_BOUNCE_CANDIDATE`, `EARLY_RECOVERY_CANDIDATE`, `CONFIRMED_RECOVERY` جدا باشند.
- کاهش فشار فروش با بازگشت تقاضای خرید یکسان نیست.
- Spot و derivatives، ETF net flow و ETF volume/AUM، stablecoin issuance و deployment جدا شوند.
- Breadth، relative strength، ساختار، پایداری زمانی و leverage risk بررسی شوند.
- ارکستراتور: BEAR_MARKET → SELLING_PRESSURE_DECAY → RELIEF_RALLY → EARLY_RECOVERY → STRUCTURE_RECOVERY → BROAD_MARKET_CONFIRMATION → SUSTAINED_RECOVERY → NEW_UPTREND_CANDIDATE.

### درس ۳۸ — EARLY_BULL_CYCLE_DETECTION_BRAIN
- هدف: تفکیک relief rally و recovery کوتاه از آغاز چرخه صعودی جدید.
- وضعیت‌ها: `BEAR_MARKET`, `SELLER_EXHAUSTION`, `ACCUMULATION_CANDIDATE`, `EARLY_RECOVERY`, `EARLY_BULL`, `BULL_EXPANSION`, `LATE_BULL_DISTRIBUTION`, `BEAR_TRANSITION`, `UNKNOWN`.
- BTC-led bull با broad crypto bull متفاوت است؛ رشد BTC مشارکت کل بازار را اثبات نمی‌کند.
- ETH/BTC، altcoin relative strength، BTC dominance، breadth، sector participation، Spot liquidity، ETF net flows، stablecoin deployment، derivatives leverage، macro و on-chain جدا بررسی شوند.
- HMM و Sparse Jump Model گزینه‌اند؛ برای تصمیم تاریخی فقط filtered probabilities مجازند. Smoothed probabilities با اطلاعات آینده برای backtest تصمیم‌گیری ممنوع‌اند.
- چرخه‌ها طول ثابت ندارند؛ الگوی چهارساله قانون قطعی نیست.
- احتمال‌ها تا آموزش و کالیبراسیون معتبر باید null بمانند.

## ۶) معماری و قواعد زمانی/اعتبارسنجی

فیلدهای زمانی مستقل:
- `observation_time`
- `event_time`
- `publication_time`
- `ingestion_time`
- `available_time`
- `bar_close_time`
- `outcome_end_time`

قواعد:
- ویژگی تصمیم فقط وقتی مجاز است که `available_time <= decision_time`.
- کندل ناقص مشخص شود و برای تأیید شکست نهایی به کار نرود.
- source، venue، exchange، market_type و quote حفظ شوند.
- gapها ثبت شوند؛ کندل ساختگی تولید نشود.
- تقسیم زمانی chronological، همراه purging و embargo برای افق‌های هم‌پوشان.
- ارزیابی walk-forward و خارج از نمونه، تفکیک‌شده برحسب رژیم، دارایی، افق و نقدشوندگی.
- معیارها: precision، recall، balanced accuracy، F1، Brier، Log Loss، ECE، false alarms، lead time، drawdown و net performance پس از fee/slippage.
- مدل باید بتواند abstain کند؛ داده ناکافی/OOD باید به UNKNOWN یا ABSTAIN برسد.

## ۷) زنجیره مغزهای آموزشی اصلی

- `HISTORICAL_PATTERN_MEMORY_BRAIN` — حافظه الگوهای تاریخی
- `CROSS_ASSET_CORRELATION_BRAIN` — همبستگی بین‌دارایی
- `CROSS_ASSET_LEAD_LAG_BRAIN` — روابط پیشرو/پیرو
- `SMART_MONEY_FLOW_BRAIN` — جریان پول
- `ACCUMULATION_DISTRIBUTION_INTELLIGENCE` — انباشت و توزیع
- `INSTITUTIONAL_ORDER_BEHAVIOR_BRAIN` — رفتار سفارش‌های بزرگ
- `LIQUIDITY_HUNT_AND_MARKET_TRAP_BRAIN` — شکار نقدینگی و تله
- `MARKET_EVENT_CAUSALITY_BRAIN` — زنجیره رخداد
- `MODEL_CONCEPT_DRIFT_AND_ADAPTATION_BRAIN` — تغییر مفهوم مدل
- `PREDICTION_RELIABILITY_AND_CONFIDENCE_BRAIN` — قابلیت اعتماد پیش‌بینی
- `PRE-MOVE_OPPORTUNITY_DISCOVERY_BRAIN` — کشف فرصت پیش از حرکت
- `MARKET_MOVE_ONSET_PREDICTION_BRAIN` — زمان آغاز حرکت
- `BREAKOUT_CONFIRMATION_AND_MOVE_VALIDATION_BRAIN` — تأیید شکست
- `TREND_CONTINUATION_AND_MOVE_EXHAUSTION_BRAIN` — ادامه و فرسودگی
- `CORRECTION_VS_REVERSAL_INTELLIGENCE` — اصلاح یا برگشت
- `RECOVERY_AUTHENTICITY_AND_DEAD_CAT_BOUNCE_BRAIN` — بازیابی واقعی یا جهش موقت
- `EARLY_BULL_CYCLE_DETECTION_BRAIN` — آغاز چرخه صعودی

## ۸) درس بعدی

### درس ۳۹ — `MULTI_SECTOR_CYCLE_INTELLIGENCE`

تشخیص چرخه‌های مستقل در بخش‌های بازار:
1. چرخه BTC و ETH.
2. چرخه DeFi.
3. چرخه Layer 1 و Layer 2.
4. چرخه Gaming و NFT.
5. چرخه Meme Coinها.
6. چرخه زیرساخت و توکن‌های اکوسیستم.
7. چرخه صرافی‌ها و توکن‌های وابسته.
8. تشخیص sector breadth و رهبران زودهنگام.
9. انتقال سرمایه میان بخش‌ها و تمایز جریان واقعی از رشد ارزش بازار.
10. آزمون تاریخی با universe همان زمان و حفظ پروژه‌های شکست‌خورده.

هدف: Storm فقط نگوید بازار صعودی است؛ مشخص کند هر بخش در چه مرحله‌ای از چرخه قرار دارد و آیا رهبری آن در حال تغییر است.

## ۹) منابع پژوهشی معرفی‌شده در درس‌ها

این‌ها مسیرهای مطالعه‌اند؛ ارجاع به آن‌ها به معنی تأیید تمام نتایج یا پیاده‌سازی در Storm نیست. پیش از استفاده عملی، تاریخ انتشار، روش، داده و دسترسی باید دوباره بررسی شود.

- Cortese, Kolm & Lindström (2023), “What drives cryptocurrency returns? A sparse statistical jump model approach”, Digital Finance.
- Guo et al. (2024), پژوهش درباره cross-cryptocurrency return predictability، Journal of Economic Dynamics and Control.
- Carol Osler، گزارش‌های NY Fed درباره stop-loss orders و price cascades در FX؛ تعمیم به کریپتو نیازمند آزمون مستقل است.
- Silantyev (2019), “Order flow analysis of cryptocurrency markets”, Digital Finance.
- پژوهش‌های ۲۰۲۴–۲۰۲۶ درباره order flow، price formation، fragmented crypto markets و cross-impact.
- مطالعات calibration: Brier، Log Loss، ECE، Platt/Isotonic/Temperature scaling و conformal prediction برای سری زمانی.
- گزارش‌های CoinGecko، Binance Research، Glassnode، OECD، IMF، CBO و داده‌های ETF برای تاریخچه بازار؛ ارقام باید همراه روش‌شناسی و تفاوت venue تفسیر شوند.

## ۱۰) مرز ادعاها و وضعیت واقعی

| موضوع | وضعیت ثبت‌شده |
|---|---|
| آموزش مفهومی درس‌های ۲۱ تا ۳۸ | در این سند آرشیو شده |
| مرور تاریخی ۲۰۱۵ تا ۲۰۲۵ | یادداشت آموزشی گردآوری شده |
| پیاده‌سازی همه مغزهای پیشنهادی | تأیید نشده |
| آموزش واقعی Early Bull model | انجام نشده/تأیید نشده |
| آموزش واقعی Extended models | انجام نشده/تأیید نشده |
| Top 100 تاریخی و delisted کامل | در دیتابیس ممیزی‌شده موجود نیست |
| اتصال وزن ۳۵٪ Radar | ممنوع تا اعتبارسنجی کامل |
| سفارش واقعی | ممنوع |
| نسخه پروژه | V23.0.334 ثابت |

## ۱۱) دستور ادامه در گفتگوی بعدی

فایل را باز کن/در گفتگوی بعدی پیوست کن و بنویس:

> از آرشیو Storm Genesis ادامه بده؛ درس ۳۹ را شروع کن. نسخه V23.0.334 ثابت، Shadow-only و بدون تغییر ۱۳ ویژگی پایه.

درس ۳۹ باید از همین نقطه شروع شود و درس‌های قبلی از ابتدا تکرار نشوند. هر درس جدید باید هدف، معماری، داده لازم، محدودیت‌ها، ماژول‌ها، آزمون تاریخی و وضعیت واقعی پیاده‌سازی را جدا کند.
