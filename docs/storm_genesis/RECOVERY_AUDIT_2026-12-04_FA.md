# ممیزی آغاز بازسازی Genesis — 2026-12-04

## دامنه و مبنا
- ZIP بررسی‌شده: TradingSignalAIPro_V23.0.334_GENESIS_NEWS_BRIDGE.zip
- تعداد ورودی‌های ZIP: 1503
- تعداد فایل‌های اجرایی Genesis در backend/learning با نام storm_genesis: 6
- ماژول‌های موجود: storm_genesis_audit.py، storm_genesis_import.py، storm_genesis_lessons_56_60.py، storm_genesis_lessons_61_64.py، storm_genesis_model.py و README_STORM_GENESIS_FA.md.
- در ZIP هیچ storm_genesis_consensus.py یا storm_genesis_market_dynamics.py و هیچ پیاده‌سازی اجرایی درس‌های 1 تا 55 وجود ندارد.
- endpoint موجود /api/news/impact فقط build_news_alert(symbol) را اجرا می‌کند و runner کامل 1–64 را فراخوانی نمی‌کند.
- خروجی فعلی خبر عمداً genesis_score=null و verdict=UNKNOWN است؛ bridge در محدوده NEWS_PANEL_ONLY است.
- README شاخه main مخزن اعلام می‌کند سورس کامل برنامه هنوز به GitHub منتقل نشده و مبنای آن V23.0.152 است. بنابراین ادغام مستقیم سورس main با ZIP V23.0.334 بدون تطبیق نسخه ممنوع است.

## آزمون پایه محلی
فرمان:
python -m pytest -q tests/test_news_genesis_bridge.py tests/test_v23_0_334_storm_genesis_archive_audit.py

نتیجه:
16 passed in 1.86s

این نتیجه فقط تست پل خبری و ممیزی ZIP است؛ تست موتور کامل 64 درس یا API زنده نیست.

## منابع بازیابی GitHub
- PR #47: بازیابی/اتصال تاریخچهٔ روزانه و runner کامل Genesis؛ فایل‌های تغییرکرده شامل consensus، history_reader، market_dynamics و تست‌ها.
- PR #52: گزارش کامل کیفیت/توضیحات 64 درس و ممیزی fixtureها.
- PR #53: اتصال lesson_quality_report به runner کامل و افزودن تست‌ها به CI.
- وضعیت ادغام و سازگاری هر PR باید با metadata/ref و CI مجدداً بررسی شود؛ شرح PR به‌تنهایی مدرک merge نیست.

## Workstreams
- #55 بازیابی سورس 1–55 و تطبیق نسخه‌ها.
- #56 اتصال runner کامل به API.
- #57 نمایش 64 درس و توضیحات در UI.
- #58 اتصال منابع واقعی و آزمون داده.
- Parent tracking: #54.

## معیارهای سخت پذیرش
1. اجرای runner واقعی L1–64 و ارائهٔ وضعیت runtime برای هر درس.
2. تفکیک scored / descriptive / blocked / error؛ هیچ درس بدون وضعیت و توضیح نماند.
3. نمرهٔ کیفیت مهندسی از نمرهٔ بازار جدا بماند.
4. نمرهٔ بازار فقط پس از اعتبارسنجی OOS و کالیبراسیون مستقل؛ در غیر این صورت null همراه blockers.
5. API و UI end-to-end در محیط Flask واقعی و Python هدف 3.10–3.12 تست شوند.
6. منابع واقعی با source/evidence identity، timestamp، availability، freshness و provenance ثبت شوند؛ fixtureها فقط تست باشند.
7. SHADOW_ONLY، real_orders_enabled=false و عدم تغییر Radar rank/membership/order تا تأیید مستقل حفظ شود.
8. ZIP نهایی با manifest، نسخه‌ها و SHA-256 بازتولیدپذیر باشد.

## تصمیم
هیچ ادغام یا فعال‌سازی market score در این مرحله انجام نشده است. نخستین مانع، نبود موتور اجرایی L1–55 و runner کامل در ZIP برنامه است.
