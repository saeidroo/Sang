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