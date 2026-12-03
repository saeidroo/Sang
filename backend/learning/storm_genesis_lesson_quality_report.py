"""Presentation layer for Genesis lesson quality grades and descriptive-only lessons.

Implementation-quality grades are kept separate from runtime market evidence.
Unapproved lessons are described, never assigned zero or included in the mean.
"""
from __future__ import annotations

from typing import Any

VERSION = "storm-genesis-lesson-quality-report-v1"
EXPECTED_LESSONS = tuple(range(1, 65))
NON_VOTING_COORDINATORS = {20, 25, 30, 35, 40, 45, 50, 55, 60}

# Descriptions are curriculum scope, not claims that a lesson has passed or
# produced usable evidence in the current run.
LESSON_CATALOG = {
    1: ("ریزساختار بازار", "تعریف هویت ابزار و زمینهٔ پایهٔ معامله؛ خروجی آن بدون دادهٔ معتبر، رأی جهت‌دار نیست."),
    2: ("هندسهٔ کندل", "بررسی بدنه، سایه‌ها و نسبت‌های OHLC برای توصیف شکل کندل؛ شکل کندل به‌تنهایی پیش‌بینی قیمت نیست."),
    3: ("بازده و ریسک", "محاسبهٔ بازده و سنجه‌های ریسک از دادهٔ تاریخی؛ کیفیت نمونه و بازهٔ زمانی باید همراه نتیجه باشد."),
    4: ("حجم و نقدشوندگی", "ارزیابی کیفیت حجم و شواهد نقدشوندگی؛ نبود spread یا عمق معتبر باید unavailable بماند."),
    5: ("سوئینگ و ساختار روند", "شناسایی نقاط چرخش تأییدشده و ساختار روند؛ نقاط تأییدنشده نباید به‌عنوان سوئینگ قطعی ثبت شوند."),
    6: ("رژیم نوسان", "طبقه‌بندی وضعیت نوسان با مرجع تاریخیِ گذشته‌نگر؛ مرجع آینده‌نگر ممنوع است."),
    7: ("حمایت و مقاومت", "ساخت نواحی قیمتی از خوشه‌های معتبر؛ gap و دادهٔ ناقص باید در وضعیت خروجی منعکس شوند."),
    8: ("جریان سفارش و دفتر سفارش", "تحلیل معاملات و سطوح دفتر سفارش با کنترل freshness، شناسه و sequence؛ دادهٔ ناقص جریان، نتیجه را محدود می‌کند."),
    9: ("زمینهٔ مشتقات", "ترکیب زمینهٔ OI، funding و liquidation؛ این داده‌ها به‌تنهایی آبشار یا جهت قطعی بازار را اثبات نمی‌کنند."),
    10: ("پهنای بازار", "اندازه‌گیری مشارکت و گستردگی حرکت در universe مشخص؛ پوشش ناقص universe باید آشکار بماند."),
    11: ("همبستگی بازار", "اندازه‌گیری هم‌حرکتی و beta بین دارایی‌ها با timestampهای هم‌تراز؛ همبستگی به معنی علیت نیست."),
    12: ("رژیم و هم‌زمانی روندها", "ترکیب زمینهٔ رژیم و هم‌جهتی حوزه‌ها؛ خروجی هماهنگ‌کننده است و رأی مستقل یا امتیاز معاملاتی نیست."),
    13: ("فشار نقدشوندگی و جریان سرمایه", "بررسی فشار عمق و جریان‌های قابل مشاهده؛ نبود feed مستقل، استنباط جریان سرمایه را محدود می‌کند."),
    14: ("اهرم و آبشار لیکوییدیشن", "ارزیابی زمینهٔ اهرم، liquidation و فشار نقدشوندگی؛ feed نمونه‌برداری‌شده به‌تنهایی آبشار را تأیید نمی‌کند."),
    15: ("سلامت و نرمال‌سازی داده", "اعتبارسنجی OHLCV، ترتیب زمانی، gap و بازسازی امن تایم‌فریم؛ دادهٔ ساختگی یا پرکردن بی‌صدا مجاز نیست."),
    16: ("خبر و ریسک رویداد کلان", "ثبت زمینهٔ خبر و رویدادهای کلان؛ عنوان خبر بدون منبع و زمان معتبر، سیگنال نیست."),
    17: ("احساسات جمعی و کیفیت منبع", "ارزیابی کیفیت و منشأ دادهٔ احساسات؛ تعداد پیام‌ها یا منبع ناشناس معادل اجماع بازار نیست."),
    18: ("عرضه، آزادسازی و انتشار توکن", "بررسی برنامهٔ عرضه و unlock توکن؛ دادهٔ اعلام‌نشده یا تأییدنشده باید نامشخص بماند."),
    19: ("هزینهٔ اجرا و اثر دفتر سفارش", "توصیف هزینه و اثر احتمالی اجرا بر اساس عمق/اسپرد معتبر؛ بدون دادهٔ بازار مناسب، مقدار ساخته نمی‌شود."),
    20: ("نقطهٔ کنترل هماهنگی", "کنترل وضعیت درس‌های قبلی؛ هماهنگ‌کنندهٔ غیررأی‌دهنده و خارج از میانگین نمرهٔ کیفیت."),
    21: ("ساختار چندتایم‌فریمی", "بررسی BOS/CHoCH و سازگاری ساختار در تایم‌فریم‌ها؛ هم‌زمانی داده‌ها شرط تفسیر است."),
    22: ("سلامت قیمت بین صرافی‌ها", "مقایسهٔ قیمت venueها با کنترل ابزار، زمان و منشأ؛ اختلاف قیمت بدون هم‌ترازی قابل تفسیر نیست."),
    23: ("فعالیت شبکه و آن‌چین", "بررسی فعالیت شبکه از دادهٔ دارای منشأ؛ فعالیت شبکه لزوماً به معنی ورود سرمایه یا جهت قیمت نیست."),
    24: ("اعتبارسنجی تاریخی و walk-forward", "ارزیابی نتیجه در پنجره‌های زمانی جدا و بدون look-ahead؛ نبود دادهٔ کافی به معنی عدم تأیید است."),
    25: ("هماهنگ‌کنندهٔ نهایی شواهد", "تجمیع و کنترل شواهد درس‌های قبلی؛ غیررأی‌دهنده و خارج از میانگین نمرهٔ درس‌ها."),
    26: ("یادگیری کندل روز قبل", "مقایسهٔ شکل کندل‌های بسته‌شده با قواعد آموزش‌دیده؛ تطبیق شکل به‌تنهایی سودآوری یا جهت آینده را اثبات نمی‌کند."),
    27: ("خوشه‌بندی نوسان", "تحلیل خوشه‌های نوسان از بازده‌های تاریخی؛ خروجی توصیفی است مگر کالیبراسیون مستقل ثبت شود."),
    28: ("قدرت نسبی مقطعی", "مقایسهٔ عملکرد دارایی با همتایان در یک universe و زمان مشترک؛ کیفیت universe بر نتیجه اثر دارد."),
    29: ("ریسک تمرکز نامزد", "توصیف تمرکز و هم‌پوشانی ریسک نامزد؛ سنجهٔ ریسک به‌تنهایی رأی خرید یا فروش نیست."),
    30: ("ممیزی یکپارچگی درس‌های ۱ تا ۲۹", "کنترل کامل‌بودن، زمان و منشأ زنجیرهٔ قبلی؛ ممیزی غیررأی‌دهنده و خارج از میانگین."),
    31: ("ارزش حراج و VWAP", "مقایسهٔ قیمت با ارزش میانگین موزون حجم از کندل‌های بسته؛ خروجی زمینهٔ حراج است نه پیش‌بینی قطعی."),
    32: ("ریسک دنبالهٔ نزولی", "محاسبهٔ سنجه‌های تاریخی VaR/ES؛ این سنجه‌ها پیش‌بینی زیان آینده نیستند."),
    33: ("سلامت برابری استیبل‌کوین", "اندازه‌گیری انحراف قیمت بازار از peg؛ قیمت بازار اثبات‌کنندهٔ ذخایر یا توان بازخرید نیست."),
    34: ("سلامت عملیاتی صرافی", "بررسی heartbeat، sequence و وضعیت عملیاتی venue؛ دادهٔ feed به‌تنهایی سلامت کل صرافی را تضمین نمی‌کند."),
    35: ("اجماع متوازن حوزه‌ها", "کنترل هم‌ترازی حوزه‌های شواهد؛ هماهنگ‌کنندهٔ غیررأی‌دهنده و بدون اختیار معامله."),
    36: ("فشار Funding", "اندازه‌گیری فشار هزینهٔ نگهداری قرارداد دائمی با دادهٔ چندمنبعی؛ funding به‌تنهایی سیگنال جهت نیست."),
    37: ("سطح نوسان ضمنی اختیار معامله", "بررسی skew و term structure اختیارها؛ سطح نوسان، پیش‌بینی مستقیم قیمت نیست."),
    38: ("تاب‌آوری نقدشوندگی", "مقایسهٔ عمق پیش و پس از شوک در افق ثابت؛ یک snapshot زمان بازیابی کامل را مشخص نمی‌کند."),
    39: ("Basis اسپات و پرپچوال", "اندازه‌گیری اختلاف قیمت بازار نقدی و قرارداد دائمی با کنترل هم‌زمانی و freshness؛ basis به‌تنهایی جهت آینده نیست."),
    40: ("ممیزی یکپارچگی درس‌های ۱ تا ۳۹", "کنترل منشأ، زمان، پوشش و تعارض شواهد؛ هماهنگ‌کنندهٔ غیررأی‌دهنده."),
    41: ("فشار لیکوییدیشن", "تجمیع notional لیکوییدیشن‌های مشاهده‌شده به تفکیک سمت و venue؛ پوشش feed باید کافی باشد."),
    42: ("رژیم Open Interest", "بررسی تغییرات OI و وضعیت قرارداد؛ تغییر OI به‌تنهایی جهت معامله را تعیین نمی‌کند."),
    43: ("فشار دفتر سفارش", "اندازه‌گیری عدم‌تعادل پایدار عمق bid/ask در چند سطح؛ عدم‌تعادل به‌تنهایی پیش‌بینی قیمت نیست."),
    44: ("جریان معاملات تهاجمی", "محاسبهٔ جریان taker از معاملات یکتا؛ print تکراری یا سمت استنباطی پذیرفته نیست."),
    45: ("ممیزی منشأ و آمادگی درس‌های ۱ تا ۴۴", "ممیزی غیررأی‌دهندهٔ هویت، زمان، هم‌پوشانی و آمادگی زنجیره."),
    46: ("شوک نوسان تحقق‌یافته", "مقایسهٔ نوسان اخیر کندل‌های بسته با baseline تاریخی؛ نتیجه وابسته به پنجرهٔ مرجع است."),
    47: ("پراکندگی Funding بین venueها", "اندازه‌گیری اختلاف نرخ funding میان venueها؛ با فشار سمت‌دار funding یکسان نیست."),
    48: ("زمینهٔ تنش لیکوییدیشن و OI", "نسبت‌دادن زمینهٔ liquidation به OI برای توصیف تنش؛ خروجی غیررأی‌دهنده است."),
    49: ("پراکندگی عمق بین venueها", "اندازه‌گیری تفاوت عمق قابل مشاهده بین venueها؛ عمق پراکنده به‌تنهایی سمت بازار را تعیین نمی‌کند."),
    50: ("ممیزی نهایی درس‌های ۱ تا ۴۹", "ممیزی غیررأی‌دهندهٔ کامل‌بودن و آمادگی درس‌های قبلی."),
    51: ("منحنی قراردادهای آتی", "مقایسهٔ سررسیدهای آتی با مرجع spot هم‌زمان؛ basis سالانه‌شده نیازمند پوشش قرارداد کافی است."),
    52: ("تمرکز حجم معاملات نقدی", "محاسبهٔ تمرکز حجم گزارش‌شده با HHI؛ تمرکز بالا به‌تنهایی اثبات wash trading نیست."),
    53: ("همبستگی بین‌دارایی", "محاسبهٔ همبستگی بازده‌های هم‌زمان؛ با قدرت نسبی و علیت متفاوت است."),
    54: ("پنجرهٔ رویدادهای زمان‌بندی‌شده", "اندازه‌گیری نزدیکی زمانی رویدادهای برنامه‌ریزی‌شده؛ پوشش تقویم باید اعلام شود."),
    55: ("ممیزی نهایی درس‌های ۱ تا ۵۴", "ممیزی غیررأی‌دهنده و نیازمند آمادگی مرحلهٔ قبلی."),
    56: ("اعتبار و زمان خبر", "اعتبارسنجی منشأ مقاله، URL و زمان انتشار برای جلوگیری از استفاده از خبر آینده."),
    57: ("نگاشت خبر به دارایی", "نگاشت خبر فقط با registry صریح alias؛ تطبیق مبهم نام دارایی پذیرفته نیست."),
    58: ("خوشه‌بندی خبرهای تکراری", "تشخیص خبرهای syndicated و جلوگیری از چندبار شمردن یک رویداد."),
    59: ("واکنش کندل بسته به خبر", "توصیف واکنش کندل‌های بسته‌شده در پنجرهٔ رویداد؛ هم‌زمانی، علیت خبر را اثبات نمی‌کند."),
    60: ("ممیزی مرحلهٔ خبر و roll-up", "کنترل آمادگی مرحله و خلاصه‌سازی رأی‌های موجود؛ هماهنگ‌کنندهٔ غیررأی‌دهنده."),
    61: ("سلامت feedهای خبر", "بررسی تازگی، موفقیت دریافت و وضعیت cache هر feed؛ cache قدیمی دادهٔ تازه محسوب نمی‌شود."),
    62: ("چرخهٔ عمر و اصلاح خبر", "حفظ زنجیرهٔ correction/retraction؛ نبود دادهٔ اصلاحیه به معنی unknown است."),
    63: ("snapshot خبر در زمان تصمیم", "قفل‌کردن مجموعهٔ اطلاعاتی که تا زمان تصمیم در دسترس بوده؛ جلوگیری از look-ahead."),
    64: ("پل خبر V23 به Genesis", "انتقال metadata خبر از پنل موجود V23 به Genesis؛ bridge متادیتایی است و از عنوان خبر جهت قیمت استنباط نمی‌کند."),
}


