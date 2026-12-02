import json
from pathlib import Path

import pytest

from backend.app.services.text_analysis import analyze_text


_RULE_CASES = [
    ("أرسل كلمة المرور", "credential-request"),
    ("Send your password", "credential-request"),
    ("verification\uFEFFcode", "credential-request"),
    ("عاجل", "urgency"),
    ("Urgent", "urgency"),
    ("مبروك، فزت بجائزة", "prize-or-offer"),
    ("Congratulations, you won a prize", "prize-or-offer"),
    ("ادفع الآن", "advance-payment"),
    ("Use a wire transfer", "advance-payment"),
    ("أدخل بياناتك", "personal-information"),
    ("Share your personal information", "personal-information"),
    ("تحقق من bit.ly/example", "short-link"),
    ("Check https://bit.ly/example", "short-link"),
    ("رسالة من البنك", "impersonation"),
    ("A notice from the bank", "impersonation"),
]

_EXPECTED_EVIDENCE = [
    {
        "id": "credential-request",
        "title": "طلب كلمة مرور أو رمز تحقق",
        "explanation": "الجهات الموثوقة لا تطلب منك عادةً مشاركة كلمة المرور أو رمز الاستخدام لمرة واحدة عبر رسالة.",
    },
    {
        "id": "urgency",
        "title": "لغة استعجال أو تهديد",
        "explanation": "الضغط لاتخاذ قرار سريع قد يقلل فرصة التحقق من مصدر الرسالة.",
    },
    {
        "id": "prize-or-offer",
        "title": "جائزة أو عرض غير متوقع",
        "explanation": "العروض المفاجئة التي تطلب منك اتخاذ إجراء قد تُستخدم لجذبك إلى مشاركة بيانات أو دفع رسوم.",
    },
    {
        "id": "advance-payment",
        "title": "طلب دفع أو تحويل مسبق",
        "explanation": "طلب المال مقدماً للحصول على جائزة أو خدمة غير متوقعة يستحق التحقق من الجهة عبر قناة مستقلة.",
    },
    {
        "id": "personal-information",
        "title": "طلب معلومات شخصية أو مالية",
        "explanation": "مشاركة بيانات شخصية أو مالية عبر رابط أو محادثة غير متوقعة قد تعرّض خصوصيتك للخطر.",
    },
    {
        "id": "short-link",
        "title": "رابط مختصر",
        "explanation": "الرابط المختصر يخفي الوجهة النهائية؛ تحقق من المصدر ولا تفتحه لمجرد وروده في الرسالة.",
    },
    {
        "id": "impersonation",
        "title": "الإيحاء بتمثيل جهة موثوقة",
        "explanation": "ذكر اسم جهة معروفة لا يثبت أن الرسالة صادرة عنها؛ تحقق من خلال تطبيقها أو وسيلة اتصال رسمية مستقلة.",
    },
]

_EXPECTED_RECOMMENDATIONS = {
    "low": [
        "لم تظهر مؤشرات قوية وفق القواعد الحالية، لكن ذلك لا يثبت أن المحتوى آمن.",
        "تحقق من هوية المرسل ومصدر الرابط قبل مشاركة أي معلومات أو اتخاذ إجراء.",
    ],
    "medium": [
        "توقف وتحقق من المرسل عبر قناة اتصال مستقلة قبل الرد أو الدفع.",
        "لا تشارك كلمات المرور أو رموز التحقق أو البيانات المالية.",
        "تجاهل الروابط غير المتوقعة حتى تتأكد من وجهتها ومصدرها.",
    ],
    "high": [
        "لا تضغط على أي رابط ولا ترسل بيانات أو أموالاً.",
        "تحقق من الجهة عبر تطبيقها الرسمي أو رقم موثوق حصلت عليه من مصدر مستقل، لا من الرسالة نفسها.",
        "إذا شاركت بياناتك بالفعل، تواصل فوراً مع الجهة المعنية لتأمين حسابك.",
    ],
}


@pytest.mark.parametrize(("text", "expected_id"), _RULE_CASES)
def test_all_message_rules_support_arabic_and_english(text, expected_id):
    result = analyze_text(text)

    assert [item.id for item in result.evidence] == [expected_id]


