# تحویل به GitHub Copilot — تکمیل و اتصال Storm Genesis

**تاریخ ممیزی:** 2026-12-03  
**شاخه مبنا:** `main`  
**مخزن:** https://github.com/saeidroo/Sang  
**شاخه این گزارش:** `copilot/genesis-handoff-20261203`

> هدف این سند: Copilot باید ابتدا وضعیت واقعی کد را بررسی کند، سپس موارد باز را با تغییرات کوچک، تست و گزارش قابل بازتولید حل کند. صرف وجود فایل یا تست واحد به معنی اتصال کامل Genesis به برنامه نیست.

## 1) آدرس دقیق Genesis در مخزن

مسیر اصلی موتور:
- `backend/learning/`

فایل‌های هسته و درس‌ها:
- `backend/learning/storm_genesis_market_structure.py` — پایه/ریزساختار بازار
- `backend/learning/storm_genesis_foundation.py` — foundation و تحلیل OHLCV
- `backend/learning/storm_genesis_context.py` — درس‌های زمینه‌ای
- `backend/learning/storm_genesis_advanced.py` — درس‌های پیشرفته
- `backend/learning/storm_genesis_extended.py` — درس‌های توسعه‌ای
- `backend/learning/storm_genesis_consensus.py` — هماهنگی و اجماع
- `backend/learning/storm_genesis_research.py` — درس‌های پژوهشی و اعتبارسنجی
- `backend/learning/storm_genesis_market_dynamics.py` — پویایی بازار
- `backend/learning/storm_genesis_lessons_31_35.py`
- `backend/learning/storm_genesis_lessons_36_40.py`
- `backend/learning/storm_genesis_lessons_41_45.py`
- `backend/learning/storm_genesis_lessons_46_50.py`
- `backend/learning/storm_genesis_lessons_51_55.py`
- `backend/learning/storm_genesis_lessons_56_60.py`
- `backend/learning/storm_genesis_lessons_61_64.py`
- `backend/learning/storm_genesis_lesson_grade_registry.json` — رجیستری نمره کیفیت پیاده‌سازی درس‌ها
- `backend/learning/storm_genesis_curriculum_grading.py`
- `backend/learning/storm_genesis_grading.py`
- `backend/learning/storm_genesis_source_catalog.py` — کاتالوگ منابع تاریخی و fallback
- `backend/learning/storm_genesis_history_reader.py`
- `backend/learning/storm_genesis_archive_adapters.py`

مستندات مرجع:
- `docs/storm_genesis/CURRICULUM_STATUS_FA.md`
- `docs/storm_genesis/GENESIS_AUDIT_REGISTER_64_FA.md`
- `docs/storm_genesis/DATA_SOURCE_POLICY_FA.md`
- `docs/storm_genesis/GENESIS_SCORING_AND_PREVIOUS_DAY_CANDLES_FA.md`
- `docs/releases/V23.0.335_GENESIS_UI_REPAIR_HANDOFF_FA.md`

تست‌ها:
- `tests/test_storm_genesis_*.py`
- `tests/test_tardis_book_snapshot_replay.py`

CI:
- `.github/workflows/storm-genesis-tests.yml`
- `.github/workflows/storm-genesis-foundation-tests.yml` (اگر در شاخه موجود است)
- سایر workflowهای `.github/workflows/storm-genesis-*.yml`

## 2) نکته حیاتی درباره محدوده مخزن

این مخزن حاوی سورس مستقل موتور Genesis، درس‌ها، مستندات و تست‌هاست؛ اما طبق README و گزارش تحویل UI، **سورس کامل برنامه اصلی V23.0.334 در این مخزن موجود نیست**. بنابراین Copilot نباید ادعا کند Genesis را به برنامه نصب‌شده متصل کرده، مگر اینکه فایل‌های واقعی برنامه/نسخه هدف را در همین محیط پیدا و مسیر اجرا را end-to-end اثبات کند.

بسته‌های ZIP موجود در ریشه مخزن، از جمله:
- `StormGenesis_Full_Engine_V23.0.334_PATCH_v2.zip`
- `TradingSignalAIPro_V23.0.334_STORM_GENESIS_DATA_QUALITY.zip`

را قبل از هر تغییری فهرست و ممیزی کن. نام ZIP به‌تنهایی اثبات نمی‌کند که همه فایل‌های برنامه یا runner کامل در آن وجود دارد. گزارش `V23.0.335_GENESIS_UI_REPAIR_HANDOFF_FA.md` صریحاً می‌گوید بسته UI، runner کامل درس‌های ۱ تا ۶۴ را ندارد و اتصال کامل API/UI هنوز حل نشده است.

## 3) وضعیت عددی قابل اتکا در رجیستری فعلی

