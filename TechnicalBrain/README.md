# TechnicalBrain — مغز مستقل تحلیل تکنیکال

**وضعیت فعلی (آخرین CI کد و تست: SHA `f156d93e4cf0a4e6d104a365edbfb780d985f141`):** ۱۱ موتور رأی‌دهندهٔ مستقل و ۱۴ آداپتور تاریخی در مخزن موجودند. ممیزی رفتاری/قراردادی موتورهای ۱۱گانه، تجمیع و Runner انجام شده و آخرین CI روی همان SHA **۵۶۶ تست موفق** دارد (Push run `46994566413` و PR run `46994575658`). مرحلهٔ نهایی تحویل و پاک‌سازی مستندات در جریان است. این PASSها صحت آزمون‌های کد را نشان می‌دهند؛ به‌علت نبود دیتاست واقعی OHLCV در مخزن، بک‌تست معتبر، کالیبراسیون و سودآوری اثبات نشده‌اند. پروژه همچنان مستقل و بدون اتصال به Genesis، Radar یا برنامهٔ اصلی است؛ هیچ سفارش یا معاملهٔ زنده‌ای اجرا نمی‌کند. آداپتورهای تاریخی موجود حفظ شده‌اند، اما توسعهٔ منبع/Provider جدید در محدودهٔ فعلی نیست.

## مأموریت و مرز استقلال

TechnicalBrain یک پروژه مستقل است:
- هیچ import، اتصال اجرایی یا وابستگی به TradingSignalAIPro، Radar یا Storm Genesis ندارد.
- ورودی استاندارد OHLCV را می‌پذیرد. تابع `run_analysis_from_spot_source` مسیر دریافت تاریخی، fallback و Runner عادی را به هم وصل می‌کند.
- fallback نسخه اول فقط Spot/USDT و هشت provider هم‌quote را پوشش می‌دهد؛ USD، USDC، IRT و مشتقات با آن مخلوط نمی‌شوند. کندل‌های venueهای مختلف هرگز merge نمی‌شوند.
- خودش جهت تحلیل، نمره کیفیت ۱ تا ۱۰، پوشش، شواهد و هشدارها را تولید می‌کند.
- هیچ سفارش یا معامله‌ای اجرا نمی‌کند. دریافت با درخواست محدود تاریخی REST انجام می‌شود؛ stream زنده، WebSocket، polling پس‌زمینه و اتصال به برنامه اصلی فعال نیست.
- اتصال به برنامه اصلی فقط در مرحله نهایی و پس از تأیید صریح انجام می‌شود.

## خروجی مستقل

- `direction`: `LONG`، `SHORT`، `NEUTRAL` یا `UNAVAILABLE`
- `signal_confirmation`: خروجی صریح نمایش تأیید؛ LONG با تیک سبز (`✓`)، SHORT با تیک قرمز (`✓`) و NEUTRAL/UNAVAILABLE بدون تیک.
- `score`: نمره کیفیت ۱ تا ۱۰؛ در صورت نبود شواهد کافی تهی می‌ماند.
- `long_score` و `short_score`: امتیازهای مستقل و متقارن.
- `coverage`: نسبت وزن مؤثر موتورهای معتبر به وزن مؤثر ثبت‌شده.
- `evidence`، `abstentions`، `errors` و `warnings`: دلایل قابل ممیزی.

نمره فعلی heuristic و کالیبره‌نشده است؛ احتمال برد نیست و تا پیش از ارزیابی out-of-sample نباید به‌عنوان احتمال تفسیر شود.

## موتورهای ثبت‌شده

ثبت پیش‌فرض دقیقاً ۱۱ موتور دارد:
1. Market Structure
2. BOS / CHOCH
3. Trend
4. Momentum
5. Ichimoku
6. Volatility
7. Volume
8. FVG
9. Order Block
10. Liquidity Sweep
11. Supply / Demand

Swing detector ابزار ساختاری مشترک است، نه موتور رأی‌دهنده مستقل. MTF، Scenario و Scenario Outcome Monitor اجزای جداگانه تحلیل/ارزیابی‌اند و جزو این ۱۱ موتور ثبت پیش‌فرض نیستند.

## ساختار کد

```text
TechnicalBrain/
  README.md
  ARCHITECTURE.md
  ROADMAP.md
  pyproject.toml
  src/technical_brain/
    contracts.py
    validation.py
    scoring.py
    runner.py
    cli.py
    registry.py
    engines/
    adapters/
  tests/
  examples/
  reports/
```

## اجرای محلی

از پوشه `TechnicalBrain`:

```bash
python -m pip install -e ".[dev]"
pytest
technical-brain --help
```

## اصول غیرقابل‌چشم‌پوشی