def _lesson_result(value: Any) -> dict:
    if not isinstance(value, dict):
        return {}
    nested = value.get("result")
    if not isinstance(nested, dict):
        return value
    # Prefer the actual lesson result for analytical fields, but never let
    # null/empty nested provenance erase explicit wrapper-level evidence metadata.
    # Non-empty nested metadata remains authoritative when both layers provide values.
    wrapper = {key: item for key, item in value.items() if key != "result"}
    merged = {**wrapper, **nested}
    for key in (
        "source_id", "source_ids", "observed_at_ms", "available_at_ms",
        "evidence_ids", "event_ids",
    ):
        outer_value = wrapper.get(key)
        if outer_value is None or outer_value == []:
            continue
        if nested.get(key) is None or nested.get(key) == []:
            merged[key] = outer_value
    return merged


def _description_payload(result: dict) -> dict:
    # Preserve explanation, data quality and provenance without copying raw
    # candles/trades/books or other bulky source observations.
    keys = (
        "summary", "description", "explanation", "reason", "reason_code",
        "reason_codes", "limitations", "metrics", "findings", "data_quality",
        "risk_context", "quality", "warnings", "missing", "partial",
        "component_statuses", "coverage", "coverage_status", "source_id",
        "source_ids", "evidence_ids", "event_ids", "instrument_id",
        "sample_count", "observation_count", "stance", "status",
        "available_at_ms", "observed_at_ms",
    )
    details = {key: result[key] for key in keys if key in result and result[key] is not None}
    if "status" not in details:
        details["status"] = "not_evaluated"
    if "explanation" not in details and "description" not in details and "summary" not in details:
        details["explanation"] = (
            "خروجی توصیفی این درس بر اساس وضعیت و فیلدهای واقعی اجرا ارائه شده است؛ "
            "به علت نبود نمرهٔ کیفیت تأییدشده، هیچ نمره‌ای به آن اختصاص داده نشده است."
        )
    return details


