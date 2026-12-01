# Normalization — مقیاس‌پذیر کردن ویژگی‌ها

هدف مقایسه منصفانه نمادها با قیمت‌های متفاوت است.

## Featureهای پایه
returns (ساده/لگاریتمی)، true range، ATR/ATR%، فاصله تا سطح بر حسب ATR و درصد، relative volume، rolling volatility، percentile، بدنه و wick نرمال‌شده.

## قواعد
- پنجره، واحد، warm-up و نسخه فرمول هر Feature ثبت می‌شود.
- قبل از تکمیل warm-up مقدار null است، نه صفر.
- محاسبه فقط از داده‌های گذشته تا decision_time استفاده می‌کند.
- آستانه خام قیمت فقط با توجیه tick-size/قواعد بازار مجاز است.
- Feature باید lineage و timestamp کندل‌های منبع را نگه دارد.

این لایه Feature تولید می‌کند، نه جهت و نه score.
