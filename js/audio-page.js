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
    significant_noise: "رُصدت ضوضاء ملحوظة (تقدير تجريبي)",
    not_significant: "لم تُرصد ضوضاء ملحوظة وفق التقدير التجريبي",
    undetermined: "تعذر تقدير مستوى الضوضاء"
  };
  const languageLabels = {
    ar: "العربية (ar)",
    en: "الإنجليزية (en)"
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
      return "اسم الملف فارغ؛ أدخل اسماً صالحاً قبل الفحص.";
    }
    if (normalized.length > 255 || /[\/\\\u0000-\u001f\u007f-\u009f]/.test(normalized)) {
      return "اسم الملف غير صالح.";
    }
    const extensionStart = normalized.lastIndexOf(".");
    if (extensionStart <= 0) {
      return extensionStart === 0
        ? "اسم الملف غير صالح؛ أدخل اسماً متبوعاً بامتداد صوتي مدعوم."
        : "امتداد اسم الملف غير مدعوم؛ اختر امتداداً صوتياً مدعوماً.";
    }
    const stem = normalized.slice(0, extensionStart).trim();
    if (!stem || stem === "." || stem === "..") {
      return "اسم الملف غير صالح؛ أدخل اسماً متبوعاً بامتداد صوتي مدعوم.";
    }
    const extension = normalized.slice(extensionStart).toLowerCase();
    if (!supportedExtensions.includes(extension)) {
      return "امتداد اسم الملف غير مدعوم؛ اختر امتداداً صوتياً مدعوماً.";
    }
    return null;
  }

  function getErrorMessage(error) {
    if (error && error.code === "invalid_filename") {
      return "اسم الملف فارغ أو غير صالح.";
    }
    if (error && error.code === "unsupported_extension") {
      return "امتداد اسم الملف غير مدعوم.";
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

  function renderResult(result) {
    const card = document.createElement("section");
    card.className = "result-card audio-validation-result";
    const heading = document.createElement("div");
    heading.className = "audio-result-heading";
    const title = document.createElement("h3");
    title.textContent = "تم فحص الصوت";
    const status = document.createElement("span");
    status.className = "audio-result-status";
    status.textContent = "اجتاز التحقق الفني";
    heading.append(title, status);

    const summary = document.createElement("p");
    summary.className = "audio-result-summary";
    const speechSummary = speechMessages[result.speech_status] || speechMessages.undetermined;
    summary.textContent = result.noise_status === "significant_noise"
      ? "اجتاز الملف الفحص التقني. نتيجة التحليل المحلي: " + speechSummary + "، مع رصد ضوضاء ملحوظة."
      : "اجتاز الملف الفحص التقني. نتيجة التحليل المحلي: " + speechSummary + ".";

    const values = document.createElement("dl");
    values.className = "audio-result-grid";
    appendValue(values, "حالة التحقق الفني", "تم التحقق");
    appendValue(values, "صيغة الصوت", result.format);
    appendValue(values, "الترميز", result.codec);
    appendValue(values, "معدل العينة", numberFormat.format(result.sample_rate_hz) + " هرتز");
    appendValue(
      values,
      "عدد القنوات والتخطيط",
      numberFormat.format(result.channel_count) + " — "
        + (result.channel_layout === "mono" ? "أحادي (mono)" : "ثنائي (stereo)")
    );
    appendValue(values, "المدة", durationFormat.format(result.duration_seconds) + " ثانية");
    appendValue(
      values,
      "العينات لكل قناة",
      numberFormat.format(result.samples_per_channel)
    );
    appendValue(
      values,
      "حجم الملف",
      result.file_size_bytes === null
        ? "غير متاح"
        : numberFormat.format(result.file_size_bytes) + " بايت"
    );
    appendValue(values, "حالة الكلام", speechMessages[result.speech_status]);
    appendValue(values, "تقدير الضوضاء", noiseMessages[result.noise_status]);
    if (result.language_code) {
      appendValue(
        values,
        "اللغة المرصودة",
        languageLabels[result.language_code] || result.language_code
      );
    }
    if (result.transcript) {
      appendValue(values, "النص المتعرف عليه (تجريبي)", result.transcript);
    }

    const disclaimer = document.createElement("p");
    disclaimer.className = "audio-result-disclaimer";
    disclaimer.textContent = "نجاح التحقق الفني لا يثبت أن الصوت آمن أو أصلي أو خالٍ من التلاعب. تحليل الكلام والضوضاء تجريبي وقد لا يكون حاسماً.";
    card.append(heading, summary, values, disclaimer);
    resultSlot.replaceChildren(card);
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

    clearError();
    resultSlot.replaceChildren();
    setPending(true);
    try {
      const result = await window.MirsadApiClient.validateAudio(
        selectedFile,
        submittedFilename
      );
      renderResult(result);
    } catch (error) {
      setError(getErrorMessage(error));
    } finally {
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
