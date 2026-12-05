"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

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
  }

  addEventListener(name, callback) {
    this.listeners[name] = callback;
  }

  setAttribute(name, value) {
    this.attributes[name] = value;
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

  focus() {
    this.focused = true;
  }
}

function createAudioPage(apiClient) {
  const ids = [
    "audio-form",
    "audio-input",
    "audio-filename",
    "audio-empty-state",
    "validate-audio",
    "audio-error",
    "audio-result"
  ];
  const elements = Object.fromEntries(ids.map(function (id) {
    return [id, new FakeElement(id)];
  }));
  const windowListeners = {};
  const document = {
    getElementById: function (id) {
      return elements[id] || null;
    },
    createElement: function (tagName) {
      const element = new FakeElement(tagName);
      element.tagName = tagName;
      return element;
    }
  };
  const scriptPath = path.join(__dirname, "..", "js", "audio-page.js");
  const script = fs.readFileSync(scriptPath, "utf8");
  vm.runInNewContext(script, {
    document: document,
    window: {
      MirsadApiClient: apiClient,
      addEventListener: function (name, callback) {
        windowListeners[name] = callback;
      }
    },
    Intl: Intl
  });
  elements._windowListeners = windowListeners;
  return elements;
}

test("audio page sends an edited filename without changing the selected file", async function () {
  const originalFile = { name: "original.wav" };
  let submitted;
  const elements = createAudioPage({
    validateAudio: async function (file, filename) {
      submitted = { file: file, filename: filename };
      return {
        feature: "audio_security_analysis",
        status: "completed",
        technical_validation: {
          format: "WAV",
          codec: "pcm_s16le",
          sample_rate_hz: 16000,
          channel_count: 1,
          channel_layout: "mono",
          duration_seconds: 1.0,
          samples_per_channel: 16000,
          data_bytes: 32000,
          file_size_bytes: 32044,
          speech_status: "processed",
          noise_status: "not_significant",
          language_code: "ar",
          transcript: "مرحبا"
        },
        content_analysis: {
          risk_level: "low",
          risk_score: 0,
          classification: "no_strong_indicators",
          evidence: [],
          limitations: ["Test limitation."],
          recommendations: ["Test recommendation."],
          analysis_status: "completed",
          transcript_used: "مرحبا"
        },
        authenticity: {
          status: "unavailable",
          detail: "Test detail.",
          limitations: ["Test limitation."]
        }
      };
    }
  });
  const fileInput = elements["audio-input"];
  const filenameInput = elements["audio-filename"];
  fileInput.files = [originalFile];
  elements["audio-empty-state"].hidden = true;
  filenameInput.value = "my edited file.wav";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(submitted.file, originalFile);
  assert.equal(submitted.filename, "my edited file.wav");
  assert.equal(originalFile.name, "original.wav");
  assert.equal(elements["audio-error"].hidden, true);
  assert.equal(elements["audio-result"].children.length, 1);
});

test("audio page lets the user clear the filename but rejects submission", async function () {
  let apiCalled = false;
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCalled = true;
    }
  });
  const fileInput = elements["audio-input"];
  const filenameInput = elements["audio-filename"];
  fileInput.files = [{ name: "recording.wav" }];
  elements["audio-empty-state"].hidden = true;
  filenameInput.value = "";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCalled, false);
  assert.equal(elements["audio-error"].textContent, "الاسم غير صحيح او الاسم غير موجود؛ تأكد من الاسم");
  assert.equal(filenameInput.focused, true);
});

test("audio page rejects a filename with an unsupported extension", async function () {
  let apiCalled = false;
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCalled = true;
    }
  });
  elements["audio-input"].files = [{ name: "recording.wav" }];
  elements["audio-filename"].value = "my test recording.exe";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCalled, false);
  assert.equal(
    elements["audio-error"].textContent,
    "امتداد الصوت غير مدعوم او الامتداد خطأ؛ اختر امتداداً صوتياً مدعوماً او امتداد صحيح."
  );
});

