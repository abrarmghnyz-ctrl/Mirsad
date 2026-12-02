"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const analyzer = require("../js/analyzer.js");

const validRiskLevels = new Set(["low", "medium", "high", "insufficient_data"]);
const requiredContractFields = [
  "content_type",
  "risk_level",
  "risk_score",
  "confidence",
  "classification",
  "evidence",
  "limitations",
  "recommendations",
  "analysis_status"
];

function assertUnifiedContract(result, contentType) {
  requiredContractFields.forEach(function (field) {
    assert.ok(Object.prototype.hasOwnProperty.call(result, field), "missing field: " + field);
  });
  assert.equal(result.content_type, contentType);
  assert.ok(validRiskLevels.has(result.risk_level));
  assert.equal(result.confidence, null);
  assert.equal(typeof result.classification, "string");
  assert.ok(Array.isArray(result.evidence));
  result.evidence.forEach(function (item) {
    assert.equal(typeof item, "object");
    assert.equal(typeof item.id, "string");
    assert.ok(item.id.length > 0);
    assert.equal(typeof item.title, "string");
    assert.ok(item.title.length > 0);
    assert.equal(typeof item.explanation, "string");
    assert.ok(item.explanation.length > 0);
  });
  assert.ok(Array.isArray(result.limitations));
  assert.ok(result.limitations.length > 0);
  result.limitations.forEach(function (item) {
    assert.equal(typeof item, "string");
    assert.ok(item.length > 0);
  });
  assert.ok(Array.isArray(result.recommendations));
  assert.ok(result.recommendations.length > 0);
  result.recommendations.forEach(function (item) {
    assert.equal(typeof item, "string");
    assert.ok(item.length > 0);
  });
  assert.ok(["completed", "insufficient_data"].includes(result.analysis_status));
  if (result.risk_level === "insufficient_data") {
    assert.equal(result.risk_score, null);
    assert.equal(result.analysis_status, "insufficient_data");
    assert.equal(result.classification, "insufficient_data");
  } else {
    assert.ok(Number.isInteger(result.risk_score));
    assert.ok(result.risk_score >= 0 && result.risk_score <= 100);
    assert.equal(result.analysis_status, "completed");
    assert.ok(result.risk_level === "low"
      ? result.classification === "no_strong_indicators"
      : result.classification === "potentially_suspicious");
  }
}

test("normal Arabic message is low risk", function () {
  const result = analyzer.analyzeMessage("تذكير: موعد اجتماع الفريق غداً الساعة العاشرة.");
  assertUnifiedContract(result, "text");
  assert.equal(result.risk_level, "low");
  assert.equal(result.evidence.length, 0);
});

test("normal English message is low risk", function () {
  const result = analyzer.analyzeMessage("Reminder: the team meeting is tomorrow at 10.");
  assertUnifiedContract(result, "text");
  assert.equal(result.risk_level, "low");
});

test("Arabic, English and mixed letter text is supported", function () {
  ["رسالة عربية عادية", "A normal English message", "Mixed رسالة"].forEach(function (text) {
    const result = analyzer.analyzeMessage(text);
    assertUnifiedContract(result, "text");
    assert.equal(result.risk_level, "low");
    assert.equal(result.risk_score, 0);
  });
});

test("urgent OTP message is high risk", function () {
  const result = analyzer.analyzeMessage("البنك: سيتم إيقاف حسابك خلال ساعة. أرسل رمز التحقق فوراً.");
  assertUnifiedContract(result, "text");
  assert.equal(result.risk_level, "high");
  assert.ok(result.evidence.some(function (item) { return item.id === "credential-request"; }));
  assert.ok(result.evidence.some(function (item) { return item.id === "urgency"; }));
});

test("English credential request is detected", function () {
  const result = analyzer.analyzeMessage("Urgent: verify your account immediately and send your verification code.");
  assertUnifiedContract(result, "text");
  assert.equal(result.risk_level, "medium");
  assert.ok(result.evidence.some(function (item) { return item.id === "credential-request"; }));
});

test("prize and advance payment are high risk", function () {
  const result = analyzer.analyzeMessage("مبروك! فزت بجائزة. ادفع رسوم التوصيل الآن لاستلامها.");
  assertUnifiedContract(result, "text");
  assert.equal(result.risk_level, "high");
  assert.ok(result.evidence.some(function (item) { return item.id === "prize-or-offer"; }));
  assert.ok(result.evidence.some(function (item) { return item.id === "advance-payment"; }));
});

