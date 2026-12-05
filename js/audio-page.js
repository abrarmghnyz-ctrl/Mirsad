(function () {
  "use strict";

  const form = document.getElementById("audio-form");
  const fileInput = document.getElementById("audio-input");
  const fileNameInput = document.getElementById("audio-filename");
  const emptyState = document.getElementById("audio-empty-state");
  const submitButton = document.getElementById("validate-audio");
  const errorElement = document.getElementById("audio-error");
  const resultSlot = document.getElementById("audio-result");
  if (!form || !fileInput || !fileNameInput || !emptyState
    || !submitButton || !errorElement || !resultSlot) return;

  const supportedExtensions = [".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma"];
  const speechMessages = {
    processed: "تمت معالجة الصوت",
    silence: "لم يتم رصد صوت (تسجيل صامت)",
    no_speech: "لم يتم رصد كلام",
    unintelligible: "الكلام غير واضح أو يتعذر فهمه",
    unsupported_language: "لغة الكلام غير مدعومة",
    undetermined: "نتيجة تحليل الكلام غير حاسمة"
  };
  const noiseMessages = {
    significant_noise: "رُصدت ضوضاء ملحوظة (فحص إرشادي)",
    not_significant: "لم تُرصد ضوضاء ملحوظة وفق الفحص الإرشادي",
    undetermined: "تعذر تقدير مستوى الضوضاء"
  };
  const languageLabels = {
    ar: "العربية (ar)",
    en: "الإنجليزية (en)"
  };
  const riskLevelLabels = {
    high: "مرتفع",
    medium: "متوسط",
    low: "منخفض",
    insufficient_data: "حرج"
  };
  let validationPending = false;
  const numberFormat = new Intl.NumberFormat("ar");
  const durationFormat = new Intl.NumberFormat("ar", { maximumFractionDigits: 3 });

  function setError(message) {
    errorElement.textContent = message;
    errorElement.hidden = false;
    resultSlot.replaceChildren();
  }

  function clearError() {
    errorElement.textContent = "";
    errorElement.hidden = true;
  }

  function setPending(isPending) {
    validationPending = isPending;
    submitButton.disabled = isPending;
    fileInput.disabled = isPending;
    fileNameInput.disabled = isPending;
    submitButton.setAttribute("aria-busy", String(isPending));
    submitButton.querySelector("span").textContent = isPending
      ? "جارٍ فحص الصوت..."
      : "فحص الصوت";
  }

  function filenameError(filename) {
    const normalized = typeof filename === "string" ? filename.trim() : "";
    if (!normalized) {
      return "الاسم غير صحيح او الاسم غير موجود؛ تأكد من الاسم";
    }
    if (normalized.length > 255 || /[\/\\\u0000-\u001f\u007f-\u009f]/.test(normalized)) {
      return "الاسم غير صحيح او الاسم غير موجود؛ تأكد من الاسم";
    }
    const extensionStart = normalized.lastIndexOf(".");
    if (extensionStart <= 0) {
      return "امتداد الصوت غير مدعوم او الامتداد خطأ؛ اختر امتداداً صوتياً مدعوماً او امتداد صحيح.";
    }
    const stem = normalized.slice(0, extensionStart).trim();
    if (!stem || stem === "." || stem === "..") {
      return "الاسم غير صحيح او الاسم غير موجود؛ تأكد من الاسم";
    }
    const components = stem.split(/[\s\-_]+/).filter(function (c) { return c.length > 0; });
    if (components.length < 3) {
      return "الاسم غير صحيح او الاسم غير موجود؛ تأكد من الاسم";
    }
    const extension = normalized.slice(extensionStart).toLowerCase();
    if (!supportedExtensions.includes(extension)) {
      return "امتداد الصوت غير مدعوم او الامتداد خطأ؛ اختر امتداداً صوتياً مدعوماً او امتداد صحيح.";
    }
    return null;
  }

  function extensionMismatchError(selectedFile, editedFilename) {
    if (!selectedFile || !selectedFile.name) {
      return null;
    }
    const selectedExt = selectedFile.name.slice(selectedFile.name.lastIndexOf(".")).toLowerCase();
    const editedExt = editedFilename.slice(editedFilename.lastIndexOf(".")).toLowerCase();
    if (selectedExt !== editedExt) {
      return "امتداد الصوت غير مدعوم او الامتداد خطأ؛ اختر امتداداً صوتياً مدعوماً او امتداد صحيح.";
    }
    return null;
  }

  function getErrorMessage(error) {
    if (error && error.code === "invalid_filename") {
      return "خطأ : اسم الصوت غير صحيح او الصوت غير موجود؛تأكد من الاسم";
    }
    if (error && error.code === "unsupported_extension") {
      return "امتداد الصوت غير مدعوم او الامتداد خطأ؛ اختر امتداداً صوتياً مدعوماً او امتداد صحيح.";
    }
    if (error && error.status === 400) {
      return "أرسل ملفاً صوتياً واحداً فقط من دون حقول إضافية.";
    }
    if (error && error.status === 413) {
      return "حجم الملف أو الطلب أكبر من الحد المسموح.";
    }
    if (error && error.status === 415) {
      return "صيغة الصوت غير مدعومة أو لا تطابق محتوى الملف.";
    }
    if (error && error.status === 422) {
      return "تعذّر فحص الملف؛ قد يكون تالفاً أو غير مكتمل.";
    }
    if (error && error.status === 503) {
      return "التحليل المحلي غير متاح أو مشغول حالياً. حاول لاحقاً.";
    }
    if (error && error.status >= 500) {
      return "تعذّر إكمال فحص الصوت حالياً. حاول مرة أخرى لاحقاً.";
    }
    if (error && error.code === "network_error") {
      return "تعذّر الاتصال بخادم مرصاد.";
    }
    return "تعذّر فحص الملف. حاول مرة أخرى.";
  }

  function appendValue(list, label, value) {
    const item = document.createElement("div");
    item.className = "audio-result-item";
    const term = document.createElement("dt");
    term.textContent = label;
    const description = document.createElement("dd");
    description.textContent = value;
    item.append(term, description);
    list.append(item);
  }

  function appendEvidence(list, evidence) {
    if (!evidence || evidence.length === 0) return;
    const evidenceSection = document.createElement("div");
    evidenceSection.className = "audio-evidence-section";
    const evidenceTitle = document.createElement("h4");
    evidenceTitle.textContent = "الأدلة المستخرجة من النص";
    evidenceSection.append(evidenceTitle);
    const evidenceList = document.createElement("dl");
    evidenceList.className = "audio-evidence-list";
    evidence.forEach(function (item) {
      const evidenceItem = document.createElement("div");
      evidenceItem.className = "audio-evidence-item";
      const term = document.createElement("dt");
      term.textContent = item.title;
      const description = document.createElement("dd");
      description.textContent = item.explanation;
      evidenceItem.append(term, description);
      evidenceList.append(evidenceItem);
    });
    evidenceSection.append(evidenceList);
    list.append(evidenceSection);
  }

  function appendLimitations(list, limitations, title) {
    if (!limitations || limitations.length === 0) return;
    const section = document.createElement("div");
    section.className = "audio-limitations-section";
    const sectionTitle = document.createElement("h4");
    sectionTitle.textContent = title;
    section.append(sectionTitle);
    const ul = document.createElement("ul");
    ul.className = "audio-limitations-list";
    limitations.forEach(function (limitation) {
      const li = document.createElement("li");
      li.textContent = limitation;
      ul.append(li);
    });
    section.append(ul);
    list.append(section);
  }

  function appendRecommendations(list, recommendations, title) {
    if (!recommendations || recommendations.length === 0) return;
    const section = document.createElement("div");
    section.className = "audio-recommendations-section";
    const sectionTitle = document.createElement("h4");
    sectionTitle.textContent = title;
    section.append(sectionTitle);
    const ul = document.createElement("ul");
    ul.className = "audio-recommendations-list";
    recommendations.forEach(function (rec) {
      const li = document.createElement("li");
      li.textContent = rec;
      ul.append(li);
    });
    section.append(ul);
    list.append(section);
  }

  function renderTechnicalValidation(tech, container) {
    const section = document.createElement("section");
    section.className = "audio-report-section technical-validation";
    const heading = document.createElement("h3");
    heading.textContent = "1. التحقق الفني";
    section.append(heading);

    const summary = document.createElement("p");
    const speechSummary = speechMessages[tech.speech_status] || speechMessages.undetermined;
    summary.textContent = "تم التحقق من صحة ملف الصوت تقنياً. " + speechSummary + ".";
    section.append(summary);

    const values = document.createElement("dl");
    values.className = "audio-result-grid";
    appendValue(values, "حالة التحقق", "تم التحقق");
    appendValue(values, "صيغة الصوت", tech.format);
    appendValue(values, "الترميز", tech.codec);
    appendValue(values, "معدل العينة", numberFormat.format(tech.sample_rate_hz) + " هرتز");
    appendValue(
      values,
      "عدد القنوات والتخطيط",
      numberFormat.format(tech.channel_count) + " — "
        + (tech.channel_layout === "mono" ? "أحادي (mono)" : "ثنائي (stereo)")
    );
    appendValue(values, "المدة", durationFormat.format(tech.duration_seconds) + " ثانية");
    appendValue(
      values,
      "العينات لكل قناة",
      numberFormat.format(tech.samples_per_channel)
    );
    appendValue(values, "حجم الملف",
      tech.file_size_bytes === null
        ? "غير متاح"
        : numberFormat.format(tech.file_size_bytes) + " بايت"
    );
    appendValue(values, "حالة الكلام", speechMessages[tech.speech_status]);
    appendValue(values, "تقدير الضوضاء", noiseMessages[tech.noise_status]);
    if (tech.language_code) {
      appendValue(
        values,
        "اللغة المرصودة",
        languageLabels[tech.language_code] || tech.language_code
      );
    }
    if (tech.transcript) {
      appendValue(values, "النص المنقول (فحص إرشادي)", tech.transcript);
    }
    section.append(values);

    const disclaimer = document.createElement("p");
    disclaimer.className = "audio-section-disclaimer";
    disclaimer.textContent = "نجاح التحقق الفني لا يثبت أن الصوت آمن أو أصلي أو خالٍ من التلاعب. تحليل الكلام والضوضاء فحص إرشادي وقد لا يكون حاسماً.";
    section.append(disclaimer);

    container.append(section);
  }

  function renderContentAnalysis(content, container) {
    const section = document.createElement("section");
    section.className = "audio-report-section content-analysis";
    const heading = document.createElement("h3");
    heading.textContent = "2. تحليل المحتوى الأمني";
    section.append(heading);

    if (content.analysis_status === "insufficient_data") {
      const notice = document.createElement("p");
      notice.className = "audio-insufficient-notice";
      notice.textContent = content.limitations[0] || "بيانات غير كافية لتحليل المحتوى.";
      section.append(notice);
      appendLimitations(section, content.limitations, "قيود التحليل:");
      appendRecommendations(section, content.recommendations, "توصيات:");
      container.append(section);
      return;
    }

    const riskSummary = document.createElement("div");
    riskSummary.className = "audio-risk-summary";

    // Risk score display with clear label and format
    const riskScoreLabel = document.createElement("div");
    riskScoreLabel.className = "audio-risk-score-label";
    riskScoreLabel.textContent = "مؤشر الخطورة";
    const riskScore = document.createElement("div");
    riskScore.className = "audio-risk-score";
    riskScore.textContent = content.risk_score !== null ? (content.risk_score + " / 100") : "—";
    const riskLevel = document.createElement("div");
    riskLevel.className = "audio-risk-level risk-" + content.risk_level;
    riskLevel.textContent = riskLevelLabels[content.risk_level];

    // Explanation of what the score means
    const riskExplanation = document.createElement("p");
    riskExplanation.className = "audio-risk-explanation";
    if (content.risk_score !== null) {
      riskExplanation.textContent = "درجة مؤشر الخطورة تتراوح من 0 (لا توجد مؤشرات) إلى 100 (مؤشرات قوية). هذا مؤشر أمني للمراجعة وليس نسبة احتمال احتيال.";
    }

    riskSummary.append(riskScoreLabel, riskScore, riskLevel, riskExplanation);
    section.append(riskSummary);

    const classificationText = document.createElement("p");
    classificationText.className = "audio-classification";
    if (content.classification === "potentially_suspicious") {
      classificationText.textContent = "النتيجة: محتوى يحتمل أن يكون مشبوهاً";
    } else {
      classificationText.textContent = "النتيجة: لا توجد مؤشرات قوية";
    }
    section.append(classificationText);

    const reasons = document.createElement("p");
    reasons.className = "audio-reasons";
    if (content.evidence.length > 0) {
      const reasonList = content.evidence.map(function (e) { return e.title; }).join("، ");
      reasons.textContent = "الأسباب الرئيسية: " + reasonList;
    } else {
      reasons.textContent = "لم تُرصد مؤشرات مشبوهة في النص المنقول.";
    }
    section.append(reasons);

    appendEvidence(section, content.evidence);

    appendLimitations(section, content.limitations, "قيود التحليل:");

    appendRecommendations(section, content.recommendations, "توصيات:");

    const disclaimer = document.createElement("p");
    disclaimer.className = "audio-section-disclaimer";
    disclaimer.textContent = "درجة الخطر مؤشر إرشادي للمراجعة، وليست نسبة احتمال احتيال. التحليل يعتمد على قواعد محلية وقد يفوت أنماطاً غير متوقعة.";
    section.append(disclaimer);

    container.append(section);
  }

  function renderAuthenticity(auth, container) {
    const section = document.createElement("section");
    section.className = "audio-report-section authenticity";
    const heading = document.createElement("h3");
    heading.textContent = "3. تحليل أصالة الصوت";
    section.append(heading);

    const statusText = document.createElement("p");
    if (auth.status === "unavailable") {
      statusText.textContent = "الحالة: غير متاح";
    } else {
      statusText.textContent = "الحالة: غير حاسم";
    }
    section.append(statusText);

    const detail = document.createElement("p");
    detail.textContent = auth.detail;
    section.append(detail);

    appendLimitations(section, auth.limitations, "قيود مهمة:");

    container.append(section);
  }

  function renderResult(result) {
    const container = document.createElement("div");
    container.className = "audio-report-container";

    renderTechnicalValidation(result.technical_validation, container);
    renderContentAnalysis(result.content_analysis, container);
    renderAuthenticity(result.authenticity, container);

    resultSlot.replaceChildren(container);
  }

  fileInput.addEventListener("change", function () {
    clearError();
    resultSlot.replaceChildren();
    const selectedFile = fileInput.files && fileInput.files[0];
    fileNameInput.value = selectedFile ? selectedFile.name : "";
    emptyState.hidden = Boolean(selectedFile);
  });

  form.addEventListener("submit", async function (event) {
    event.preventDefault();
    if (validationPending) return;

    const selectedFile = fileInput.files && fileInput.files[0];
    if (!selectedFile) {
      setError("اختر ملفاً صوتياً أولاً.");
      fileInput.focus();
      return;
    }

    const submittedFilename = fileNameInput.value.trim();
    const invalidFilenameMessage = filenameError(submittedFilename);
    if (invalidFilenameMessage) {
      setError(invalidFilenameMessage);
      fileNameInput.focus();
      return;
    }

    const extensionMismatchMessage = extensionMismatchError(selectedFile, submittedFilename);
    if (extensionMismatchMessage) {
      setError(extensionMismatchMessage);
      fileNameInput.focus();
      return;
    }

    clearError();
    resultSlot.replaceChildren();
    setPending(true);
    const controller = (typeof AbortController !== "undefined")
      ? new AbortController()
      : (typeof window !== "undefined" && typeof window.AbortController === "function"
        ? new window.AbortController()
        : null);
    const timeoutId = controller ? setTimeout(function () { controller.abort(); }, 120000) : null;
    try {
      const result = await window.MirsadApiClient.validateAudio(
        selectedFile,
        submittedFilename,
        { signal: controller ? controller.signal : undefined }
      );
      renderResult(result);
    } catch (error) {
      if (error && error.name === "AbortError") {
        setError("انتهت مهلة فحص الصوت. حاول مرة أخرى.");
      } else {
        setError(getErrorMessage(error));
      }
    } finally {
      if (timeoutId) clearTimeout(timeoutId);
      fileInput.value = "";
      fileNameInput.value = "";
      emptyState.hidden = false;
      setPending(false);
    }
  });

  if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
    window.addEventListener("pagehide", function () {
      clearError();
      resultSlot.replaceChildren();
      fileInput.value = "";
      fileNameInput.value = "";
      emptyState.hidden = false;
    });
  }
}());