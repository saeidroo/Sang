# درس ۲۳ — فعالیت شبکه و شاخص‌های on-chain

وضعیت: کد اجرایی در backend/learning/storm_genesis_research.py ثبت شده است.

## هدف
مقایسهٔ فعالیت واقعی گزارش‌شدهٔ یک شبکه در پنجرهٔ جاری با پنجرهٔ پایهٔ پیشین، بدون اشتباه‌گرفتن فعالیت شبکه با جریان ورود/خروج صرافی‌ها.

## ورودی
هر observation باید observation_id، metric، asset_id، chain_id، source_id، unit، period_start_ms، period_end_ms، available_at_ms و value داشته باشد. یکتایی observation_id در محدودهٔ هر metric/source سنجیده می‌شود، نه بین metricهای مستقل.

policy باید metricهای مورد نیاز، تعداد دوره‌های baseline/current، حداقل نمونه در هر پنجره، حداکثر عمر داده و آستانه‌های تغییر مثبت/منفی را مشخص کند.

## منطق
فقط metricهای صریحاً فهرست‌شده در `required_metrics` وارد validation، provenance و محاسبه می‌شوند؛ metricهای اضافی خارج از درخواست نباید نتیجه را تغییر دهند.

1. asset و chain در کل مجموعه باید یکسان باشند.
2. واحد و source_id هر metric نباید بین دوره‌های baseline/current تغییر کند؛ تغییر provider در میانهٔ سری بدون normalization مستقل باعث partial می‌شود.
3. periodها باید هم‌اندازه، پیوسته و بدون duplicate/conflict باشند؛ پنجره‌های baseline/current تمام metricهای موردنیاز نیز باید دقیقاً مرزهای زمانی یکسان داشته باشند.
4. داده پس از پایان دوره در دسترس شده باشد و زمان دسترسی آن قبل از زمان تصمیم باشد.
5. median پنجرهٔ پایه با median پنجرهٔ جاری مقایسه می‌شود.
6. فقط وقتی تمام metricهای مورد نیاز به‌طور معتبر در دسترس باشند، پنجره‌های زمانی آن‌ها هم‌تراز باشند و هیچ observation ردشده/متعارضی در feed وجود نداشته باشد، وضعیت فعالیت شبکه از expanding، contracting، stable یا mixed تعیین می‌شود؛ در غیر این صورت کل درس partial و stance=unknown است.

## خروجی
تغییر درصدی هر metric، medianهای baseline/current، شناسه‌های مشاهده، منبع و وضعیت کلی activity. stance فقط دربارهٔ گسترش یا افت فعالیت شبکه است، نه دربارهٔ سودآوری معامله.

## محدودیت
این درس هویت واقعی wallet، جریان ورودی/خروجی صرافی، رفتار نهنگ، فعالیت اقتصادی واقعی یا صحت provider را اثبات نمی‌کند. metricهای نمونه باید از indexer واقعی تأمین شوند.

## منبع تاریخی اضافه‌شده
آداپتر `fetch_coinmetrics_community_onchain_metrics` به `backend/learning/storm_genesis_historical_sources.py` اضافه شده است:
- منبع: Coin Metrics Community API (بدون کلید برای داده‌های Community؛ محدودیت نرخ درخواست دارد).
- مسیر: فقط `timeseries/asset-metrics` با `frequency=1d` و بازهٔ start/end صریح؛ هیچ stream یا endpoint زنده‌ای فراخوانی نمی‌شود.
- شاخص‌های قابل درخواست باید صریحاً به‌همراه واحدشان داده شوند؛ نمونهٔ BTC: `AdrActCnt` و `TxCnt`.
- pagination با token و سقف تعداد صفحه کنترل می‌شود؛ ردیف دارایی اشتباه، تاریخ نامعتبر و دادهٔ تکراری متعارض رد می‌شود.
- برای جلوگیری از look-ahead، زمان دسترسی محافظه‌کارانه برابر پایان روز به‌علاوهٔ حداقل یک روز تأخیر انتشار است؛ فقط observationهایی که تا زمان تصمیم قابل دسترسی شده‌اند به درس می‌روند.
- این API یک منبع مستقل است، نه چند منبع مستقل؛ نباید تعداد شاخص‌ها را به‌اشتباه تعداد providerها حساب کرد.
- پوشش Community برای همهٔ دارایی‌ها و metricها تضمین‌شده نیست؛ برای هر دارایی/شاخص باید coverage واقعی بررسی شود و در صورت نبود داده، درس partial/abstain بماند.

