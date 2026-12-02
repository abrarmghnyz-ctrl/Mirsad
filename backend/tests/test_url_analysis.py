import json
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.app.services.url_analysis import (
    _collect_url_indicators,
    _normalize_hostname,
    _parse_http_url,
    analyze_url,
)


_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_NODE = shutil.which("node")

_RULE_CASES = [
    (
        "http://example.com/",
        "no-https",
        10,
        "الرابط لا يستخدم HTTPS",
        "الاتصال غير مشفر من طرف المستخدم إلى الموقع؛ وجود HTTPS وحده لا يضمن موثوقية الموقع.",
    ),
    (
        "https://user:pass@example.com/",
        "userinfo",
        30,
        "معلومات مستخدم مضمنة في العنوان",
        "وجود بيانات قبل علامة @ قد يجعل اسم النطاق الحقيقي أقل وضوحاً؛ اقرأ اسم المضيف بعناية.",
    ),
    (
        "https://192.0.2.10/",
        "ip-host",
        30,
        "اسم المضيف عنوان IP مباشر",
        "استخدام عنوان رقمي بدلاً من اسم نطاق مألوف لا يثبت الضرر، لكنه يستحق التحقق من المصدر.",
    ),
    (
        "https://xn--r1a.example.com/",
        "punycode",
        20,
        "اسم نطاق بترميز دولي",
        "Punycode لا يثبت الاحتيال بحد ذاته؛ هو مؤشر مراجعة لأن الأحرف المتشابهة قد تسبب خداعاً بصرياً.",
    ),
    (
        "https://a.b.c.d.example.com/",
        "many-subdomains",
        20,
        "عدد كبير من النطاقات الفرعية",
        "كثرة أجزاء النطاق قد تصعّب تمييز اسم الموقع الأساسي.",
    ),
    (
        "https://bit.ly/",
        "shortened-url",
        20,
        "خدمة اختصار روابط معروفة",
        "الرابط المختصر يخفي الوجهة النهائية؛ لا تفتحه قبل التحقق من مصدره.",
    ),
    (
        "https://example.com/%2e",
        "encoded-characters",
        10,
        "أحرف خاصة مرمّزة في العنوان",
        "الترميز قد يجعل بعض أجزاء الرابط أقل وضوحاً عند القراءة.",
    ),
    (
        "https://example.com\\path",
        "backslash",
        20,
        "يحتوي الرابط على شرطة مائلة عكسية",
        "الأحرف غير المعتادة قد تجعل قراءة الوجهة المقصودة مربكة.",
    ),
    (
        "https://paypal.example/",
        "brand-in-domain",
        30,
        "اسم علامة معروفة ضمن نطاق غير مطابق",
        "قد يظهر اسم علامة تجارية كجزء من نطاق مضلل أو فرعي؛ هذا المؤشر لا يثبت سمعة النطاق ولا انتحال الهوية وحده.",
    ),
    (
        "https://secure-login.example/",
        "deceptive-wording",
        10,
        "كلمات توحي بتسجيل الدخول أو التحقق",
        "هذه الكلمات شائعة في الروابط الشرعية أيضاً، لكنها تستحق فحص النطاق كاملاً.",
    ),
]

_URL_COMPATIBILITY_CASES = [
    "https://support.example.com/security",
    "http://example.com/path",
    "http://192.0.2.10/account",
    "http://127.1/",
    "http://0x7f.1/",
    "http://[2001:db8::1]/",
    "https://[2001:DB8::1]/",
    "https://[2001:0db8:0000:0000:0000:0000:0000:0001]/",
    "https://[2001:db8::1]:8443/path?query=value#fragment",
    "https://[::ffff:192.0.2.128]/",
    "https://xn--r1a.example.com/login",
    "https://bit.ly/test",
    "https://paypal-secure.example.com/login",
    "https://user:pass@example.com/path",
    "https://example.com/%2f%40",
    "https://example%2ecom/",
    "http://example.com\\path",
    "https://bücher.de/path",
    "https://faß.de/",
    "https://ｅｘａｍｐｌｅ.com/",
    "https://example.com./path",
    "https://ab\u200d.com/",
    "http://bad host.example/",
    "ftp://example.com/",
    "https://localhost/",
    "https://example.com:99999/",
]


def test_each_reachable_rule_has_exact_evidence_text_and_score():
    for url, expected_id, expected_score, expected_title, expected_explanation in _RULE_CASES:
        result = analyze_url(url)

        assert result.risk_score == expected_score, url
        assert [item.model_dump() for item in result.evidence] == [
            {
                "id": expected_id,
                "title": expected_title,
                "explanation": expected_explanation,
            }
        ], url
        assert result.confidence is None
        assert result.analysis_status == "completed"


