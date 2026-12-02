import ipaddress
import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

from backend.app.models.analysis import (
    MAX_URL_LENGTH,
    AnalysisResponse,
    EvidenceItem,
    trim_ecmascript_whitespace,
    utf16_code_unit_length,
)


_URL_SHORTENERS = {
    "bit.ly",
    "t.co",
    "tinyurl.com",
    "is.gd",
    "ow.ly",
    "short.example",
}
_OFFICIAL_BRAND_DOMAINS = {
    "paypal": ("paypal.com",),
    "microsoft": (
        "microsoft.com",
        "microsoftonline.com",
        "office.com",
        "live.com",
        "windows.com",
    ),
    "apple": ("apple.com",),
    "amazon": ("amazon.com",),
    "google": ("google.com",),
    "netflix": ("netflix.com",),
    "whatsapp": ("whatsapp.com",),
    "facebook": ("facebook.com", "fb.com"),
    "instagram": ("instagram.com",),
}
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
_URL_LIMITATIONS = [
    "يقوم التحليل بقواعد محلية ولا يثبت سلامة المحتوى أو الاحتيال.",
    "لا يتحقق التحليل من تسجيل النطاق أو سمعته أو محتواه؛ الرابط لا يُفتح ولا يُحمّل.",
]
_ASCII_CONTROL_OR_SPACE = re.compile(r"[\x00-\x20\x7f]")
_HTTP_PREFIX = re.compile(r"^https?://", re.IGNORECASE | re.ASCII)
_IPV4_DECIMAL = re.compile(r"^[0-9]+$", re.ASCII)
_FORBIDDEN_HOST_CHARACTER = re.compile(r"[\x00-\x20#%/:<>?@\[\\\]^|]")
_ENCODED_CHARACTERS = re.compile(r"%(?:2e|2f|40|5c)", re.IGNORECASE | re.ASCII)
_IPV4_HOST = re.compile(r"^(?:[0-9]{1,3}\.){3}[0-9]{1,3}$", re.ASCII)


@dataclass(frozen=True)
class _ParsedUrl:
    raw: str
    protocol: str
    hostname: str
    has_userinfo: bool

    @property
    def is_https(self) -> bool:
        return self.protocol == "https:"


def _insufficient_result(explanation: str) -> AnalysisResponse:
    return AnalysisResponse(
        content_type="url",
        risk_level="insufficient_data",
        risk_score=None,
        confidence=None,
        classification="insufficient_data",
        evidence=[],
        limitations=[explanation],
        recommendations=[_INSUFFICIENT_RECOMMENDATION],
        analysis_status="insufficient_data",
    )


def _parse_ipv4_number(value: str) -> int | None:
    if not value:
        return 0
    if value[:2].lower() == "0x":
        digits, base = value[2:], 16
        pattern = r"^[0-9a-fA-F]+$"
    elif len(value) > 1 and value.startswith("0"):
        digits, base = value[1:], 8
        pattern = r"^[0-7]+$"
    else:
        digits, base = value, 10
        pattern = r"^[0-9]+$"
    if not digits:
        return 0 if base == 16 else None
    if not re.fullmatch(pattern, digits, re.ASCII):
        return None
    try:
        return int(digits, base)
    except ValueError:
        return None


def _normalize_whatwg_ipv4(hostname: str) -> tuple[bool, str | None]:
    parts = hostname.split(".")
    if parts and not parts[-1]:
        parts.pop()
    if not parts:
        return False, None

    last_part_is_number = (
        _parse_ipv4_number(parts[-1]) is not None
        or _IPV4_DECIMAL.fullmatch(parts[-1]) is not None
    )
    if not last_part_is_number:
        return False, None
    if len(parts) > 4:
        raise ValueError("invalid IPv4 host")

    numbers = [_parse_ipv4_number(part) for part in parts]
    if any(number is None for number in numbers):
        raise ValueError("invalid IPv4 host")
    if any(number > 255 for number in numbers[:-1]):
        raise ValueError("invalid IPv4 host")

    last_maximum = 256 ** (5 - len(numbers))
    if numbers[-1] >= last_maximum:
        raise ValueError("invalid IPv4 host")

    address = sum(number * 256 ** (3 - index) for index, number in enumerate(numbers[:-1]))
    address += numbers[-1]
    return True, ".".join(
        str((address >> shift) & 255) for shift in (24, 16, 8, 0)
    )