test("audio page rejects dotfiles and missing filename stems before submission", async function () {
  let apiCalled = false;
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCalled = true;
    }
  });
  elements["audio-input"].files = [{ name: "recording.wav" }];

  // Cases with dot at start (no valid stem) - extension error
  for (const badName of [".wav", "  .mp3"]) {
    elements["audio-filename"].value = badName;
    await elements["audio-form"].listeners.submit({ preventDefault: function () {} });
    assert.equal(apiCalled, false);
    assert.equal(
      elements["audio-error"].textContent,
      "امتداد الصوت غير مدعوم او الامتداد خطأ؛ اختر امتداداً صوتياً مدعوماً او امتداد صحيح."
    );
  }

  // Case with invalid stem (..wav) - filename error
  elements["audio-filename"].value = "..wav";
  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });
  assert.equal(apiCalled, false);
  assert.equal(
    elements["audio-error"].textContent,
    "الاسم غير صحيح او الاسم غير موجود؛ تأكد من الاسم"
  );
});

test("index and audio pages use the required Arabic labels and wording", function () {
  const indexHtml = fs.readFileSync(path.join(__dirname, "..", "index.html"), "utf8");
  const audioHtml = fs.readFileSync(path.join(__dirname, "..", "pages", "audio.html"), "utf8");

  assert.match(indexHtml, /<a href="pages\/audio\.html">فحص الصوت<\/a>/);
  assert.doesNotMatch(indexHtml, /فحص WAV/);
  assert.match(audioHtml, /<title>فحص الصوت \| مرصاد<\/title>/);
  assert.match(audioHtml, /<h1>فحص الصوت<\/h1>/);
  assert.match(audioHtml, />اختيار صوت<\/label>/);
  assert.match(audioHtml, />لم يتم اختيار الصوت<\/span>/);
  assert.match(audioHtml, /فحص إرشادي/);
});

function collectText(node) {
  if (!node) return "";
  const own = typeof node.textContent === "string" ? node.textContent : "";
  const kids = Array.isArray(node.children) ? node.children.map(collectText).join(" | ") : "";
  return [own, kids].filter(Boolean).join(" | ");
}