def test_non_ascii_host_rule_condition_is_preserved_but_not_reached_after_idna():
    evidence, points = _collect_url_indicators(
        "https://exämple.com/",
        "https",
        "exämple.com",
        False,
    )
    assert points == 2
    assert [item.id for item in evidence] == ["non-ascii-host"]

    parsed_result = analyze_url("https://bücher.de/")
    assert [item.id for item in parsed_result.evidence] == ["punycode"]
    assert "non-ascii-host" not in [item.id for item in parsed_result.evidence]


def test_http_and_https_have_distinct_transport_features_and_evidence():
    https_url = "https://support.example.com/security"
    http_url = "http://support.example.com/security"
    secure = _parse_http_url(https_url)
    unencrypted = _parse_http_url(http_url)

    assert secure.is_https is True
    assert unencrypted.is_https is False
    assert secure.raw == https_url
    assert unencrypted.raw == http_url

    secure_result = analyze_url(https_url)
    unencrypted_result = analyze_url(http_url)
    assert secure_result.risk_level == unencrypted_result.risk_level == "low"
    assert secure_result.classification == unencrypted_result.classification == "no_strong_indicators"
    assert secure_result.risk_score == 0
    assert unencrypted_result.risk_score == 10
    assert secure_result.evidence == []
    assert [item.id for item in unencrypted_result.evidence] == ["no-https"]
    assert unencrypted_result.evidence[0].title == "الرابط لا يستخدم HTTPS"
    assert "الاتصال غير مشفر" in unencrypted_result.evidence[0].explanation
    assert "لا يضمن موثوقية الموقع" in unencrypted_result.evidence[0].explanation


def test_combined_rules_preserve_order_and_cap_score():
    url = (
        "http://user:pass@xn--r1a.paypal.secure-login.a.b.c.d."
        "example.invalid/%2e\\path"
    )
    result = analyze_url(url)

    assert [item.id for item in result.evidence] == [
        "no-https",
        "userinfo",
        "punycode",
        "many-subdomains",
        "encoded-characters",
        "backslash",
        "brand-in-domain",
        "deceptive-wording",
    ]
    assert result.risk_level == "high"
    assert result.risk_score == 100
    assert result.classification == "potentially_suspicious"
    assert result.confidence is None


def test_score_thresholds_classification_and_url_advice():
    low = analyze_url("https://example.com/%2e")
    medium = analyze_url("https://user:pass@example.com/")
    high = analyze_url(
        "https://user:pass@paypal.example/%2e\\path"
    )

    assert (low.risk_level, low.risk_score, low.classification) == (
        "low",
        10,
        "no_strong_indicators",
    )
    assert (medium.risk_level, medium.risk_score, medium.classification) == (
        "medium",
        30,
        "potentially_suspicious",
    )
    assert (high.risk_level, high.risk_score, high.classification) == (
        "high",
        90,
        "potentially_suspicious",
    )
    assert high.limitations == [
        "يقوم التحليل بقواعد محلية ولا يثبت سلامة المحتوى أو الاحتيال.",
        "لا يتحقق التحليل من تسجيل النطاق أو سمعته أو محتواه؛ الرابط لا يُفتح ولا يُحمّل.",
    ]
    assert high.recommendations == [
        "لا تضغط على أي رابط ولا ترسل بيانات أو أموالاً.",
        "تحقق من الجهة عبر تطبيقها الرسمي أو رقم موثوق حصلت عليه من مصدر مستقل، لا من الرسالة نفسها.",
        "إذا شاركت بياناتك بالفعل، تواصل فوراً مع الجهة المعنية لتأمين حسابك.",
    ]
    assert low.recommendations == [
        "لم تظهر مؤشرات قوية وفق القواعد الحالية، لكن ذلك لا يثبت أن المحتوى آمن.",
        "تحقق من هوية المرسل ومصدر الرابط قبل مشاركة أي معلومات أو اتخاذ إجراء.",
    ]
    assert medium.recommendations == [
        "توقف وتحقق من المرسل عبر قناة اتصال مستقلة قبل الرد أو الدفع.",
        "لا تشارك كلمات المرور أو رموز التحقق أو البيانات المالية.",
        "تجاهل الروابط غير المتوقعة حتى تتأكد من وجهتها ومصدرها.",
    ]