def _normalize_hostname(hostname: str) -> str:
    decoded = unquote(hostname, encoding="utf-8", errors="strict")
    if ":" in decoded:
        if "%" in decoded:
            raise ValueError("IPv6 zone identifiers are unsupported")
        return ipaddress.IPv6Address(decoded).compressed

    decoded = decoded.replace("\u3002", ".").replace("\uff0e", ".").replace("\uff61", ".")
    decoded = unicodedata.normalize("NFKC", decoded).lower()
    is_ipv4, ipv4_host = _normalize_whatwg_ipv4(decoded)
    if is_ipv4:
        return ipv4_host or ""

    if _FORBIDDEN_HOST_CHARACTER.search(decoded):
        raise ValueError("invalid hostname")
    # Reject format controls rather than risk a mismatched contextual IDNA mapping.
    if any(
        unicodedata.category(character) in {"Cc", "Cf", "Cs", "Co", "Cn"}
        for character in decoded
    ):
        raise ValueError("unsupported hostname code point")

    normalized = unicodedata.normalize("NFC", decoded)
    labels = normalized.split(".")
    labels_without_terminal_dot = labels[:-1] if labels[-1] == "" else labels
    if not labels_without_terminal_dot or any(
        not label for label in labels_without_terminal_dot
    ):
        raise ValueError("invalid hostname")
    ascii_labels = []
    for label in labels:
        if not label or label.isascii():
            ascii_labels.append(label)
        else:
            ascii_labels.append("xn--" + label.encode("punycode").decode("ascii"))
    return ".".join(ascii_labels)


def _parse_http_url(value: object) -> _ParsedUrl | AnalysisResponse:
    raw = trim_ecmascript_whitespace(value) if isinstance(value, str) else ""
    if not raw:
        return _insufficient_result("أدخل رابطاً أولاً.")
    if utf16_code_unit_length(raw) > MAX_URL_LENGTH:
        return _insufficient_result("الحد الأقصى لطول الرابط هو 2048 حرفاً.")
    if _ASCII_CONTROL_OR_SPACE.search(raw):
        return _insufficient_result("أزل المسافات أو الأحرف غير المرئية من الرابط.")
    if not _HTTP_PREFIX.match(raw):
        return _insufficient_result("أدخل رابطاً يبدأ بـ https:// أو http://.")

    try:
        # WHATWG treats backslashes as separators for special HTTP(S) URLs.
        parsed = urlsplit(raw.replace("\\", "/"))
        protocol = f"{parsed.scheme.lower()}:"
        if protocol not in {"http:", "https:"}:
            return _insufficient_result("يُسمح بروابط HTTP وHTTPS فقط.")
        hostname = parsed.hostname
        if not hostname:
            return _insufficient_result("صيغة الرابط غير صالحة. راجع العنوان وحاول مجدداً.")
        _ = parsed.port
        normalized_hostname = _normalize_hostname(hostname)
    except (UnicodeError, ValueError):
        return _insufficient_result("صيغة الرابط غير صالحة. راجع العنوان وحاول مجدداً.")

    if not normalized_hostname or (
        "." not in normalized_hostname and ":" not in normalized_hostname
    ):
        return _insufficient_result("لم نتمكن من قراءة اسم النطاق في الرابط.")

    has_userinfo = bool(parsed.username or parsed.password)
    return _ParsedUrl(
        raw=raw,
        protocol=protocol,
        hostname=normalized_hostname,
        has_userinfo=has_userinfo,
    )