def build_lesson_quality_report(
    curriculum_grading: Any,
    lesson_results: Any = None,
    *,
    expected_lessons: tuple[int, ...] = EXPECTED_LESSONS,
) -> dict:
    """Split approved implementation grades from descriptive-only lesson reports."""
    if not isinstance(curriculum_grading, dict):
        curriculum_grading = {}
    if not isinstance(lesson_results, dict):
        lesson_results = {}
    grades = curriculum_grading.get("lesson_grades", {})
    if not isinstance(grades, dict):
        grades = {}

    scored, scored_ids = [], set()
    for key, record in grades.items():
        if not isinstance(record, dict):
            continue
        try:
            lesson_id = int(key)
        except (TypeError, ValueError):
            continue
        if (lesson_id in scored_ids or lesson_id not in expected_lessons
                or lesson_id in NON_VOTING_COORDINATORS
                or record.get("grade_status") != "approved"):
            continue
        grade = record.get("grade_0_to_10")
        if isinstance(grade, bool) or not isinstance(grade, (int, float)):
            continue
        if not 0.0 <= float(grade) <= 10.0:
            continue
        scored_ids.add(lesson_id)
        title, _ = LESSON_CATALOG.get(lesson_id, (f"درس {lesson_id}", ""))
        scored.append({
            "lesson_id": lesson_id,
            "title": title,
            "grade_0_to_10": float(grade),
            "grade_type": "implementation_quality",
            "reviewed_at": record.get("reviewed_at"),
            "grading_note": record.get("grading_note"),
            "non_blocking_limitations": record.get("non_blocking_limitations", []),
            "evidence_refs": record.get("evidence_refs", []),
        })
    scored.sort(key=lambda item: item["lesson_id"])

    descriptive = []
    for lesson_id in expected_lessons:
        if lesson_id in scored_ids:
            continue
        title, scope = LESSON_CATALOG.get(lesson_id, (f"درس {lesson_id}", "شرح موضوع در پروندهٔ درس ثبت شود."))
        result = _lesson_result(lesson_results.get(str(lesson_id), lesson_results.get(lesson_id)))
        runtime = _description_payload(result)
        role = "non_voting_coordinator" if lesson_id in NON_VOTING_COORDINATORS else "descriptive_evidence"
        descriptive.append({
            "lesson_id": lesson_id,
            "title": title,
            "role": role,
            "scope_description": scope,
            "runtime": runtime,
            "quality_grade": None,
            "grade_status": "not_approved_or_not_registered",
        })

    # Recompute from the exact displayed eligible set so coordinators can
    # never leak into the mean, even if a malformed registry lists one.
    average = (
        round(sum(item["grade_0_to_10"] for item in scored) / len(scored), 2)
        if scored else None
    )

    return {
        "version": VERSION,
        "status": "available" if scored or descriptive else "empty",
        "grade_semantics": "implementation_quality_not_market_direction_or_profit_probability",
        "scored_lessons": scored,
        "scored_lesson_count": len(scored),
        "approved_quality_mean_0_to_10": average,
        "descriptive_lessons": descriptive,
        "descriptive_lesson_count": len(descriptive),
        "non_voting_coordinator_ids": sorted(NON_VOTING_COORDINATORS.intersection(expected_lessons)),
        "market_score_activated": False,
        "real_orders_enabled": False,
        "radar_membership_or_rank_mutation": False,
    }
