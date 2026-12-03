"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const apiClientModule = require("../js/api-client.js");

class FakeElement {
  constructor(id) {
    this.id = id || "";
    this.value = "";
    this.textContent = "";
    this.className = "";
    this.children = [];
    this.listeners = {};
    this.attributes = {};
    this.disabled = false;
    this.hidden = false;
    this.type = "";
    this.form = null;
    this.style = {};
    this.classNames = new Set();
    this.classList = {
      add: (name) => this.classNames.add(name),
      remove: (name) => this.classNames.delete(name),
      contains: (name) => this.classNames.has(name),
      toggle: (name, force) => {
        const shouldAdd = force === undefined ? !this.classNames.has(name) : force;
        if (shouldAdd) this.classNames.add(name);
        else this.classNames.delete(name);
        return shouldAdd;
      }
    };

    if (id === "analyze-message" || id === "analyze-url" || id === "analyze-image") {
      this.label = new FakeElement();
      this.label.tagName = "SPAN";
      this.children.push(this.label);
    }
  }

  addEventListener(name, callback) {
    this.listeners[name] = callback;
  }

  appendChild(child) {
    this.children.push(child);
    return child;
  }

  replaceChildren() {
    this.children = Array.from(arguments);
  }

  setAttribute(name, value) {
    this.attributes[name] = String(value);
  }

  getAttribute(name) {
    return this.attributes[name] || null;
  }

  querySelector(selector) {
    return selector === "span" ? this.label || null : null;
  }

  click() {
    if (this.disabled) return Promise.resolve();
    if (this.type === "submit" && this.form) return this.form.submit();
    return this.listeners.click({ currentTarget: this });
  }

  submit() {
    const event = {
      defaultPrevented: false,
      preventDefault() {
        this.defaultPrevented = true;
      }
    };
    const result = this.listeners.submit(event);
    this.lastSubmitPrevented = event.defaultPrevented;
    return result;
  }

  requestSubmit() {
    this.lastSubmission = this.submit();
    return this.lastSubmission;
  }

  focus() {}
}

function validResponse(contentType) {
  return {
    content_type: contentType,
    risk_level: "medium",
    risk_score: 30,
    confidence: null,
    classification: "potentially_suspicious",
    evidence: [{
      id: "urgency",
      title: "لغة استعجال",
      explanation: "تستحق الرسالة التحقق."
    }],
    limitations: ["التحليل لا يثبت وقوع الاحتيال."],
    recommendations: ["تحقق من المصدر عبر قناة مستقلة."],
    analysis_status: "completed"
  };
}

function reportText(element) {
  if (!element) return "";
  const ownText = typeof element.textContent === "string" ? element.textContent : "";
  return ownText + (Array.isArray(element.children)
    ? element.children.map(reportText).join("")
    : "");
}

function reportSections(card) {
  return card.children.filter(function (child) {
    return typeof child.className === "string"
      && child.className.split(" ").includes("result-section");
  });
}

function assertReportOrder(card) {
  assert.deepEqual(reportSections(card).map(function (section) {
    return section.children[0].textContent;
  }), [
    "النتيجة",
    "مستوى المخاطر والدرجة",
    "ما العلامات التي ظهرت؟ ولماذا تهم؟",
    "ما الخطوة المناسبة؟",
    "ما الذي قد لا يكشفه هذا الفحص؟"
  ]);
}

function createApp(page, apiFetch, apiClientOverride) {
  const ids = page === "message"
    ? [
        "message-input",
        "message-error",
        "message-result",
        "message-form",
        "analyze-message",
        "message-count",
        "message-source",
        "message-samples"
      ]
    : page === "links"
    ? [
        "url-input",
        "url-error",
        "url-result",
        "url-form",
        "analyze-url",
        "url-count",
        "url-source",
        "url-samples"
      ]
    : [
        "image-input",
        "image-file-name",
        "image-error",
        "image-result",
        "image-form",
        "analyze-image",
        "image-source"
      ];
  const elements = Object.fromEntries(ids.map(function (id) {
    return [id, new FakeElement(id)];
  }));
  if (page === "message") {
    elements["analyze-message"].type = "submit";
    elements["analyze-message"].form = elements["message-form"];
  }
  if (page === "links") {
    elements["analyze-url"].type = "submit";
    elements["analyze-url"].form = elements["url-form"];
  }
  if (page === "images") {
    elements["image-input"].files = [];
    elements["image-input"].name = "file";
    elements["image-file-name"].value = "";
    elements["analyze-image"].type = "submit";
    elements["analyze-image"].form = elements["image-form"];
  }
  const primaryNav = new FakeElement("primary-nav");
  const menuToggle = new FakeElement("menu-toggle");
  const navLinks = Array.from({ length: 6 }, function (_, index) {
    return new FakeElement("nav-link-" + index);
  });
  const sampleRow = new FakeElement("sample-row");
  const localAnalyzerCalls = { message: 0, url: 0 };
  const document = {
    currentScript: { src: "http://localhost/js/app.js" },
    getElementById: function (id) {
      return elements[id] || null;
    },
    createElement: function (tagName) {
      const element = new FakeElement();
      element.tagName = tagName.toUpperCase();
      return element;
    },
    createTextNode: function (text) {
      return { textContent: String(text) };
    },
    querySelectorAll: function (selector) {
      if (selector === ".primary-nav a") return navLinks;
      if (selector === ".sample-row") return [sampleRow];
      return [];
    },
    querySelector: function (selector) {
      return selector === ".menu-toggle" ? menuToggle : primaryNav;
    }
  };
  const window = {
    MirsadApiClient: apiClientOverride || apiClientModule.createApiClient({
      baseUrl: "http://api.test/",
      fetchImpl: apiFetch
    }),
    MirsadAnalyzer: {
      analyzeMessage: function () { localAnalyzerCalls.message += 1; },
      analyzeUrl: function () { localAnalyzerCalls.url += 1; }
    }
  };
  const navigationSource = fs.readFileSync(
    path.join(__dirname, "..", "js", "navigation.js"),
    "utf8"
  );
  const appSource = fs.readFileSync(
    path.join(__dirname, "..", "js", "app.js"),
    "utf8"
  );
  const sampleRequests = [];

  vm.runInNewContext(navigationSource, { document: document });
  vm.runInNewContext(appSource, {
    document: document,
    window: window,
    URL: URL,
    FormData: FormData,
    fetch: async function (url) {
      sampleRequests.push(String(url));
      return {
        ok: true,
        json: async function () {
          return { messages: [], urls: [] };
        }
      };
    },
    console: { error: function () {} }
  });

  return {
    elements: elements,
    localAnalyzerCalls: localAnalyzerCalls,
    menuToggle: menuToggle,
    navLinks: navLinks,
    primaryNav: primaryNav,
    sampleRequests: sampleRequests
  };
}

