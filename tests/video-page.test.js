"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

// --- Existing durationError logic tests (unchanged) ---

const MAX_VIDEO_DURATION_SECONDS = 300;

function durationError(duration) {
  if (typeof duration !== "number" || !isFinite(duration) || duration <= 0) {
    return "تعذر قراءة مدة الفيديو؛ تأكد من أن الملف سليم.";
  }
  if (duration > MAX_VIDEO_DURATION_SECONDS) {
    return "مدة الفيديو تتجاوز الحد الأقصى المسموح به (5 دقائق / 300 ثانية).";
  }
  return null;
}

test("durationError rejects negative or zero duration", function () {
  assert.equal(durationError(0), "تعذر قراءة مدة الفيديو؛ تأكد من أن الملف سليم.");
  assert.equal(durationError(-1), "تعذر قراءة مدة الفيديو؛ تأكد من أن الملف سليم.");
});

test("durationError rejects non-finite duration", function () {
  assert.equal(durationError(NaN), "تعذر قراءة مدة الفيديو؛ تأكد من أن الملف سليم.");
  assert.equal(durationError(Infinity), "تعذر قراءة مدة الفيديو؛ تأكد من أن الملف سليم.");
});

test("durationError accepts duration <= 300 seconds", function () {
  assert.equal(durationError(1), null);
  assert.equal(durationError(120), null);
  assert.equal(durationError(300), null);
});

test("durationError rejects duration > 300 seconds", function () {
  const err = durationError(301);
  assert.ok(err.includes("5 دقائق") || err.includes("300 ثانية"));
  assert.ok(durationError(600).includes("5 دقائق") || durationError(600).includes("300 ثانية"));
});

test("durationError accepts exactly 300 seconds", function () {
  assert.equal(durationError(300), null);
});

test("durationError rejects string duration", function () {
  assert.ok(durationError("300").includes("تعذر قراءة"));
  assert.ok(durationError("long").includes("تعذر قراءة"));
});

test("durationError rejects null/undefined", function () {
  assert.ok(durationError(null).includes("تعذر قراءة"));
  assert.ok(durationError(undefined).includes("تعذر قراءة"));
});

// --- VM-based lifecycle tests for the rebuilt video page ---

class FakeElement {
  constructor(id) {
    this.id = id;
    this.listeners = {};
    this.attributes = {};
    this.children = [];
    this.value = "";
    this.files = [];
    this.hidden = false;
    this.disabled = false;
    this.textContent = "";
    this.buttonLabel = { textContent: "" };
    this.focused = false;
    this.className = "";
    this.style = {};
    this._classList = new Set();
  }
  addEventListener(name, callback) {
    this.listeners[name] = callback;
  }
  setAttribute(name, value) {
    this.attributes[name] = value;
  }
  get classList() {
    return {
      add: (...classes) => { classes.forEach(c => this._classList.add(c)); this.className = [...this._classList].join(" "); },
      remove: (...classes) => { classes.forEach(c => this._classList.delete(c)); this.className = [...this._classList].join(" "); },
      contains: c => this._classList.has(c),
      toggle: (c, force) => {
        if (force === undefined) force = !this._classList.has(c);
        if (force) this._classList.add(c); else this._classList.delete(c);
        this.className = [...this._classList].join(" ");
        return force;
      }
    };
  }
  querySelector() {
    return this.buttonLabel;
  }
  replaceChildren(...children) {
    this.children = children;
  }
  append(...children) {
    this.children.push(...children);
  }
  appendChild(child) {
    this.children.push(child);
    return child;
  }
  focus() {
    this.focused = true;
  }
}

