# درس ۲۰ — هماهنگ‌کنندهٔ نهایی همهٔ درس‌ها و قرارداد نمره/تیک

وضعیت: کد در backend/learning/storm_genesis_consensus.py پیاده‌سازی شده است. این درس aggregator است، نه رأی مستقل.

## ساختار
- درس ۱ تا ۵: foundation؛
- درس ۶ تا ۱۰: context؛
- درس ۱۱ تا ۱۵: advanced؛
- درس ۱۶ تا ۱۹: event risk، sentiment، token supply و execution cost؛
- درس ۲۰: اجرای همهٔ runnerها، یکسان‌سازی metadata و هماهنگی نهایی.

## مسئولیت‌های درس ۲۰
1. وضعیت، provenance، observed time و available time تمام ۱۹ درس را ثبت می‌کند.
2. شواهد و event IDهای مشترک را پیدا می‌کند تا یک کندل، خبر یا رویداد چند بار رأی مستقل نگیرد.
3. coverage و تعارض در هر domain را گزارش می‌کند؛ stance دادهٔ invalid/stale در جمع‌بندی دامنه لحاظ نمی‌شود.
4. درس ۱۲ فقط aggregation داخلی بازار است و امتیاز مستقل ندارد.
5. درس ۱۵ quality gate است و رأی صعودی/نزولی نیست.
6. آموزش کندل‌های روز قبل و مشاهدات واقعی کندل‌های روزانهٔ بسته‌شده، دو ورودی اجباری و جدا هستند.
7. خروجی با candidate ID و reason codeها قابل ممیزی است.

## قرارداد نمره و تیک
ساختار آیندهٔ score از کیفیت شواهد هر domain، coverage، freshness، provenance، dedup و تعارض تشکیل می‌شود. این نسخه هنوز وزن عددی، threshold نهایی یا calibration فعال ندارد. بنابراین خروجی قطعی آن:
- genesis_score=null؛
- verdict=UNKNOWN؛
- badge=neutral؛
- decision_readiness=BLOCKED_SCORING_NOT_CALIBRATED.

ارسال calibration flag از caller نمی‌تواند این قفل را باز کند. فعال‌سازی APPROVE/REJECT و score ۱ تا ۱۰ به dataset برچسب‌دار، سیاست وزن نسخه‌بندی‌شده، آزمون walk-forward خارج از نمونه و بازبینی مستقل نیاز دارد.

## عدم تغییر Radar
Lesson 20 همچنان sidecar، read-only و SHADOW_ONLY است. عضویت، ترتیب، رتبه و تعداد نامزدهای Radar و مدل پایهٔ ۱۳ ویژگی تغییر نمی‌کنند و سفارش واقعی خاموش است.