test("message page contains its controls and loads navigation, API client, then app", function () {
  const html = fs.readFileSync(path.join(__dirname, "..", "pages", "messages.html"), "utf8");
  assert.match(html, /<form\b[^>]*id="message-form"/);
  assert.match(html, /<button\b[^>]*id="analyze-message"[^>]*type="submit"/);
  assert.match(html, /<textarea\b[^>]*id="message-input"/);
  [
    "message-input",
    "message-count",
    "message-samples",
    "analyze-message",
    "message-error",
    "message-result",
    "message-source"
  ].forEach(function (id) {
    assert.match(html, new RegExp('id="' + id + '"'));
  });
  assert.match(html, /id="message-source">فحص إرشادي</);
  assert.doesNotMatch(html, /Python|FastAPI/);
  assert.doesNotMatch(html, /id="url-input"/);
  assert.doesNotMatch(html, /js\/analyzer\.js/);
  assert.deepEqual(
    Array.from(html.matchAll(/<script src="([^"]+)"><\/script>/g), function (match) {
      return match[1];
    }),
    ["../js/navigation.js", "../js/api-client.js", "../js/app.js?v=20261202"]
  );
});

test("URL page contains its controls and loads navigation, API client, then app", function () {
  const html = fs.readFileSync(path.join(__dirname, "..", "pages", "links.html"), "utf8");
  assert.match(html, /<form\b[^>]*id="url-form"/);
  assert.match(html, /<button\b[^>]*id="analyze-url"[^>]*type="submit"/);
  assert.match(html, /<input\b[^>]*id="url-input"/);
  [
    "url-input",
    "url-count",
    "url-samples",
    "analyze-url",
    "url-error",
    "url-result",
    "url-source"
  ].forEach(function (id) {
    assert.match(html, new RegExp('id="' + id + '"'));
  });
  assert.match(html, /id="url-source">فحص إرشادي</);
  assert.doesNotMatch(html, /Python|FastAPI/);
  assert.doesNotMatch(html, /id="message-input"/);
  assert.doesNotMatch(html, /js\/analyzer\.js/);
  assert.deepEqual(
    Array.from(html.matchAll(/<script src="([^"]+)"><\/script>/g), function (match) {
      return match[1];
    }),
    ["../js/navigation.js", "../js/api-client.js", "../js/app.js?v=20261202"]
  );
});

test("message submission uses the text endpoint and labels the result as advisory", async function () {
  const requests = [];
  const app = createApp("message", async function (url, options) {
    requests.push({ url: url, options: options });
    return {
      ok: true,
      status: 200,
      json: async function () { return validResponse("text"); }
    };
  });
  const { elements } = app;
  elements["message-input"].value = "Suspicious message";

  await elements["analyze-message"].click();

  assert.equal(elements["message-form"].lastSubmitPrevented, true);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, "http://api.test/api/v1/analyze/text");
  assert.equal(requests[0].options.method, "POST");
  assert.deepEqual(JSON.parse(requests[0].options.body), { text: "Suspicious message" });
  assert.equal(elements["message-source"].textContent, "فحص إرشادي");
  assert.deepEqual(app.localAnalyzerCalls, { message: 0, url: 0 });
  assert.deepEqual(app.sampleRequests, ["http://localhost/data/samples.json"]);
  assert.equal(elements["analyze-message"].disabled, false);
  assert.equal(elements["analyze-message"].getAttribute("aria-busy"), "false");
});

test("empty and whitespace-only messages show validation without an API request", async function () {
  let requestCount = 0;
  const app = createApp("message", async function () {
    requestCount += 1;
  });
  const { elements } = app;

  for (const value of ["", " \t\n "]) {
    elements["message-input"].value = value;
    await elements["message-form"].requestSubmit();
    assert.equal(
      elements["message-error"].textContent,
      "يرجى إدخال نص الرسالة قبل التحليل."
    );
    assert.equal(elements["message-error"].hidden, false);
  }

  assert.equal(requestCount, 0);
  assert.equal(elements["analyze-message"].disabled, false);
});

test("over-limit messages show validation without an API request", async function () {
  let requestCount = 0;
  const app = createApp("message", async function () {
    requestCount += 1;
  });
  app.elements["message-input"].value = "x".repeat(5001);

  await app.elements["message-form"].requestSubmit();

  assert.equal(requestCount, 0);
  assert.equal(
    app.elements["message-error"].textContent,
    "الحد الأقصى لطول الرسالة هو 5000 حرف."
  );
});

test("short messages remain eligible for analysis", async function () {
  let requestedText;
  const app = createApp("message", async function (url, options) {
    requestedText = JSON.parse(options.body).text;
    return {
      ok: true,
      status: 200,
      json: async function () { return validResponse("text"); }
    };
  });
  app.elements["message-input"].value = "Yes";

  await app.elements["message-form"].requestSubmit();

  assert.equal(requestedText, "Yes");
  assert.equal(app.elements["message-error"].hidden, true);
  assert.equal(app.elements["message-result"].children[0].className, "result-card risk-medium");
});