test("audio page displays distinct Arabic messages for all analysis outcomes and clears on pagehide", async function () {
  const cases = [
    {
      response: {
        feature: "audio_security_analysis",
        status: "completed",
        technical_validation: {
          format: "MP3",
          codec: "mp3float",
          sample_rate_hz: 16000,
          channel_count: 1,
          channel_layout: "mono",
          duration_seconds: 1.5,
          samples_per_channel: 24000,
          data_bytes: null,
          file_size_bytes: 12000,
          speech_status: "processed",
          noise_status: "not_significant",
          language_code: "ar",
          transcript: "مرحبا بكم"
        },
        content_analysis: {
          risk_level: "low",
          risk_score: 0,
          classification: "no_strong_indicators",
          evidence: [],
          limitations: ["يقوم التحليل بقواعد محلية على النص المنقول فقط ولا يثبت سلامة المحتوى أو الاحتيال.", "قد تفوت القواعد رسائل مصاغة بطرق غير متوقعة وقد تنتج مؤشرات خاطئة.", "لا يقيّم هذا التحليل أصالة التسجيل الصوتي أو كشف التزييف العميق."],
          recommendations: ["لم تظهر مؤشرات قوية وفق القواعد الحالية، لكن ذلك لا يثبت أن المحتوى آمن.", "تحقق من هوية المتصل ومصدر أي طلب قبل مشاركة معلومات أو اتخاذ إجراء."],
          analysis_status: "completed",
          transcript_used: "مرحبا بكم"
        },
        authenticity: {
          status: "unavailable",
          detail: "كشف التزييف العميق للصوت غير متاح في هذه النسخة.",
          limitations: ["لا يتم إجراء تحليل لأصالة التسجيل أو كشف التوليد بالذكاء الاصطناعي.", "قد يكون التسجيل حقيقياً أو معدلاً؛ هذا التحليل لا يثبت أي منهما."]
        }
      },
      expectedTexts: ["تمت معالجة الصوت", "لم تُرصد ضوضاء ملحوظة وفق الفحص الإرشادي", "العربية (ar)", "مرحبا بكم", "مؤشر الخطورة", "منخفض", "0 / 100"]
    },
    {
      response: {
        feature: "audio_security_analysis",
        status: "completed",
        technical_validation: {
          format: "WAV",
          codec: "pcm_s16le",
          sample_rate_hz: 16000,
          channel_count: 1,
          channel_layout: "mono",
          duration_seconds: 1.0,
          samples_per_channel: 16000,
          data_bytes: 32000,
          file_size_bytes: 32044,
          speech_status: "unintelligible",
          noise_status: "significant_noise",
          language_code: "en",
          transcript: null
        },
        content_analysis: {
          risk_level: "insufficient_data",
          risk_score: null,
          classification: "insufficient_data",
          evidence: [],
          limitations: ["لا يوجد نص منقول لتحليله."],
          recommendations: ["تحقق من اكتمال البيانات وأدخل محتوى واضحاً قبل إعادة التحليل."],
          analysis_status: "insufficient_data",
          transcript_used: ""
        },
        authenticity: {
          status: "unavailable",
          detail: "كشف التزييف العميق للصوت غير متاح في هذه النسخة.",
          limitations: ["لا يتم إجراء تحليل لأصالة التسجيل أو كشف التوليد بالذكاء الاصطناعي.", "قد يكون التسجيل حقيقياً أو معدلاً؛ هذا التحليل لا يثبت أي منهما."]
        }
      },
      expectedTexts: ["الكلام غير واضح أو يتعذر فهمه", "رُصدت ضوضاء ملحوظة (فحص إرشادي)", "لا يوجد نص منقول لتحليله."]
    },
    {
      response: {
        feature: "audio_security_analysis",
        status: "completed",
        technical_validation: {
          format: "FLAC",
          codec: "flac",
          sample_rate_hz: 16000,
          channel_count: 1,
          channel_layout: "mono",
          duration_seconds: 1.0,
          samples_per_channel: 16000,
          data_bytes: null,
          file_size_bytes: 8000,
          speech_status: "no_speech",
          noise_status: "undetermined",
          language_code: null,
          transcript: null
        },
        content_analysis: {
          risk_level: "insufficient_data",
          risk_score: null,
          classification: "insufficient_data",
          evidence: [],
          limitations: ["لا يوجد نص منقول لتحليله."],
          recommendations: ["تحقق من اكتمال البيانات وأدخل محتوى واضحاً قبل إعادة التحليل."],
          analysis_status: "insufficient_data",
          transcript_used: ""
        },
        authenticity: {
          status: "unavailable",
          detail: "كشف التزييف العميق للصوت غير متاح في هذه النسخة.",
          limitations: ["لا يتم إجراء تحليل لأصالة التسجيل أو كشف التوليد بالذكاء الاصطناعي.", "قد يكون التسجيل حقيقياً أو معدلاً؛ هذا التحليل لا يثبت أي منهما."]
        }
      },
      expectedTexts: ["لم يتم رصد كلام", "تعذر تقدير مستوى الضوضاء", "لا يوجد نص منقول لتحليله."]
    },
    {
      response: {
        feature: "audio_security_analysis",
        status: "completed",
        technical_validation: {
          format: "OGG",
          codec: "opus",
          sample_rate_hz: 48000,
          channel_count: 1,
          channel_layout: "mono",
          duration_seconds: 1.0,
          samples_per_channel: 48000,
          data_bytes: null,
          file_size_bytes: 5000,
          speech_status: "unsupported_language",
          noise_status: "undetermined",
          language_code: "fr",
          transcript: null
        },
        content_analysis: {
          risk_level: "insufficient_data",
          risk_score: null,
          classification: "insufficient_data",
          evidence: [],
          limitations: ["لا يوجد نص منقول لتحليله."],
          recommendations: ["تحقق من اكتمال البيانات وأدخل محتوى واضحاً قبل إعادة التحليل."],
          analysis_status: "insufficient_data",
          transcript_used: ""
        },
        authenticity: {
          status: "unavailable",
          detail: "كشف التزييف العميق للصوت غير متاح في هذه النسخة.",
          limitations: ["لا يتم إجراء تحليل لأصالة التسجيل أو كشف التوليد بالذكاء الاصطناعي.", "قد يكون التسجيل حقيقياً أو معدلاً؛ هذا التحليل لا يثبت أي منهما."]
        }
      },
      expectedTexts: ["لغة الكلام غير مدعومة", "fr", "لا يوجد نص منقول لتحليله."]
    }
  ];

  for (const testCase of cases) {
    const elements = createAudioPage({
      validateAudio: async function () {
        return testCase.response;
      }
    });
    const format = testCase.response.technical_validation.format.toLowerCase();
    elements["audio-input"].files = [{ name: "sample test file." + format }];
    elements["audio-filename"].value = "sample test file." + format;

    await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

    assert.equal(elements["audio-error"].hidden, true);
    assert.equal(elements["audio-result"].children.length, 1);
    const rendered = collectText(elements["audio-result"].children[0]);
    for (const expected of testCase.expectedTexts) {
      assert.ok(rendered.includes(expected), "Expected rendered card to include: " + expected);
    }

    elements._windowListeners.pagehide();
    assert.equal(elements["audio-result"].children.length, 0);
    assert.equal(elements["audio-filename"].value, "");
  }
});

