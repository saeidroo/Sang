# Testing — نظام آزمون

## Unit
فرمول اندیکاتور، warm-up، مرزها، flat/spike، داده کم، statusها و محدوده score.

## Contract/Integration
ورودی و خروجی مشترک، اجرای یک snapshot و برابری score پایه Radar/Analysis.

## Invariants
- prefix-invariance: افزودن کندل پس از زمان تصمیم نتیجه گذشته را تغییر ندهد.
- mirror symmetry: وارونگی سری باید رفتار دو سمت را قرینه کند.
- scale invariance برای ویژگی‌های نرمال‌شده.
- deterministic replay برای ورودی/نسخه یکسان.
- abstain نباید score صفر یا وزن پنهانی تولید کند.

## Historical/Walk-forward
تقسیم زمانی train/validation/test، ارزیابی LONG و SHORT جدا، coverage و abstention، و در صورت وجود داده معتبر fee/slippage/funding. SOL و ICP با داده تاریخی واقعی و به تفکیک timeframe.

## گزارش
نمونه، بازه، نماد، timeframe، داده ردشده، coverage، abstention، hit rate، expectancy، drawdown و محدودیت‌ها.

عبارت «بدون باگ» بدون شواهد ممنوع است. تعداد تست‌های موفق و شکست‌خورده و تست‌نشده باید صریح باشد. داده زنده فقط پس از عبور از دروازه تاریخی بررسی می‌شود.
