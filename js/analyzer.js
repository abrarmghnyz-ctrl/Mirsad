(function (root) {
  "use strict";

  const RISK = {
    low: { label: "مؤشرات منخفضة", title: "لم نرصد مؤشرات قوية", symbol: "✓" },
    medium: { label: "مؤشرات متوسطة", title: "توجد نقاط تستحق الانتباه", symbol: "!" },
    high: { label: "مؤشرات مرتفعة", title: "توجد عدة إشارات مقلقة", symbol: "!" }
  };

  const RISK_THRESHOLDS = {
    medium: 3,
    high: 6
  };

  // Arabic letter-only ranges; omit punctuation, marks, digits, and format controls.
  const SUPPORTED_TEXT_PATTERN = /[A-Za-z\u0620-\u063A\u0641-\u064A\u066E-\u066F\u0671-\u06D3\u06D5\u06EE-\u06EF\u06FA-\u06FC\u06FF]/;

  const MESSAGE_RULES = [
    { id: "credential-request", points: 4, pattern: /(?:كلمة\s*المرور|كلمه\s*المرور|رمز\s*(?:التحقق|التفعيل|التوثيق)|كود\s*(?:التحقق|التفعيل)?|verification\s*code|one[\s-]?time\s*password|otp|password)/i, title: "طلب كلمة مرور أو رمز تحقق", explanation: "الجهات الموثوقة لا تطلب منك عادةً مشاركة كلمة المرور أو رمز الاستخدام لمرة واحدة عبر رسالة." },
    { id: "urgency", points: 1, pattern: /(?:فوراً|فورا|عاجل|حالاً|حالا|خلال\s*\d+\s*(?:دقيقة|ساعة)|سيتم\s*(?:إيقاف|تعليق|حظر)|immediately|urgent|act now|within\s+\d+\s+(?:minute|hour))/i, title: "لغة استعجال أو تهديد", explanation: "الضغط لاتخاذ قرار سريع قد يقلل فرصة التحقق من مصدر الرسالة." },
    { id: "prize-or-offer", points: 3, pattern: /(?:فزت|مبروك|جائزة|اربح|ربحت|هدية\s*مجانية|عرض\s*حصري|مكافأة\s*مالية|you(?:'|’)ve won|congratulations|prize|free reward)/i, title: "جائزة أو عرض غير متوقع", explanation: "العروض المفاجئة التي تطلب منك اتخاذ إجراء قد تُستخدم لجذبك إلى مشاركة بيانات أو دفع رسوم." },
    { id: "advance-payment", points: 3, pattern: /(?:رسوم\s*(?:مسبقة|التوصيل|الإفراج)|ادفع\s*(?:الآن|مقدماً|مقدما)|تحويل\s*(?:مبلغ|مالي)|دفعة\s*مسبقة|رسوم\s*لتأكيد|pay\s+(?:a\s+)?fee|advance\s+payment|wire\s+transfer)/i, title: "طلب دفع أو تحويل مسبق", explanation: "طلب المال مقدماً للحصول على جائزة أو خدمة غير متوقعة يستحق التحقق من الجهة عبر قناة مستقلة." },
    { id: "personal-information", points: 2, pattern: /(?:رقم\s*(?:الهوية|البطاقة|الحساب)|بياناتك\s*(?:الشخصية|البنكية)|أدخل\s*(?:بيانات|رقم|معلومات)|تأكيد\s*(?:هويتك|بياناتك)|personal\s+information|bank\s+details)/i, title: "طلب معلومات شخصية أو مالية", explanation: "مشاركة بيانات شخصية أو مالية عبر رابط أو محادثة غير متوقعة قد تعرّض خصوصيتك للخطر." },
    { id: "short-link", points: 2, pattern: /(?:https?:\/\/)?(?:bit\.ly|t\.co|tinyurl\.com|short\.example)\b/i, title: "رابط مختصر", explanation: "الرابط المختصر يخفي الوجهة النهائية؛ تحقق من المصدر ولا تفتحه لمجرد وروده في الرسالة." },
    { id: "impersonation", points: 2, pattern: /(?:البنك|المصرف|وزارة|الجهة\s*الحكومية|الدعم\s*الفني|شركة\s*الشحن|حسابك\s*الرسمي|bank|government|support\s+team|delivery\s+company)/i, title: "الإيحاء بتمثيل جهة موثوقة", explanation: "ذكر اسم جهة معروفة لا يثبت أن الرسالة صادرة عنها؛ تحقق من خلال تطبيقها أو وسيلة اتصال رسمية مستقلة." }
  ];

  const URL_SHORTENERS = new Set(["bit.ly", "t.co", "tinyurl.com", "is.gd", "ow.ly", "short.example"]);
  const OFFICIAL_BRAND_DOMAINS = {
    paypal: ["paypal.com"],
    microsoft: ["microsoft.com", "microsoftonline.com", "office.com", "live.com", "windows.com"],
    apple: ["apple.com"],
    amazon: ["amazon.com"],
    google: ["google.com"],
    netflix: ["netflix.com"],
    whatsapp: ["whatsapp.com"],
    facebook: ["facebook.com", "fb.com"],
    instagram: ["instagram.com"]
  };
  const ADVICE = {
    high: [
      "لا تضغط على أي رابط ولا ترسل بيانات أو أموالاً.",
      "تحقق من الجهة عبر تطبيقها الرسمي أو رقم موثوق حصلت عليه من مصدر مستقل، لا من الرسالة نفسها.",
      "إذا شاركت بياناتك بالفعل، تواصل فوراً مع الجهة المعنية لتأمين حسابك."
    ],
    medium: [
      "توقف وتحقق من المرسل عبر قناة اتصال مستقلة قبل الرد أو الدفع.",
      "لا تشارك كلمات المرور أو رموز التحقق أو البيانات المالية.",
      "تجاهل الروابط غير المتوقعة حتى تتأكد من وجهتها ومصدرها."
    ],
    low: [
      "لم تظهر مؤشرات قوية وفق القواعد الحالية، لكن ذلك لا يثبت أن المحتوى آمن.",
      "تحقق من هوية المرسل ومصدر الرابط قبل مشاركة أي معلومات أو اتخاذ إجراء."
    ]
  };

  function makeResult(contentType, score, indicators) {
    const level = score >= RISK_THRESHOLDS.high
      ? "high"
      : score >= RISK_THRESHOLDS.medium
        ? "medium"
        : "low";
    const classification = level === "low"
      ? "no_strong_indicators"
      : "potentially_suspicious";
    const evidence = indicators.map(function (item) {
      return {
        id: item.id,
        title: item.title,
        explanation: item.explanation
      };
    });
    const limitations = [
      "يقوم التحليل بقواعد محلية ولا يثبت سلامة المحتوى أو الاحتيال.",
      contentType === "text"
        ? "قد تفوت القواعد رسائل مصاغة بطرق غير متوقعة وقد تنتج مؤشرات خاطئة."
        : "لا يتحقق التحليل من تسجيل النطاق أو سمعته أو محتواه؛ الرابط لا يُفتح ولا يُحمّل."
    ];
    return {
      content_type: contentType,
      risk_level: level,
      risk_score: Math.min(score * 10, 100),
      confidence: null,
      classification: classification,
      evidence: evidence,
      limitations: limitations,
      recommendations: ADVICE[level],
      analysis_status: "completed",
      level: level,
      label: RISK[level].label,
      title: RISK[level].title,
      score: score,
      indicators: indicators,
      advice: ADVICE[level],
      disclaimer: "هذا فحص إرشادي يعتمد على قواعد نصية محلية، وليس حكماً قاطعاً. قد توجد رسائل احتيالية لا تكتشفها القواعد، كما أن التنبيه لا يثبت وحده وقوع احتيال."
    };
  }

  function makeInsufficientResult(contentType, explanation) {
    return {
      content_type: contentType,
      risk_level: "insufficient_data",
      risk_score: null,
      confidence: null,
      classification: "insufficient_data",
      evidence: [],
      limitations: [explanation],
      recommendations: ["تحقق من اكتمال البيانات وأدخل محتوى واضحاً قبل إعادة التحليل."],
      analysis_status: "insufficient_data",
      level: "insufficient_data",
      label: "بيانات غير كافية",
      title: "تعذر إنتاج تقييم موثوق",
      score: null,
      indicators: [],
      advice: ["تحقق من اكتمال البيانات وأدخل محتوى واضحاً قبل إعادة التحليل."],
      disclaimer: "لم تتوفر بيانات كافية لإجراء تقييم ذي معنى. لا يصف هذا التصنيف المحتوى بأنه آمن أو احتيالي."
    };
  }

  function analyzeMessage(value) {
    const text = typeof value === "string" ? value.trim() : "";
    if (!text) return makeInsufficientResult("text", "أدخل نص الرسالة أولاً.");
    if (text.length > 5000) return makeInsufficientResult("text", "الحد الأقصى لطول الرسالة هو 5000 حرف.");
    if (!SUPPORTED_TEXT_PATTERN.test(text)) return makeInsufficientResult("text", "المحتوى لا يحتوي على نص عربي أو إنجليزي يمكن للمحلل قراءته.");

    const indicators = [];
    let score = 0;
    MESSAGE_RULES.forEach(function (rule) {
      if (rule.pattern.test(text)) {
        score += rule.points;
        indicators.push({ id: rule.id, title: rule.title, explanation: rule.explanation });
      }
    });
    return makeResult("text", score, indicators);
  }

  function parseHttpUrl(value) {
    const raw = typeof value === "string" ? value.trim() : "";
    if (!raw) return makeInsufficientResult("url", "أدخل رابطاً أولاً.");
    if (raw.length > 2048) return makeInsufficientResult("url", "الحد الأقصى لطول الرابط هو 2048 حرفاً.");
    if (/[\u0000-\u0020\u007f]/.test(raw)) return makeInsufficientResult("url", "أزل المسافات أو الأحرف غير المرئية من الرابط.");
    if (!/^https?:\/\//i.test(raw)) return makeInsufficientResult("url", "أدخل رابطاً يبدأ بـ https:// أو http://.");
    let parsed;
    try {
      parsed = new URL(raw);
    } catch (error) {
      return makeInsufficientResult("url", "صيغة الرابط غير صالحة. راجع العنوان وحاول مجدداً.");
    }
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return makeInsufficientResult("url", "يُسمح بروابط HTTP وHTTPS فقط.");
    const isBracketedIpv6 = parsed.hostname.startsWith("[") && parsed.hostname.endsWith("]");
    if (!parsed.hostname || (!parsed.hostname.includes(".") && !isBracketedIpv6)) {
      return makeInsufficientResult("url", "لم نتمكن من قراءة اسم النطاق في الرابط.");
    }
    if (isBracketedIpv6 && parsed.hostname.includes("%")) {
      return makeInsufficientResult("url", "صيغة الرابط غير صالحة. راجع العنوان وحاول مجدداً.");
    }
    return { raw: raw, parsed: parsed };
  }

  function analyzeUrl(value) {
    const parsedResult = parseHttpUrl(value);
    if (parsedResult.analysis_status === "insufficient_data") return parsedResult;

    const raw = parsedResult.raw;
    const parsed = parsedResult.parsed;
    const host = parsed.hostname.toLowerCase().replace(/\.$/, "");
    const indicators = [];
    let score = 0;
    function add(id, points, title, explanation) {
      indicators.push({ id: id, title: title, explanation: explanation });
      score += points;
    }

    if (parsed.protocol === "http:") add("no-https", 1, "الرابط لا يستخدم HTTPS", "الاتصال غير مشفر من طرف المستخدم إلى الموقع؛ وجود HTTPS وحده لا يضمن موثوقية الموقع.");
    if (parsed.username || parsed.password || /@/.test(raw.split("/")[2] || "")) {
      add("userinfo", 3, "معلومات مستخدم مضمنة في العنوان", "وجود بيانات قبل علامة @ قد يجعل اسم النطاق الحقيقي أقل وضوحاً؛ اقرأ اسم المضيف بعناية.");
    }
    if (/^(?:\d{1,3}\.){3}\d{1,3}$/.test(host) || /^\[[0-9a-f:.]+\]$/i.test(host)) add("ip-host", 3, "اسم المضيف عنوان IP مباشر", "استخدام عنوان رقمي بدلاً من اسم نطاق مألوف لا يثبت الضرر، لكنه يستحق التحقق من المصدر.");
    if (host.indexOf("xn--") !== -1) add("punycode", 2, "اسم نطاق بترميز دولي", "Punycode لا يثبت الاحتيال بحد ذاته؛ هو مؤشر مراجعة لأن الأحرف المتشابهة قد تسبب خداعاً بصرياً.");
    const labels = host.split(".");
    if (labels.length >= 5) add("many-subdomains", 2, "عدد كبير من النطاقات الفرعية", "كثرة أجزاء النطاق قد تصعّب تمييز اسم الموقع الأساسي.");
    if (URL_SHORTENERS.has(host)) add("shortened-url", 2, "خدمة اختصار روابط معروفة", "الرابط المختصر يخفي الوجهة النهائية؛ لا تفتحه قبل التحقق من مصدره.");
    if (/%(?:2e|2f|40|5c)/i.test(raw)) add("encoded-characters", 1, "أحرف خاصة مرمّزة في العنوان", "الترميز قد يجعل بعض أجزاء الرابط أقل وضوحاً عند القراءة.");
    if (/[\\]/.test(raw)) add("backslash", 2, "يحتوي الرابط على شرطة مائلة عكسية", "الأحرف غير المعتادة قد تجعل قراءة الوجهة المقصودة مربكة.");

    const hostText = host.replace(/^www\./, "");
    const brandMention = Object.keys(OFFICIAL_BRAND_DOMAINS).find(function (brand) {
      if (!hostText.includes(brand)) return false;
      const officialDomains = OFFICIAL_BRAND_DOMAINS[brand];
      const isOfficialDomain = officialDomains.some(function (officialDomain) {
        return hostText === officialDomain || hostText.endsWith("." + officialDomain);
      });
      return !isOfficialDomain;
    });
    if (brandMention) add("brand-in-domain", 3, "اسم علامة معروفة ضمن نطاق غير مطابق", "قد يظهر اسم علامة تجارية كجزء من نطاق مضلل أو فرعي؛ هذا المؤشر لا يثبت سمعة النطاق ولا انتحال الهوية وحده.");
    if (host.indexOf("secure-") !== -1 || host.indexOf("login-") !== -1 || host.indexOf("verify-") !== -1) {
      add("deceptive-wording", 1, "كلمات توحي بتسجيل الدخول أو التحقق", "هذه الكلمات شائعة في الروابط الشرعية أيضاً، لكنها تستحق فحص النطاق كاملاً.");
    }
    if (/[^\x00-\x7F]/.test(host)) add("non-ascii-host", 2, "أحرف غير لاتينية في اسم المضيف", "قد يصعب تمييز بعض الأحرف المتشابهة بصرياً؛ تحقق من مصدر الرابط مباشرة.");
    return makeResult("url", score, indicators);
  }

  const api = {
    analyzeMessage: analyzeMessage,
    analyzeUrl: analyzeUrl
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.MirsadAnalyzer = api;
  }
}(typeof window !== "undefined" ? window : globalThis));
