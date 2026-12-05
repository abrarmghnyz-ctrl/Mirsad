from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from lingua import Language, LanguageDetectorBuilder
from wordfreq import simple_tokenize, zipf_frequency

from backend.app.models.analysis import (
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

MAX_TRANSCRIPT_LENGTH = 5000


@dataclass(frozen=True)
class _AudioContentRule:
    id: str
    points: int
    pattern: re.Pattern[str]
    title: str
    explanation: str


def _compile_js_pattern(pattern: str) -> re.Pattern[str]:
    pattern = pattern.replace(
        r"[\s-]", f"[{_JS_WHITESPACE_CLASS_CONTENT}-]"
    )
    pattern = pattern.replace(r"\s", _JS_WHITESPACE_PATTERN)
    return re.compile(pattern, re.IGNORECASE | re.ASCII)


_AUDIO_CONTENT_RULES = (
    _AudioContentRule(
        "credential-request",
        4,
        _compile_js_pattern(
            r"(?:كلمة\s*المرور|كلمه\s*المرور|رمز\s*(?:التحقق|التفعيل|التوثيق)|"
            r"كود\s*(?:التحقق|التفعيل)?|verification\s*code|"
            r"one[\s-]?time\s*password|otp|password)"
        ),
        "طلب كلمة مرور أو رمز تحقق",
        "الجهات الموثوقة لا تطلب منك عادةً مشاركة كلمة المرور أو رمز الاستخدام لمرة واحدة عبر مكالمة أو رسالة صوتية.",
    ),
    _AudioContentRule(
        "urgency",
        1,
        _compile_js_pattern(
            r"(?:فوراً|فورا|عاجل|حالاً|حالا|خلال\s*\d+\s*(?:دقيقة|ساعة)|"
            r"سيتم\s*(?:إيقاف|تعليق|حظر)|immediately|urgent|act now|"
            r"within\s+\d+\s+(?:minute|hour))"
        ),
        "لغة استعجال أو تهديد",
        "الضغط لاتخاذ قرار سريع قد يقلل فرصة التحقق من مصدر المكالمة.",
    ),
    _AudioContentRule(
        "prize-or-offer",
        3,
        _compile_js_pattern(
            r"(?:فزت|مبروك|جائزة|اربح|ربحت|هدية\s*مجانية|عرض\s*حصري|مكافأة\s*مالية|"
            r"you(?:'|’)ve won|congratulations|prize|free reward)"
        ),
        "جائزة أو عرض غير متوقع",
        "العروض المفاجئة التي تطلب منك اتخاذ إجراء قد تُستخدم لجذبك إلى مشاركة بيانات أو دفع رسوم.",
    ),
    _AudioContentRule(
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
    _AudioContentRule(
        "personal-information",
        2,
        _compile_js_pattern(
            r"(?:رقم\s*(?:الهوية|البطاقة|الحساب)|بياناتك\s*(?:الشخصية|البنكية)|"
            r"أدخل\s*(?:بيانات|رقم|معلومات)|تأكيد\s*(?:هويتك|بياناتك)|"
            r"personal\s+information|bank\s+details)"
        ),
        "طلب معلومات شخصية أو مالية",
        "مشاركة بيانات شخصية أو مالية عبر مكالمة غير متوقعة قد تعرّض خصوصيتك للخطر.",
    ),
    _AudioContentRule(
        "short-link",
        2,
        _compile_js_pattern(
            r"(?:https?://)?(?:bit\.ly|t\.co|tinyurl\.com|short\.example)\b"
        ),
        "رابط مختصر",
        "الرابط المختصر يخفي الوجهة النهائية؛ تحقق من المصدر ولا تفتحه لمجرد وروده في المكالمة.",
    ),
    _AudioContentRule(
        "impersonation",
        2,
        _compile_js_pattern(
            r"(?:البنك|المصرف|وزارة|الجهة\s*الحكومية|الدعم\s*الفني|شركة\s*الشحن|"
            r"حسابك\s*الرسمي|bank|government|support\s+team|delivery\s+company)"
        ),
        "الإيحاء بتمثيل جهة موثوقة",
        "ذكر اسم جهة معروفة لا يثبت أن المكالمة صادرة عنها؛ تحقق من خلال تطبيقها أو وسيلة اتصال رسمية مستقلة.",
    ),
    _AudioContentRule(
        "install-software",
        3,
        _compile_js_pattern(
            r"(?:ثبّت|ثبت|حمّل|حمل|نزّل|تنزيل|أي\s*تطبيق|تطبيق\s*بسيط|"
            r"install\s+(?:an\s+)?app|download\s+(?:an\s+)?app|remote\s+access|anydesk|teamviewer)"
        ),
        "طلب تثبيت برامج أو منح وصول عن بعد",
        "طلبات تثبيت تطبيقات أو منح وصول عن بعد لجهازك هي مؤشر قوي على محاولة اختراق.",
    ),
)

_RISK_THRESHOLDS = {"medium": 3, "high": 6}
_ADVICE = {
    "high": [
        "لا ترسل بيانات أو أموالاً بناء على هذه المكالمة.",
        "تحقق من الجهة عبر تطبيقها الرسمي أو رقم موثوق حصلت عليه من مصدر مستقل، لا من المكالمة نفسها.",
        "إذا شاركت بياناتك بالفعل، تواصل فوراً مع الجهة المعنية لتأمين حسابك.",
    ],
    "medium": [
        "توقف وتحقق من المتصل عبر قناة اتصال مستقلة قبل الرد أو الدفع.",
        "لا تشارك كلمات المرور أو رموز التحقق أو البيانات المالية.",
        "تجاهل أي طلبات غير متوقعة حتى تتأكد من مصدرها.",
    ],
    "low": [
        "لم تظهر مؤشرات قوية وفق القواعد الحالية، لكن ذلك لا يثبت أن المحتوى آمن.",
        "تحقق من هوية المتصل ومصدر أي طلب قبل مشاركة معلومات أو اتخاذ إجراء.",
    ],
}
_INSUFFICIENT_RECOMMENDATION = (
    "تحقق من اكتمال البيانات وأدخل محتوى واضحاً قبل إعادة التحليل."
)
_AUDIO_CONTENT_LIMITATIONS = [
    "يقوم التحليل بقواعد محلية على النص المنسوخ فقط ولا يثبت سلامة المحتوى أو الاحتيال.",
    "قد تفوت القواعد رسائل مصاغة بطرق غير متوقعة وقد تنتج مؤشرات خاطئة.",
    "لا يقيّم هذا التحليل أصالة التسجيل الصوتي أو كشف التزييف العميق.",
]


def _insufficient_result(explanation: str) -> AudioContentAnalysisResult:
    return AudioContentAnalysisResult(
        risk_level="insufficient_data",
        risk_score=None,
        classification="insufficient_data",
        evidence=[],
        limitations=[explanation],
        recommendations=[_INSUFFICIENT_RECOMMENDATION],
        analysis_status="insufficient_data",
        transcript_used="",
    )


@dataclass(frozen=True)
class AudioContentAnalysisResult:
    risk_level: Literal["low", "medium", "high", "insufficient_data"]
    risk_score: int | None
    classification: Literal[
        "no_strong_indicators", "potentially_suspicious", "insufficient_data"
    ]
    evidence: list[EvidenceItem]
    limitations: list[str]
    recommendations: list[str]
    analysis_status: Literal["completed", "insufficient_data"]
    transcript_used: str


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


def analyze_audio_transcript(transcript: str | None) -> AudioContentAnalysisResult:
    """Analyze audio transcript for security risk indicators using local rules."""
    if not transcript:
        return _insufficient_result("لا يوجد نص منقول لتحليله.")

    text = trim_ecmascript_whitespace(transcript)
    if not text:
        return _insufficient_result("النص المنقول فارغ بعد إزالة الفراغات.")

    if utf16_code_unit_length(text) > MAX_TRANSCRIPT_LENGTH:
        text = text[:MAX_TRANSCRIPT_LENGTH]

    if not _has_reliable_supported_language(text):
        return _insufficient_result(
            "تعذر تحديد النص المنقول بوصفه عربياً أو إنجليزياً بدرجة موثوقة."
        )

    evidence = []
    score = 0
    for rule in _AUDIO_CONTENT_RULES:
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
    return AudioContentAnalysisResult(
        risk_level=risk_level,
        risk_score=min(score * 10, 100),
        classification=(
            "no_strong_indicators" if risk_level == "low" else "potentially_suspicious"
        ),
        evidence=evidence,
        limitations=_AUDIO_CONTENT_LIMITATIONS.copy(),
        recommendations=_ADVICE[risk_level].copy(),
        analysis_status="completed",
        transcript_used=text,
    )