در زمان تهیه این گزارش، `storm_genesis_lesson_grade_registry.json` شامل ۱۴ درس تأییدشده برای **کیفیت/تکمیل پیاده‌سازی** است:
- درس‌های ۳ تا ۱۴
- درس‌های ۲۷ و ۲۸

این نمره‌ها نمره کیفیت کدنویسی/ممیزی‌اند، نه نمره جهت بازار، احتمال سود یا سیگنال LONG/SHORT. وجود این ۱۴ نمره به معنی تکمیل ۶۴ درس نیست. برای درس فاقد شواهد معتبر، نمره نباید جعل یا از مقدار پیش‌فرض ساخته شود.

## 4) مشکلات باز و اولویت حل

### P0 — اتصال واقعی Runner به برنامه اصلی (بزرگ‌ترین مانع)
1. مسیر کامل `Radar candidate → Genesis adapter → full curriculum runner → sidecar result → UI` در سورس برنامه اصلی قابل اثبات نیست.
2. گزارش UI می‌گوید route خبر `/api/news/impact` فقط packet خبر می‌سازد و runner کامل را فراخوانی نمی‌کند؛ وجود news bridge به معنی اجرای ۶۴ درس نیست.
3. مسیر انتخاب دستی دارایی از بخش Analysis نیز باید از همان adapter/runner عبور کند و منشأ `manual_analysis` را حفظ کند.
4. قرارداد خروجی واحد برای نتیجه هر درس، پوشش، دلیل unavailable/partial، توضیح متنی و sidecar باید در مسیر واقعی API/UI بررسی و تست شود.
5. اگر سورس V23.0.334 در این مخزن نیست، صریحاً فایل‌ها و وابستگی‌های لازم را فهرست کن؛ با حدس یا فایل جعلی integration نساز.

**معیار پذیرش P0:** تست end-to-end با داده تاریخی fixture/آرشیو واقعیِ checksumدار که نشان دهد هر دو ورودی Radar و Analysis به runner می‌رسند، نتیجه به همان نماد برمی‌گردد، خطای یک نماد به نماد دیگر نشت نمی‌کند و UI نتیجه را درست نمایش می‌دهد.

### P1 — آمادگی واقعی ۶۴ درس و وضعیت هر درس
1. تمام ۶۴ درس را از روی تابع اجرایی، قرارداد ورودی/خروجی، runner، تست و شواهد تاریخی audit کن؛ فقط نام فایل یا تست fixture را تکمیل‌شده محسوب نکن.
2. درس‌های ۳۷ تا ۶۴ به‌خصوص نیازمند بررسی منبع داده، اتصال runner و replay تاریخی اختصاصی‌اند. وضعیت هرکدام را از فایل‌های جاری استخراج و به‌روز کن؛ از گزارش‌های قدیمی نتیجه‌گیری نکن.
3. درس‌های هماهنگ‌کننده/ممیز را رأی مستقل بازار حساب نکن. طبق مستندات، درس‌های ۲۰، ۲۵، ۳۰، ۳۵، ۴۰، ۴۵، ۵۰، ۵۵ و ۶۰ نقش هماهنگ‌کننده/ممیز دارند؛ Lesson 12 نیز aggregation است.
4. وضعیت هر درس را به‌صورت دقیق و مستقل ثبت کن: `implemented`, `tested`, `historical_replay_passed`, `integrated`, `graded`؛ این‌ها مترادف نیستند.
5. رجیستری نمره را فقط با evidence واقعی، صفر بودن bug/blocker، CI موفق و ارجاع قابل‌ردیابی به run/commit به‌روزرسانی کن.

### P2 — داده تاریخی و point-in-time
1. ورودی‌های تاریخی باید manifest، SHA-256، schema، timezone، instrument identity، interval، coverage و `available_at` داشته باشند.
2. داده زنده، WebSocket، polling یا API جاری برای Genesis در مرحله فعلی ممنوع است؛ طبق `DATA_SOURCE_POLICY_FA.md` فقط historical/archive و fixture برچسب‌خورده مجازند.
3. داده مصنوعی فقط برای unit/regression و تست مرزی مجاز است و هرگز نباید به‌عنوان شاهد بازار یا replay تاریخی گزارش شود.
4. universe تاریخی باید point-in-time باشد؛ فهرست امروزِ top coins جایگزین top-100 تاریخی هر تاریخ از 2015 نیست. داده‌های `legacy_unknown` باید قرنطینه شوند و وارد آموزش/رأی نشوند.
5. کندل روزانه باید کاملاً بسته‌شده باشد؛ کندل باز، آینده‌نگر، timestamp نامعتبر یا داده فاقد provenance نباید score بسازد.
6. برای درس‌هایی که آرشیو معتبر ندارند، خروجی `partial/insufficient_data/unavailable` بماند؛ داده را با provider نامرتبط یا مقدار فرضی پر نکن.