def test_result_contains_only_the_unified_nine_field_contract():
    result = analyze_url("https://example.com/")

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
    assert result.content_type == "url"


@pytest.mark.parametrize(
    ("value", "expected_limitation"),
    [
        ("", "أدخل رابطاً أولاً."),
        (" \t\n\ufeff ", "أدخل رابطاً أولاً."),
        (None, "أدخل رابطاً أولاً."),
        (42, "أدخل رابطاً أولاً."),
        ("not a url", "أزل المسافات أو الأحرف غير المرئية من الرابط."),
        ("ftp://example.com/path", "أدخل رابطاً يبدأ بـ https:// أو http://."),
        ("https://localhost/", "لم نتمكن من قراءة اسم النطاق في الرابط."),
        ("http://[", "صيغة الرابط غير صالحة. راجع العنوان وحاول مجدداً."),
        ("x" * 2049, "الحد الأقصى لطول الرابط هو 2048 حرفاً."),
    ],
)
def test_invalid_or_unsupported_urls_return_insufficient_data(
    value, expected_limitation
):
    result = analyze_url(value)

    assert result.content_type == "url"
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


def test_standard_library_parser_edge_cases():
    assert [item.id for item in analyze_url("https://user@example.com/").evidence] == [
        "userinfo"
    ]
    assert [item.id for item in analyze_url("http://192.0.2.10/").evidence] == [
        "no-https",
        "ip-host",
    ]
    assert [item.id for item in analyze_url("http://127.1/").evidence] == [
        "no-https",
        "ip-host",
    ]
    ipv6 = analyze_url("http://[2001:db8::1]/")
    assert ipv6.risk_level == "medium"
    assert ipv6.risk_score == 40
    assert ipv6.classification == "potentially_suspicious"
    assert [item.id for item in ipv6.evidence] == ["no-https", "ip-host"]
    assert [item.id for item in analyze_url("http://example.com\\path").evidence] == [
        "no-https",
        "backslash",
    ]
    assert [item.id for item in analyze_url("https://example.com/%2f").evidence] == [
        "encoded-characters"
    ]
    assert [item.id for item in analyze_url("https://bücher.de/").evidence] == [
        "punycode"
    ]
    assert analyze_url("https://faß.de/").analysis_status == "completed"
    assert analyze_url("https://ｅｘａｍｐｌｅ.com/").risk_score == 0
    assert analyze_url("https://ab\u200d.com/").analysis_status == "insufficient_data"
    assert analyze_url("https://example.com./").analysis_status == "completed"
    assert analyze_url("http://bad host.example/").analysis_status == "insufficient_data"


@pytest.mark.parametrize(
    "url",
    [
        "https://example..com",
        "https://.example.com",
        "https://..example.com",
        "https://example.com..",
        "https://example",
        "https://localhost",
    ],
)
def test_malformed_and_dotless_hostnames_return_insufficient_data(url):
    result = analyze_url(url)

    assert result.risk_level == "insufficient_data"
    assert result.risk_score is None
    assert result.classification == "insufficient_data"
    assert result.analysis_status == "insufficient_data"
    assert result.evidence == []


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com",
        "https://example.com.",
        "https://192.0.2.10/",
        "https://[2001:db8::1]/",
        "https://[::ffff:192.0.2.128]/",
    ],
)
def test_valid_domain_and_ip_hosts_remain_accepted(url):
    assert analyze_url(url).analysis_status == "completed"


def test_single_trailing_dot_is_preserved_by_hostname_normalization():
    assert _normalize_hostname("example.com.") == "example.com."


@pytest.mark.parametrize(
    "url",
    [
        "https://[2001:db8::1]/",
        "https://[2001:0db8:0000:0000:0000:0000:0000:0001]/",
        "https://[2001:DB8::1]/",
        "https://[2001:db8::1]:8443/",
        "https://[2001:db8::1]:8443/path?query=value#fragment",
        "https://[::ffff:192.0.2.128]/",
    ],
)
def test_valid_ipv6_urls_are_ip_hosts_with_existing_weight(url):
    result = analyze_url(url)

    assert result.risk_level == "medium"
    assert result.risk_score == 30
    assert result.classification == "potentially_suspicious"
    assert [item.id for item in result.evidence] == ["ip-host"]
    assert sum(item.id == "ip-host" for item in result.evidence) == 1


def test_http_ipv6_preserves_rule_order_and_score():
    result = analyze_url("http://[2001:db8::1]/path")

    assert result.risk_level == "medium"
    assert result.risk_score == 40
    assert result.classification == "potentially_suspicious"
    assert [item.id for item in result.evidence] == ["no-https", "ip-host"]