test("message reports keep normal and high scores in a clear order without confidence percentages", async function () {
  const cases = [
    {
      risk_level: "low",
      risk_score: 0,
      classification: "no_strong_indicators",
      evidence: [],
      title: "لم تظهر علامات مقلقة",
      level: "مستوى المخاطر: منخفض"
    },
    {
      risk_level: "high",
      risk_score: 90,
      classification: "potentially_suspicious",
      evidence: [{
        id: "credential-request",
        title: "طلب رمز تحقق",
        explanation: "قد يؤدي ذلك إلى كشف معلوماتك."
      }],
      title: "هناك علامات تستحق الحذر",
      level: "مستوى المخاطر: مرتفع"
    }
  ];

  for (const testCase of cases) {
    const response = Object.assign(validResponse("text"), testCase, {
      confidence: 0.99
    });
    const app = createApp("message", null, {
      analyzeText: async function () { return response; }
    });
    app.elements["message-input"].value = "A message to analyze.";
    await app.elements["message-form"].requestSubmit();

    const card = app.elements["message-result"].children[0];
    assertReportOrder(card);
    assert.equal(card.className, "result-card risk-" + testCase.risk_level);
    assert.equal(card.children[0].children[1].children[1].children[0].textContent, testCase.title);
    const summary = reportSections(card)[1];
    assert.equal(
      summary.children.find(function (child) { return child.className === "risk-label"; }).textContent,
      testCase.level
    );
    assert.equal(
      summary.children.find(function (child) { return child.className === "risk-score"; }).textContent,
      "مؤشر المخاطر: " + testCase.risk_score + " من 100"
    );
    assert.equal(
      summary.children.find(function (child) { return child.className === "risk-score-note"; }).textContent,
      "هذا مؤشر للمراجعة، وليس نسبة لاحتمال الاحتيال."
    );
    assert.doesNotMatch(reportText(card), /مستوى الثقة|Python|FastAPI/);
    if (testCase.evidence.length) {
      assert.match(reportText(card), /طلب كلمة مرور أو رمز تحقق: مشاركة كلمة المرور أو رمز التحقق قد تتيح للآخرين الدخول إلى حسابك/);
    }
  }
});

test("message evidence decodes Arabic entities and remains safely rendered as text", async function () {
  const response = Object.assign(validResponse("text"), {
    evidence: [{
      id: "legacy-evidence",
      title: "تنبيه&#x20;&#642; &#637;",
      explanation: "افحص&#x20;الرابط&#x60C; واستخدم English &amp; Arabic. &lt;script&gt;literal&lt;/script&gt;"
    }]
  });
  const app = createApp("message", null, {
    analyzeText: async function () { return response; }
  });
  app.elements["message-input"].value = "رسالة للتحليل";
  await app.elements["message-form"].requestSubmit();

  const card = app.elements["message-result"].children[0];
  const evidenceRow = reportSections(card)[2].children[1].children[0];
  assert.equal(evidenceRow.children[0].tagName, "STRONG");
  assert.equal(evidenceRow.children[0].textContent, "تنبيه ق ط: ");
  assert.equal(
    evidenceRow.children[1].textContent,
    "افحص الرابط، واستخدم English & Arabic. <script>literal</script>"
  );
  assert.equal(evidenceRow.children[1].tagName, undefined);
  assert.doesNotMatch(reportText(card), /&#(?:x20|x60C|642|637);/i);
});

test("insufficient text status overrides risk fields and replaces the previous result", async function () {
  let resolveInsufficientResponse;
  let requestCount = 0;
  const response = Object.assign(validResponse("text"), {
    risk_level: "insufficient_data",
    risk_score: null,
    confidence: null,
    classification: "insufficient_data",
    evidence: [],
    limitations: ["لم يتوفر نص واضح للتحليل."],
    analysis_status: "insufficient_data"
  });
  const app = createApp("message", null, {
    analyzeText: async function () {
      requestCount += 1;
      if (requestCount === 1) return validResponse("text");
      return new Promise(function (resolve) {
        resolveInsufficientResponse = function () { resolve(response); };
      });
    }
  });
  const input = app.elements["message-input"];
  const resultSlot = app.elements["message-result"];
  input.value = "A normal message.";
  await app.elements["message-form"].requestSubmit();
  assert.equal(resultSlot.children[0].className, "result-card risk-medium");

  input.value = "؟؟؟";
  const submission = app.elements["message-form"].requestSubmit();
  assert.equal(resultSlot.children.length, 0);
  resolveInsufficientResponse();
  await submission;

  const card = resultSlot.children[0];
  assert.equal(card.className, "result-card risk-insufficient_data");
  assertReportOrder(card);
  assert.equal(card.children[0].children[1].children[1].children[0].textContent, "لا تتوفر معلومات كافية لتقييم هذه الرسالة");
  const summary = reportSections(card)[1];
  assert.equal(summary.children.find(function (child) {
    return child.className === "risk-label";
  }).textContent, "مستوى المخاطر: لا تكفي البيانات");
  assert.equal(summary.children.some(function (child) {
    return child.className === "risk-score";
  }), false);
  assert.match(reportText(card), /لم يتوفر نص واضح للتحليل/);
  assert.doesNotMatch(reportText(card), /مستوى الثقة/);
});

test("message Enter and button submissions analyze two messages and replace the result", async function () {
  const requests = [];
  let resolveSecondResponse;
  const app = createApp("message", async function (url, options) {
    const body = JSON.parse(options.body);
    requests.push({ url: url, body: body });
    const result = validResponse("text");
    if (body.text === "A second message.") {
      result.risk_level = "high";
      result.risk_score = 60;
      result.evidence = [{
        id: "credential-request",
        title: "طلب كلمة مرور أو رمز تحقق",
        explanation: "تستحق الرسالة التحقق."
      }];
      return new Promise(function (resolve) {
        resolveSecondResponse = function () {
          resolve({
            ok: true,
            status: 200,
            json: async function () { return result; }
          });
        };
      });
    }
    return {
      ok: true,
      status: 200,
      json: async function () { return result; }
    };
  });
  const { elements } = app;
  const input = elements["message-input"];
  const form = elements["message-form"];
  const button = elements["analyze-message"];
  input.value = "A first message.";

  const shiftEnter = {
    key: "Enter",
    shiftKey: true,
    isComposing: false,
    defaultPrevented: false,
    preventDefault() { this.defaultPrevented = true; }
  };
  input.listeners.keydown(shiftEnter);
  assert.equal(shiftEnter.defaultPrevented, false);
  assert.equal(requests.length, 0);

  const enter = {
    key: "Enter",
    shiftKey: false,
    isComposing: false,
    defaultPrevented: false,
    preventDefault() { this.defaultPrevented = true; }
  };
  input.listeners.keydown(enter);
  await form.lastSubmission;

  assert.equal(enter.defaultPrevented, true);
  assert.equal(form.lastSubmitPrevented, true);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, "http://api.test/api/v1/analyze/text");
  assert.deepEqual(requests[0].body, { text: "A first message." });
  assert.equal(input.value, "A first message.");
  assert.equal(elements["message-result"].children[0].className, "result-card risk-medium");

  input.value = "A second message.";
  const secondSubmission = button.click();

  assert.equal(form.lastSubmitPrevented, true);
  assert.equal(requests.length, 2);
  assert.deepEqual(requests[1].body, { text: "A second message." });
  assert.equal(elements["message-result"].children.length, 0);
  assert.equal(input.value, "A second message.");
  assert.equal(button.disabled, true);
  assert.equal(button.getAttribute("aria-busy"), "true");

  const duplicateEnter = {
    key: "Enter",
    shiftKey: false,
    isComposing: false,
    defaultPrevented: false,
    preventDefault() { this.defaultPrevented = true; }
  };
  input.listeners.keydown(duplicateEnter);
  await form.lastSubmission;
  await button.click();
  assert.equal(requests.length, 2);

  resolveSecondResponse();
  await secondSubmission;

  assert.equal(button.disabled, false);
  assert.equal(button.getAttribute("aria-busy"), "false");
  assert.equal(input.value, "A second message.");
  assert.equal(elements["message-result"].children[0].className, "result-card risk-high");
});

