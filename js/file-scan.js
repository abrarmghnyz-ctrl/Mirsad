(function () {
  "use strict";

  const form = document.getElementById("file-form");
  const fileInput = document.getElementById("file-input");
  const fileNameInput = document.getElementById("file-display-name");
  const emptyState = document.getElementById("file-empty-state");
  const submitButton = document.getElementById("analyze-file");
  const errorElement = document.getElementById("file-error");
  const resultSlot = document.getElementById("file-result");
  if (!form || !fileInput || !fileNameInput
    || !submitButton || !errorElement || !resultSlot) return;

  const supportedExtensions = [
    ".txt",
    ".md",
    ".log",
    ".csv",
    ".json",
    ".xml",
    ".html",
    ".htm",
    ".rtf",
    ".ini",
    ".conf",
    ".yaml",
    ".yml",
    ".toml",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".bmp",
    ".tiff",
    ".tif",
    ".gif",
    ".avif"
  ];
  const contentTypeLabels = {
    text: "ملف نصي",
    image: "صورة",
    binary: "ملف ثنائي",
    unsupported: "صيغة غير مدعومة"
  };
  const riskLevelLabels = {
    high: "مرتفع",
    medium: "متوسط",
    low: "منخفض",
    insufficient_data: "بيانات غير كافية"
  };
  const riskSymbols = {
    low: "✓",
    medium: "!",
    high: "!",
    insufficient_data: "?"
  };
  let analysisPending = false;
  const numberFormat = new Intl.NumberFormat("ar");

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
    analysisPending = isPending;
    submitButton.disabled = isPending;
    fileInput.disabled = isPending;
    fileNameInput.disabled = isPending;
    submitButton.setAttribute("aria-busy", String(isPending));
    submitButton.querySelector("span").textContent = isPending
      ? "جارٍ فحص الملف..."
      : "فحص الملف";
  }

  function filenameError(filename) {
    const normalized = typeof filename === "string" ? filename.trim() : "";
    if (!normalized) {
      return "اسم الملف غير صحيح أو غير موجود؛ تأكد من الاسم.";
    }
    if (normalized.length > 255 || /[\/\\\u0000-\u001f\u007f-\u009f]/.test(normalized)) {
      return "اسم الملف غير صحيح أو غير موجود؛ تأكد من الاسم.";
    }
    const extensionStart = normalized.lastIndexOf(".");
    if (extensionStart <= 0) {
      return "امتداد الملف غير مدعوم أو غير صحيح؛ اختر ملفاً مدعوماً.";
    }
    const stem = normalized.slice(0, extensionStart).trim();
    if (!stem || stem === "." || stem === "..") {
      return "اسم الملف غير صحيح أو غير موجود؛ تأكد من الاسم.";
    }
    const extension = normalized.slice(extensionStart).toLowerCase();
    if (!supportedExtensions.includes(extension)) {
      return "امتداد الملف غير مدعوم أو غير صحيح؛ اختر ملفاً مدعوماً.";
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
      return "امتداد اسم العرض لا يطابق امتداد الملف المحدد.";
    }
    return null;
  }

  function getErrorMessage(error) {
    if (error && error.code === "invalid_filename") {
      return "اسم الملف غير صحيح أو غير موجود؛ تأكد من الاسم.";
    }
    if (error && error.code === "unsupported_extension") {
      return "امتداد الملف غير مدعوم أو غير صحيح؛ اختر ملفاً نصياً أو صورة.";
    }
    if (error && error.status === 413) {
      return "حجم الملف أو الطلب أكبر من الحد المسموح.";
    }
    if (error && error.status === 415) {
      return "صيغة الملف غير مدعومة.";
    }
    if (error && error.status === 422) {
      return "تعذّر فحص الملف؛ قد يكون تالفاً أو غير مكتمل.";
    }
    if (error && error.status >= 500) {
      return "تعذّر إكمال فحص الملف حالياً. حاول مرة أخرى لاحقاً.";
    }
    if (error && error.code === "network_error") {
      return "تعذّر الاتصال بخادم مرصاد.";
    }
    return "تعذّر فحص الملف. حاول مرة أخرى.";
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
      row.textContent = item;
      list.appendChild(row);
    });
    block.appendChild(list);
    section.appendChild(block);
  }

  function riskLevelTitle(level) {
    return {
      low: "لم تظهر علامات مقلقة",
      medium: "هناك علامات تستحق الانتباه",
      high: "هناك علامات تستحق الحذر",
      insufficient_data: "لا تتوفر معلومات كافية لتقييم هذا الملف"
    }[level] || "لا تتوفر معلومات كافية";
  }

  function renderResult(result) {
    const isInsufficient = result.analysis_status === "insufficient_data"
      || result.risk_level === "insufficient_data";
    const riskLevel = isInsufficient ? "insufficient_data" : result.risk_level;
    const hasValidRiskScore = Number.isInteger(result.risk_score)
      && result.risk_score >= 0
      && result.risk_score <= 100;
    const evidence = !isInsufficient && Array.isArray(result.evidence) ? result.evidence : [];
    const recommendations = Array.isArray(result.recommendations) ? result.recommendations : [];
    const limitations = Array.isArray(result.limitations) ? result.limitations : [];

    const card = createElement("article", "result-card risk-" + riskLevel);

    const outcome = createElement("section", "result-section result-outcome");
    outcome.appendChild(createElement("h4", "", "النتيجة"));
    const top = createElement("div", "result-top");
    const icon = createElement(
      "span",
      "risk-mark",
      riskSymbols[riskLevel]
    );
    icon.setAttribute("aria-hidden", "true");
    const heading = createElement("div");
    heading.appendChild(createElement("h4", "result-title", riskLevelTitle(riskLevel)));
    heading.appendChild(createElement("p", "result-subtitle", "فحص الملف"));
    top.appendChild(icon);
    top.appendChild(heading);
    outcome.appendChild(top);

    const fileInfo = createElement("div", "submitted-file-section");
    fileInfo.appendChild(createElement("strong", "", "الملف الذي تم فحصه: "));
    const fileNameValue = createElement("p", "submitted-file", result.file_name);
    fileNameValue.dir = "ltr";
    fileInfo.appendChild(fileNameValue);
    const fileSize = createElement("p", "submitted-file-size", "حجم الملف: " + numberFormat.format(result.file_size_bytes) + " بايت — النوع: " + (contentTypeLabels[result.content_type] || result.content_type));
    fileSize.dir = "ltr";
    fileInfo.appendChild(fileSize);
    outcome.appendChild(fileInfo);

    const outcomeText = isInsufficient
      ? "لا تتوفر معلومات كافية لتقييم هذا الملف بطريقة موثوقة. "
        + (result.analysis_status_detail || "لم تتوفر تفاصيل تشرح سبب تعذر الفحص.")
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
      "مستوى المخاطر: " + riskLevelLabels[riskLevel]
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
        ? evidence.map(function (ev) { return ev.title + ": " + ev.explanation; })
        : [isInsufficient
            ? "لا تتوفر معلومات كافية لعرض علامات."
            : "لم تظهر علامات مقلقة مما يفحصه النظام حالياً."],
      "indicator-list"
    );

    if (typeof result.extracted_text === "string" && result.extracted_text.length > 0) {
      const extracted = createElement("section", "result-section");
      extracted.appendChild(createElement("h4", "", "المحتوى المقروء من الملف"));
      const text = createElement("p", "ocr-extracted-text", result.extracted_text);
      text.style.whiteSpace = "pre-wrap";
      extracted.appendChild(text);
      card.appendChild(extracted);
    }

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

    resultSlot.replaceChildren(card);
  }

  fileInput.addEventListener("change", function () {
    clearError();
    resultSlot.replaceChildren();
    const selectedFile = fileInput.files && fileInput.files[0];
    fileNameInput.value = selectedFile ? selectedFile.name : "";
    if (emptyState) emptyState.hidden = Boolean(selectedFile);
  });

  form.addEventListener("submit", async function (event) {
    event.preventDefault();
    if (analysisPending) return;

    const selectedFile = fileInput.files && fileInput.files[0];
    if (!selectedFile) {
      setError("اختر ملفاً أولاً.");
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
      const result = await window.MirsadApiClient.analyzeFile(
        selectedFile,
        { signal: controller ? controller.signal : undefined }
      );
      renderResult(result);
    } catch (error) {
      if (error && error.name === "AbortError") {
        setError("انتهت مهلة فحص الملف. حاول مرة أخرى.");
      } else {
        setError(getErrorMessage(error));
      }
    } finally {
      if (timeoutId) clearTimeout(timeoutId);
      fileInput.value = "";
      fileNameInput.value = "";
      if (emptyState) emptyState.hidden = false;
      setPending(false);
    }
  });

  if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
    window.addEventListener("pagehide", function () {
      clearError();
      resultSlot.replaceChildren();
      fileInput.value = "";
      fileNameInput.value = "";
      if (emptyState) emptyState.hidden = false;
    });
  }
}());