test("audio page filename validation blocks API request for empty filename", async function () {
  let apiCallCount = 0;
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCallCount++;
    }
  });
  elements["audio-input"].files = [{ name: "recording.wav" }];
  elements["audio-empty-state"].hidden = true;
  elements["audio-filename"].value = "";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCallCount, 0);
  assert.equal(elements["audio-error"].textContent, "الاسم غير صحيح او الاسم غير موجود؛ تأكد من الاسم");
});

test("audio page filename validation blocks API request for whitespace-only filename", async function () {
  let apiCallCount = 0;
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCallCount++;
    }
  });
  elements["audio-input"].files = [{ name: "recording.wav" }];
  elements["audio-empty-state"].hidden = true;
  elements["audio-filename"].value = "   ";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCallCount, 0);
  assert.equal(elements["audio-error"].textContent, "الاسم غير صحيح او الاسم غير موجود؛ تأكد من الاسم");
});

test("audio page filename validation blocks API request for filename without extension", async function () {
  let apiCallCount = 0;
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCallCount++;
    }
  });
  elements["audio-input"].files = [{ name: "recording.wav" }];
  elements["audio-empty-state"].hidden = true;
  elements["audio-filename"].value = "recording";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCallCount, 0);
  assert.equal(elements["audio-error"].textContent, "امتداد الصوت غير مدعوم او الامتداد خطأ؛ اختر امتداداً صوتياً مدعوماً او امتداد صحيح.");
});

test("audio page filename validation blocks API request for unsupported extension", async function () {
  let apiCallCount = 0;
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCallCount++;
    }
  });
  elements["audio-input"].files = [{ name: "recording.wav" }];
  elements["audio-empty-state"].hidden = true;
  elements["audio-filename"].value = "my test recording.exe";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCallCount, 0);
  assert.equal(
    elements["audio-error"].textContent,
    "امتداد الصوت غير مدعوم او الامتداد خطأ؛ اختر امتداداً صوتياً مدعوماً او امتداد صحيح."
  );
});

