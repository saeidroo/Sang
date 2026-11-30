# درس ۲۴ — برچسب‌گذاری پیامد تاریخی و اعتبارسنجی Walk-Forward

وضعیت: کد اجرایی در backend/learning/storm_genesis_research.py ثبت شده است.

## هدف
ساخت برچسب پیامد تاریخی با احتساب هزینه و ممیزی جداسازی زمانی train/OOS؛ جلوگیری از نشت اطلاعات آینده به بخش آموزش.

## ورودی هر sample
- sample_id، candidate_id، `candidate_side` صریحاً long/short، instrument_id و source_id؛
- decision_time_ms و decision_available_at_ms؛
- entry_time_ms، exit_time_ms و زمان available شدن outcome؛
- entry_price، exit_price و total_cost_bps.

metadata مجموعه باید dataset_version، universe_snapshot_id، label_policy_version، survivorship_controlled و available_at_ms داشته باشد.

policy باید train_fraction، حداقل تعداد train/OOS، embargo_ms، آستانهٔ برچسب مثبت/منفی، حداقل تعداد کلاس مثبت/منفی و حداقل تعداد instrumentهای مستقل در OOS (`min_oos_instruments`) را صریح تعیین کند.

## محاسبات و کنترل نشت
1. دادهٔ تصمیم باید تا decision_time قابل دسترس بوده باشد.
2. entry نباید پیش از زمان تصمیم باشد؛ exit باید بعد از entry و قبل از زمان مشاهده تمام شده باشد.
3. outcome فقط بعد از exit و تا زمان تصمیم فعلی قابل استفاده است.
4. بازده ناخالص به bps بر اساس candidate_side محاسبه می‌شود: برای long از تغییر قیمت entry به exit و برای short از افت قیمت entry به exit؛ سپس total_cost_bps از آن کم می‌شود. side نامشخص یا نامعتبر sample را malformed می‌کند.
5. برچسب مثبت، منفی یا خنثی بر مبنای thresholdهای صریح ساخته می‌شود.
6. تقسیم train/OOS فقط به‌ترتیب زمان تصمیم انجام می‌شود؛ shuffle ممنوع است.
7. نمونهٔ train فقط وقتی حفظ می‌شود که outcome_available_at_ms آن پیش از مرز اولین تصمیم OOS منهای embargo باشد؛ صرفاً exit_time کافی نیست.
8. شناسهٔ sample تکراری یا متعارض حذف و گزارش می‌شود.
9. پوشش هر دو کلاس مثبت و منفی و حداقل تعداد instrumentهای OOS مطابق policy لازم است؛ مقدار حداقل instrument نباید به‌صورت ثابت و پنهان روی یک نماد فرض شود.

## خروجی
تعداد و توزیع برچسب‌ها، شناسهٔ trainهای نگه‌داشته‌شده و purged، اندازهٔ OOS، میانگین net return، directional hit rate و reason codeها.

محاسبهٔ side-aware در این نسخه بر مبنای بازده قیمت با notional خطی/spot است؛ قراردادهای inverse، multiplier، funding و leverage باید پیش از ورود به این validator به بازده خالص صحیح تبدیل شوند و در غیر این صورت نباید به این ماژول داده شوند.

## مرز بسیار مهم
عبور lesson 24 فقط یعنی ساختار dataset و جداسازی OOS از نظر قواعد این adapter قابل قبول است. این ماژول مدل امتیاز را fit نمی‌کند، score را کالیبره نمی‌کند و احتمال سود را محاسبه نمی‌کند. تأیید survivorship در این نسخه بر اساس metadata اعلام‌شدهٔ caller است و مستقلاً اثبات رمزنگاری‌شده یا audit خارجی نیست.
