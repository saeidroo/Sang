# Scoring — امتیازدهی و تجمیع

## تفکیک دو مفهوم
Engine strength برای هر جهت در بازه ۰..۱؛ quality score خروجی تجمیع‌شده در بازه ۱..۱۰. این عدد احتمال برد یا تضمین سود نیست.

## تجمیع
فقط Engineهای VALID در میانگین long/short وارد می‌شوند. وزن Engineهای ABSTAIN/ERROR از مخرج score حذف می‌شود؛ وزن آن‌ها در مجموع وزن فعال برای coverage باقی می‌ماند.

coverage = وزن Engineهای معتبر / وزن همه Engineهای فعال.

long_quality و short_quality جداگانه محاسبه می‌شوند. جهت تنها با coverage کافی، حداقل قدرت سمت و directional margin تعیین می‌شود.

## Abstention
- abstain هرگز رأی صفر نیست.
- دلیل abstain الزامی است.
- coverage/count ناکافی → UNAVAILABLE.
- داده کافی اما دو سمت نزدیک → NEUTRAL.
- خطای فنی به نمره منفی تبدیل نمی‌شود.

## کنترل هم‌بستگی
وزن گروه‌های evidence سقف دارد. هم‌بستگی Engineها در آزمون تاریخی سنجیده می‌شود تا چند اندیکاتور هم‌خانواده یک پدیده را چندبار تقویت نکنند.

تمام weightها، marginها و thresholds در config نسخه‌دارند. کالیبراسیون probability فقط بعد از آزمون out-of-sample مجاز است.