test("audio page filename validation blocks API request for invalid filename characters", async function () {
  let apiCallCount = 0;
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCallCount++;
    }
  });
  elements["audio-input"].files = [{ name: "recording.wav" }];
  elements["audio-empty-state"].hidden = true;

  for (const badName of ["rec/ording.wav", "rec\\ording.wav", "rec\x00rding.wav", "recording\u007f.wav"]) {
    apiCallCount = 0;
    elements["audio-filename"].value = badName;
    await elements["audio-form"].listeners.submit({ preventDefault: function () {} });
    assert.equal(apiCallCount, 0);
    assert.equal(
      elements["audio-error"].textContent,
      "الاسم غير صحيح او الاسم غير موجود؛ تأكد من الاسم"
    );
  }
});

test("audio page filename validation blocks API request when user edits valid to invalid before clicking", async function () {
  let apiCallCount = 0;
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCallCount++;
    }
  });
  elements["audio-input"].files = [{ name: "recording.wav" }];
  elements["audio-empty-state"].hidden = true;
  elements["audio-filename"].value = "my valid name.wav";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });
  assert.equal(apiCallCount, 1); // First submission with valid name - API called

  // Now change to invalid name and submit again
  elements["audio-filename"].value = "";
  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });
  assert.equal(apiCallCount, 1); // Still 1 - second call was blocked
  assert.equal(elements["audio-error"].textContent, "الاسم غير صحيح او الاسم غير موجود؛ تأكد من الاسم");
});

test("audio page allows valid filename and makes exactly one API request", async function () {
  let apiCallCount = 0;
  const mockResponse = {
    feature: "audio_security_analysis",
    status: "completed",
    technical_validation: {
      format: "WAV",
      codec: "pcm_s16le",
      sample_rate_hz: 16000,
      channel_count: 1,
      channel_layout: "mono",
      duration_seconds: 1.0,
      samples_per_channel: 16000,
      data_bytes: 32000,
      file_size_bytes: 32044,
      speech_status: "processed",
      noise_status: "not_significant",
      language_code: "ar",
      transcript: "مرحبا"
    },
    content_analysis: {
      risk_level: "low",
      risk_score: 0,
      classification: "no_strong_indicators",
      evidence: [],
      limitations: ["Test limitation."],
      recommendations: ["Test recommendation."],
      analysis_status: "completed",
      transcript_used: "مرحبا"
    },
    authenticity: {
      status: "unavailable",
      detail: "Test detail.",
      limitations: ["Test limitation."]
    }
  };
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCallCount++;
      return mockResponse;
    }
  });
  elements["audio-input"].files = [{ name: "recording.wav" }];
  elements["audio-empty-state"].hidden = true;
  elements["audio-filename"].value = "my test audio.wav";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCallCount, 1);
  assert.equal(elements["audio-error"].hidden, true);
  assert.equal(elements["audio-result"].children.length, 1);
});

test("audio page allows correcting invalid filename and retrying successfully", async function () {
  let apiCallCount = 0;
  const mockResponse = {
    feature: "audio_security_analysis",
    status: "completed",
    technical_validation: {
      format: "WAV",
      codec: "pcm_s16le",
      sample_rate_hz: 16000,
      channel_count: 1,
      channel_layout: "mono",
      duration_seconds: 1.0,
      samples_per_channel: 16000,
      data_bytes: 32000,
      file_size_bytes: 32044,
      speech_status: "processed",
      noise_status: "not_significant",
      language_code: "ar",
      transcript: "مرحبا"
    },
    content_analysis: {
      risk_level: "low",
      risk_score: 0,
      classification: "no_strong_indicators",
      evidence: [],
      limitations: ["Test limitation."],
      recommendations: ["Test recommendation."],
      analysis_status: "completed",
      transcript_used: "مرحبا"
    },
    authenticity: {
      status: "unavailable",
      detail: "Test detail.",
      limitations: ["Test limitation."]
    }
  };
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCallCount++;
      return mockResponse;
    }
  });
  elements["audio-input"].files = [{ name: "recording.wav" }];
  elements["audio-empty-state"].hidden = true;

  // First attempt with invalid filename
  elements["audio-filename"].value = "";
  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });
  assert.equal(apiCallCount, 0);
  assert.equal(elements["audio-error"].textContent, "الاسم غير صحيح او الاسم غير موجود؛ تأكد من الاسم");

  // Correct the filename and retry
  elements["audio-filename"].value = "my corrected name.wav";
  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCallCount, 1);
  assert.equal(elements["audio-error"].hidden, true);
  assert.equal(elements["audio-result"].children.length, 1);
});

