(function () {
  "use strict";

  const form = document.getElementById("video-form");
  const fileInput = document.getElementById("video-input");
  const fileNameInput = document.getElementById("video-filename");
  const emptyState = document.getElementById("video-empty-state");
  const submitButton = document.getElementById("validate-video");
  const errorElement = document.getElementById("video-error");
  const resultSlot = document.getElementById("video-result");
  if (!form || !fileInput || !fileNameInput || !emptyState
    || !submitButton || !errorElement || !resultSlot) return;

  const supportedExtensions = [".mp4", ".m4v", ".mov", ".3gp", ".3g2", ".mkv", ".webm", ".avi", ".flv"];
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
  const audioAnalysisStatusLabels = {
    completed: "مكتمل",
    no_audio: "لا يوجد مسار صوتي",
    unavailable: "نموذج التحليل غير متاح",
    failed: "فشل التحليل"
  };
  let validationPending = false;
  const numberFormat = new Intl.NumberFormat("ar");
  const durationFormat = new Intl.NumberFormat("ar", { maximumFractionDigits: 2 });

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
      ? "جارٍ فحص الفيديو..."
      : "فحص الفيديو";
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
        ? "اسم الملف غير صالح؛ أدخل اسماً متبوعاً بامتداد فيديو مدعوم."
        : "امتداد اسم الملف غير مدعوم؛ اختر امتداداً فيديو مدعوماً.";
    }
    const stem = normalized.slice(0, extensionStart).trim();
    if (!stem || stem === "." || stem === "..") {
      return "اسم الملف غير صالح؛ أدخل اسماً متبوعاً بامتداد فيديو مدعوماً.";
    }
    const extension = normalized.slice(extensionStart).toLowerCase();
    if (!supportedExtensions.includes(extension)) {
      return "امتداد اسم الملف غير مدعوم؛ اختر امتداداً فيديو مدعوماً.";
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
      return "أرسل ملف فيديو واحداً فقط من دون حقول إضافية.";
    }
    if (error && error.status === 413) {
      return "حجم الملف أو الطلب أكبر من الحد المسموح.";
    }
    if (error && error.status === 415) {
      return "صيغة الفيديو غير مدعومة أو لا تطابق محتوى الملف.";
    }
    if (error && error.status === 422) {
      return "تعذّر فحص الملف؛ قد يكون تالفاً أو غير مكتمل.";
    }
    if (error && error.status === 503) {
      return "التحليل المحلي غير متاح أو مشغول حالياً. حاول لاحقاً.";
    }
    if (error && error.status >= 500) {
      return "تعذّر إكمال فحص الفيديو حالياً. حاول مرة أخرى لاحقاً.";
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

  function renderFrameResults(frameResults) {
    const section = document.createElement("section");
    section.className = "result-section";
    const title = document.createElement("h4");
    title.textContent = "نتائج تحليل الإطارات";
    section.append(title);

    if (!frameResults || frameResults.length === 0) {
      const p = document.createElement("p");
      p.textContent = "لم يتم تحليل أي إطارات.";
      section.append(p);
      return section;
    }

    const completedFrames = frameResults.filter(f => f.ocr_status === "completed");
    const noTextFrames = frameResults.filter(f => f.ocr_status === "no_text");
    const failedFrames = frameResults.filter(f => f.ocr_status === "failed");

    const summary = document.createElement("p");
    summary.textContent = `تم تحليل ${completedFrames.length} إطاراً بنجاح، ${noTextFrames.length} إطاراً بدون نص مقروء، ${failedFrames.length} إطاراً فشل تحليلها.`;
    section.append(summary);

    if (completedFrames.length > 0) {
      const framesContainer = document.createElement("div");
      framesContainer.style.display = "grid";
      framesContainer.style.gap = "10px";

      completedFrames.slice(0, 5).forEach((frame, idx) => {
        const frameDiv = document.createElement("div");
        frameDiv.style.border = "1px solid var(--line)";
        frameDiv.style.borderRadius = "8px";
        frameDiv.style.padding = "10px";
        frameDiv.style.background = "rgba(255,255,255,.02)";

        const frameTitle = document.createElement("h5");
        frameTitle.style.margin = "0 0 8px";
        frameTitle.style.fontSize = "14px";
        frameTitle.textContent = `الإطار ${frame.index} (${durationFormat.format(frame.timestamp_seconds)}ث)`;
        frameDiv.append(frameTitle);

        if (frame.extracted_text) {
          const textDiv = document.createElement("div");
          textDiv.style.maxHeight = "150px";
          textDiv.style.overflow = "auto";
          textDiv.style.padding = "8px";
          textDiv.style.border = "1px solid var(--line)";
          textDiv.style.borderRadius = "6px";
          textDiv.style.background = "rgba(5, 19, 30, .68)";
          textDiv.style.color = "#e0eaed";
          textDiv.style.fontSize = "14px";
          textDiv.style.lineHeight = "1.6";
          textDiv.style.whiteSpace = "pre-wrap";
          textDiv.style.direction = "auto";
          textDiv.textContent = frame.extracted_text;
          frameDiv.append(textDiv);
        }

        if (frame.text_analysis) {
          const riskDiv = document.createElement("div");
          riskDiv.style.marginTop = "8px";
          riskDiv.style.fontSize = "14px";
          const riskColors = { high: "#ff8e88", medium: "#ffc96e", low: "#7af0e8", insufficient_data: "#b8cad1" };
          const riskColor = riskColors[frame.text_analysis.risk_level] || "#b8cad1";
          riskDiv.innerHTML = `<strong style="color:${riskColor}">مستوى الخطر: ${frame.text_analysis.risk_level}</strong> | الدرجة: ${frame.text_analysis.risk_score !== null ? frame.text_analysis.risk_score + " / 100" : "—"}`;
          frameDiv.append(riskDiv);
        }

        framesContainer.append(frameDiv);
      });

      if (completedFrames.length > 5) {
        const more = document.createElement("p");
        more.style.margin = "8px 0 0";
        more.style.fontSize = "13px";
        more.style.color = "var(--muted)";
        more.textContent = `و ${completedFrames.length - 5} إطارات أخرى...`;
        framesContainer.append(more);
      }

      section.append(framesContainer);
    }

    return section;
  }

  function renderAudioResult(audioResult) {
    if (!audioResult) return null;

    const section = document.createElement("section");
    section.className = "result-section";
    const title = document.createElement("h4");
    title.textContent = "نتيجة تحليل المسار الصوتي";
    section.append(title);

    const statusDiv = document.createElement("p");
    statusDiv.textContent = `حالة التحليل: ${audioAnalysisStatusLabels[audioResult.analysis_status] || audioResult.analysis_status}`;
    section.append(statusDiv);

    if (audioResult.error) {
      const errorDiv = document.createElement("p");
      errorDiv.style.color = "#ffaaa5";
      errorDiv.textContent = audioResult.error;
      section.append(errorDiv);
    }

    if (audioResult.analysis_status === "completed") {
      const values = document.createElement("dl");
      values.className = "audio-result-grid";

      if (audioResult.speech_status) {
        appendValue(values, "حالة الكلام", speechMessages[audioResult.speech_status] || audioResult.speech_status);
      }
      if (audioResult.noise_status) {
        appendValue(values, "تقدير الضوضاء", noiseMessages[audioResult.noise_status] || audioResult.noise_status);
      }
      if (audioResult.language_code) {
        appendValue(values, "اللغة المرصودة", languageLabels[audioResult.language_code] || audioResult.language_code);
      }
      if (audioResult.transcript) {
        appendValue(values, "النص المتعرف عليه (تجريبي)", audioResult.transcript);
      }

      section.append(values);
    }

    return section;
  }

  function renderResult(result) {
    const card = document.createElement("section");
    card.className = "result-card video-validation-result";

    const heading = document.createElement("div");
    heading.className = "result-top";

    const titleDiv = document.createElement("div");
    const title = document.createElement("h3");
    title.className = "result-title";
    title.textContent = "نتيجة فحص الفيديو";
    titleDiv.append(title);

    const riskMark = document.createElement("span");
    riskMark.className = "risk-mark";
    const riskLabels = { high: "مرتفع", medium: "متوسط", low: "منخفض", insufficient_data: "غير كافٍ" };
    riskMark.textContent = riskLabels[result.overall_risk_level] || "—";
    const riskClass = `risk-${result.overall_risk_level}`;
    riskMark.classList.add(riskClass);

    heading.append(titleDiv, riskMark);

    const summary = document.createElement("p");
    summary.className = "audio-result-summary";

    if (result.analysis_status === "insufficient_data") {
      summary.textContent = "لم يتم استخراج محتوى نصي أو صوتي مفيد من الفيديو. لا يمكن تحديد مستوى خطر.";
    } else {
      const frameSummary = result.analyzed_frame_count > 0
        ? `تم تحليل ${result.analyzed_frame_count} إطاراً من ${result.frame_count} إطاراً.`
        : "لم يتم تحليل إطارات بنجاح.";
      const audioSummary = result.has_audio
        ? `المسار الصوتي: ${audioAnalysisStatusLabels[result.audio_result?.analysis_status] || "—"}.`
        : "لا يوجد مسار صوتي.";
      summary.textContent = `${frameSummary} ${audioSummary} مستوى الخطر العام: ${riskLabels[result.overall_risk_level] || "—"}${result.overall_risk_score !== null ? ` (${numberFormat.format(result.overall_risk_score)} / 100)` : ""}.`;
    }

    const values = document.createElement("dl");
    values.className = "audio-result-grid";

    appendValue(values, "حالة التحليل", result.analysis_status === "completed" ? "مكتمل" : "بيانات غير كافية");
    appendValue(values, "حاوية الفيديو", result.container_format);
    if (result.video_codec) {
      appendValue(values, "ترميز الفيديو", result.video_codec.toUpperCase());
    }
    if (result.width && result.height) {
      appendValue(values, "أبعاد الفيديو", `${numberFormat.format(result.width)} × ${numberFormat.format(result.height)}`);
    }
    if (result.frame_rate) {
      appendValue(values, "معدل الإطارات", durationFormat.format(result.frame_rate) + " إطار/ث");
    }
    appendValue(values, "المدة", durationFormat.format(result.duration_seconds) + " ثانية");
    appendValue(values, "إجمالي الإطارات", numberFormat.format(result.frame_count));
    appendValue(values, "الإطارات المحللة", numberFormat.format(result.analyzed_frame_count));
    appendValue(values, "مسار صوتي", result.has_audio ? "نعم" : "لا");

    if (result.has_audio) {
      if (result.audio_codec) {
        appendValue(values, "ترميز الصوت", result.audio_codec.toUpperCase());
      }
      if (result.audio_sample_rate) {
        appendValue(values, "معدل عينة الصوت", numberFormat.format(result.audio_sample_rate) + " هرتز");
      }
      if (result.audio_channel_count) {
        appendValue(values, "قنوات الصوت", numberFormat.format(result.audio_channel_count) + " — " + (result.audio_channel_layout === "mono" ? "أحادي" : "ثنائي"));
      }
    }

    if (result.overall_risk_score !== null) {
      const scoreDiv = document.createElement("div");
      scoreDiv.style.gridColumn = "1 / -1";
      scoreDiv.style.textAlign = "center";
      scoreDiv.style.padding = "12px";
      scoreDiv.style.border = "1px solid var(--line)";
      scoreDiv.style.borderRadius = "8px";
      scoreDiv.style.background = "rgba(255,255,255,.02)";
      const dt = document.createElement("dt");
      dt.textContent = "درجة الخطر الإجمالية";
      const dd = document.createElement("dd");
      dd.style.margin = "4px 0 0";
      dd.style.fontSize = "28px";
      dd.style.fontWeight = "700";
      const riskColors = { high: "#ff8e88", medium: "#ffc96e", low: "#7af0e8" };
      dd.style.color = riskColors[result.overall_risk_level] || "#f0f7f8";
      dd.textContent = numberFormat.format(result.overall_risk_score) + " / 100";
      scoreDiv.append(dt, dd);
      values.append(scoreDiv);

      const note = document.createElement("p");
      note.style.gridColumn = "1 / -1";
      note.style.textAlign = "center";
      note.style.margin = "8px 0 0";
      note.style.fontSize = "13px";
      note.style.color = "var(--muted)";
      note.textContent = "هذا مؤشر للمراجعة، وليس نسبة لاحتمال الاحتيال.";
      values.append(note);
    }

    card.append(heading, summary, values);

    if (result.frame_results && result.frame_results.length > 0) {
      card.append(renderFrameResults(result.frame_results));
    }

    if (result.audio_result) {
      const audioSection = renderAudioResult(result.audio_result);
      if (audioSection) card.append(audioSection);
    }

    if (result.evidence && result.evidence.length > 0) {
      const evidenceSection = document.createElement("section");
      evidenceSection.className = "result-section";
      const evTitle = document.createElement("h4");
      evTitle.textContent = "المؤشرات المرصودة";
      evidenceSection.append(evTitle);

      const evidenceList = document.createElement("ul");
      evidenceList.className = "indicator-list";
      result.evidence.forEach(ev => {
        const li = document.createElement("li");
        li.innerHTML = `<strong>${ev.title}</strong>: ${ev.explanation}`;
        evidenceList.append(li);
      });
      evidenceSection.append(evidenceList);
      card.append(evidenceSection);
    }

    const limitationsSection = document.createElement("section");
    limitationsSection.className = "result-section";
    const limTitle = document.createElement("h4");
    limTitle.textContent = "قيود التحليل";
    limitationsSection.append(limTitle);
    const limList = document.createElement("ul");
    limList.className = "advice-list";
    result.limitations.forEach(lim => {
      const li = document.createElement("li");
      li.textContent = lim;
      limList.append(li);
    });
    limitationsSection.append(limList);
    card.append(limitationsSection);

    const recommendationsSection = document.createElement("section");
    recommendationsSection.className = "result-section";
    const recTitle = document.createElement("h4");
    recTitle.textContent = "توصيات";
    recommendationsSection.append(recTitle);
    const recList = document.createElement("ul");
    recList.className = "advice-list";
    result.recommendations.forEach(rec => {
      const li = document.createElement("li");
      li.textContent = rec;
      recList.append(li);
    });
    recommendationsSection.append(recList);
    card.append(recommendationsSection);

    if (result.analysis_status_detail) {
      const disclaimer = document.createElement("p");
      disclaimer.className = "audio-result-disclaimer";
      disclaimer.textContent = result.analysis_status_detail;
      card.append(disclaimer);
    }

    const finalDisclaimer = document.createElement("p");
    finalDisclaimer.className = "audio-result-disclaimer";
    finalDisclaimer.textContent = "نجاح التحقق الفني لا يثبت أن الفيديو آمن أو أصلي أو خالٍ من التلاعب. تحليل الإطارات والصوت تجريبي وقد لا يكون حاسماً. لا يتم فحص الفيديو بالكامل، بل عينة من الإطارات فقط.";
    card.append(finalDisclaimer);

    resultSlot.replaceChildren(card);

    if (result.audio_result && result.audio_result.transcript) {
      const transcriptEl = document.createElement("p");
      transcriptEl.textContent = result.audio_result.transcript;
      card.append(transcriptEl);
    }
    for (const ev of result.evidence || []) {
      const evEl = document.createElement("div");
      evEl.textContent = ev.title;
      card.append(evEl);
    }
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
      setError("اختر ملف فيديو أولاً.");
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
    let duration = null;
    try {
      const url = URL.createObjectURL(selectedFile);
      const video = document.createElement("video");
      video.preload = "metadata";
      duration = await new Promise(function (resolve, reject) {
        const t = setTimeout(function () { reject(new Error("timeout")); }, 10000);
        video.onloadedmetadata = function () { clearTimeout(t); resolve(video.duration); };
        video.onerror = function () { clearTimeout(t); reject(new Error("err")); };
        video.src = url;
      });
      URL.revokeObjectURL(url);
    } catch (e) { duration = null; }
    if (duration !== null && (typeof duration !== "number" || !isFinite(duration) || duration <= 0 || duration > 300)) {
      setError("مدة الفيديو تتجاوز الحد الأقصى المسموح به (5 دقائق / 300 ثانية).");
      setPending(false);
      return;
    }
    const controller = new AbortController();
    try {
      const result = await window.MirsadApiClient.analyzeVideo(
        selectedFile,
        submittedFilename,
        { signal: controller.signal }
      );
      renderResult(result);
    } catch (error) {
      if (error && error.code === "aborted") {
        setError(error.message || "تم إيقاف انتظار نتيجة الفحص.");
      } else {
        setError(getErrorMessage(error));
      }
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