آزمون CI اختصاصی، بازهٔ تاریخی مارس ۲۰۲۴ برای BTC را از API دریافت می‌کند و خروجی را از `run_lessons_21_to_24` عبور می‌دهد. این آزمون علاوه بر دریافت داده، وضعیت نهایی Lesson 23، هم‌ترازی پنجره‌ها و provenance را بررسی می‌کند.
## منبع مستقل دوم برای BTC
آداپتر `fetch_blockchain_com_charts_onchain_metrics` به‌عنوان منبع جداگانه اضافه شده است:
- منبع: Blockchain.com Charts API، فقط برای شبکهٔ Bitcoin؛ endpointهای روزانهٔ Unique Addresses Used و Confirmed Transactions Per Day.
- این metricها با `AdrActCnt` یا `TxCnt` در Coin Metrics یکی فرض نمی‌شوند و شناسه/تعریف مستقل خود را حفظ می‌کنند.
- timestampهای ثانیه‌ای به بازه‌های روزانهٔ UTC تبدیل می‌شوند؛ زمان دسترسی محافظه‌کارانه با lag انتشار محاسبه می‌شود.
- این provider برای ETH، SOL، ICP یا سایر شبکه‌ها fallback نیست؛ برای آن‌ها فقط وقتی source سازگار و پوشش واقعی وجود داشته باشد قابل استفاده است.
- در تست یکپارچهٔ تاریخی BTC، observationهای دو provider در یک ورودی Lesson 23 جمع می‌شوند؛ اجماع فقط وقتی خروجی `available` می‌دهد که تمام metricهای اجباری پنجره‌های هم‌تراز و دادهٔ معتبر داشته باشند.

## شواهد اجرای واقعی و اتصال به Genesis — 2026-12-01

- اجرای workflow آداپترهای تاریخی روی PR #9، run **46650999062**، با موفقیت تمام شد:
  - تست‌های آفلاین adapter و point-in-time: **26 passed**.
  - replay تاریخی ثابت مارس 2024: **3 passed, 1 skipped**.
  - تست BTC در همان replay، هر دو منبع Coin Metrics و Blockchain.com را دریافت کرد؛ چهار metric اجباری، حداقل 28 observation برای هر metric، نبود خطای provider، هم‌ترازی دوره‌ها و عبور payload از `run_lessons_21_to_24` را assert کرد.
  - تست Bybit به علت پاسخ HTTP 403 از محیط CI skip شد؛ هیچ دامنهٔ جایگزین برای دور زدن محدودیت جغرافیایی امتحان نشد. این skip به‌عنوان موفقیت Bybit گزارش نمی‌شود.
- اجرای مجموعهٔ اصلی Genesis، run **46650999153**، با موفقیت تمام شد: **662 passed, 24 skipped**. این اجرا شامل regression test جدیدی است که مسیر `research_payload.lesson_23_payload` را از `run_full_genesis_evidence` تا coordinator نهایی بررسی می‌کند.
- regression test اتصال کامل نشان می‌دهد وقتی دادهٔ تاریخی Lesson 23 معتبر است، وضعیت و source identity آن به consensus می‌رسد؛ اما چون نگاشت پیش‌بینی جهت/بازده هنوز کالیبره و خارج از نمونه اعتبارسنجی نشده، `score` درس عمداً `null` باقی می‌ماند و هیچ نمرهٔ ساختگی به Genesis اضافه نمی‌شود.
- `SHADOW_ONLY`، `real_orders_enabled=False` و عدم تغییر عضویت/رتبهٔ Radar حفظ شده‌اند.

## محدودیت‌های باز پیش از ثبت نمرهٔ کیفیت پیاده‌سازی

1. منبع Blockchain.com در این adapter فقط BTC/Bitcoin را پوشش می‌دهد؛ برای ETH، SOL، ICP یا شبکه‌های دیگر نباید به‌عنوان fallback استفاده شود.
2. Bybit در این runner به علت HTTP 403 تأیید نشد؛ محدودیت جغرافیایی دور زده نمی‌شود.
3. اجرای Foundation مربوط به همین commit هنگام ثبت این گزارش هنوز در حال اجرا بود.
4. نمرهٔ کیفیت پیاده‌سازی پس از موفقیت Foundation، Genesis، ZIP Audit و replay تاریخی در Registry ثبت شد: **۹ از ۱۰**. رکورد درس ۲۳ در `storm_genesis_lesson_grade_registry.json` قرار دارد؛ میانگین رسمی کیفیت درس‌ها اکنون **۹٫۰۷ از ۱۰** برای ۱۴ درس واجد شرایط است.
5. `score=null` برای Lesson 23 به معنی حذف اجباری درس از شواهد نیست: stance و provenance معتبر آن به coordinator می‌رسند، اما تا وقتی رابطهٔ تاریخی on-chain با بازده آینده به‌صورت point-in-time و خارج از نمونه اعتبارسنجی نشده، این stance به نمرهٔ جهت‌دار بازار تبدیل نمی‌شود.

