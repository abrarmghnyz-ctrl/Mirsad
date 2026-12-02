import re
from dataclasses import dataclass

from lingua import Language, LanguageDetectorBuilder
from wordfreq import simple_tokenize, zipf_frequency

from backend.app.models.analysis import (
    MAX_TEXT_LENGTH,
    AnalysisResponse,
    EvidenceItem,
    trim_ecmascript_whitespace,
    utf16_code_unit_length,
)


_JS_WHITESPACE_CLASS_CONTENT = (
    r"\u0009-\u000d\u0020\u00a0\u1680\u2000-\u200a\u2028\u2029"
    r"\u202f\u205f\u3000\ufeff"
)
_JS_WHITESPACE_PATTERN = f"[{_JS_WHITESPACE_CLASS_CONTENT}]"
_LANGUAGE_DETECTOR = LanguageDetectorBuilder.from_all_languages().build()
_SUPPORTED_LANGUAGE_CODES = {
    Language.ARABIC: "ar",
    Language.ENGLISH: "en",
}
_UNSUPPORTED_LANGUAGE_CONFIDENCE = 0.65
_MIN_WORD_ZIPF_FREQUENCY = 3.0
_MIN_COMMON_WORD_FRACTION = 0.5


@dataclass(frozen=True)
class _MessageRule:
    id: str
    points: int
    pattern: re.Pattern[str]
    title: str
    explanation: str


def _compile_js_pattern(pattern: str) -> re.Pattern[str]:
    # Match ECMAScript whitespace explicitly; re.ASCII also preserves JS \d and \b.
    pattern = pattern.replace(
        r"[\s-]", f"[{_JS_WHITESPACE_CLASS_CONTENT}-]"
    )
    pattern = pattern.replace(r"\s", _JS_WHITESPACE_PATTERN)
    return re.compile(pattern, re.IGNORECASE | re.ASCII)


_MESSAGE_RULES = (
    _MessageRule(
        "credential-request",
        4,
        _compile_js_pattern(
            r"(?:كلمة\s*المرور|كلمه\s*المرور|رمز\s*(?:التحقق|التفعيل|التوثيق)|"
            r"كود\s*(?:التحقق|التفعيل)?|verification\s*code|"
            r"one[\s-]?time\s*password|otp|password)"
        ),
        "طلب كلمة مرور أو رمز تحقق",
        "الجهات الموثوقة لا تطلب منك عادةً مشاركة كلمة المرور أو رمز الاستخدام لمرة واحدة عبر رسالة.",
    ),
    _MessageRule(
        "urgency",
        1,
        _compile_js_pattern(
            r"(?:فوراً|فورا|عاجل|حالاً|حالا|خلال\s*\d+\s*(?:دقيقة|ساعة)|"
            r"سيتم\s*(?:إيقاف|تعليق|حظر)|immediately|urgent|act now|"
            r"within\s+\d+\s+(?:minute|hour))"
        ),
        "لغة استعجال أو تهديد",
        "الضغط لاتخاذ قرار سريع قد يقلل فرصة التحقق من مصدر الرسالة.",
    ),
    _MessageRule(
        "prize-or-offer",
        3,
        _compile_js_pattern(
            r"(?:فزت|مبروك|جائزة|اربح|ربحت|هدية\s*مجانية|عرض\s*حصري|مكافأة\s*مالية|"
            r"you(?:'|’)ve won|congratulations|prize|free reward)"
        ),
        "جائزة أو عرض غير متوقع",
        "العروض المفاجئة التي تطلب منك اتخاذ إجراء قد تُستخدم لجذبك إلى مشاركة بيانات أو دفع رسوم.",
    ),
    _MessageRule(
        "advance-payment",
        3,
        _compile_js_pattern(
            r"(?:رسوم\s*(?:مسبقة|التوصيل|الإفراج)|ادفع\s*(?:الآن|مقدماً|مقدما)|"
            r"تحويل\s*(?:مبلغ|مالي)|دفعة\s*مسبقة|رسوم\s*لتأكيد|"
            r"pay\s+(?:a\s+)?fee|advance\s+payment|wire\s+transfer)"
        ),
        "طلب دفع أو تحويل مسبق",
        "طلب المال مقدماً للحصول على جائزة أو خدمة غير متوقعة يستحق التحقق من الجهة عبر قناة مستقلة.",
    ),
    _MessageRule(
        "personal-information",
        2,
        _compile_js_pattern(
            r"(?:رقم\s*(?:الهوية|البطاقة|الحساب)|بياناتك\s*(?:الشخصية|البنكية)|"
            r"أدخل\s*(?:بيانات|رقم|معلومات)|تأكيد\s*(?:هويتك|بياناتك)|"
            r"personal\s+information|bank\s+details)"
        ),
        "طلب معلومات شخصية أو مالية",
        "مشاركة بيانات شخصية أو مالية عبر رابط أو محادثة غير متوقعة قد تعرّض خصوصيتك للخطر.",
    ),
    _MessageRule(
        "short-link",
        2,
        _compile_js_pattern(
            r"(?:https?://)?(?:bit\.ly|t\.co|tinyurl\.com|short\.example)\b"
        ),
        "رابط مختصر",
        "الرابط المختصر يخفي الوجهة النهائية؛ تحقق من المصدر ولا تفتحه لمجرد وروده في الرسالة.",
    ),
    _MessageRule(
        "impersonation",
        2,
        _compile_js_pattern(
            r"(?:البنك|المصرف|وزارة|الجهة\s*الحكومية|الدعم\s*الفني|شركة\s*الشحن|"
            r"حسابك\s*الرسمي|bank|government|support\s+team|delivery\s+company)"
        ),
        "الإيحاء بتمثيل جهة موثوقة",
        "ذكر اسم جهة معروفة لا يثبت أن الرسالة صادرة عنها؛ تحقق من خلال تطبيقها أو وسيلة اتصال رسمية مستقلة.",
    ),
)