test("audio page rejects single-word stem as invalid filename", async function () {
  let apiCallCount = 0;
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCallCount++;
    }
  });
  elements["audio-input"].files = [{ name: "recording.wav" }];
  elements["audio-empty-state"].hidden = true;
  elements["audio-filename"].value = "WhatsApp.aac";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCallCount, 0);
  assert.equal(
    elements["audio-error"].textContent,
    "الاسم غير صحيح او الاسم غير موجود؛ تأكد من الاسم"
  );
});

test("audio page rejects WhatsApp with space before extension as invalid filename", async function () {
  let apiCallCount = 0;
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCallCount++;
    }
  });
  elements["audio-input"].files = [{ name: "recording.aac" }];
  elements["audio-empty-state"].hidden = true;
  elements["audio-filename"].value = "WhatsApp .aac";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCallCount, 0);
  assert.equal(
    elements["audio-error"].textContent,
    "الاسم غير صحيح او الاسم غير موجود؛ تأكد من الاسم"
  );
});

test("audio page accepts valid WhatsApp filename with timestamp", async function () {
  let apiCallCount = 0;
  const mockResponse = {
    feature: "audio_security_analysis",
    status: "completed",
    technical_validation: {
      format: "AAC",
      codec: "aac",
      sample_rate_hz: 16000,
      channel_count: 1,
      channel_layout: "mono",
      duration_seconds: 1.0,
      samples_per_channel: 16000,
      data_bytes: 32000,
      file_size_bytes: 32044,
      speech_status: "processed",
      noise_status: "not_significant",
      language_code: "ar",
      transcript: "مرحبا"
    },
    content_analysis: {
      risk_level: "low",
      risk_score: 0,
      classification: "no_strong_indicators",
      evidence: [],
      limitations: ["Test limitation."],
      recommendations: ["Test recommendation."],
      analysis_status: "completed",
      transcript_used: "مرحبا"
    },
    authenticity: {
      status: "unavailable",
      detail: "Test detail.",
      limitations: ["Test limitation."]
    }
  };
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCallCount++;
      return mockResponse;
    }
  });
  elements["audio-input"].files = [{ name: "recording.aac" }];
  elements["audio-empty-state"].hidden = true;
  elements["audio-filename"].value = "WhatsApp Audio 2026-12-01 at 5.52.33 PM.aac";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCallCount, 1);
  assert.equal(elements["audio-error"].hidden, true);
  assert.equal(elements["audio-result"].children.length, 1);
});

test("audio page rejects short label WhatsApp Audio", async function () {
  let apiCallCount = 0;
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCallCount++;
    }
  });
  elements["audio-input"].files = [{ name: "recording.aac" }];
  elements["audio-empty-state"].hidden = true;
  elements["audio-filename"].value = "WhatsApp Audio.aac";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCallCount, 0);
  assert.equal(
    elements["audio-error"].textContent,
    "الاسم غير صحيح او الاسم غير موجود؛ تأكد من الاسم"
  );
});

test("audio page rejects WhatsApp with space before extension", async function () {
  let apiCallCount = 0;
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCallCount++;
    }
  });
  elements["audio-input"].files = [{ name: "recording.aac" }];
  elements["audio-empty-state"].hidden = true;
  elements["audio-filename"].value = "WhatsApp .aac";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCallCount, 0);
  assert.equal(
    elements["audio-error"].textContent,
    "الاسم غير صحيح او الاسم غير موجود؛ تأكد من الاسم"
  );
});

