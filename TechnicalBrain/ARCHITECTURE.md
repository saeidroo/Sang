# معماری فنی TechnicalBrain

## مرز سیستم

`Historical OHLCV Input -> Validation -> Shared Feature Context -> Independent Engines -> Evidence Aggregation -> BrainResult`

هیچ مسیر اجرایی از این نمودار به برنامه اصلی وجود ندارد. آداپتور اتصال نهایی خارج از هسته و در آخرین مرحله توسعه خواهد آمد.

## لایه‌ها

- Contracts: مدل‌های ورودی، وضعیت موتور، شواهد و خروجی نهایی.
- Validation: کنترل نوع داده، ترتیب زمانی، timestamp، OHLCV، کندل بسته و cutoff.
- Normalization: True Range/Wilder ATR، بازده، مقیاس نسبی و Feature Context مشترک.
- Engines: موتورهای مستقل با خروجی LONG/SHORT و وضعیت VALID/ABSTAIN/ERROR.
- Scoring: تجمیع فقط خروجی معتبر، حذف دوباره‌شماری شواهد و محاسبه coverage.
- Runner: اجرای موتورهای ثبت‌شده روی یک snapshot معتبر.
- CLI: ورودی/خروجی JSON برای اجرای آفلاین و قابل تکرار.
- Adapters: آداپتورهای تاریخی موجود در لایه ورودی جدا هستند؛ جزو ۱۱ موتور رأی‌دهنده نیستند. در ممیزی فعلی منبع یا Provider جدیدی اضافه نمی‌شود و stream زنده/اتصال اجرایی به برنامه اصلی فعال نیست.

## قرارداد موتور

هر موتور باید نام و نسخه داشته باشد و EngineResult برگرداند. خروجی معتبر باید هر دو امتیاز long_strength و short_strength را در بازه 0..10 بدهد. اگر داده کافی نیست، status=ABSTAIN و abstain_reason الزامی است. خطای محاسباتی status=ERROR است و نباید به امتیاز تبدیل شود.

## زمان و جلوگیری از نشت آینده

- timestampها UTC milliseconds هستند.
- هر Candle دارای open_time_ms و close_time_ms است.
- close_time_ms باید کوچک‌تر یا مساوی as_of_ms باشد.
- موتور فقط به کندل‌های ورودی پس از اعتبارسنجی دسترسی می‌گیرد.
- تأیید pivot، شکست ساختار، FVG، OB و retest باید زمان تأیید را رعایت کنند؛ صرف دیدن شکل نهایی در تاریخچه کافی نیست.

## امتیاز

امتیاز کیفیت، پیش‌بینی احتمال برد نیست. Aggregator فقط موتورهای VALID را در میانگین وارد می‌کند؛ ABSTAIN/ERROR در score صفر نمی‌شوند اما در پوشش کل لحاظ می‌شوند. اگر coverage یا تعداد موتور معتبر از حداقل کمتر باشد، direction=UNAVAILABLE و score=null است.