## تکمیل replay چنددارایی — 2026-12-01

پس از replay موفق BTC، یک replay مستقل ETH نیز به تست شبکهٔ تاریخی اضافه شد تا محدودیت BTC-only منبع Blockchain.com رعایت شود:

- `Coin Metrics Community` برای ETH با asset id برابر `eth` و chain id برابر `ethereum`، در بازهٔ بستهٔ مارس ۲۰۲۴، دو metric `AdrActCnt` و `TxCnt` را دریافت کرد.
- هر دو metric دارای حداقل ۲۸ مشاهدهٔ روزانه، پنجره‌های هم‌تراز و publication lag یک‌روزه بودند؛ payload از Lesson 23 عبور کرد و وضعیت `available` را با source identity درست برگرداند.
- اجرای workflow آداپترها روی commit `164be0d0a1e374fbe9915053c2548768d737eb53`، run **46651456080**: تست‌های آفلاین **26 passed**؛ replay تاریخی **4 passed, 1 skipped**. مورد skipشده Bybit به علت HTTP 403 است؛ Binance Vision، OKX، BTC on-chain دو منبعی و ETH on-chain Coin Metrics موفق شدند.
- اجرای Foundation همان commit، run **46651456258**: **362 passed**.
- اجرای مجموعهٔ کامل Genesis همان commit، run **46651456104**: **662 passed, 24 skipped**؛ regression test مسیر Lesson 23 تا consensus نیز در همین اجرا پاس شد.

بنابراین دریافت و اتصال تاریخی Lesson 23 اکنون روی BTC (دو provider) و ETH (Coin Metrics) با شواهد CI تأیید شده است. این تأیید به معنی کالیبره‌شدن نمرهٔ بازار نیست؛ score درس همچنان `null` باقی می‌ماند.


## ثبت نهایی نمرهٔ کیفیت درس ۲۳

- نمره: **۹/۱۰**؛ وضعیت: `approved`؛ باگ شناخته‌شده: ۰؛ مانع باز در محدودهٔ تعریف‌شده: ۰.
- شواهد اولیه: Foundation run `46651839649`، Genesis run `46651839721`، ZIP Audit run `46651839679`، historical adapter run `46651839864`. اجرای مجدد Foundation روی PR merge tree، run `46652352276` نیز **362 passed** ثبت کرد.
- پس از اصلاح aggregate و آزمون‌های مرتبط، اجرای مجدد روی PR merge tree نیز Genesis run `46652352912` را با **662 passed, 24 skipped**، آداپترها run `46652352800` را با **26 passed** و replay تاریخی همان run را با **4 passed, 1 skipped** ثبت کرد؛ ZIP Audit run `46652352114` نیز موفق شد.
- نمرهٔ `9/10` فقط کیفیت پیاده‌سازی و ممیزی است؛ **نمرهٔ بازار Lesson 23 همچنان `null`** است و stance فعالیت شبکه به‌تنهایی به رأی سودآوری تبدیل نمی‌شود.

### آخرین بازاجرای نهایی پس از regression ثبت نمره

- Genesis run `46652797081`: **663 passed, 24 skipped**؛ شامل تست اختصاصی Registry و میانگین ۹٫۰۷ پس از اضافه‌شدن درس ۲۳.
- ZIP Audit run `46652797466`: موفق؛ ۱۴۹۹ ورودی آرشیو بررسی و ۱۴۹۹ فایل استخراج شد.
- Historical adapter run `46652797429`: تست‌های آفلاین **26 passed**؛ replay تاریخی BTC/ETH برابر **4 passed, 1 skipped**.
- Foundation run `46652352276`: **362 passed**؛ این اجرا روی همان کد Foundation انجام شد و تغییرات بعدی فقط تست/Registry/مستندات بودند.
- اجرای تازهٔ Foundation برای commit بعدی نیز در صف اجرا بود؛ نمرهٔ ثبت‌شده بر اساس اجرای موفق 362 تست روی همان کد Foundation است.