test("audio page rejects unsupported extension .a", async function () {
  let apiCallCount = 0;
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCallCount++;
    }
  });
  elements["audio-input"].files = [{ name: "recording.aac" }];
  elements["audio-empty-state"].hidden = true;
  elements["audio-filename"].value = "WhatsApp Audio 2026-12-01 at 5.52.33 PM.a";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCallCount, 0);
  assert.equal(
    elements["audio-error"].textContent,
    "امتداد الصوت غير مدعوم او الامتداد خطأ؛ اختر امتداداً صوتياً مدعوماً او امتداد صحيح."
  );
});

test("audio page rejects unsupported extension .ffi", async function () {
  let apiCallCount = 0;
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCallCount++;
    }
  });
  elements["audio-input"].files = [{ name: "recording.aac" }];
  elements["audio-empty-state"].hidden = true;
  elements["audio-filename"].value = "WhatsApp Audio 2026-12-01 at 5.52.33 PM.ffi";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCallCount, 0);
  assert.equal(
    elements["audio-error"].textContent,
    "امتداد الصوت غير مدعوم او الامتداد خطأ؛ اختر امتداداً صوتياً مدعوماً او امتداد صحيح."
  );
});
test("audio page rejects filename with extension mismatch", async function () {
  let apiCallCount = 0;
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCallCount++;
    }
  });
  elements["audio-input"].files = [{ name: "recording.wav" }];
  elements["audio-empty-state"].hidden = true;
  elements["audio-filename"].value = "my test recording.aac";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCallCount, 0);
  assert.equal(
    elements["audio-error"].textContent,
    "امتداد الصوت غير مدعوم او الامتداد خطأ؛ اختر امتداداً صوتياً مدعوماً او امتداد صحيح."
  );
});

test("audio page rejects filename with extension mismatch (different case)", async function () {
  let apiCallCount = 0;
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCallCount++;
    }
  });
  elements["audio-input"].files = [{ name: "recording.WAV" }];
  elements["audio-empty-state"].hidden = true;
  elements["audio-filename"].value = "my test recording.mp3";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCallCount, 0);
  assert.equal(
    elements["audio-error"].textContent,
    "امتداد الصوت غير مدعوم او الامتداد خطأ؛ اختر امتداداً صوتياً مدعوماً او امتداد صحيح."
  );
});

test("audio page accepts filename with matching extension", async function () {
  let apiCallCount = 0;
  const mockResponse = {
    feature: "audio_security_analysis",
    status: "completed",
    technical_validation: {
      format: "WAV",
      codec: "pcm_s16le",
      sample_rate_hz: 16000,
      channel_count: 1,
      channel_layout: "mono",
      duration_seconds: 1.0,
      samples_per_channel: 16000,
      data_bytes: 32000,
      file_size_bytes: 32044,
      speech_status: "processed",
      noise_status: "not_significant",
      language_code: "ar",
      transcript: "مرحبا"
    },
    content_analysis: {
      risk_level: "low",
      risk_score: 0,
      classification: "no_strong_indicators",
      evidence: [],
      limitations: ["Test limitation."],
      recommendations: ["Test recommendation."],
      analysis_status: "completed",
      transcript_used: "مرحبا"
    },
    authenticity: {
      status: "unavailable",
      detail: "Test detail.",
      limitations: ["Test limitation."]
    }
  };
  const elements = createAudioPage({
    validateAudio: async function () {
      apiCallCount++;
      return mockResponse;
    }
  });
  elements["audio-input"].files = [{ name: "recording.wav" }];
  elements["audio-empty-state"].hidden = true;
  elements["audio-filename"].value = "my test audio.wav";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCallCount, 1);
  assert.equal(elements["audio-error"].hidden, true);
  assert.equal(elements["audio-result"].children.length, 1);
});