test("three-point threshold marks a single strong payment or prize indicator as medium", function () {
  const prize = analyzer.analyzeMessage("فزت بجائزة غير متوقعة.");
  const payment = analyzer.analyzeMessage("ادفع رسوم التوصيل مقدماً.");
  assertUnifiedContract(prize, "text");
  assertUnifiedContract(payment, "text");
  assert.equal(prize.risk_level, "medium");
  assert.equal(payment.risk_level, "medium");
});

test("six-point threshold marks combined credential and advance-payment indicators as high", function () {
  const result = analyzer.analyzeMessage("أرسل رمز التحقق فوراً، وادفع رسوم التوصيل مقدماً.");
  assertUnifiedContract(result, "text");
  assert.equal(result.risk_level, "high");
});

test("empty, symbol-only and overlong messages are insufficient data", function () {
  ["  ", "🔐🔥", "؟؟؟", "؟؛،", "!?.,—", "x".repeat(5001), null, 42].forEach(function (value) {
    const result = analyzer.analyzeMessage(value);
    assertUnifiedContract(result, "text");
    assert.equal(result.risk_level, "insufficient_data");
  });
});

test("text length uses trimmed UTF-16 code units", function () {
  const exactly5000Units = "A" + "😀".repeat(2499) + "B";
  const over5000Units = "A" + "😀".repeat(2500);
  const exactly5000Surrounded = "\t" + exactly5000Units + "\n";
  const rawLongButTrimmedValid = " ".repeat(5001) + "Reminder" + " ".repeat(5001);

  [
    exactly5000Units,
    exactly5000Surrounded,
    rawLongButTrimmedValid
  ].forEach(function (text) {
    const result = analyzer.analyzeMessage(text);
    assertUnifiedContract(result, "text");
    assert.equal(result.analysis_status, "completed");
  });

  const rejected = analyzer.analyzeMessage(over5000Units);
  assertUnifiedContract(rejected, "text");
  assert.equal(rejected.analysis_status, "insufficient_data");
});

test("normal HTTPS URL is low risk", function () {
  const result = analyzer.analyzeUrl("https://support.example.com/security");
  assertUnifiedContract(result, "url");
  assert.equal(result.risk_level, "low");
  assert.equal(result.evidence.length, 0);
});

test("HTTP IP URL is medium risk", function () {
  const result = analyzer.analyzeUrl("http://192.0.2.10/account");
  assertUnifiedContract(result, "url");
  assert.equal(result.risk_level, "medium");
  assert.deepEqual(result.evidence.map(function (item) { return item.id; }), ["no-https", "ip-host"]);
});

test("valid IPv6 URLs use the existing ip-host indicator", function () {
  const urls = [
    "https://[2001:db8::1]/",
    "https://[2001:0db8:0000:0000:0000:0000:0000:0001]/",
    "https://[2001:DB8::1]/",
    "https://[2001:db8::1]:8443/path?query=value#fragment",
    "https://[::ffff:192.0.2.128]/"
  ];

  urls.forEach(function (url) {
    const result = analyzer.analyzeUrl(url);
    assertUnifiedContract(result, "url");
    assert.equal(result.risk_level, "medium", url);
    assert.equal(result.risk_score, 30, url);
    assert.equal(result.classification, "potentially_suspicious", url);
    assert.deepEqual(result.evidence.map(function (item) { return item.id; }), ["ip-host"], url);
    assert.equal(result.evidence.filter(function (item) { return item.id === "ip-host"; }).length, 1, url);
  });
});

test("HTTP IPv6 preserves no-https then ip-host evidence order", function () {
  const result = analyzer.analyzeUrl("http://[2001:db8::1]/path");
  assertUnifiedContract(result, "url");
  assert.equal(result.risk_level, "medium");
  assert.equal(result.risk_score, 40);
  assert.equal(result.classification, "potentially_suspicious");
  assert.deepEqual(result.evidence.map(function (item) { return item.id; }), ["no-https", "ip-host"]);
});

test("invalid, scoped and malformed IPv6 and dotless hosts are insufficient", function () {
  [
    "https://[2001:db8:::1]/",
    "https://[gggg::1]/",
    "https://2001:db8::1/",
    "https://[2001:db8::1/",
    "https://2001:db8::1]/",
    "https://[fe80::1%25eth0]/",
    "https://localhost/",
    "https://invalidhost/",
    "https://example/"
  ].forEach(function (url) {
    const result = analyzer.analyzeUrl(url);
    assertUnifiedContract(result, "url");
    assert.equal(result.risk_level, "insufficient_data", url);
    assert.equal(result.risk_score, null, url);
    assert.equal(result.classification, "insufficient_data", url);
    assert.deepEqual(result.evidence, [], url);
  });
});