function validVideoResult(overrides) {
  return Object.assign({
    media_type: "video",
    analysis_status: "completed",
    container_format: "mp4",
    duration_seconds: 2.0,
    width: 320,
    height: 240,
    frame_rate: 10.0,
    video_codec: "h264",
    has_audio: true,
    audio_codec: "aac",
    audio_sample_rate: 16000,
    audio_channel_count: 2,
    audio_channel_layout: "stereo",
    frame_count: 30,
    analyzed_frame_count: 30,
    frame_results: [
      { index: 0, timestamp_seconds: 0.0, ocr_status: "no_text", extracted_text: "", text_analysis: null, ocr_error: null },
      { index: 10, timestamp_seconds: 1.0, ocr_status: "completed", extracted_text: "عاجل كلمة المرور", text_analysis: { content_type: "text", risk_level: "insufficient_data", risk_score: null, confidence: null, classification: "insufficient_data", evidence: [], limitations: [], recommendations: [], analysis_status: "insufficient_data" }, ocr_error: null }
    ],
    audio_result: {
      analysis_status: "completed",
      speech_status: "no_speech",
      noise_status: "undetermined",
      language_code: null,
      transcript: null,
      content_analysis: null,
      error: null
    },
    overall_risk_level: "low",
    overall_risk_score: 0,
    evidence: [],
    limitations: ["تحليل تجريبي."],
    recommendations: ["تحقق من المصدر."],
    analysis_status_detail: null
  }, overrides || {});
}

function createVideoPage(apiClient, options = {}) {
  const ids = [
    "video-form",
    "video-input",
    "video-filename",
    "video-empty-state",
    "validate-video",
    "video-error",
    "video-status",
    "video-file-info",
    "video-result"
  ];
  const elements = Object.fromEntries(ids.map(function (id) {
    return [id, new FakeElement(id)];
  }));
  const windowListeners = {};
  let lastVideo = null;
  const durationValue = options.duration !== undefined ? options.duration : 2.0;
  const durationShouldFail = !!options.durationFail;
  const document = {
    createTextNode: function (text) {
      return { textContent: text, children: [] };
    },
    getElementById: function (id) {
      return elements[id] || null;
    },
    createElement: function (tagName) {
      if (tagName === "video") {
        const video = new FakeElement("video");
        video.duration = durationValue;
        video.src = null;
        video.onloadedmetadata = null;
        video.onerror = null;
        lastVideo = video;
        return video;
      }
      const element = new FakeElement(tagName);
      element.tagName = tagName;
      return element;
    }
  };
  const globalURL = {
    createObjectURL: function () { return "blob:fake"; },
    revokeObjectURL: function () { }
  };
  const scriptPath = path.join(__dirname, "..", "js", "video-page.js");
  const script = fs.readFileSync(scriptPath, "utf8");
  vm.runInNewContext(script, {
    document: document,
    URL: globalURL,
    AbortController: AbortController,
    setTimeout: setTimeout,
    clearTimeout: clearTimeout,
    window: {
      MirsadApiClient: apiClient,
      addEventListener: function (name, callback) {
        windowListeners[name] = callback;
      }
    },
    Intl: Intl
  });
  elements._windowListeners = windowListeners;
  elements._video = lastVideo;
  elements.triggerLoad = function () {
    if (lastVideo && lastVideo.onloadedmetadata) {
      lastVideo.onloadedmetadata();
    }
  };
  elements.triggerError = function () {
    if (lastVideo && lastVideo.onerror) {
      lastVideo.onerror();
    }
  };
  return elements;
}

async function submitForm(elements) {
  const form = elements["video-form"];
  const promise = form.listeners.submit({ preventDefault: function () {} });
  return promise;
}

test("video page uploads and renders a successful analysis", async function () {
  let submitted = null;
  const elements = createVideoPage({
    analyzeVideo: async function (file, filename, options) {
      submitted = { file: file, filename: filename, signal: options && options.signal };
      return validVideoResult();
    }
  }, { duration: 2.0 });

  const fileInput = elements["video-input"];
  fileInput.files = [{ name: "sample.mp4", size: 1234 }];
  elements["video-empty-state"].hidden = true;
  elements["video-filename"].value = "sample.mp4";

  const submitPromise = submitForm(elements);
  elements.triggerLoad();
  await submitPromise;

  assert.equal(submitted.file.name, "sample.mp4");
  assert.equal(submitted.filename, "sample.mp4");
  assert.ok(submitted.signal, "an AbortSignal should be passed");
  assert.equal(typeof submitted.signal.aborted, "boolean");
  assert.equal(elements["video-error"].hidden, true, "no error should be shown on success");
  assert.ok(elements["video-result"].children.length > 0, "results should be rendered into the slot");
  assert.equal(elements["video-result"].children[0].className, "result-card video-validation-result");
});