def test_all_rule_evidence_text_and_order_match_javascript():
    text = (
        "البنك: عاجل، أدخل كلمة المرور ورقم الهوية. "
        "مبروك فزت بجائزة، ادفع الآن، واستخدم bit.ly/example."
    )
    result = analyze_text(text)

    assert [item.model_dump() for item in result.evidence] == _EXPECTED_EVIDENCE
    assert result.risk_level == "high"
    assert result.risk_score == 100


@pytest.mark.parametrize(
    ("text", "risk_level", "risk_score"),
    [
        ("تذكير بموعد الاجتماع غداً.", "low", 0),
        ("رقم الهوية", "low", 20),
        ("فزت بجائزة", "medium", 30),
        ("password urgent", "medium", 50),
        ("password personal information", "high", 60),
    ],
)
def test_exact_score_thresholds_and_conversion(text, risk_level, risk_score):
    result = analyze_text(text)

    assert result.risk_level == risk_level
    assert result.risk_score == risk_score


def test_repeated_occurrences_of_a_rule_only_add_points_once():
    result = analyze_text("password password urgent urgent urgent")

    assert [item.id for item in result.evidence] == [
        "credential-request",
        "urgency",
    ]
    assert result.risk_score == 50
    assert result.risk_level == "medium"


@pytest.mark.parametrize(
    ("text", "expected_level", "expected_score", "expected_ids"),
    [
        (
            "تذكير: موعد اجتماع الفريق غداً الساعة العاشرة.",
            "low",
            0,
            [],
        ),
        ("Reminder: the team meeting is tomorrow at 10.", "low", 0, []),
        (
            "البنك: سيتم إيقاف حسابك خلال ساعة. أرسل رمز التحقق فوراً.",
            "high",
            70,
            ["credential-request", "urgency", "impersonation"],
        ),
        (
            "Urgent: verify your account immediately and send your verification code.",
            "medium",
            50,
            ["credential-request", "urgency"],
        ),
        (
            "مبروك! فزت بجائزة. ادفع رسوم التوصيل الآن لاستلامها.",
            "high",
            60,
            ["prize-or-offer", "advance-payment"],
        ),
        ("فزت بجائزة غير متوقعة.", "medium", 30, ["prize-or-offer"]),
        (
            "ادفع رسوم التوصيل مقدماً.",
            "medium",
            30,
            ["advance-payment"],
        ),
        (
            "أرسل رمز التحقق فوراً، وادفع رسوم التوصيل مقدماً.",
            "high",
            80,
            ["credential-request", "urgency", "advance-payment"],
        ),
    ],
)
def test_existing_javascript_text_cases(
    text, expected_level, expected_score, expected_ids
):
    result = analyze_text(text)

    assert result.risk_level == expected_level
    assert result.risk_score == expected_score
    assert result.classification == (
        "no_strong_indicators" if expected_level == "low" else "potentially_suspicious"
    )
    assert [item.id for item in result.evidence] == expected_ids
    assert result.recommendations == _EXPECTED_RECOMMENDATIONS[expected_level]
    assert result.analysis_status == "completed"


def test_completed_result_has_exactly_the_nine_contract_fields():
    result = analyze_text("تذكير بموعد الاجتماع غداً.")

    assert set(result.model_dump()) == {
        "content_type",
        "risk_level",
        "risk_score",
        "confidence",
        "classification",
        "evidence",
        "limitations",
        "recommendations",
        "analysis_status",
    }
    assert result.content_type == "text"
    assert result.confidence is None
    assert result.limitations == [
        "يقوم التحليل بقواعد محلية ولا يثبت سلامة المحتوى أو الاحتيال.",
        "قد تفوت القواعد رسائل مصاغة بطرق غير متوقعة وقد تنتج مؤشرات خاطئة.",
    ]