test("message API failures show safe errors and never invoke local analysis", async function () {
  const cases = [
    {
      fetch: async function () { throw new Error("private submitted content"); },
      expected: "تعذّر الاتصال بخادم التحليل. تحقق من تشغيله ثم حاول مجدداً."
    },
    {
      fetch: async function () {
        return { ok: false, status: 422 };
      },
      expected: "لم يقبل الخادم الرسالة. تأكد من إدخال نص ضمن الحد المسموح."
    },
    {
      fetch: async function () {
        return { ok: true, json: async function () { throw new Error("private response"); } };
      },
      expected: "وصل رد غير صالح من خدمة التحليل. حاول مرة أخرى لاحقاً."
    }
  ];

  for (const testCase of cases) {
    const app = createApp("message", testCase.fetch);
    const { elements } = app;
    elements["message-input"].value = "private submitted text";

    await elements["analyze-message"].click();

    assert.equal(elements["message-error"].textContent, testCase.expected);
    assert.equal(elements["message-error"].textContent.includes("private"), false);
    assert.equal(elements["message-result"].children.length, 0);
    assert.deepEqual(app.localAnalyzerCalls, { message: 0, url: 0 });
    assert.equal(elements["analyze-message"].disabled, false);
    assert.equal(elements["analyze-message"].getAttribute("aria-busy"), "false");
  }
});

test("message form recovers from an API error and accepts a retry", async function () {
  let requestCount = 0;
  const app = createApp("message", async function () {
    requestCount += 1;
    if (requestCount === 1) throw new Error("temporary network failure");
    return {
      ok: true,
      status: 200,
      json: async function () { return validResponse("text"); }
    };
  });
  const { elements } = app;
  elements["message-input"].value = "Retry this message.";

  await elements["message-form"].requestSubmit();

  assert.equal(elements["message-error"].textContent, "تعذّر الاتصال بخادم التحليل. تحقق من تشغيله ثم حاول مجدداً.");
  assert.equal(elements["analyze-message"].disabled, false);
  assert.equal(elements["analyze-message"].getAttribute("aria-busy"), "false");
  assert.equal(elements["message-result"].children.length, 0);

  await elements["message-form"].requestSubmit();

  assert.equal(requestCount, 2);
  assert.equal(elements["message-error"].hidden, true);
  assert.equal(elements["message-result"].children[0].className, "result-card risk-medium");
  assert.equal(elements["message-input"].value, "Retry this message.");
});

test("links page submits to the URL endpoint without exposing implementation details", async function () {
  const indexHtml = fs.readFileSync(path.join(__dirname, "..", "index.html"), "utf8");
  assert.doesNotMatch(indexHtml, /id="url-input"/);
  assert.doesNotMatch(indexHtml, /id="analyze-url"/);
  assert.doesNotMatch(indexHtml, /id="message-input"/);
  [
    "pages/messages.html",
    "pages/links.html",
    "pages/images.html",
    "pages/audio.html",
    "pages/video.html",
    "pages/reports.html",
    "pages/about.html"
  ].forEach(function (href) {
    assert.ok(indexHtml.includes('href="' + href + '"'));
  });
  assert.equal(
    Array.from(indexHtml.matchAll(/<script src="([^"]+)"><\/script>/g))
      .filter(function (match) { return match[1] === "js/navigation.js"; }).length,
    1
  );

  const requests = [];
  const app = createApp("links", async function (url, options) {
    requests.push({ url: url, options: options });
    return {
      ok: true,
      status: 200,
      json: async function () { return validResponse("url"); }
    };
  });
  const { elements } = app;
  elements["url-input"].value = "https://example.com/";

  await elements["analyze-url"].click();

  assert.equal(elements["url-form"].lastSubmitPrevented, true);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, "http://api.test/api/v1/analyze/url");
  assert.deepEqual(JSON.parse(requests[0].options.body), { url: "https://example.com/" });
  assert.equal(elements["url-source"].textContent, "فحص إرشادي");
  assert.deepEqual(app.localAnalyzerCalls, { message: 0, url: 0 });
  assert.equal(elements["analyze-url"].disabled, false);
});