test("lookalike brand domain is high risk", function () {
  const result = analyzer.analyzeUrl("http://secure-paypal.login.account.example.invalid/login");
  assertUnifiedContract(result, "url");
  assert.equal(result.risk_level, "high");
  assert.ok(result.evidence.some(function (item) { return item.id === "brand-in-domain"; }));
});

test("official brand domains are not reported as misleading", function () {
  const officialDomains = [
    "https://www.paypal.com/login",
    "https://login.microsoftonline.com/common",
    "https://support.apple.com",
    "https://www.google.com/account"
  ];
  officialDomains.forEach(function (value) {
    const result = analyzer.analyzeUrl(value);
    assertUnifiedContract(result, "url");
    assert.equal(result.evidence.some(function (item) { return item.id === "brand-in-domain"; }), false);
  });
});

test("legitimate brand subdomains are not reported as misleading", function () {
  const subdomains = [
    "https://payments.paypal.com/checkout",
    "https://login.microsoft.com/auth",
    "https://store.apple.com/shop",
    "https://accounts.google.com/signin"
  ];
  subdomains.forEach(function (value) {
    const result = analyzer.analyzeUrl(value);
    assertUnifiedContract(result, "url");
    assert.equal(result.evidence.some(function (item) { return item.id === "brand-in-domain"; }), false);
  });
});

test("misleading lookalike brand domains are detected", function () {
  const lookalikes = [
    "https://paypal-secure.example.com/login",
    "https://microsoft-login.invalid.example",
    "https://secure.apple.example.net",
    "https://google.verify-account.example.org"
  ];
  lookalikes.forEach(function (value) {
    const result = analyzer.analyzeUrl(value);
    assertUnifiedContract(result, "url");
    assert.ok(result.evidence.some(function (item) { return item.id === "brand-in-domain"; }));
  });
});

test("Punycode is a review indicator and not proof of fraud", function () {
  const result = analyzer.analyzeUrl("https://xn--r1a.example.com/login");
  assertUnifiedContract(result, "url");
  assert.ok(result.evidence.some(function (item) { return item.id === "punycode"; }));
  assert.match(result.evidence.find(function (item) { return item.id === "punycode"; }).explanation, /لا يثبت الاحتيال/i);
});

test("shortened URL is detected", function () {
  const result = analyzer.analyzeUrl("https://bit.ly/test");
  assertUnifiedContract(result, "url");
  assert.ok(result.evidence.some(function (item) { return item.id === "shortened-url"; }));
});

test("invalid, unsupported and empty URL inputs are insufficient data", function () {
  ["", "not a url", "javascript:alert(1)", "ftp://example.com/file", "https://localhost"].forEach(function (value) {
    const result = analyzer.analyzeUrl(value);
    assertUnifiedContract(result, "url");
    assert.equal(result.risk_level, "insufficient_data");
  });
});

test("overlong and whitespace URLs are insufficient data", function () {
  const longUrl = "https://example.com/" + "a".repeat(2050);
  const overlongResult = analyzer.analyzeUrl(longUrl);
  const whitespaceResult = analyzer.analyzeUrl("https://example.com/a b");
  assertUnifiedContract(overlongResult, "url");
  assertUnifiedContract(whitespaceResult, "url");
  assert.equal(overlongResult.risk_level, "insufficient_data");
  assert.equal(whitespaceResult.risk_level, "insufficient_data");
});

test("JSON examples match classifications and evidence", function () {
  const samples = require("../data/samples.json");
  samples.messages.forEach(function (sample) {
    const result = analyzer.analyzeMessage(sample.value);
    assertUnifiedContract(result, "text");
    assert.equal(result.risk_level, sample.expectedClassification, sample.id);
    assert.deepEqual(result.evidence.map(function (item) { return item.id; }), sample.indicators, sample.id);
  });
  samples.urls.forEach(function (sample) {
    const result = analyzer.analyzeUrl(sample.value);
    assertUnifiedContract(result, "url");
    assert.equal(result.risk_level, sample.expectedClassification, sample.id);
    assert.deepEqual(result.evidence.map(function (item) { return item.id; }), sample.indicators, sample.id);
  });
});
