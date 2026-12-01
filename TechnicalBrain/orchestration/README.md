# Orchestration — هماهنگ‌کننده

Orchestrator تنها مسیر اجرای هسته است: درخواست را دریافت می‌کند، snapshot تغییرناپذیر می‌سازد، validation و normalization را اجرا می‌کند، Engineها را اجرا می‌کند، scoring را فراخوانی می‌کند و BrainResult/audit را برمی‌گرداند.

خطای یک Engine با ERROR ثبت و coverage را کاهش می‌دهد؛ خطای ورودی مانع scoring می‌شود. هیچ adapter نباید محاسبه را دوباره اجرا کند. ورودی و نسخه یکسان باید خروجی قطعی بدهد.