test("URL results display the submitted URL and HTTP evidence", async function () {
  const submittedUrls = [
    "https://support.example.com/security",
    "http://support.example.com/security",
    "https://user:pass@example.com/"
  ];
  const requests = [];
  const app = createApp("links", async function (url, options) {
    const submittedUrl = JSON.parse(options.body).url;
    requests.push(submittedUrl);
    const result = validResponse("url");
    const hasCredentials = submittedUrl.includes("user:pass@");
    const isHttp = submittedUrl.startsWith("http://");
    result.risk_level = hasCredentials ? "high" : "low";
    result.risk_score = hasCredentials ? 90 : isHttp ? 10 : 0;
    result.classification = hasCredentials
      ? "potentially_suspicious"
      : "no_strong_indicators";
    result.evidence = hasCredentials
      ? [{
          id: "userinfo",
          title: "معلومات مستخدم مضمنة في العنوان",
          explanation: "قد تجعل الوجهة الحقيقية أقل وضوحاً."
        }]
      : isHttp
      ? [{
          id: "no-https",
          title: "الرابط لا يستخدم HTTPS",
          explanation: "الاتصال غير مشفر من طرف المستخدم إلى الموقع."
        }]
      : [];
    return {
      ok: true,
      status: 200,
      json: async function () { return result; }
    };
  });
  const { elements } = app;

  for (const submittedUrl of submittedUrls) {
    elements["url-input"].value = submittedUrl;
    await elements["url-form"].requestSubmit();

    const card = elements["url-result"].children[0];
    assertReportOrder(card);
    const urlSection = card.children[0].children.find(function (child) {
      return child.className === "submitted-url-section";
    });
    assert.ok(urlSection);
    assert.equal(urlSection.children[1].textContent, submittedUrl);
    assert.equal(urlSection.children[1].dir, "ltr");

    const sections = reportSections(card);
    const summary = sections[1];
    const score = summary.children.find(function (child) { return child.className === "risk-score"; });
    const evidence = sections[2];
    assert.equal(score.textContent, "مؤشر المخاطر: "
      + (submittedUrl.includes("user:pass@") ? "90" : submittedUrl.startsWith("http://") ? "10" : "0")
      + " من 100");
    assert.equal(summary.children.find(function (child) {
      return child.className === "risk-label";
    }).textContent, "مستوى المخاطر: " + (submittedUrl.includes("user:pass@") ? "مرتفع" : "منخفض"));
    if (!submittedUrl.includes("user:pass@")) {
      assert.match(reportText(card), /لم تظهر علامات مقلقة/);
    }
    if (submittedUrl.includes("user:pass@")) {
      assert.match(reportText(evidence), /معلومات مضافة داخل الرابط: قد تجعل المعلومات قبل علامة @ اسم الموقع الحقيقي أقل وضوحاً/);
    } else if (submittedUrl.startsWith("http://")) {
      assert.match(reportText(evidence), /الاتصال بالموقع غير محمي: قد يتمكن آخرون من الاطلاع على البيانات المتبادلة/);
      assert.match(reportText(evidence), /هذا وحده لا يثبت أن الموقع احتيالي/);
    } else {
      assert.match(reportText(evidence), /لم تظهر علامات مقلقة مما يفحصه النظام حالياً/);
    }
    assert.match(reportText(summary), /ليس نسبة لاحتمال الاحتيال/);
    assert.doesNotMatch(reportText(card), /Python|FastAPI|مستوى الثقة/);
  }

  assert.deepEqual(requests, submittedUrls);
});

test("URL reports explain technical indicators and limits in everyday Arabic", async function () {
  const response = Object.assign(validResponse("url"), {
    risk_level: "high",
    risk_score: 70,
    evidence: [
      {
        id: "punycode",
        title: "اسم نطاق بترميز دولي",
        explanation: "Punycode لا يثبت الاحتيال بحد ذاته."
      },
      {
        id: "ip-host",
        title: "اسم المضيف عنوان IP مباشر",
        explanation: "عنوان IP لا يثبت الضرر."
      }
    ],
    recommendations: [
      "تحقق من الجهة عبر تطبيقها الرسمي أو رقم موثوق حصلت عليه من مصدر مستقل، لا من الرسالة نفسها."
    ],
    limitations: [
      "يقوم التحليل بقواعد محلية ولا يثبت سلامة المحتوى أو الاحتيال.",
      "لا يتحقق التحليل من تسجيل النطاق أو سمعته أو محتواه؛ الرابط لا يُفتح ولا يُحمّل."
    ]
  });
  const app = createApp("links", null, {
    analyzeUrl: async function () { return response; }
  });
  app.elements["url-input"].value = "https://xn--example.test/";
  await app.elements["url-form"].requestSubmit();

  const card = app.elements["url-result"].children[0];
  assertReportOrder(card);
  assert.match(reportText(card), /صيغة لكتابة اسم الموقع قد تخفي تشابه الحروف/);
  assert.match(reportText(card), /استخدام عنوان رقمي لا يثبت أن الموقع ضار/);
  assert.match(reportText(card), /تواصل مع الجهة من تطبيقها الرسمي أو من رقم وجدته بنفسك/);
  assert.match(reportText(card), /لا نفتح الرابط أو نزور الموقع/);
  assert.doesNotMatch(reportText(card), /Punycode|IP مباشر|HTTPS|قواعد محلية|تسجيل النطاق/);
  assert.equal(reportSections(card)[1].children.find(function (child) {
    return child.className === "risk-score";
  }).textContent, "مؤشر المخاطر: 70 من 100");
});

test("insufficient URL reports explain the missing analysis without inventing a score", async function () {
  const response = {
    content_type: "url",
    risk_level: "insufficient_data",
    risk_score: null,
    confidence: null,
    classification: "insufficient_data",
    evidence: [],
    limitations: ["صيغة الرابط غير صالحة."],
    recommendations: ["أدخل رابطاً صالحاً قبل إعادة التحليل."],
    analysis_status: "insufficient_data"
  };
  const app = createApp("links", null, {
    analyzeUrl: async function () { return response; }
  });
  app.elements["url-input"].value = "https://example.com/";
  await app.elements["url-form"].requestSubmit();

  const card = app.elements["url-result"].children[0];
  assertReportOrder(card);
  assert.equal(card.children[0].children[1].children[1].children[0].textContent, "لا تتوفر معلومات كافية لتقييم هذا الرابط");
  assert.match(reportText(card), /تعذر قراءة الرابط بصيغته الحالية/);
  assert.equal(reportSections(card)[1].children.some(function (child) {
    return child.className === "risk-score";
  }), false);
  assert.doesNotMatch(reportText(card), /مؤشر المخاطر:|مستوى الثقة/);
});

