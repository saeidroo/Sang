# Data Validation — دروازه کیفیت داده

هیچ Engineای داده خام را مستقیماً نمی‌خواند.

## کنترل‌های اجباری
۱ نماد و تایم‌فریم سازگار؛ ۲ timestamp معتبر و یکتا؛ ۳ ترتیب صعودی؛ ۴ هیچ کندلی بعد از decision_time؛ ۵ پیش‌فرض فقط کندل بسته‌شده؛ ۶ OHLC مثبت و finite با high/low سازگار؛ ۷ volume غیرمنفی و finite؛ ۸ تشخیص gap/duplicate/کندل باز؛ ۹ حداقل تاریخچه هر Engine؛ ۱۰ هم‌ترازی تایم‌فریم بالاتر؛ ۱۱ ثبت source و fingerprint.

## ERROR / WARNING / ABSTAIN
- ERROR اعتبار ورودی را باطل می‌کند و مانع scoring می‌شود.
- WARNING داده را محدود ولی قابل استفاده می‌داند و باید نمایش داده شود.
- ABSTAIN یعنی snapshot کلی معتبر است ولی برای یک Engine کافی نیست.
- ERROR Engine خطای فنی است؛ امتیاز منفی یا صفر نمی‌سازد.

## Gap
gap بسته به بازار می‌تواند هشدار یا خطای سخت باشد. سیاست نسخه‌دار است. ساخت کندل جعلی برای پرکردن gap ممنوع؛ resampling فقط در مسیر مستقل با حفظ provenance.

## Warm-up
هر Engine حداقل history خودش را اعلام می‌کند. برای نمونه Ichimoku با پنج کندل نباید امتیاز بدهد.

## تست
empty، کمبود تاریخچه، duplicate، ترتیب غلط، OHLC ناسازگار، volume منفی، NaN/Inf، future candle، کندل باز و gap.
