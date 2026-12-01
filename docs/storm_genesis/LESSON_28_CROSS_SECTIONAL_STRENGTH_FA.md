# درس ۲۸ — قدرت نسبی مقطعی در گروه همتا

## هدف
مقایسهٔ بازده نامزد با میانهٔ گروه همتای همان snapshot برای سنجش قدرت نسبی، بدون دستکاری فهرست Radar.

## تابع اجرایی
`analyze_cross_sectional_strength(observations, observed_at_ms=..., policy=...)`

## قرارداد
- تمام دارایی‌ها باید snapshot زمانی، source_id، `universe_snapshot_id`، return_window_ms، quote_currency و market_type یکسان و زمان دسترسی معتبر داشته باشند؛ cohort مخلوط از provider، universe یا بازهٔ بازده قابل مقایسه نیست.
- شناسهٔ ابزار تکراری، دادهٔ کهنه/آینده، نبود نامزد یا کمبود اعضا موجب partial می‌شود.
- حداقل تعداد دارایی، آستانهٔ اختلاف بازده، حداکثر قدرمطلق بازده و شناسهٔ نامزد اجباری است؛ return_pct باید بازده سادهٔ معتبر و بزرگ‌تر از ‎−۱۰۰٪ باشد.
- `survivorship_controlled=true` الزامی است؛ این flag هنوز caller-declared است و اثبات مستقل universe تاریخی نیست. `candidate_side=long/short` جهت stance را تعیین می‌کند؛ بدون آن فقط relative strength گزارش و stance=unknown می‌ماند. Long از outperform و Short از underperform حمایت می‌گیرد.

## محدودیت
مقایسهٔ مقطعی رابطهٔ علّی یا عملکرد آینده را ثابت نمی‌کند.
