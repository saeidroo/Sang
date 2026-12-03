# ممیزی درس ۱ — هویت ابزار و ریزساختار بازار

تاریخ ممیزی: ۳ دسامبر ۲۰۲۶

## دامنهٔ بررسی
- هویت canonical ابزار شامل venue، symbol، نوع بازار، دارایی پایه/مظنه، تسویه و contract ID برای قرارداد سررسیددار.
- جداسازی Spot، Perpetual و قراردادهای سررسیددار.
- اعتبارسنجی timestamp، freshness، دفتر سفارش قفل‌شده/متقاطع و سطوح نامعتبر.
- محاسبهٔ spread، عمق، size/depth imbalance و microprice.
- کنترل quantity unit و contract multiplier قبل از محاسبهٔ quote notional.
- تطبیق هویت batch و ردیف معاملات، deduplication شناسهٔ پایدار و رد duplicate متناقض.
- اتصال read-only به Foundation runner؛ بدون تغییر candidate membership/order/score.

## شواهد تست
- تست اختصاصی `tests/test_storm_genesis_market_structure.py` شامل ۳۰ مورد regression/edge.
- Genesis CI run `47045713863`: **689 passed / 24 skipped**.
- Foundation CI run `47045713897`: **480 passed / 2 skipped**؛ شامل تست‌های مسیر Foundation و identity forwarding.
- ZIP audit run `47046573092`: موفق.

## Rubric
| معیار | امتیاز |
|---|---:|
| قرارداد هویت ابزار و دامنه | ۲/۲ |
| محاسبات دفتر سفارش و معاملات با واحدهای صریح | ۲/۲ |
| کنترل‌های fail-closed و تست‌های مرزی | ۲/۲ |
| CI یکپارچه و اتصال read-only | ۲/۲ |
| replay آرشیو واقعی checksum-verified برای همین تحلیلگر | ۰/۲ |
| **جمع** | **۸/۱۰** |

## محدودیت‌ها
- replay اختصاصی آرشیو واقعی order-book/trades مستقیماً از `analyze_market_structure` ثبت نشده است.
- تطبیق identity، سازگاری metadata اعلام‌شده توسط caller را می‌سنجد و اصالت رمزنگاری‌شدهٔ provider را اثبات نمی‌کند.
- خروجی صرفاً شواهد توصیفی است؛ رأی جهت‌دار، رتبه‌بندی Radar یا سفارش تولید نمی‌کند.

## تصمیم
**نمرهٔ مهندسی درس ۱: ۸ از ۱۰ — تأییدشده.**

این نمره کیفیت پیاده‌سازی و ممیزی را می‌سنجد، نه دقت پیش‌بینی، سودآوری یا مجوز معامله.
