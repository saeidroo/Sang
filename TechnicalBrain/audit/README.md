# Audit Register — ممیزی آغازین

## فایل New Text Document (5).txt
این snapshot شامل ۱۵ بخش است: models، swing، structure، BOS/CHOCH، Ichimoku، FVG، Order Block، Liquidity، Supply/Demand، Confluence، Opportunity، Radar response، Analysis response، Facade و main.

یافته‌های قابل مشاهده:
- main در پایان فایل وسط مقداردهی volume= قطع شده و کامل اجرایی نیست.
- نمونه main فقط پنج کندل دارد؛ برای Engineهایی با warm-up طولانی مثل Ichimoku کافی نیست.
- RadarBuilder.color_by_score در بدنه موجود ناقص است.
- RadarBuilder.build متد opportunity_label را صدا می‌زند؛ پیاده‌سازی آن در همان بخش دیده نمی‌شود.
- OpportunityEngine در همین snapshot long_score و short_score را در توابع جدا می‌سازد؛ ادعای مقدار ثابت ۲۰ برای short از این فایل پشتیبانی نمی‌شود.
- confidence برابر اختلاف مطلق دو score است؛ این confidence آماری یا احتمال برد نیست.
- direction صرفاً با بزرگ‌تر بودن یکی از دو score تعیین شده؛ margin و دروازه پوشش در این تابع دیده نمی‌شود.

این snapshot برای ممیزی و استخراج قواعد است، نه برای merge مستقیم.

## وضعیت مخزن در شروع
درخت اصلی GitHub شامل ZIP پروژه، backend/learning مرتبط با Storm Genesis، docs و tests است. وجود ZIP به معنی بررسی محتوای داخلی آن نیست. اتصال اجرایی فعلی Radar/Analysis هنوز از فایل‌های متنی ریشه تأیید نشده است.

## تصمیم‌ها
TechnicalBrain در همین مخزن توسعه می‌یابد. کد Storm Genesis بدون ممیزی به Engine تکنیکال تبدیل نمی‌شود. ابتدا قراردادها و validation، سپس Engineها و اتصال. فاز فعلی historical/offline است.

## موارد باز مرحله ۰
استخراج manifest و محتوای ZIP کامل V23.0.334؛ تطبیق با snapshot؛ شناسایی APIهای واقعی Radar/Analysis؛ ثبت dependencyها و فرمان تست.