1. فقط داده تاریخی و آفلاین تا زمان تکمیل اعتبارسنجی.
2. ردیف‌های ورودی نامرتب یا خراب جدا/مرتب می‌شوند و هشدار می‌گیرند.
3. کندل باز یا آینده وارد موتورهای تحلیل نمی‌شود؛ داده بسته و سالم باقی‌مانده حفظ می‌شود.
4. duplicateهای یکسان ادغام می‌شوند؛ duplicateهای متعارض و کندل‌های هم‌پوشان حذف و علت ثبت می‌شود.
5. اگر هیچ کندل بسته و سالمی باقی نماند، نتیجه `UNAVAILABLE` است؛ یک ردیف خراب نباید کل batch سالم را متوقف کند.
6. موتور ناقص یا فاقد داده کافی باید `ABSTAIN` کند؛ عدد صفر ساختگی تولید نمی‌کند.
7. موتورهای abstain شده از میانگین امتیاز حذف می‌شوند اما در coverage لحاظ می‌مانند.
8. LONG و SHORT جداگانه و متقارن محاسبه می‌شوند.
9. شواهد هم‌بسته با سقف گروهی اولیه کنترل می‌شوند؛ کالیبراسیون تجربی هنوز باز است.
10. تمام تصمیم‌ها باید شواهد، نسخه موتور، زمان و دلیل قابل ردیابی داشته باشند.
11. هیچ اتصال به برنامه اصلی یا معامله زنده پیش از تکمیل آزمون و اجازه صریح انجام نمی‌شود.

## وضعیت

- [x] مرز استقلال و خروجی ثابت
- [x] قراردادها، اعتبارسنجی و آماده‌سازی منعطف OHLCV
- [x] timestamp normalizer و آداپتور استاندارد آفلاین
- [x] ۱۱ موتور در ثبت پیش‌فرض و runner مستقل
- [x] تجمیع اولیه LONG/SHORT، abstention و coverage
- [x] MTF، سناریو و پایش outcome
- [x] چارچوب ارزیابی تاریخی
- [x] ۱۴ آداپتور مستقل تاریخی با fixture tests و گزارش وضعیت network smoke در reports/STATUS.md
- [x] fallback محدود Spot/USDT به همراه provenance و canonical symbol؛ اتصال به Runner عادی از طریق source_runner.py
- [x] CI مستقل نسخه جاری: ۴۶۹ تست موفق (SHA `20bd5242ad58f423699cc33b27a80bedd2de00d3`، run `46935536066`, job `143656081725`).
- [x] Smoke test واقعی Nobitex BTCIRT: دو GET عمومی؛ نسبت UDF تومان به اردربوک ریال ۱۰٫۰ تأیید شد (run `46849850172`).
- [x] Primary smoke شبکه‌ای BTC/Spot/1m: ۱۱ PASS، یک GEO_BLOCKED و صفر FAILED؛ BingX از مسیر Spot v2 PASS شد (run `46935534105`, job `143656074394`). probe خود adapter نیز fallback تاریخی ۳۰ روز قبل را با ۵ کندل PASS کرد. وضعیت کل PARTIAL فقط به‌علت Bybit GEO_BLOCKED است.
- [x] آخرین fallback SOL/ICP: Bybit GEO_BLOCKED، MEXC برای SOL و OKX برای ICP هر کدام ۱۲۰ کندل بسته 1m تأمین کردند؛ SOL: NEUTRAL/5.03، coverage=1.0؛ ICP: LONG/6.25، coverage=0.7333 و دو Abstain در liquidity_sweep و supply_demand (run `46935534105`).
- [ ] smoke Bybit از منطقه مجاز، آزمون مستقل LBank پس از شفاف‌شدن timestamp، و گسترش fallback به گروه‌های quote/market دیگر
- [ ] provenance کامل شامل زمان دریافت/coverage طولانی، cache، اختلاف منبع و تاریخچه SOL/ICP برای بک‌تست
- [x] ممیزی رفتاری/قراردادی ۱۱ موتور، تجمیع، Runner و CLI؛ محدودیت‌های هر مرحله در ENGINE_AUDIT_PLAN.md ثبت شده است
- [ ] بک‌تست واقعی، out-of-sample و کالیبراسیون با دیتاست معتبر OHLCV؛ چارچوب walk-forward و تست‌های زمانی آماده است، اما دیتاست واقعی در مخزن موجود نیست
- [ ] Shadow، بازبینی امنیتی و بسته تحویل
- [ ] آداپتور اتصال نهایی به برنامه اصلی (فعلاً ساخته/فعال نشده)

**این مخزن هنوز سیگنال‌دهنده تأییدشده برای معامله نیست.** جزئیات وضعیت و موارد باز در `reports/STATUS.md` و `ROADMAP.md` ثبت می‌شوند.
