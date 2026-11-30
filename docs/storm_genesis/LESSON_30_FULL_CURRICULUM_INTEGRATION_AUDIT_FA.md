# درس ۳۰ — ممیزی هماهنگی درس‌های ۱ تا ۲۹

## نقش
درس ۳۰ فقط ممیزی کامل‌بودن، وضعیت، منشأ، تداخل شناسه‌های رویداد/شواهد و دروازهٔ کندل روز قبل را انجام می‌دهد. این درس رأی مستقل یا امتیاز نیست.

## تابع اجرایی
`coordinate_lessons_1_to_29(lesson_results, observed_at_ms=..., previous_day_candle_training=..., previous_day_candle_observations=...)`

## قواعد
- درس‌های ۱ تا ۲۹ ممیزی می‌شوند؛ Lesson 25 می‌تواند status هماهنگ‌کنندهٔ `evidence_assembled_not_decision_ready` داشته باشد و Lesson 20 checkpoint است؛ هیچ‌کدام رأی مستقل ندارند. نبودن/ناقص‌بودن یک درس فقط همان درس را از `eligible_lessons` خارج می‌کند و به‌تنهایی نباید درس‌های سالم دیگر را صفر یا مسدود کند.
- درس ۲۵ هماهنگ‌کنندهٔ تجمیع است، نه رأی مستقل.
- هر درس رأی‌دهنده با status available باید source_id/source_ids و observed_at_ms/available_at_ms معتبر و غیرآینده داشته باشد؛ Lesson 20 و Lesson 25 از الزام source/time مستقل معاف‌اند چون checkpoint/coordinator هستند.
- event_ids/evidence_ids باید list از شناسه‌های یکتا درون هر درس باشند؛ duplicate داخلی یا overlap بین درس‌های رأی‌دهنده integration gate را block می‌کند.
- آموزش کندل‌های روز قبل و کندل‌های روزانهٔ بسته‌شده باید جداگانه قابل‌اعتبارسنجی باشند.
- تداخل evidence_id یا event_id، و duplicate داخلی هر درس، درس‌های درگیر را از `eligible_lessons` خارج می‌کند. `integration_gate` فقط وقتی blocked است که هیچ درس رأی‌دهندهٔ سالمی باقی نماند؛ `coverage_complete` جداگانه نشان می‌دهد آیا تمام پوشش ۱ تا ۲۹ کامل است.
- خروجی `eligible_lessons` و `excluded_lessons` را جدا می‌کند تا بعداً فقط درس‌های سالم در محاسبه شرکت کنند؛ با این حال خروجی فعلی همواره `genesis_score=null`، `verdict=UNKNOWN`، `badge=neutral` و `SHADOW_ONLY` است.
- هیچ تغییری در عضویت/ترتیب/رتبهٔ Radar و هیچ سفارش واقعی مجاز نیست.

## مرز تکمیل
این هماهنگی فقط زمانی عملیاتی محسوب می‌شود که payloadهای واقعی تمام درس‌ها از برنامهٔ V23.0.334 با timestamp و provenance معتبر برسند. وجود runner و تست واحد، اتصال end-to-end برنامه را ثابت نمی‌کند.