test("video page rejects empty filename before upload", async function () {
  let apiCalled = false;
  const elements = createVideoPage({
    analyzeVideo: async function () {
      apiCalled = true;
      return validVideoResult();
    }
  }, { duration: 2.0 });

  const fileInput = elements["video-input"];
  fileInput.files = [{ name: "sample.mp4" }];
  elements["video-empty-state"].hidden = true;
  elements["video-filename"].value = "";

  const submitPromise = submitForm(elements);
  elements.triggerLoad();
  await submitPromise;

  assert.equal(apiCalled, false, "analyzeVideo must not be called for empty filename");
  assert.equal(elements["video-error"].hidden, false, "validation error should be shown");
});

test("video page rejects duration over five minutes", async function () {
  let apiCalled = false;
  const elements = createVideoPage({
    analyzeVideo: async function () {
      apiCalled = true;
      return validVideoResult();
    }
  }, { duration: 400 });

  const fileInput = elements["video-input"];
  fileInput.files = [{ name: "long.mp4" }];
  elements["video-empty-state"].hidden = true;
  elements["video-filename"].value = "long.mp4";

  const submitPromise = submitForm(elements);
  elements.triggerLoad();
  await submitPromise;

  assert.equal(apiCalled, false, "analyzeVideo must not be called when duration exceeds limit");
  assert.equal(elements["video-error"].hidden, false, "duration error should be shown");
});

test("video page shows a visible error on network failure and restores controls", async function () {
  const elements = createVideoPage({
    analyzeVideo: async function () {
      throw { code: "network_error", message: "Unable to reach the Mirsad API." };
    }
  }, { duration: 2.0 });

  const fileInput = elements["video-input"];
  fileInput.files = [{ name: "sample.mp4" }];
  elements["video-empty-state"].hidden = true;
  elements["video-filename"].value = "sample.mp4";

  const submitPromise = submitForm(elements);
  elements.triggerLoad();
  await submitPromise;

  assert.equal(elements["video-error"].hidden, false, "network error should be visible");
  assert.ok(elements["video-error"].textContent.includes("اتصال"), "Arabic network error message");
});

test("video page shows a visible error on invalid backend response", async function () {
  const elements = createVideoPage({
    analyzeVideo: async function () {
      throw { code: "invalid_response", message: "invalid response" };
    }
  }, { duration: 2.0 });

  const fileInput = elements["video-input"];
  fileInput.files = [{ name: "sample.mp4" }];
  elements["video-empty-state"].hidden = true;
  elements["video-filename"].value = "sample.mp4";

  const submitPromise = submitForm(elements);
  elements.triggerLoad();
  await submitPromise;

  assert.equal(elements["video-error"].hidden, false, "invalid response error should be visible");
  assert.equal(elements["video-result"].children.length, 0, "no results should be rendered on invalid response");
});