@pytest.mark.parametrize(
    "url",
    [
        "https://[2001:db8:::1]/",
        "https://[gggg::1]/",
        "https://2001:db8::1/",
        "https://[2001:db8::1/",
        "https://2001:db8::1]/",
        "https://[fe80::1%25eth0]/",
        "https://localhost/",
        "https://invalidhost/",
        "https://example/",
    ],
)
def test_invalid_ipv6_brackets_scopes_and_dotless_hosts_are_insufficient(url):
    result = analyze_url(url)

    assert result.risk_level == "insufficient_data"
    assert result.risk_score is None
    assert result.classification == "insufficient_data"
    assert result.evidence == []


def test_analyzer_uses_trimmed_utf16_url_length():
    prefix = "https://example.com/"
    exactly_2048_units = prefix + ("x" * (2048 - len(prefix)))
    exactly_2048_surrounded = "\t" + exactly_2048_units + "\n"
    raw_long_but_trimmed_valid = (" " * 2049) + prefix + ("x" * 10) + (" " * 2049)
    supplementary_boundary = prefix + ("😀" * 1013) + "ab"
    over_2048_units = prefix + ("😀" * 1014) + "a"

    assert analyze_url(exactly_2048_units).analysis_status == "completed"
    assert analyze_url(exactly_2048_surrounded).analysis_status == "completed"
    assert analyze_url(raw_long_but_trimmed_valid).analysis_status == "completed"
    assert analyze_url(supplementary_boundary).analysis_status == "completed"
    assert analyze_url(over_2048_units).limitations == [
        "الحد الأقصى لطول الرابط هو 2048 حرفاً."
    ]


def test_existing_url_fixtures_match_expected_levels_and_evidence():
    samples_path = _PROJECT_ROOT / "data" / "samples.json"
    samples = json.loads(samples_path.read_text(encoding="utf-8"))

    for sample in samples["urls"]:
        result = analyze_url(sample["value"])
        assert result.risk_level == sample["expectedClassification"], sample["id"]
        assert [item.id for item in result.evidence] == sample["indicators"], sample["id"]


@pytest.mark.skipif(_NODE is None, reason="Node.js is required for JavaScript parity checks")
def test_representative_results_match_javascript_reference():
    script = """
const fs = require("node:fs");
const analyzer = require("./js/analyzer.js");
const urls = JSON.parse(fs.readFileSync(0, "utf8"));
const results = urls.map((url) => {
  const result = analyzer.analyzeUrl(url);
  return {
    risk_level: result.risk_level,
    risk_score: result.risk_score,
    classification: result.classification,
    evidence: result.evidence.map((item) => item.id)
  };
});
process.stdout.write(JSON.stringify(results));
"""
    completed = subprocess.run(
        [_NODE, "-e", script],
        input=json.dumps(_URL_COMPATIBILITY_CASES, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=_PROJECT_ROOT,
        check=True,
    )
    javascript_results = json.loads(completed.stdout)

    for url, javascript_result in zip(_URL_COMPATIBILITY_CASES, javascript_results):
        python_result = analyze_url(url)
        assert python_result.risk_level == javascript_result["risk_level"], url
        assert python_result.risk_score == javascript_result["risk_score"], url
        assert python_result.classification == javascript_result["classification"], url
        assert [item.id for item in python_result.evidence] == javascript_result["evidence"], url


@pytest.mark.skipif(_NODE is None, reason="Node.js is required to verify this parser difference")
def test_contextual_zwnj_hostname_is_safely_rejected_as_known_difference():
    url = "https://\u0646\u0627\u0645\u0647\u200c\u0627\u06cc.example/"
    python_result = analyze_url(url)
    script = """
const fs = require("node:fs");
const analyzer = require("./js/analyzer.js");
const url = JSON.parse(fs.readFileSync(0, "utf8"));
const result = analyzer.analyzeUrl(url);
process.stdout.write(JSON.stringify({
  status: result.analysis_status,
  evidence: result.evidence.map((item) => item.id)
}));
"""
    javascript = subprocess.run(
        [_NODE, "-e", script],
        input=json.dumps(url, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=_PROJECT_ROOT,
        check=True,
    )
    javascript_result = json.loads(javascript.stdout)

    assert python_result.analysis_status == "insufficient_data"
    assert javascript_result == {
        "status": "completed",
        "evidence": ["punycode"],
    }