@pytest.mark.parametrize(
    ("value", "expected_limitation"),
    [
        ("", "أدخل نص الرسالة أولاً."),
        (" \t\n\uFEFF ", "أدخل نص الرسالة أولاً."),
        (None, "أدخل نص الرسالة أولاً."),
        (42, "أدخل نص الرسالة أولاً."),
        ("🔐🔥", "تعذر تحديد النص بوصفه عربياً أو إنجليزياً بدرجة موثوقة."),
        ("\u001c", "تعذر تحديد النص بوصفه عربياً أو إنجليزياً بدرجة موثوقة."),
        ("؟؟؟", "تعذر تحديد النص بوصفه عربياً أو إنجليزياً بدرجة موثوقة."),
        ("؟؛،", "تعذر تحديد النص بوصفه عربياً أو إنجليزياً بدرجة موثوقة."),
        ("!?.,—", "تعذر تحديد النص بوصفه عربياً أو إنجليزياً بدرجة موثوقة."),
        ("x" * 5001, "الحد الأقصى لطول الرسالة هو 5000 حرف."),
        ("😀" * 2501, "الحد الأقصى لطول الرسالة هو 5000 حرف."),
    ],
)
def test_invalid_or_unsupported_inputs_return_insufficient_data(
    value, expected_limitation
):
    result = analyze_text(value)

    assert result.risk_level == "insufficient_data"
    assert result.risk_score is None
    assert result.confidence is None
    assert result.classification == "insufficient_data"
    assert result.evidence == []
    assert result.limitations == [expected_limitation]
    assert result.analysis_status == "insufficient_data"
    assert result.recommendations == [
        "تحقق من اكتمال البيانات وأدخل محتوى واضحاً قبل إعادة التحليل."
    ]


@pytest.mark.parametrize(
    "text",
    ["رسالة عربية عادية", "A normal English message", "Mixed رسالة"],
)
def test_arabic_english_and_mixed_letter_text_is_supported(text):
    result = analyze_text(text)

    assert result.analysis_status == "completed"
    assert result.risk_level == "low"
    assert result.risk_score == 0


@pytest.mark.parametrize(
    ("text", "expected_status"),
    [
        ("تذكير بموعد الاجتماع غداً.", "completed"),
        ("This is a normal English message.", "completed"),
        ("تسميبتسانشخهت سكشميبتكهختبشك شتكخهابسكهشت", "insufficient_data"),
        ("qwrtypsdfghjkl zxcvbnm qwrty", "insufficient_data"),
        ("مرحبا", "completed"),
        ("Hi", "completed"),
        ("", "insufficient_data"),
    ],
)
def test_language_and_lexical_validation_accepts_supported_text_and_rejects_gibberish(
    text, expected_status
):
    result = analyze_text(text)

    assert result.analysis_status == expected_status
    if expected_status == "completed":
        assert result.risk_level == "low"
    else:
        assert result.risk_level == "insufficient_data"
        assert result.risk_score is None


def test_confidently_unsupported_language_returns_insufficient_data():
    result = analyze_text("Este es un mensaje escrito en español.")

    assert result.analysis_status == "insufficient_data"
    assert result.risk_level == "insufficient_data"
    assert result.risk_score is None
    assert result.limitations == [
        "تعذر تحديد النص بوصفه عربياً أو إنجليزياً بدرجة موثوقة."
    ]


def test_javascript_utf16_length_and_trim_whitespace_are_preserved():
    exactly_5000_units = "A" + ("😀" * 2499) + "B"
    over_5000_units = "A" + ("😀" * 2500)
    surrounded_by_whitespace = "\t" + exactly_5000_units + "\n"
    raw_long_but_trimmed_valid = (" " * 5001) + "Reminder" + (" " * 5001)

    assert analyze_text(exactly_5000_units).analysis_status == "completed"
    assert analyze_text(surrounded_by_whitespace).analysis_status == "completed"
    assert analyze_text(raw_long_but_trimmed_valid).analysis_status == "completed"
    assert analyze_text(over_5000_units).limitations == [
        "الحد الأقصى لطول الرسالة هو 5000 حرف."
    ]


def test_existing_message_fixtures_match_expected_levels_and_evidence():
    project_root = Path(__file__).resolve().parents[2]
    samples_path = project_root / "data" / "samples.json"
    samples = json.loads(samples_path.read_text(encoding="utf-8"))

    for sample in samples["messages"]:
        result = analyze_text(sample["value"])
        assert result.risk_level == sample["expectedClassification"], sample["id"]
        assert [item.id for item in result.evidence] == sample["indicators"], sample["id"]
