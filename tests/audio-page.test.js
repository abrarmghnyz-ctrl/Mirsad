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
      throw { status: 415 };
    }
  });
  const fileInput = elements["audio-input"];
  const filenameInput = elements["audio-filename"];
  fileInput.files = [originalFile];
  elements["audio-empty-state"].hidden = true;
  filenameInput.value = "edited-name.mp3";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(submitted.file, originalFile);
  assert.equal(submitted.filename, "edited-name.mp3");
  assert.equal(originalFile.name, "original.wav");
  assert.equal(elements["audio-error"].textContent, "صيغة الصوت غير مدعومة أو لا تطابق محتوى الملف.");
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
  assert.equal(elements["audio-error"].textContent, "اسم الملف فارغ؛ أدخل اسماً صالحاً قبل الفحص.");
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
  elements["audio-filename"].value = "recording.exe";

  await elements["audio-form"].listeners.submit({ preventDefault: function () {} });

  assert.equal(apiCalled, false);
  assert.equal(
    elements["audio-error"].textContent,
    "امتداد اسم الملف غير مدعوم؛ اختر امتداداً صوتياً مدعوماً."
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

  for (const badName of [".wav", "  .mp3", "..wav"]) {
    elements["audio-filename"].value = badName;
    await elements["audio-form"].listeners.submit({ preventDefault: function () {} });
    assert.equal(apiCalled, false);
    assert.equal(
      elements["audio-error"].textContent,
      "اسم الملف غير صالح؛ أدخل اسماً متبوعاً بامتداد صوتي مدعوم."
    );
  }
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
  assert.match(audioHtml, /تجريبي/);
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
        feature: "experimental_audio_input_validation",
        status: "validated",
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
      expectedTexts: ["تمت معالجة الصوت", "لم تُرصد ضوضاء ملحوظة", "العربية (ar)", "مرحبا بكم", "لا يثبت أن الصوت آمن"]
    },
    {
      response: {
        feature: "experimental_audio_input_validation",
        status: "validated",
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
      expectedTexts: ["الكلام غير واضح أو يتعذر فهمه", "رُصدت ضوضاء ملحوظة"]
    },
    {
      response: {
        feature: "experimental_audio_input_validation",
        status: "validated",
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
      expectedTexts: ["لم يتم رصد كلام", "تعذر تقدير مستوى الضوضاء"]
    },
    {
      response: {
        feature: "experimental_audio_input_validation",
        status: "validated",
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
      expectedTexts: ["لغة الكلام غير مدعومة", "fr"]
    }
  ];

  for (const testCase of cases) {
    const elements = createAudioPage({
      validateAudio: async function () {
        return testCase.response;
      }
    });
    elements["audio-input"].files = [{ name: "sample." + testCase.response.format.toLowerCase() }];
    elements["audio-filename"].value = "sample." + testCase.response.format.toLowerCase();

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
