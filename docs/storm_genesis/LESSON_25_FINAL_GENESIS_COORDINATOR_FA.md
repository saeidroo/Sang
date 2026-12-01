# درس ۲۵ — هماهنگ‌کنندهٔ تحلیلی Genesis برای درس‌های ۱ تا ۲۴ و ۲۶ تا ۲۹

وضعیت: **تکمیل و Approved — نمرهٔ کیفیت پیاده‌سازی ۹/۱۰**. کد اجرایی در `backend/learning/storm_genesis_consensus.py` پیاده‌سازی شده است. درس ۲۵ رأی مستقل تولید نمی‌کند و sidecar هماهنگی باقی می‌ماند.

## ساختار درس‌ها
- ۱ تا ۱۹: ماژول‌های تحلیلی پایه و توسعه‌یافته؛
- ۲۰: checkpoint داخلی هماهنگی درس‌های ۱ تا ۱۹، بدون رأی مستقل؛
- ۲۱ تا ۲۴: ساختار چندتایم‌فریمی، سلامت بین‌صرافی، فعالیت on-chain و اعتبارسنجی پیامد تاریخی؛
- ۲۵: هماهنگ‌کنندهٔ تحلیلی خروجی‌های ۱ تا ۲۴ و ۲۶ تا ۲۹؛ خود درس ۲۵ رأی ندارد.
- ۳۰: ممیزی نهایی یکپارچگی درس‌های ۱ تا ۲۹؛ بدون رأی مستقل.

## کار درس ۲۵
1. وضعیت ۲۸ ورودی تحلیلی، منبع، زمان مشاهده/دسترسی، evidence_id و event_id را ثبت می‌کند؛ شناسه‌های malformed یا duplicate داخلی را بی‌صدا حذف نمی‌کند.
2. هویت instrument نامزد را از candidate_id ردیابی جدا می‌کند؛ برای هر درس امتیازدهنده باید instrument_id همان نامزد صریحاً برابر باشد. نبود هویت یا mismatch باعث abstain همان درس از میانگین امتیاز می‌شود.
3. درس ۲۰ را فقط به‌عنوان checkpoint فرایندی ثبت می‌کند؛ stance آن از شمارش رأی صعودی/نزولی کنار گذاشته می‌شود.
4. دامنه‌های تخصصی را جدا نگه می‌دارد؛ تضاد و واگرایی را پنهان نمی‌کند.
5. هر دادهٔ invalid، partial، stale یا دارای زمان نامعتبر را از رأی معتبر خارج می‌کند.
6. overlap شناسهٔ شواهد و رویدادها را گزارش می‌کند و تمام درس‌های درگیر را از میانگین امتیاز حذف می‌کند تا یک مشاهده چند بار وزن نگیرد.
7. lesson 15 را quality gate و lesson 24 را walk-forward validation gate و lesson 26 را اتصال آموزش کندل روز قبل به مشاهدات واقعی بسته‌شده بررسی می‌کند.
8. آموزش الگوهای کندل روز قبل و مشاهدات واقعی کندل‌های روزانهٔ بسته‌شده را همچنان اجباری نگه می‌دارد.
9. خروجی نهایی را همراه candidate_id، candidate_instrument_id، coverage، domain summaries و reason codeها تولید می‌کند.

## ساختار نمره و تیک
معیارهای آماده برای نسخهٔ آتی:
- پوشش همهٔ دامنه‌ها و کیفیت داده؛
- freshness و provenance؛
- هم‌سویی یا تعارض در هر دامنه؛
- حذف دوباره‌شماری؛
- اعتبارسنجی زمانی و OOS.

ولی وزن نهایی و calibration معتبر هنوز فعال نیست. در این نسخه:
- میانگین امتیازهای صریح ۱ تا ۱۰ فقط از درس‌های ۱ تا ۱۹، پس از کنترل availability، provenance، evidence ID، نبود overlap، نبود conflict و تطبیق دقیق candidate_instrument_id محاسبه می‌شود؛ درس abstain کرده یا نامرتبط با instrument نامزد از مخرج حذف می‌شود.
- این میانگین، امتیاز توصیفی/آزمایشی شواهد است، نه احتمال سود و نه کالیبراسیون خروجی مدل؛ اگر هیچ درس معتبر و asset-bound باقی نماند `genesis_score=null` می‌ماند.
- `verdict=UNKNOWN`؛
- `badge=neutral`؛
- `decision_readiness=BLOCKED_SCORING_NOT_CALIBRATED`؛
- `calibration_activated=False`.

lesson 24 به‌تنهایی مجوز فعال‌سازی score نیست؛ dataset برچسب‌دار واقعی، نسخهٔ سیاست وزن، آزمون walk-forward مستقل و release بازبینی‌شده لازم است.