test("empty and whitespace-only URLs show validation without an API request", async function () {
  let requestCount = 0;
  const app = createApp("links", async function () {
    requestCount += 1;
  });
  const { elements } = app;

  for (const value of ["", " \t\n "]) {
    elements["url-input"].value = value;
    await elements["url-form"].requestSubmit();
    assert.equal(elements["url-error"].textContent, "يرجى إدخال رابط قبل التحليل.");
    assert.equal(elements["url-error"].hidden, false);
  }

  assert.equal(requestCount, 0);
  assert.equal(elements["analyze-url"].disabled, false);
});

test("over-limit URLs show validation without an API request", async function () {
  let requestCount = 0;
  const app = createApp("links", async function () {
    requestCount += 1;
  });
  app.elements["url-input"].value = "https://example.com/" + "x".repeat(2030);

  await app.elements["url-form"].requestSubmit();

  assert.equal(requestCount, 0);
  assert.equal(
    app.elements["url-error"].textContent,
    "الحد الأقصى لطول الرابط هو 2048 حرفاً."
  );
});

test("malformed URLs show validation without an API request", async function () {
  let requestCount = 0;
  const app = createApp("links", async function () {
    requestCount += 1;
  });
  const { elements } = app;

  for (const value of ["not a url", "ftp://example.com/", "https://["]) {
    elements["url-input"].value = value;
    await elements["url-form"].requestSubmit();
    assert.equal(
      elements["url-error"].textContent,
      "الرابط غير صالح، يرجى التحقق من صياغته."
    );
    assert.equal(elements["url-error"].hidden, false);
  }

  assert.equal(requestCount, 0);
  assert.equal(elements["analyze-url"].disabled, false);
});

test("URL form submission and button click preserve the input and replace the result for a changed URL", async function () {
  const requests = [];
  let resolveSecondResponse;
  const app = createApp("links", async function (url, options) {
    const body = JSON.parse(options.body);
    requests.push({ url: url, body: body });
    const result = validResponse("url");
    if (body.url === "http://192.0.2.1/login") {
      result.risk_level = "high";
      result.risk_score = 60;
      result.evidence = [{
        id: "ip-host",
        title: "اسم المضيف عنوان IP مباشر",
        explanation: "استخدام عنوان رقمي يستحق التحقق."
      }];
      return new Promise(function (resolve) {
        resolveSecondResponse = function () {
          resolve({
            ok: true,
            status: 200,
            json: async function () { return result; }
          });
        };
      });
    }
    return {
      ok: true,
      status: 200,
      json: async function () { return result; }
    };
  });
  const { elements } = app;
  const input = elements["url-input"];
  const form = elements["url-form"];
  input.value = "https://example.com/";

  await form.submit();

  assert.equal(form.lastSubmitPrevented, true);
  assert.equal(input.value, "https://example.com/");
  assert.equal(requests.length, 1);
  assert.equal(elements["url-result"].children[0].className, "result-card risk-medium");

  input.value = "http://192.0.2.1/login";
  const secondSubmission = elements["analyze-url"].click();

  assert.equal(form.lastSubmitPrevented, true);
  assert.equal(requests.length, 2);
  assert.equal(elements["url-result"].children.length, 0);
  assert.equal(elements["analyze-url"].disabled, true);
  assert.deepEqual(requests.map(function (request) { return request.body; }), [
    { url: "https://example.com/" },
    { url: "http://192.0.2.1/login" }
  ]);
  assert.equal(input.value, "http://192.0.2.1/login");

  resolveSecondResponse();
  await secondSubmission;

  assert.equal(elements["url-result"].children[0].className, "result-card risk-high");
});

test("URL API network failures show an error without rendering or local fallback", async function () {
  const requests = [];
  const app = createApp("links", async function (url, options) {
    requests.push({ url: url, options: options });
    throw new Error("private network details");
  });
  const { elements } = app;
  elements["url-input"].value = "https://example.com/private";

  await elements["analyze-url"].click();

  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, "http://api.test/api/v1/analyze/url");
  assert.equal(requests[0].options.method, "POST");
  assert.deepEqual(JSON.parse(requests[0].options.body), {
    url: "https://example.com/private"
  });
  assert.equal(
    elements["url-error"].textContent,
    "تعذّر الاتصال بخادم التحليل. تحقق من تشغيله ثم حاول مجدداً."
  );
  assert.equal(elements["url-result"].children.length, 0);
  assert.equal(elements["url-source"].textContent, "");
  assert.deepEqual(app.localAnalyzerCalls, { message: 0, url: 0 });
  assert.equal(elements["analyze-url"].disabled, false);
  assert.equal(elements["analyze-url"].getAttribute("aria-busy"), "false");
});

test("API errors after prior results clear stale message and URL cards", async function () {
  const cases = [
    { page: "message", type: "text", inputId: "message-input", value: "A new message." },
    { page: "links", type: "url", inputId: "url-input", value: "https://example.com/new" }
  ];

  for (const testCase of cases) {
    let requestCount = 0;
    const app = createApp(testCase.page, async function () {
      requestCount += 1;
      if (requestCount > 1) throw new Error("temporary network failure");
      return {
        ok: true,
        status: 200,
        json: async function () { return validResponse(testCase.type); }
      };
    });
    const elements = app.elements;
    const inputId = testCase.inputId;
    const errorId = testCase.page === "message" ? "message-error" : "url-error";
    const resultId = testCase.page === "message" ? "message-result" : "url-result";
    const formId = testCase.page === "message" ? "message-form" : "url-form";

    elements[inputId].value = testCase.page === "message"
      ? "An initial message."
      : "https://example.com/initial";
    await elements[formId].requestSubmit();
    assert.equal(elements[resultId].children.length, 1);

    elements[inputId].value = testCase.value;
    await elements[formId].requestSubmit();

    assert.equal(requestCount, 2);
    assert.equal(elements[resultId].children.length, 0);
    assert.equal(
      elements[errorId].textContent,
      "تعذّر الاتصال بخادم التحليل. تحقق من تشغيله ثم حاول مجدداً."
    );
    assert.equal(elements[testCase.page === "message" ? "analyze-message" : "analyze-url"].disabled, false);
  }
});