test("video page renders audio content analysis evidence when present", async function () {
  const elements = createVideoPage({
    analyzeVideo: async function () {
      return validVideoResult({
        audio_result: {
          analysis_status: "completed",
          speech_status: "processed",
          noise_status: "not_significant",
          language_code: "ar",
          transcript: "كلمة المرور ورمز التحقق",
          content_analysis: {
            risk_level: "high",
            risk_score: 70,
            classification: "potentially_suspicious",
            evidence: [{
              id: "credential-request",
              title: "طلب بيانات اعتماد",
              explanation: "يطلب النص الصوتي كلمة مرور أو رمز تحقق."
            }],
            limitations: ["التحليل المحلي محدود."],
            recommendations: ["لا تشارك كلمة المرور."],
            analysis_status: "completed",
            transcript_used: "كلمة المرور ورمز التحقق"
          },
          error: null
        },
        overall_risk_level: "high",
        overall_risk_score: 70,
        evidence: [{
          id: "credential-request",
          title: "طلب بيانات اعتماد",
          explanation: "يطلب النص الصوتي كلمة مرور أو رمز تحقق."
        }]
      });
    }
  }, { duration: 2.0 });

  const fileInput = elements["video-input"];
  fileInput.files = [{ name: "sample.mp4" }];
  elements["video-empty-state"].hidden = true;
  elements["video-filename"].value = "sample.mp4";

  const submitPromise = submitForm(elements);
  elements.triggerLoad();
  await submitPromise;

  const resultHtml = elements["video-result"].children[0];
  let text = "";
  function collect(node) {
    if (node.textContent) text += node.textContent + "\n";
    (node.children || []).forEach(collect);
  }
  collect(resultHtml);
  assert.ok(text.includes("كلمة المرور"), "transcript should appear in rendered result");
  assert.ok(text.includes("طلب بيانات اعتماد"), "audio evidence should appear in rendered result");
  assert.ok(text.includes("مرتفع"), "risk level should appear in rendered result");
});

test("video page treats insufficient_data as not safe and renders it", async function () {
  const elements = createVideoPage({
    analyzeVideo: async function () {
      return validVideoResult({
        analysis_status: "insufficient_data",
        overall_risk_level: "insufficient_data",
        overall_risk_score: null,
        evidence: [],
        limitations: ["لا يوجد محتوى نصي أو صوتي مفيد."],
        recommendations: ["اختر فيديو يحتوي على نص أو كلام."],
        analysis_status_detail: "No meaningful text or speech content could be extracted from the video."
      });
    }
  }, { duration: 2.0 });

  const fileInput = elements["video-input"];
  fileInput.files = [{ name: "empty.mp4" }];
  elements["video-empty-state"].hidden = true;
  elements["video-filename"].value = "empty.mp4";

  const submitPromise = submitForm(elements);
  elements.triggerLoad();
  await submitPromise;

  assert.equal(elements["video-error"].hidden, true, "insufficient_data is not an error");
  const resultHtml = elements["video-result"].children[0];
  let text = "";
  function collect(node) {
    if (node.textContent) text += node.textContent + "\n";
    (node.children || []).forEach(collect);
  }
  collect(resultHtml);
  assert.ok(text.includes("غير كافٍ") || text.includes("بيانات غير كافية"), "insufficient_data should be shown as not safe");
});

test("video page aborts and shows cancelled state when request is aborted", async function () {
  const elements = createVideoPage({
    analyzeVideo: async function () {
      throw { code: "aborted", message: "تم إيقاف طلب الفحص." };
    }
  }, { duration: 2.0 });

  const fileInput = elements["video-input"];
  fileInput.files = [{ name: "sample.mp4" }];
  elements["video-empty-state"].hidden = true;
  elements["video-filename"].value = "sample.mp4";

  const submitPromise = submitForm(elements);
  elements.triggerLoad();
  await submitPromise;

  assert.equal(elements["video-error"].hidden, false, "aborted error should be visible");
  assert.ok(elements["video-error"].textContent.includes("إيقاف"), "Arabic cancelled message");
});

test("video page metadata read failure does not block upload", async function () {
  let apiCalled = false;
  const elements = createVideoPage({
    analyzeVideo: async function () {
      apiCalled = true;
      return validVideoResult();
    }
  }, { durationFail: true });

  const fileInput = elements["video-input"];
  fileInput.files = [{ name: "sample.mp4" }];
  elements["video-empty-state"].hidden = true;
  elements["video-filename"].value = "sample.mp4";

  const submitPromise = submitForm(elements);
  elements.triggerError();
  await submitPromise;

  assert.equal(apiCalled, true, "upload should proceed even when duration metadata cannot be read");
  assert.ok(elements["video-result"].children.length > 0, "results should render");
});
