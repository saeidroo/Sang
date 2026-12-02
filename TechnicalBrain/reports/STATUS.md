APPEND


## نتیجه نهایی CI آداپتور Binance — 2026-12-02

- اصلاحات آخر `binance.py`: شمارش `received_rows` اکنون تمام ردیف‌های برگشتی provider را شامل می‌شود، حتی ردیف‌های malformed؛ اعتبارسنجی timeout و backoff نیز ورودی‌های non-finite، غیرعددی و bool را رد می‌کند.
- دو تست جدید: `test_received_row_count_includes_malformed_provider_rows` و `test_non_finite_retry_timing_parameters_are_rejected`.
- Commit شاخه شامل تغییرات: `3b56a0edaa7d53c95927162d04d4972370592c24`.
- GitHub Actions run `46820042298`، job `143251207026`: **موفق**؛ لاگ همان job صریحاً `241 passed in 0.84s` را نشان می‌دهد.
- نکته دقت گزارش: workflow مربوط به PR #11، کد شاخه را همراه base در merge commit آزمایشی `c16de3d092a2a6854b3f0393b7560758fa3169e4` تست کرده است؛ این SHA merge آزمایشی است، نه commit شاخه.
- این CI fixture/unit tests را تأیید می‌کند؛ اتصال شبکه واقعی Binance همچنان تست نشده و adapter هنوز به Runner وصل نیست.