test("duplicate URL form submissions are ignored while analysis is pending", async function () {
  let resolveResponse;
  let requestCount = 0;
  const app = createApp("links", function () {
    requestCount += 1;
    return new Promise(function (resolve) {
      resolveResponse = resolve;
    });
  });
  const form = app.elements["url-form"];
  const button = app.elements["analyze-url"];
  app.elements["url-input"].value = "https://example.com/";

  const firstSubmission = form.submit();

  assert.equal(form.lastSubmitPrevented, true);
  assert.equal(button.disabled, true);
  assert.equal(button.getAttribute("aria-busy"), "true");
  assert.equal(button.label.textContent, "جارٍ التحليل...");
  await form.submit();
  await button.click();
  assert.equal(requestCount, 1);

  resolveResponse({
    ok: true,
    status: 200,
    json: async function () { return validResponse("url"); }
  });
  await firstSubmission;

  assert.equal(button.disabled, false);
  assert.equal(button.getAttribute("aria-busy"), "false");
  assert.equal(button.label.textContent, "حلّل الرابط");
  assert.equal(app.elements["url-input"].value, "https://example.com/");
});

test("mobile navigation toggles and closes on both analysis pages", function () {
  for (const page of ["message", "links"]) {
    const app = createApp(page, async function () {
      return {
        ok: true,
        status: 200,
        json: async function () { return validResponse(page === "message" ? "text" : "url"); }
      };
    });

    app.menuToggle.click();
    assert.equal(app.menuToggle.getAttribute("aria-expanded"), "true");
    assert.equal(app.primaryNav.classList.contains("is-open"), true);

    app.navLinks[0].click();
    assert.equal(app.menuToggle.getAttribute("aria-expanded"), "false");
    assert.equal(app.primaryNav.classList.contains("is-open"), false);
  }
});

test("duplicate message submissions are ignored while the API request is pending", async function () {
  let resolveResponse;
  let requestCount = 0;
  const app = createApp("message", function () {
    requestCount += 1;
    return new Promise(function (resolve) {
      resolveResponse = resolve;
    });
  });
  app.elements["message-input"].value = "A pending message.";
  const button = app.elements["analyze-message"];
  const firstSubmission = button.click();

  assert.equal(button.disabled, true);
  await button.click();
  assert.equal(requestCount, 1);

  resolveResponse({
    ok: true,
    status: 200,
    json: async function () { return validResponse("text"); }
  });
  await firstSubmission;
  assert.equal(button.disabled, false);
  assert.equal(button.getAttribute("aria-busy"), "false");
});

test("image page has an editable display-name input", function () {
  const html = fs.readFileSync(
    path.join(__dirname, "..", "pages", "images.html"),
    "utf8"
  );
  assert.match(html, /<label\b[^>]*for="image-file-name"/);
  assert.match(html, /<input\b[^>]*id="image-file-name"[^>]*type="text"/);
  assert.match(html, /id="image-input"[\s\S]*type="file"/);
  assert.match(html, /فحص إرشادي/);
  assert.match(html, /قراءة النص الظاهر في الصورة/);
  assert.doesNotMatch(html, /Python|FastAPI|OCR/);
});

test("no selected file shows the file-selection message", async function () {
  let requestCount = 0;
  const app = createApp("images", async function () {
    requestCount += 1;
  });
  app.elements["image-input"].files = [];
  app.elements["image-file-name"].value = "";

  await app.elements["image-form"].submit();

  assert.equal(requestCount, 0);
  assert.equal(
    app.elements["image-error"].textContent,
    "اختر صورة قبل بدء التحليل."
  );
});

test("empty custom image name prevents analysis", async function () {
  let requestCount = 0;
  const app = createApp("images", async function () {
    requestCount += 1;
  });
  app.elements["image-input"].files = [{ name: "photo.png" }];
  app.elements["image-file-name"].value = "   ";

  await app.elements["image-form"].submit();

  assert.equal(requestCount, 0);
  assert.equal(app.elements["image-error"].textContent, "أدخل اسمًا للصورة.");
});

test("missing and changed custom image extensions prevent analysis", async function () {
  for (const displayName of ["photo", "photo.jpg"]) {
    let requestCount = 0;
    const app = createApp("images", async function () {
      requestCount += 1;
    });
    app.elements["image-input"].files = [{ name: "photo.png" }];
    app.elements["image-file-name"].value = displayName;

    await app.elements["image-form"].submit();

    assert.equal(requestCount, 0);
    assert.equal(
      app.elements["image-error"].textContent,
      "اسم الصورة غير صالح. يجب الاحتفاظ بامتداد الملف الأصلي."
    );
  }
});

test("valid custom image name keeps original file object for upload", async function () {
  const originalFile = new File(["image"], "photo.png", { type: "image/png" });
  let uploadedFile;
  const app = createApp("images", async function (url, options) {
    const formData = options.body;
    uploadedFile = formData.get ? formData.get("file") : originalFile;
    return {
      ok: true,
      status: 200,
      json: async function () {
        return {
          media_type: "image",
          analysis_status: "insufficient_data",
          ocr_status: "no_text",
          extracted_text: "",
          text_analysis: null,
          analysis_status_detail: "No meaningful text."
        };
      }
    };
  });
  app.elements["image-input"].files = [originalFile];
  app.elements["image-file-name"].value = "مرصاد Photo.PNG";

  await app.elements["image-form"].submit();

  assert.equal(originalFile.name, "photo.png");
  assert.equal(app.elements["image-file-name"].value, "مرصاد Photo.PNG");
  assert.equal(uploadedFile, originalFile);
});

