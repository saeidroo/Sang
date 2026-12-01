# معماری کلان TechnicalBrain

## مسئولیت لایه‌ها
| لایه | وظیفه | ممنوعیت |
|---|---|---|
| Contracts | زبان مشترک داده | محاسبه اندیکاتور |
| Validation | اعتبارسنجی ورودی | ترمیم حدسی |
| Normalization | ویژگی‌های مقیاس‌پذیر | تعیین جهت |
| Engines | شواهد تخصصی | امتیاز نهایی |
| Scoring | تجمیع و پوشش | ساخت شواهد |
| Orchestration | اجرای هماهنگ | رأی‌گیری پنهان |
| Adapters | سازگارسازی UI | تغییر نتیجه |
| Audit/Reports | بازتولیدپذیری | ادعای بدون تست |

## جریان
AnalysisRequest → Validation → immutable snapshot → normalized context → independent Engines → EngineResult/Evidence → Scoring → BrainResult → Radar/Analysis adapters.

همه Engineها دقیقاً یک snapshot و decision_time می‌بینند. برای تایم‌فریم بالاتر فقط آخرین کندلی مجاز است که تا زمان تصمیم واقعاً بسته شده باشد.

## قرارداد Engine
هر Engine دارای engine_id و version است و یکی از وضعیت‌های VALID، ABSTAIN یا ERROR را برمی‌گرداند.
- VALID: هر دو long_strength و short_strength در بازه ۰..۱ و evidence قابل ردیابی دارد.
- ABSTAIN: داده/تاریخچه برای تحلیل کافی نیست؛ دلیل الزامی است.
- ERROR: خطای فنی؛ هرگز به امتیاز صفر تبدیل نمی‌شود.

## امتیاز و پوشش
فقط Engineهای VALID در میانگین دو جهت وارد می‌شوند. coverage برابر مجموع وزن Engineهای معتبر تقسیم بر مجموع وزن همه Engineهای فعال است. در نتیجه abstain امتیاز صفر نمی‌گیرد، ولی کاهش پوشش پنهان نمی‌شود.

وزن‌ها در سطح گروه شواهد سقف دارند تا اندیکاتورهای هم‌خانواده یک واقعیت را چند بار تقویت نکنند. جهت فقط با coverage کافی، حداقل قدرت و اختلاف کافی میان دو سمت تعیین می‌شود.

## وضعیت خروجی
- NEUTRAL: داده و پوشش کافی است ولی برتری روشن نیست.
- UNAVAILABLE: داده یا پوشش برای امتیاز معتبر کافی نیست.
- LONG/SHORT: همه دروازه‌های کیفیت و margin عبور کرده‌اند.

## ضد نشت آینده
Pivot بعد از کندل‌های تأیید راست؛ BOS/CHOCH در زمان بسته‌شدن تأییدکننده؛ FVG/OB فقط با کندل‌های بعد از تشکیل برای mitigation؛ MTF بر اساس زمان بسته‌شدن واقعی. تست prefix-invariance اجباری است.

## بازتولید
هر نتیجه باید symbol، timeframe، decision_time، source، input_fingerprint، engine_version، config_version و وضعیت همه Engineها را ثبت کند.