_RISK_THRESHOLDS = {"medium": 3, "high": 6}
_ADVICE = {
    "high": [
        "لا تضغط على أي رابط ولا ترسل بيانات أو أموالاً.",
        "تحقق من الجهة عبر تطبيقها الرسمي أو رقم موثوق حصلت عليه من مصدر مستقل، لا من الرسالة نفسها.",
        "إذا شاركت بياناتك بالفعل، تواصل فوراً مع الجهة المعنية لتأمين حسابك.",
    ],
    "medium": [
        "توقف وتحقق من المرسل عبر قناة اتصال مستقلة قبل الرد أو الدفع.",
        "لا تشارك كلمات المرور أو رموز التحقق أو البيانات المالية.",
        "تجاهل الروابط غير المتوقعة حتى تتأكد من وجهتها ومصدرها.",
    ],
    "low": [
        "لم تظهر مؤشرات قوية وفق القواعد الحالية، لكن ذلك لا يثبت أن المحتوى آمن.",
        "تحقق من هوية المرسل ومصدر الرابط قبل مشاركة أي معلومات أو اتخاذ إجراء.",
    ],
}
_INSUFFICIENT_RECOMMENDATION = (
    "تحقق من اكتمال البيانات وأدخل محتوى واضحاً قبل إعادة التحليل."
)
_TEXT_LIMITATIONS = [
    "يقوم التحليل بقواعد محلية ولا يثبت سلامة المحتوى أو الاحتيال.",
    "قد تفوت القواعد رسائل مصاغة بطرق غير متوقعة وقد تنتج مؤشرات خاطئة.",
]


def _insufficient_result(explanation: str) -> AnalysisResponse:
    return AnalysisResponse(
        content_type="text",
        risk_level="insufficient_data",
        risk_score=None,
        confidence=None,
        classification="insufficient_data",
        evidence=[],
        limitations=[explanation],
        recommendations=[_INSUFFICIENT_RECOMMENDATION],
        analysis_status="insufficient_data",
    )


def _has_reliable_supported_language(text: str) -> bool:
    normalized_text = re.sub(_JS_WHITESPACE_PATTERN, " ", text)
    confidence_values = _LANGUAGE_DETECTOR.compute_language_confidence_values(
        normalized_text
    )
    most_likely = max(confidence_values, key=lambda confidence: confidence.value)

    if (
        most_likely.value >= _UNSUPPORTED_LANGUAGE_CONFIDENCE
        and most_likely.language not in _SUPPORTED_LANGUAGE_CODES
    ):
        return False

    for language_code in _SUPPORTED_LANGUAGE_CODES.values():
        tokens = [
            token
            for token in simple_tokenize(normalized_text, language_code)
            if any(character.isalpha() for character in token)
        ]
        if not tokens:
            continue

        frequencies = [zipf_frequency(token, language_code) for token in tokens]
        common_word_fraction = sum(
            frequency >= _MIN_WORD_ZIPF_FREQUENCY for frequency in frequencies
        ) / len(frequencies)
        average_frequency = sum(frequencies) / len(frequencies)
        if (
            common_word_fraction >= _MIN_COMMON_WORD_FRACTION
            and average_frequency >= _MIN_WORD_ZIPF_FREQUENCY
        ):
            return True

    return False


def analyze_text(value: object) -> AnalysisResponse:
    """Analyze a message using the same local rules and limits as JavaScript."""
    text = trim_ecmascript_whitespace(value) if isinstance(value, str) else ""
    if not text:
        return _insufficient_result("أدخل نص الرسالة أولاً.")
    if utf16_code_unit_length(text) > MAX_TEXT_LENGTH:
        return _insufficient_result("الحد الأقصى لطول الرسالة هو 5000 حرف.")
    if not _has_reliable_supported_language(text):
        return _insufficient_result(
            "تعذر تحديد النص بوصفه عربياً أو إنجليزياً بدرجة موثوقة."
        )

    evidence = []
    score = 0
    for rule in _MESSAGE_RULES:
        if rule.pattern.search(text):
            score += rule.points
            evidence.append(
                EvidenceItem(
                    id=rule.id,
                    title=rule.title,
                    explanation=rule.explanation,
                )
            )

    risk_level = (
        "high"
        if score >= _RISK_THRESHOLDS["high"]
        else "medium"
        if score >= _RISK_THRESHOLDS["medium"]
        else "low"
    )
    return AnalysisResponse(
        content_type="text",
        risk_level=risk_level,
        risk_score=min(score * 10, 100),
        confidence=None,
        classification=(
            "no_strong_indicators" if risk_level == "low" else "potentially_suspicious"
        ),
        evidence=evidence,
        limitations=_TEXT_LIMITATIONS.copy(),
        recommendations=_ADVICE[risk_level].copy(),
        analysis_status="completed",
    )