### P3 — نمره، رأی و توضیحات
1. `genesis_score` معاملاتی تا زمان کالیبراسیون و walk-forward خارج از نمونه نباید فعال یا به‌عنوان احتمال سود نمایش داده شود.
2. درس‌های دارای شواهد عددی معتبر از درس‌های صرفاً توصیفی جدا شوند؛ فقط درس‌های واقعاً واجد شرایط در میانگین عددی شرکت کنند. درس فاقد score باید توضیح و دلیل وضعیت داشته باشد، نه عدد جعلی.
3. UI باید توضیح درس‌های توصیفی و دلایل unavailable/partial را قابل مشاهده کند (tooltip/expand روی بخش Genesis).
4. `supports_evidence` به معنی LONG نیست و `contradicts_evidence` به معنی SHORT نیست. فقط نقش‌های direction-aware و side-aware با candidate side و instrument یکسان می‌توانند در منطق رأی شرکت کنند.
5. تا زمانی که شروط رأی و اعتبارسنجی پاس نشده‌اند، `verdict=UNKNOWN/ABSTAIN` بماند.

### P4 — اعتبارسنجی تاریخی و سناریوهای واقعی
- برای درس‌های فاقد replay، آرشیو واقعی و checksumدار پیدا و replay deterministic بساز؛ در نبود آرشیو، blocker را ثبت کن.
- Walk-forward باید chronological، بدون look-ahead و با جداسازی train/validation/test باشد.
- حداقل سناریوهای تاریخی BTC، ETH، SOL و ICP و چند وضعیت بازار (روند، رنج، نوسان شدید، افت) را پوشش بده؛ داده و خروجی هر سناریو باید قابل بازتولید باشد.
- نتیجه باید شامل coverage، abstain rate، خطاهای هویت/زمان، calibration و تفکیک long/short باشد؛ صرفاً pass شدن unit test کافی نیست.

## 5) قوانین غیرقابل تغییر در حین اصلاح

- `SHADOW_ONLY` و `real_orders_enabled=false` باید حفظ شوند.
- هیچ سفارش واقعی، API زنده، WebSocket یا polling برای Genesis اضافه نکن.
- Genesis نباید عضویت، تعداد، ترتیب، رتبه یا امتیاز پایه Radar را تغییر دهد. فقط sidecar مستقل کنار نامزد تولید کند.
- هیچ نمره، outcome، کندل، خبر یا آرشیو فرضی نساز.
- داده ناقص باید fail-closed و با دلیل مشخص گزارش شود؛ اما یک درس ناقص نباید بی‌دلیل کل نتایج معتبر درس‌های دیگر را پاک کند.
- ساختار فعلی را حفظ کن؛ ماژول موازی تکراری نساز. پیش از تغییر، call graph و تست‌های موجود را بررسی کن.

## 6) فرمان‌های حداقلی برای اجرای تست

از ریشه مخزن و با Python 3.11:
```bash
python -m pytest -q tests/test_storm_genesis_foundation.py tests/test_storm_genesis_context.py tests/test_storm_genesis_market_structure.py
python -m pytest -q tests/test_storm_genesis_*.py tests/test_tardis_book_snapshot_replay.py
```

اگر تستی به آرشیو محلی نیاز دارد، نبود فایل را با fixture مصنوعی به‌جای replay واقعی پنهان نکن؛ تست را با وضعیت واضح `skipped/unavailable` گزارش کن. تست‌های کامل را روی commit نهایی اجرا کن و URL/Run ID را ثبت کن.

## 7) خروجی‌ای که از Copilot انتظار می‌رود

1. اول یک جدول ممیزی ۶۴ درس با ستون‌های کد، runner، تست، replay تاریخی، اتصال به برنامه، نمره کیفیت، blocker و وضعیت.
2. سپس رفع P0 (اتصال واقعی) یا گزارش دقیق فایل‌های مفقود برنامه اصلی که مانع اتصال‌اند.
3. رفع باگ‌ها در branch جداگانه؛ هر تغییر باید تست regression داشته باشد.
4. گزارش نهایی شامل فایل‌های تغییرکرده، دلیل تغییر، فرمان تست، تعداد pass/fail/skip، commit SHA و مواردی که هنوز به داده/فایل برنامه نیاز دارند.
5. در پایان هیچ موردی را «تکمیل» ننام مگر اینکه تست متناظر و شواهد قابل بازتولید داشته باشد.

**اولویت اصلی:** ابتدا ثابت کن runner کامل ۱ تا ۶۴ از ورودی واقعی Radar و Analysis فراخوانی می‌شود و sidecar به UI می‌رسد؛ بعد سراغ گسترش ویژگی‌ها یا providerهای تازه برو.