test("image OCR API failure displays an error without a report", async function () {
  const requests = [];
  const app = createApp("images", async function (url, options) {
    requests.push({ url: url, options: options });
    return { ok: false, status: 500 };
  });
  app.elements["image-input"].files = [
    new File(["image"], "photo.png", { type: "image/png" })
  ];
  app.elements["image-file-name"].value = "photo.png";

  await app.elements["image-form"].submit();

  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, "http://api.test/api/v1/analyze/media/image");
  assert.equal(
    app.elements["image-error"].textContent,
    "تعذّرت قراءة النص من الصورة بسبب مشكلة تقنية. يرجى المحاولة مرة أخرى بصورة مختلفة أو لاحقاً."
  );
  assert.equal(app.elements["image-result"].children.length, 0);
});

test("image reports show read status and extracted text before the shared normal and high-risk report", async function () {
  for (const testCase of [
    {
      risk_level: "low",
      risk_score: 0,
      classification: "no_strong_indicators",
      evidence: [],
      level: "مستوى المخاطر: منخفض"
    },
    {
      risk_level: "high",
      risk_score: 90,
      classification: "potentially_suspicious",
      evidence: [{
        id: "credential-request",
        title: "طلب رمز تحقق",
        explanation: "قد يؤدي ذلك إلى كشف معلوماتك."
      }],
      level: "مستوى المخاطر: مرتفع"
    }
  ]) {
    const textAnalysis = Object.assign(validResponse("text"), {
      risk_level: testCase.risk_level,
      risk_score: testCase.risk_score,
      classification: testCase.classification,
      evidence: testCase.evidence,
      confidence: 0.99
    });
    const response = {
      media_type: "image",
      analysis_status: "completed",
      ocr_status: "completed",
      extracted_text: "<script>literal text</script>",
      text_analysis: textAnalysis,
      analysis_status_detail: null
    };
    const app = createApp("images", null, {
      analyzeImage: async function () { return response; }
    });
    app.elements["image-input"].files = [new File(["image"], "photo.png", { type: "image/png" })];
    app.elements["image-file-name"].value = "photo.png";
    await app.elements["image-form"].submit();

    assert.equal(app.elements["image-error"].textContent, "");
    const imageCard = app.elements["image-result"].children[0];
    assert.match(reportText(imageCard), /تمت قراءة النص/);
    assert.match(reportText(imageCard), /قرأنا نصاً من الصورة/);
    const status = imageCard.children.find(function (child) {
      return child.className === "result-section"
        && child.children[0].textContent === "حالة الفحص";
    });
    assert.ok(status);
    const extracted = imageCard.children.find(function (child) {
      return child.className === "result-section"
        && child.children[0].textContent === "النص المقروء من الصورة";
    });
    assert.equal(extracted.children[1].textContent, "<script>literal text</script>");
    const nestedCard = imageCard.children.find(function (child) {
      return child.className === "image-text-analysis";
    }).children[0];
    assertReportOrder(nestedCard);
    assert.equal(nestedCard.className, "result-card risk-" + testCase.risk_level);
    const summary = reportSections(nestedCard)[1];
    assert.equal(summary.children.find(function (child) {
      return child.className === "risk-label";
    }).textContent, testCase.level);
    assert.equal(summary.children.find(function (child) {
      return child.className === "risk-score";
    }).textContent, "مؤشر المخاطر: " + testCase.risk_score + " من 100");
    assert.match(reportText(imageCard), /لا يقيّم بقية الصورة أو الشعارات أو مصدرها/);
    assert.doesNotMatch(reportText(imageCard), /OCR|Python|FastAPI|مستوى الثقة/);
  }
});

test("insufficient image reports explain missing text or reuse the insufficient text report", async function () {
  const cases = [
    {
      response: {
        media_type: "image",
        analysis_status: "insufficient_data",
        ocr_status: "no_text",
        extracted_text: "",
        text_analysis: null,
        analysis_status_detail: "No meaningful text was extracted from the image."
      },
      expectedReason: "لم نعثر على نص واضح يمكن قراءته في الصورة."
    },
    {
      response: {
        media_type: "image",
        analysis_status: "insufficient_data",
        ocr_status: "completed",
        extracted_text: "unreadable content",
        text_analysis: {
          content_type: "text",
          risk_level: "insufficient_data",
          risk_score: null,
          confidence: null,
          classification: "insufficient_data",
          evidence: [],
          limitations: ["تعذر تحديد النص بوصفه عربياً أو إنجليزياً بدرجة موثوقة."],
          recommendations: ["أدخل محتوى واضحاً قبل إعادة التحليل."],
          analysis_status: "insufficient_data"
        },
        analysis_status_detail: null
      },
      expectedReason: "لم نتمكن من التأكد أن النص مفهوم بالعربية أو الإنجليزية."
    }
  ];

  for (const testCase of cases) {
    const app = createApp("images", null, {
      analyzeImage: async function () { return testCase.response; }
    });
    app.elements["image-input"].files = [new File(["image"], "photo.png", { type: "image/png" })];
    app.elements["image-file-name"].value = "photo.png";
    await app.elements["image-form"].submit();

    assert.equal(app.elements["image-error"].textContent, "");
    const imageCard = app.elements["image-result"].children[0];
    assert.match(reportText(imageCard), /لم يُعثر على نص واضح|لم نتمكن من تقييم النص بشكل موثوق/);
    assert.match(reportText(imageCard), new RegExp(testCase.expectedReason));
    assert.doesNotMatch(reportText(imageCard), /OCR|Python|FastAPI|مستوى الثقة/);
    const nested = imageCard.children.find(function (child) {
      return child.className === "image-text-analysis";
    });
    if (testCase.response.text_analysis) {
      assert.ok(nested);
      assertReportOrder(nested.children[0]);
      assert.equal(reportSections(nested.children[0])[1].children.some(function (child) {
        return child.className === "risk-score";
      }), false);
    } else {
      assert.equal(nested, undefined);
      assert.doesNotMatch(reportText(imageCard), /مؤشر المخاطر:/);
    }
  }
});
