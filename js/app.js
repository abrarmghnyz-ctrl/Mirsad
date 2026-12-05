(function () {
  "use strict";

  const messageInput = document.getElementById("message-input");
  const urlInput = document.getElementById("url-input");
  const messageError = document.getElementById("message-error");
  const urlError = document.getElementById("url-error");
  const imageError = document.getElementById("image-error");
  const messageResult = document.getElementById("message-result");
  const urlResult = document.getElementById("url-result");
  const imageResult = document.getElementById("image-result");
  const messageForm = document.getElementById("message-form");
  const urlForm = document.getElementById("url-form");
  const imageForm = document.getElementById("image-form");
  const imageInput = document.getElementById("image-input");
  const imageDisplayName = document.getElementById("image-file-name");
  const analyzeMessageButton = document.getElementById("analyze-message");
  const analyzeUrlButton = document.getElementById("analyze-url");
  const analyzeImageButton = document.getElementById("analyze-image");
  const messageCount = document.getElementById("message-count");
  const urlCount = document.getElementById("url-count");
  let imageAnalysisPending = false;

  const evidenceCopy = {
    "credential-request": {
      title: "طلب كلمة مرور أو رمز تحقق",
      explanation: "مشاركة كلمة المرور أو رمز التحقق قد تتيح للآخرين الدخول إلى حسابك؛ لا ترسله عبر الرسائل."
    },
    urgency: {
      title: "استعجال أو تهديد",
      explanation: "الضغط لاتخاذ قرار سريع قد يدفعك للتصرف قبل التأكد من هوية المرسل."
    },
    "prize-or-offer": {
      title: "جائزة أو عرض غير متوقع",
      explanation: "قد يكون العرض المفاجئ وسيلة لدفعك لمشاركة بياناتك أو دفع مال؛ تحقق من الجهة أولاً."
    },
    "advance-payment": {
      title: "طلب دفع أو تحويل مسبق",
      explanation: "طلب المال مقدماً مقابل جائزة أو خدمة غير متوقعة يستحق التحقق من الجهة مباشرة."
    },
    "personal-information": {
      title: "طلب معلومات شخصية أو مالية",
      explanation: "إرسال بياناتك إلى جهة غير معروفة قد يعرّض خصوصيتك أو أموالك للخطر."
    },
    "short-link": {
      title: "رابط مختصر يخفي وجهته",
      explanation: "لا يظهر الرابط المختصر الصفحة التي سيفتحها؛ تأكد من مصدره قبل فتحه."
    },
    impersonation: {
      title: "الرسالة توحي بأنها من جهة معروفة",
      explanation: "ذكر اسم جهة معروفة لا يثبت أنها أرسلت الرسالة؛ تواصل معها عبر تطبيقها أو رقمها الرسمي."
    },
    "no-https": {
      title: "الاتصال بالموقع غير محمي",
      explanation: "قد يتمكن آخرون من الاطلاع على البيانات المتبادلة؛ لا تدخل معلومات شخصية. هذا وحده لا يثبت أن الموقع احتيالي."
    },
    userinfo: {
      title: "معلومات مضافة داخل الرابط",
      explanation: "قد تجعل المعلومات قبل علامة @ اسم الموقع الحقيقي أقل وضوحاً؛ تأكد من اسم الموقع قبل فتحه."
    },
    "ip-host": {
      title: "الرابط يستخدم أرقاماً بدل اسم الموقع",
      explanation: "استخدام عنوان رقمي لا يثبت أن الموقع ضار، لكنه يستحق التحقق من مصدر الرابط."
    },
    punycode: {
      title: "صيغة لكتابة اسم الموقع قد تخفي تشابه الحروف",
      explanation: "قد تبدو بعض أحرف اسم الموقع متشابهة ويصعب تمييزها؛ تحقق من الرابط عبر مصدر موثوق. هذا لا يثبت الاحتيال."
    },
    "many-subdomains": {
      title: "أجزاء كثيرة في عنوان الموقع",
      explanation: "قد تجعل هذه الأجزاء معرفة الموقع الأساسي أصعب؛ راجع اسم الموقع كاملاً قبل فتح الرابط."
    },
    "shortened-url": {
      title: "رابط مختصر يخفي وجهته",
      explanation: "لا يوضح الرابط المختصر الصفحة التي سيفتحها؛ تحقق من الجهة التي أرسلته قبل فتحه."
    },
    "encoded-characters": {
      title: "رموز تجعل قراءة الرابط أصعب",
      explanation: "قد تخفي بعض الرموز تفاصيل العنوان؛ لا تفتح الرابط إذا لم تكن واثقاً من مصدره."
    },
    backslash: {
      title: "علامة غير معتادة في الرابط",
      explanation: "قد يصعّب هذا الرمز معرفة الصفحة التي سيفتحها الرابط؛ تحقق من مصدره أولاً."
    },
    "brand-in-domain": {
      title: "اسم علامة معروفة ضمن عنوان موقع مختلف",
      explanation: "ظهور اسم العلامة في العنوان لا يعني أن الموقع تابع لها؛ استخدم موقعها أو تطبيقها الرسمي."
    },
    "deceptive-wording": {
      title: "كلمات توحي بتسجيل الدخول أو التحقق",
      explanation: "قد تظهر هذه الكلمات في روابط عادية أيضاً؛ تحقق من اسم الموقع والجهة المرسلة."
    },
    "non-ascii-host": {
      title: "أحرف غير مألوفة في اسم الموقع",
      explanation: "قد تبدو بعض الأحرف مثل أحرف أخرى؛ تأكد من العنوان عبر الموقع أو التطبيق الرسمي."
    }
  };

  const reportTextCopy = {
    "لا تضغط على أي رابط ولا ترسل بيانات أو أموالاً.": "لا تفتح الروابط ولا ترسل بياناتك أو أموالك.",
    "تحقق من الجهة عبر تطبيقها الرسمي أو رقم موثوق حصلت عليه من مصدر مستقل، لا من الرسالة نفسها.": "تواصل مع الجهة من تطبيقها الرسمي أو من رقم وجدته بنفسك، لا من الرسالة.",
    "إذا شاركت بياناتك بالفعل، تواصل فوراً مع الجهة المعنية لتأمين حسابك.": "إذا أرسلت بياناتك، فاتصل بالجهة الرسمية فوراً لحماية حسابك.",
    "توقف وتحقق من المرسل عبر قناة اتصال مستقلة قبل الرد أو الدفع.": "تحقق من هوية المرسل باستخدام تطبيق أو رقم رسمي عثرت عليه بنفسك، قبل الرد أو الدفع.",
    "لم تظهر مؤشرات قوية وفق القواعد الحالية، لكن ذلك لا يثبت أن المحتوى آمن.": "لم تظهر علامات مقلقة مما يفحصه النظام، لكن هذا لا يضمن سلامة المحتوى.",
    "تحقق من هوية المرسل ومصدر الرابط قبل مشاركة أي معلومات أو اتخاذ إجراء.": "تأكد من هوية المرسل ومصدر الرابط قبل مشاركة معلوماتك أو اتخاذ خطوة.",
    "تحقق من المصدر عبر قناة مستقلة.": "تأكد من المصدر باستخدام تطبيق أو رقم رسمي عثرت عليه بنفسك.",
    "تحقق من اكتمال البيانات وأدخل محتوى واضحاً قبل إعادة التحليل.": "تأكد من إدخال محتوى كامل وواضح، ثم حاول الفحص مجدداً.",
    "يقوم التحليل بقواعد محلية ولا يثبت سلامة المحتوى أو الاحتيال.": "يعتمد الفحص على علامات محددة، ولا يؤكد أن المحتوى آمن أو احتيالي.",
    "قد تفوت القواعد رسائل مصاغة بطرق غير متوقعة وقد تنتج مؤشرات خاطئة.": "قد لا يلاحظ الفحص بعض الأساليب، وقد ينبه إلى محتوى غير ضار.",
    "لا يتحقق التحليل من تسجيل النطاق أو سمعته أو محتواه؛ الرابط لا يُفتح ولا يُحمّل.": "لا نفتح الرابط أو نزور الموقع؛ لذلك لا نتحقق من محتواه أو سمعته.",
    "تعذر تحديد النص بوصفه عربياً أو إنجليزياً بدرجة موثوقة.": "لم نتمكن من التأكد أن النص مفهوم بالعربية أو الإنجليزية.",
    "صيغة الرابط غير صالحة.": "تعذر قراءة الرابط بصيغته الحالية؛ راجع العنوان وحاول مجدداً.",
    "No meaningful text was extracted from the image.": "لم نعثر على نص واضح يمكن قراءته في الصورة.",
    "Extracted text exceeds the 5000 UTF-16 code-unit text-analysis limit.": "النص المقروء من الصورة أطول من الحد المسموح لفحص النص."
  };

  function formatReportText(text) {
    return Object.prototype.hasOwnProperty.call(reportTextCopy, text)
      ? reportTextCopy[text]
      : text;
  }

  function decodeEvidenceText(text) {
    const namedEntities = {
      amp: "&",
      apos: "'",
      gt: ">",
      lt: "<",
      nbsp: "\u00a0",
      quot: "\""
    };
    return text.replace(/&(#(?:x[0-9a-f]{1,6}|[0-9]{1,7})|amp|apos|gt|lt|nbsp|quot);/gi, function (entity, reference) {
      if (reference.charAt(0) !== "#") {
        return namedEntities[reference.toLowerCase()];
      }

      const isHex = /^#x/i.test(reference);
      const digits = reference.slice(isHex ? 2 : 1);
      let codePoint = parseInt(digits, isHex ? 16 : 10);
      // Older reports omitted the x prefix from hexadecimal Arabic code points.
      if (!isHex && /^[0-9]{3}$/.test(digits)) {
        const legacyArabicCodePoint = parseInt(digits, 16);
        if (legacyArabicCodePoint >= 0x600 && legacyArabicCodePoint <= 0x6ff) {
          codePoint = legacyArabicCodePoint;
        }
      }
      if (codePoint === 0
        || codePoint > 0x10ffff
        || (codePoint >= 0xd800 && codePoint <= 0xdfff)) {
        return entity;
      }
      return String.fromCodePoint(codePoint);
    });
  }

  function createElement(tagName, className, text) {
    const element = document.createElement(tagName);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  }

  function appendList(section, heading, items, className) {
    const block = createElement("section", "result-section");
    block.appendChild(createElement("h4", "", heading));
    const list = createElement("ul", className);
    items.forEach(function (item) {
      const row = createElement("li");
      if (item && typeof item === "object") {
        const copy = typeof item.id === "string" ? evidenceCopy[item.id] : null;
        row.appendChild(createElement(
          "strong",
          "",
          decodeEvidenceText((copy ? copy.title : item.title) + ": ")
        ));
        row.appendChild(document.createTextNode(
          decodeEvidenceText(copy ? copy.explanation : item.explanation)
        ));
      } else {
        row.textContent = formatReportText(item);
      }
      list.appendChild(row);
    });
    block.appendChild(list);
    section.appendChild(block);
  }

  function renderResult(container, result, inputType, submittedInput) {
    const resultType = result.content_type === "text"
      ? "message"
      : result.content_type === "url" ? "url" : inputType;
    const reportedRiskLevel = ["low", "medium", "high", "insufficient_data"].includes(result.risk_level)
      ? result.risk_level
      : "insufficient_data";
    const isInsufficient = result.analysis_status === "insufficient_data"
      || reportedRiskLevel === "insufficient_data";
    const riskLevel = isInsufficient ? "insufficient_data" : reportedRiskLevel;
    const titles = {
      low: "لم تظهر علامات مقلقة",
      medium: "هناك علامات تستحق الانتباه",
      high: "هناك علامات تستحق الحذر",
      insufficient_data: resultType === "message"
        ? "لا تتوفر معلومات كافية لتقييم هذه الرسالة"
        : "لا تتوفر معلومات كافية لتقييم هذا الرابط"
    };
    const labels = {
      low: "منخفض",
      medium: "متوسط",
      high: "مرتفع",
      insufficient_data: "لا تكفي البيانات"
    };
    const hasValidRiskScore = Number.isInteger(result.risk_score)
      && result.risk_score >= 0
      && result.risk_score <= 100;
    const evidence = !isInsufficient && Array.isArray(result.evidence) ? result.evidence : [];
    const recommendations = Array.isArray(result.recommendations) ? result.recommendations : [];
    const limitations = Array.isArray(result.limitations) ? result.limitations : [];
    const sourceBadge = document.getElementById(
      resultType === "message" ? "message-source" : "url-source"
    );

    if (sourceBadge) sourceBadge.textContent = "فحص إرشادي";

    const card = createElement("article", "result-card risk-" + riskLevel);
    const outcome = createElement("section", "result-section result-outcome");
    outcome.appendChild(createElement("h4", "", "النتيجة"));
    const top = createElement("div", "result-top");
    const icon = createElement(
      "span",
      "risk-mark",
      riskLevel === "low" ? "✓" : riskLevel === "insufficient_data" ? "?" : "!"
    );
    icon.setAttribute("aria-hidden", "true");
    const heading = createElement("div");
    heading.appendChild(createElement("h4", "result-title", titles[riskLevel]));
    heading.appendChild(createElement("p", "result-subtitle", resultType === "message" ? "فحص الرسالة" : "فحص الرابط"));
    top.appendChild(icon);
    top.appendChild(heading);
    outcome.appendChild(top);

    if (resultType === "url" && typeof submittedInput === "string") {
      const submittedUrl = createElement("div", "submitted-url-section");
      submittedUrl.appendChild(createElement("strong", "", "الرابط الذي تم فحصه: "));
      const value = createElement("p", "submitted-url", submittedInput);
      value.dir = "ltr";
      submittedUrl.appendChild(value);
      outcome.appendChild(submittedUrl);
    }

    const outcomeText = isInsufficient
      ? "لا تتوفر معلومات كافية لتقييم "
        + (resultType === "message" ? "الرسالة" : "الرابط")
        + " بطريقة موثوقة. "
        + formatReportText(limitations[0] || "لم تتوفر تفاصيل تشرح سبب تعذر الفحص.")
        + (hasValidRiskScore ? "" : " لذلك لا تظهر درجة لهذا الفحص.")
      : riskLevel === "low"
        ? "لم تظهر علامات مقلقة مما يفحصه النظام، لكن هذا لا يضمن أن المحتوى آمن."
        : "ظهرت علامات تستحق المراجعة، لكنها لا تثبت وحدها أن المحتوى احتيالي.";
    outcome.appendChild(createElement("p", "result-outcome-text", outcomeText));
    card.appendChild(outcome);

    const riskSummary = createElement("section", "result-section risk-summary");
    riskSummary.appendChild(createElement("h4", "", "مستوى المخاطر والدرجة"));
    riskSummary.appendChild(createElement(
      "span",
      "risk-label",
      "مستوى المخاطر: " + labels[riskLevel]
    ));
      if (hasValidRiskScore) {
        riskSummary.appendChild(createElement(
          "p",
          "risk-score",
          "مؤشر المخاطر: " + result.risk_score + " / 100"
        ));
      riskSummary.appendChild(createElement(
        "p",
        "risk-score-note",
        "هذا مؤشر للمراجعة، وليس نسبة لاحتمال الاحتيال."
      ));
    }
    card.appendChild(riskSummary);

    appendList(
      card,
      "ما العلامات التي ظهرت؟ ولماذا تهم؟",
      evidence.length
        ? evidence
        : [isInsufficient
            ? "لا تتوفر معلومات كافية لعرض علامات."
            : "لم تظهر علامات مقلقة مما يفحصه النظام حالياً."],
      "indicator-list"
    );

    appendList(
      card,
      "ما الخطوة المناسبة؟",
      recommendations.length
        ? recommendations
        : ["تحقق من المصدر عبر تطبيق أو رقم رسمي وجدته بنفسك قبل اتخاذ أي إجراء."],
      "advice-list"
    );
    appendList(
      card,
      "ما الذي قد لا يكشفه هذا الفحص؟",
      limitations.length
        ? limitations
        : ["لم تتوفر تفاصيل إضافية عن حدود هذا الفحص."],
      "advice-list"
    );

    container.replaceChildren(card);
  }

  function setError(element, message, resultSlot) {
    element.textContent = message;
    element.hidden = !message;
    resultSlot.replaceChildren();
  }

  function isValidHttpUrlSyntax(value) {
    const raw = value.trim();
    if (!raw
      || /[\u0000-\u0020\u007f]/.test(raw)
      || !/^https?:\/\//i.test(raw)) return false;

    let parsed;
    try {
      parsed = new URL(raw.replace(/\\/g, "/"));
    } catch (_error) {
      return false;
    }

    if ((parsed.protocol !== "http:" && parsed.protocol !== "https:")
      || !parsed.hostname) return false;
    if (parsed.hostname.startsWith("[") && parsed.hostname.endsWith("]")) {
      return parsed.hostname.includes(":");
    }

    const hostname = parsed.hostname.endsWith(".")
      ? parsed.hostname.slice(0, -1)
      : parsed.hostname;
    return hostname.includes(".")
      && hostname.split(".").every(function (label) { return label.length > 0; });
  }

  function showLoading(button, isLoading) {
    button.disabled = isLoading;
    button.setAttribute("aria-busy", String(isLoading));
    const label = button.querySelector("span");
    label.textContent = isLoading
      ? "جارٍ التحليل..."
      : button.id === "analyze-message"
        ? "حلّل الرسالة"
        : button.id === "analyze-image" ? "حلّل الصورة" : "حلّل الرابط";
  }

  function getApiErrorMessage(error, type) {
    if (error && error.code === "network_error") {
      return "تعذّر الاتصال بخادم التحليل. تحقق من تشغيله ثم حاول مجدداً.";
    }
    if (error && error.code === "http_error" && error.status === 422) {
      return type === "message"
        ? "لم يقبل الخادم الرسالة. تأكد من إدخال نص ضمن الحد المسموح."
        : "لم يقبل الخادم الرابط. تأكد من إدخال رابط ضمن الحد المسموح.";
    }
    if (error && error.code === "http_error") {
      return "تعذّر إكمال التحليل على الخادم. حاول مرة أخرى لاحقاً.";
    }
    if (error && (error.code === "invalid_json" || error.code === "invalid_response")) {
      return "وصل رد غير صالح من خدمة التحليل. حاول مرة أخرى لاحقاً.";
    }
    return "حدث خطأ أثناء تحليل المحتوى. حاول مرة أخرى.";
  }

  async function analyze(input, errorElement, resultSlot, button, type) {
    if (button.disabled) return;
    const raw = input.value;
    if (type === "message" && !raw.trim()) {
      setError(errorElement, "يرجى إدخال نص الرسالة قبل التحليل.", resultSlot);
      input.focus();
      return;
    }
    if (type === "message" && raw.trim().length > 5000) {
      setError(errorElement, "الحد الأقصى لطول الرسالة هو 5000 حرف.", resultSlot);
      input.focus();
      return;
    }
    if (type === "url") {
      if (!raw.trim()) {
        setError(errorElement, "يرجى إدخال رابط قبل التحليل.", resultSlot);
        input.focus();
        return;
      }
      if (raw.trim().length > 2048) {
        setError(errorElement, "الحد الأقصى لطول الرابط هو 2048 حرفاً.", resultSlot);
        input.focus();
        return;
      }
      if (!isValidHttpUrlSyntax(raw)) {
        setError(errorElement, "الرابط غير صالح، يرجى التحقق من صياغته.", resultSlot);
        input.focus();
        return;
      }
    }
    setError(errorElement, "", resultSlot);
    showLoading(button, true);
    try {
      const result = type === "message"
        ? await window.MirsadApiClient.analyzeText(raw)
        : await window.MirsadApiClient.analyzeUrl(raw);
      renderResult(resultSlot, result, type, type === "url" ? raw : null);
    } catch (error) {
      setError(errorElement, getApiErrorMessage(error, type), resultSlot);
    } finally {
      showLoading(button, false);
    }
  }

  function renderImageResult(container, result) {
    const isInsufficient = result.analysis_status === "insufficient_data";
    const statusLabels = {
      completed: "تمت قراءة النص الظاهر",
      no_text: "لم يُعثر على نص واضح"
    };
    const analysisLabels = {
      completed: "اكتمل فحص النص",
      insufficient_data: "لم نتمكن من تقييم النص بشكل موثوق"
    };
    const detailTranslations = {
      "No meaningful text was extracted from the image.": "لم نعثر على نص واضح يمكن قراءته في الصورة.",
      "Extracted text exceeds the 5000 UTF-16 code-unit text-analysis limit.": "النص المقروء من الصورة أطول من الحد المسموح لفحص النص."
    };
    const rawDetail = typeof result.analysis_status_detail === "string"
      ? result.analysis_status_detail.trim()
      : "";
    const statusDetail = rawDetail
      ? detailTranslations[rawDetail] || "لم تتوفر تفاصيل تشرح سبب عدم اكتمال الفحص."
      : "لم ترد تفاصيل عن سبب عدم اكتمال الفحص.";
    const hasExtractedText = typeof result.extracted_text === "string"
      && result.extracted_text.length > 0;
    const imageOutcome = result.ocr_status === "no_text"
      ? "لم نتمكن من قراءة نص واضح في الصورة، لذلك لا توجد نتيجة لفحص النص."
      : result.text_analysis
        ? "قرأنا نصاً من الصورة، وتظهر نتيجة فحصه أدناه."
        : isInsufficient
          ? "قرأنا النص، لكن لم تتوفر معلومات كافية لتقييمه."
          : "قرأنا النص الظاهر في الصورة.";
    const statusLabel = statusLabels[result.ocr_status] || "لم تتحدد حالة قراءة النص";
    const analysisLabel = analysisLabels[result.analysis_status] || "لم تتحدد نتيجة فحص النص";
    const card = createElement(
      "article",
      "result-card image-result-card" + (isInsufficient ? " risk-insufficient_data" : "")
    );

    const top = createElement("div", "result-top");
    top.appendChild(createElement(
      "span",
      "risk-mark",
      isInsufficient ? "?" : "✓"
    ));
    const heading = createElement("div");
    heading.appendChild(createElement("h4", "result-title", "نتيجة قراءة النص في الصورة"));
    heading.appendChild(createElement(
      "p",
      "result-subtitle",
      "يعتمد هذا الفحص على النص المقروء، ولا يقيّم الصورة كاملةً."
    ));
    top.appendChild(heading);
    top.appendChild(createElement(
      "span",
      "risk-label",
      statusLabel
    ));
    card.appendChild(top);
    card.appendChild(createElement("p", "result-outcome-text", imageOutcome));

    appendList(
      card,
      "حالة الفحص",
      [
        "قراءة النص: " + statusLabel,
        "فحص النص: " + analysisLabel
      ],
      "advice-list"
    );

    if (isInsufficient && !result.text_analysis) {
      appendList(
        card,
        "سبب عدم اكتمال التحليل",
        [statusDetail],
        "advice-list"
      );
    }

    if (typeof result.extracted_text === "string") {
      const extracted = createElement("section", "result-section");
      extracted.appendChild(createElement("h4", "", "النص المقروء من الصورة"));
      const text = createElement(
        "p",
        "ocr-extracted-text",
        hasExtractedText ? result.extracted_text : "لم نتمكن من قراءة نص واضح."
      );
      text.style.whiteSpace = "pre-wrap";
      extracted.appendChild(text);
      card.appendChild(extracted);
    }

    if (result.text_analysis) {
      const textAnalysisSlot = createElement("div", "image-text-analysis");
      card.appendChild(textAnalysisSlot);
      renderResult(textAnalysisSlot, result.text_analysis, "message", null);
    } else if (isInsufficient) {
      appendList(
        card,
        "ما الخطوة المناسبة؟",
        [result.ocr_status === "no_text"
          ? "اختر صورة أوضح تحتوي على نص مقروء."
          : "أعد الفحص بصورة تحتوي على نص واضح وأقصر."],
        "advice-list"
      );
    }

    appendList(
      card,
      "ما الذي لا يشمله فحص الصورة؟",
      ["يقتصر الفحص على النص الظاهر الذي أمكن قراءته؛ ولا يقيّم بقية الصورة أو الشعارات أو مصدرها."],
      "advice-list"
    );

    container.replaceChildren(card);
  }

  function getImageApiErrorMessage(error) {
    if (error && error.code === "network_error") {
      return "تعذّر الاتصال بخادم التحليل. تحقق من تشغيله ثم حاول مجدداً.";
    }
    if (error && error.code === "http_error" && error.status === 413) {
      return "حجم الصورة يتجاوز الحد المسموح البالغ 10 ميغابايت.";
    }
    if (error && error.code === "http_error" && error.status === 415) {
      return "صيغة الصورة غير مدعومة. استخدم PNG أو JPG أو WebP أو BMP أو TIFF أو GIF أو AVIF.";
    }
    if (error && error.code === "http_error" && error.status === 422) {
      return "الصورة غير صالحة أو تالف محتواها. اختر ملف صورة آخر.";
    }
    if (error && error.code === "http_error") {
      return "تعذّرت قراءة النص من الصورة بسبب مشكلة تقنية. يرجى المحاولة مرة أخرى بصورة مختلفة أو لاحقاً.";
    }
    if (error && (error.code === "invalid_json" || error.code === "invalid_response")) {
      return "وصل رد غير صالح من خدمة تحليل الصور. حاول مرة أخرى لاحقاً.";
    }
    if (error && error.code === "invalid_request") {
      return "اختر ملف صورة قبل بدء التحليل.";
    }
    return "حدث خطأ أثناء تحليل الصورة. حاول مرة أخرى.";
  }

  async function analyzeImage(file, errorElement, resultSlot, button) {
    if (button.disabled) return;
    setError(errorElement, "", resultSlot);
    if (!file) {
      setError(errorElement, "اختر صورة قبل بدء التحليل.", resultSlot);
      return;
    }
    const supportedImageExtensions = [
      "png",
      "jpg",
      "jpeg",
      "webp",
      "bmp",
      "tiff",
      "tif",
      "gif",
      "avif"
    ];
    const fileNameParts = file.name ? file.name.split(".") : [];
    const fileExtension = fileNameParts.length > 1
      ? fileNameParts.pop().toLowerCase()
      : "";
    if (!supportedImageExtensions.includes(fileExtension)) {
      setError(
        errorElement,
        "صيغة الملف غير مدعومة. اختر PNG أو JPG/JPEG أو WebP أو BMP أو TIFF/TIF أو GIF أو AVIF.",
        resultSlot
      );
      return;
    }
    if (imageDisplayName) {
      const customName = imageDisplayName.value.trim();
      if (!customName) {
        setError(
          errorElement,
          "أدخل اسمًا للصورة.",
          resultSlot
        );
        imageDisplayName.focus();
        return;
      }

      const customNameParts = customName.split(".");
      const customExtension = customNameParts.length > 1
        ? customNameParts.pop().toLowerCase()
        : "";
      const customBaseName = customNameParts.join(".").trim();

      if (!customBaseName
        || !customExtension
        || customExtension !== fileExtension) {
        setError(
          errorElement,
          "اسم الصورة غير صالح. يجب الاحتفاظ بامتداد الملف الأصلي.",
          resultSlot
        );
        imageDisplayName.focus();
        return;
      }
    }
    if (imageAnalysisPending) return;
    imageAnalysisPending = true;
    showLoading(button, true);
    try {
      const result = await window.MirsadApiClient.analyzeImage(file);
      renderImageResult(resultSlot, result);
    } catch (error) {
      setError(errorElement, getImageApiErrorMessage(error), resultSlot);
    } finally {
      imageAnalysisPending = false;
      showLoading(button, false);
    }
  }

  function updateCount(input, counter, maximum) {
    counter.textContent = input.value.length + " / " + maximum;
  }

  if (messageInput && messageCount) {
    messageInput.addEventListener("input", function () { updateCount(messageInput, messageCount, 5000); });
  }
  if (messageInput && messageForm) {
    messageInput.addEventListener("keydown", function (event) {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        messageForm.requestSubmit();
      }
    });
  }
  if (urlInput && urlCount) {
    urlInput.addEventListener("input", function () { updateCount(urlInput, urlCount, 2048); });
  }
  if (imageInput && imageDisplayName) {
    imageInput.addEventListener("change", function () {
      const file = imageInput.files && imageInput.files[0]
        ? imageInput.files[0]
        : null;
      imageDisplayName.value = file ? file.name : "";
    });
  }
  if (imageInput && imageForm && analyzeImageButton) {
    imageInput.addEventListener("keydown", function (event) {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        imageForm.requestSubmit(analyzeImageButton);
      }
    });
  }
  if (messageForm && messageInput && messageError && messageResult && analyzeMessageButton) {
    messageForm.addEventListener("submit", function (event) {
      event.preventDefault();
      return analyze(messageInput, messageError, messageResult, analyzeMessageButton, "message");
    });
  }
  if (urlForm && urlInput && urlError && urlResult && analyzeUrlButton) {
    urlForm.addEventListener("submit", function (event) {
      event.preventDefault();
      return analyze(urlInput, urlError, urlResult, analyzeUrlButton, "url");
    });
  }
  if (imageForm && imageInput && imageError && imageResult && analyzeImageButton) {
    imageForm.addEventListener("submit", function (event) {
      event.preventDefault();
      if (imageAnalysisPending) return;
      const file = imageInput.files && imageInput.files[0]
        ? imageInput.files[0]
        : null;
      return analyzeImage(file, imageError, imageResult, analyzeImageButton);
    });
  }

  const messageSamples = document.getElementById("message-samples");
  const urlSamples = document.getElementById("url-samples");
  const samplesPath = document.currentScript
    ? new URL("../data/samples.json", document.currentScript.src).toString()
    : "data/samples.json";

  if (messageSamples || urlSamples) fetch(samplesPath)
    .then(function (response) {
      if (!response.ok) throw new Error("HTTP " + response.status);
      return response.json();
    })
    .then(function (data) {
      if (messageSamples && messageInput) renderSamples(data.messages, messageSamples, messageInput);
      if (urlSamples && urlInput) renderSamples(data.urls, urlSamples, urlInput);
    })
    .catch(function (error) {
      document.querySelectorAll(".sample-row").forEach(function (row) {
        const note = document.createElement("small");
        note.className = "dataset-error";
        note.textContent = "تعذّر تحميل الأمثلة؛ شغّل المشروع عبر Live Server.";
        row.appendChild(note);
      });
      console.error("Mirsad sample data could not be loaded:", error);
    });

  function renderSamples(samples, container, input) {
    samples.forEach(function (sample) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "sample-button";
      button.textContent = sample.label;
      button.addEventListener("click", function () {
        input.value = sample.value;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.focus();
      });
      container.appendChild(button);
    });
  }
}());