## ایمنی
درس ۲۵ sidecar و read-only باقی می‌ماند. هیچ تغییری در عضویت، تعداد، ترتیب یا رتبهٔ Radar، مدل پایهٔ ۱۳ ویژگی یا سفارش واقعی ایجاد نمی‌کند.


## هماهنگی با درس ۳۰
پس از تجمیع درس ۲۵، درس ۳۰ وضعیت درس‌های ۱ تا ۲۹، حضور checkpoint درس ۲۰، منشأ و تداخل event/evidence را دوباره ممیزی می‌کند. درس ۳۰ نیز رأی مستقل نیست و در صورت هر نقص، دروازهٔ ادغام را blocked نگه می‌دارد. این معماری ۲۸ درس تحلیلی دارد؛ درس‌های ۲۰، ۲۵ و ۳۰ نقش هماهنگی/ممیزی دارند و رأی اضافه نمی‌سازند.


## مرز هویت نامزد و دامنهٔ رأی

`candidate_id` شناسهٔ ردیابی درخواست است و جایگزین instrument نیست. برای محاسبهٔ میانگین امتیازهای درس‌های ۱ تا ۱۹، `candidate_instrument_id` باید صریح باشد و هر درس امتیازدهنده باید `instrument_id` یا `candidate_instrument_id` یکسان داشته باشد؛ شناسهٔ گمشده یا متفاوت از میانگین حذف می‌شود. این کنترل در این مرحله بر metadata ارائه‌شده به coordinator تکیه دارد و به‌تنهایی authenticity بیرونی یا اتصال end-to-end UI را اثبات نمی‌کند. خروجی چنددارایی خبر/sentiment/supply همچنان باید به همان instrument فیلتر شود.

در گزارش دامنه، `excluded_lessons` تمام درس‌های غیرقابل استفاده را نشان می‌دهد؛ `partial_lessons` فقط وضعیت partial را نگه می‌دارد. neutral/unknown در خلاصهٔ دامنه فقط از درس‌های available با source/time معتبر محاسبه می‌شود؛ دادهٔ invalid نباید به‌عنوان neutral نمایش داده شود.

این coordinator در صورت وجود نمره‌های صریح، معتبر و هم‌ساز با instrument نامزد، میانگین توصیفی آن‌ها را در `lesson_score_aggregation.score_1_to_10` و `genesis_score` نگه می‌دارد؛ اما `decision_readiness` تا کالیبراسیون و OOS مستقل BLOCKED می‌ماند و verdict همواره UNKNOWN است. این عدد احتمال سود نیست و مجوز تصمیم/سفارش نیست. اگر هویت نامزد یا پوشش معتبر نبود score=null باقی می‌ماند.


## ثبت نهایی و شواهد CI — ۱ دسامبر ۲۰۲۶

- Genesis full regression: run `46673824456`, **682 passed, 24 skipped**.
- Foundation: run `46673824402`, **362 passed**.
- ZIP audit: run `46673824290`, success.
- Supporting historical evidence: Lesson 24 run `46673824265` (1 historical replay + 88 research/consensus tests passed), Lesson 21 run `46673824496`, Lesson 22 run `46673824473`, Lesson 9 run `46673824482` (2 passed), Lesson 14 run `46671683508` (1 passed; 136,169 L2 updates, 61 valid samples, zero sequence gaps).
- **Implementation grade: 9/10 — approved.** One point is withheld because candidate instrument provenance still depends on the caller/lesson payload and end-to-end delivery from Radar/Manual Analysis UI/API has not been proven.

## محدودیت‌های تأییدشده

1. میانگین فقط از نمره‌های صریح درس‌های ۱ تا ۱۹ محاسبه می‌شود؛ Lessons 21–24 و 26–29 در این نسخه context/gate هستند و رأی عددی مستقل اضافه نمی‌کنند.
2. candidate_instrument_id باید جدا از candidate_id ارائه شود. تا وقتی هر lesson score یک instrument_id دقیقاً منطبق نداشته باشد، از میانگین حذف می‌شود.
3. هویت ابزار/منبع بر metadata فراخواننده تکیه دارد؛ این بررسی به‌تنهایی احراز اصالت بیرونی یا اتصال end-to-end رابط برنامه نیست.
4. score عددی صرفاً میانگین توصیفی شواهد است؛ احتمال سود، سیگنال قطعی یا مجوز معامله نیست. calibration و OOS release جداگانه لازم است.
5. overlap، conflict و دادهٔ ناقص موجب exclusion/abstention می‌شوند؛ در صورت نبود درس واجد شرایط، score=null می‌ماند.

حالت `SHADOW_ONLY`، verdict=`UNKNOWN`، badge=`neutral`، سفارش واقعی خاموش و Radar read-only حفظ شده‌اند.
