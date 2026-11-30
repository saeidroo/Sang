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
