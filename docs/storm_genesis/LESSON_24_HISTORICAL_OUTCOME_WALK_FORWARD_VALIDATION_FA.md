# درس ۲۴ — برچسب‌گذاری پیامد تاریخی و اعتبارسنجی Walk-Forward

وضعیت: کد اجرایی در backend/learning/storm_genesis_research.py ثبت شده است.

## هدف
ساخت برچسب پیامد تاریخی با احتساب هزینه و ممیزی جداسازی زمانی train/OOS؛ جلوگیری از نشت اطلاعات آینده به بخش آموزش.

## ورودی هر sample
- sample_id، candidate_id، `candidate_side` صریحاً long/short، instrument_id و source_id؛
- `contract_model` فقط `spot` یا `linear` و `cost_scope=all_in_bps`؛ قرارداد inverse/quanto و هزینهٔ صرفاً قیمتی رد می‌شود؛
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
6. تقسیم train/OOS فقط به‌ترتیب زمان تصمیم انجام می‌شود؛ shuffle ممنوع است. تمام نمونه‌های دارای timestamp تصمیم یکسان (مثلاً BTC و ETH در یک لحظه) به‌صورت یک گروه در یک سوی split باقی می‌مانند.
7. نمونهٔ train فقط وقتی حفظ می‌شود که outcome_available_at_ms آن پیش از مرز اولین تصمیم OOS منهای embargo باشد؛ صرفاً exit_time کافی نیست.
8. شناسهٔ sample تکراری یا متعارض حذف و گزارش می‌شود.
9. پوشش هر دو کلاس مثبت و منفی و حداقل تعداد instrumentهای OOS مطابق policy لازم است؛ مقدار حداقل instrument نباید به‌صورت ثابت و پنهان روی یک نماد فرض شود.

## خروجی
تعداد و توزیع برچسب‌ها، شناسهٔ trainهای خام/نگه‌داشته‌شده و purged، شناسه‌های OOS، تعداد timestampهای هر بخش، میانگین net return، نسبت خروجی مثبت در نمونه‌های جهت‌دار OOS و reason codeها. نسبت مثبت، دقت پیش‌بینی مدل نیست؛ این ماژول مدل یا سیگنال را تولید نمی‌کند.

محاسبهٔ side-aware در این نسخه بر مبنای بازده قیمت با notional خطی/spot است؛ قراردادهای inverse، multiplier، funding و leverage باید پیش از ورود به این validator به بازده خالص صحیح تبدیل شوند و در غیر این صورت نباید به این ماژول داده شوند.

## مرز بسیار مهم
عبور lesson 24 فقط یعنی ساختار dataset و جداسازی OOS از نظر قواعد این adapter قابل قبول است. این ماژول مدل امتیاز را fit نمی‌کند، score را کالیبره نمی‌کند و احتمال سود را محاسبه نمی‌کند. تأیید survivorship در این نسخه بر اساس metadata اعلام‌شدهٔ caller است و مستقلاً اثبات رمزنگاری‌شده یا audit خارجی نیست.


## ممیزی تاریخی چنددارایی
برای replay ثابت، آرشیو رسمی Binance Spot روزانهٔ BTCUSDT و ETHUSDT در مارس ۲۰۲۴ با فایل checksum رسمی دانلود و قبل از آزمون SHA-256 آن بررسی می‌شود. چون دادهٔ replay از بازار Spot است، فقط نمونه‌های long ساخته می‌شوند؛ ساخت نمونهٔ short از Spot بدون قرارداد مارجین/borrow معتبر انجام نمی‌شود و validator نیز spot-short را رد می‌کند. هر نمونه از تصمیم در مرز بسته‌شدن کندل روزانه به ورود در بازشدن کندل بعدی و خروج در بسته‌شدن همان کندل بعدی ساخته می‌شود؛ برابری timestamp بسته‌شدن و بازشدن دو کندل متوالی، مرز طبیعی دو جلسه است و look-ahead نیست. زمان بسته‌شدن کندل، proxy دسترس‌پذیری است و timestamp واقعی اولین انتشار provider محسوب نمی‌شود. هزینهٔ ۱ bps یک فرض ثابت تست است، نه کارمزد واقعی حساب.

این replay فقط صحت محاسبه، split زمانی، اتصال Lesson 24 به Genesis و fail-closed بودن را می‌آزماید. انتخاب BTC/ETH یک universe ثابت و از پیش اعلام‌شده برای fixture آزمون است؛ این آزمون کنترل survivorship در کل بازار را اثبات نمی‌کند. نمرهٔ بازار همچنان null باقی می‌ماند و این درس رأی جهت‌دار مستقلی ندارد.