def _collect_url_indicators(
    raw: str,
    protocol: str,
    hostname: str,
    has_userinfo: bool,
) -> tuple[list[EvidenceItem], int]:
    host = hostname.lower()
    if host.endswith("."):
        host = host[:-1]

    evidence: list[EvidenceItem] = []
    score = 0

    def add(rule_id: str, points: int, title: str, explanation: str) -> None:
        nonlocal score
        evidence.append(
            EvidenceItem(id=rule_id, title=title, explanation=explanation)
        )
        score += points

    if protocol == "http:":
        add(
            "no-https",
            1,
            "الرابط لا يستخدم HTTPS",
            "الاتصال غير مشفر من طرف المستخدم إلى الموقع؛ وجود HTTPS وحده لا يضمن موثوقية الموقع.",
        )
    raw_parts = raw.split("/")
    raw_authority = raw_parts[2] if len(raw_parts) > 2 else ""
    if has_userinfo or "@" in raw_authority:
        add(
            "userinfo",
            3,
            "معلومات مستخدم مضمنة في العنوان",
            "وجود بيانات قبل علامة @ قد يجعل اسم النطاق الحقيقي أقل وضوحاً؛ اقرأ اسم المضيف بعناية.",
        )
    if _IPV4_HOST.fullmatch(host) or ":" in host:
        add(
            "ip-host",
            3,
            "اسم المضيف عنوان IP مباشر",
            "استخدام عنوان رقمي بدلاً من اسم نطاق مألوف لا يثبت الضرر، لكنه يستحق التحقق من المصدر.",
        )
    if "xn--" in host:
        add(
            "punycode",
            2,
            "اسم نطاق بترميز دولي",
            "Punycode لا يثبت الاحتيال بحد ذاته؛ هو مؤشر مراجعة لأن الأحرف المتشابهة قد تسبب خداعاً بصرياً.",
        )
    if len(host.split(".")) >= 5:
        add(
            "many-subdomains",
            2,
            "عدد كبير من النطاقات الفرعية",
            "كثرة أجزاء النطاق قد تصعّب تمييز اسم الموقع الأساسي.",
        )
    if host in _URL_SHORTENERS:
        add(
            "shortened-url",
            2,
            "خدمة اختصار روابط معروفة",
            "الرابط المختصر يخفي الوجهة النهائية؛ لا تفتحه قبل التحقق من مصدره.",
        )
    if _ENCODED_CHARACTERS.search(raw):
        add(
            "encoded-characters",
            1,
            "أحرف خاصة مرمّزة في العنوان",
            "الترميز قد يجعل بعض أجزاء الرابط أقل وضوحاً عند القراءة.",
        )
    if "\\" in raw:
        add(
            "backslash",
            2,
            "يحتوي الرابط على شرطة مائلة عكسية",
            "الأحرف غير المعتادة قد تجعل قراءة الوجهة المقصودة مربكة.",
        )

    host_text = host[4:] if host.startswith("www.") else host
    brand_mention = next(
        (
            brand
            for brand in _OFFICIAL_BRAND_DOMAINS
            if brand in host_text
            and not any(
                host_text == official_domain
                or host_text.endswith("." + official_domain)
                for official_domain in _OFFICIAL_BRAND_DOMAINS[brand]
            )
        ),
        None,
    )
    if brand_mention:
        add(
            "brand-in-domain",
            3,
            "اسم علامة معروفة ضمن نطاق غير مطابق",
            "قد يظهر اسم علامة تجارية كجزء من نطاق مضلل أو فرعي؛ هذا المؤشر لا يثبت سمعة النطاق ولا انتحال الهوية وحده.",
        )
    if any(word in host for word in ("secure-", "login-", "verify-")):
        add(
            "deceptive-wording",
            1,
            "كلمات توحي بتسجيل الدخول أو التحقق",
            "هذه الكلمات شائعة في الروابط الشرعية أيضاً، لكنها تستحق فحص النطاق كاملاً.",
        )
    if any(ord(character) > 0x7F for character in host):
        add(
            "non-ascii-host",
            2,
            "أحرف غير لاتينية في اسم المضيف",
            "قد يصعب تمييز بعض الأحرف المتشابهة بصرياً؛ تحقق من مصدر الرابط مباشرة.",
        )

    return evidence, score


def analyze_url(value: object) -> AnalysisResponse:
    """Analyze URL text locally without opening it or contacting its host."""
    parsed = _parse_http_url(value)
    if isinstance(parsed, AnalysisResponse):
        return parsed

    evidence, score = _collect_url_indicators(
        parsed.raw,
        parsed.protocol,
        parsed.hostname,
        parsed.has_userinfo,
    )
    risk_level = (
        "high"
        if score >= _RISK_THRESHOLDS["high"]
        else "medium"
        if score >= _RISK_THRESHOLDS["medium"]
        else "low"
    )
    return AnalysisResponse(
        content_type="url",
        risk_level=risk_level,
        risk_score=min(score * 10, 100),
        confidence=None,
        classification=(
            "no_strong_indicators" if risk_level == "low" else "potentially_suspicious"
        ),
        evidence=evidence,
        limitations=_URL_LIMITATIONS.copy(),
        recommendations=_ADVICE[risk_level].copy(),
        analysis_status="completed",
    )
