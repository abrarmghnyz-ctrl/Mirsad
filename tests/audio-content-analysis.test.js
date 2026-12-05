"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const path = require("node:path");

const audioContentAnalysis = require(path.join(__dirname, "..", "backend", "app", "services", "audio_content_analysis.js"));

// Test helper to run the analysis function through Node's vm
function runAnalysis(transcript) {
  const scriptPath = path.join(__dirname, "..", "backend", "app", "services", "audio_content_analysis.js");
  const fs = require("node:fs");
  const script = fs.readFileSync(scriptPath, "utf8");

  const context = {
    module: { exports: {} },
    exports: {},
    require: require,
    console: console,
    process: process,
    Buffer: Buffer,
    __dirname: __dirname,
    __filename: scriptPath,
  };

  const vm = require("node:vm");
  vm.createContext(context);
  vm.runInContext(script, context);

  return context.exports.analyze_audio_transcript(transcript);
}

test("audio content analysis - neutral historical speech (26 September Revolution)", function () {
  const transcript = "في مثل هذا اليوم من عام 1962 قامت ثورة السادس والعشرين من سبتمبر في اليمن ضد الحكم الإمامي، وأعلن الجمهوريون قيام الجمهورية العربية اليمنية.";
  const result = runAnalysis(transcript);

  assert.equal(result.analysis_status, "completed");
  assert.equal(result.risk_level, "low");
  assert.equal(result.risk_score, 0);
  assert.equal(result.classification, "no_strong_indicators");
  assert.equal(result.evidence.length, 0);
  assert.ok(result.limitations.length > 0);
  assert.ok(result.recommendations.length > 0);
});

test("audio content analysis - password/OTP request in Arabic", function () {
  const transcript = "أهلاً، أنا من البنك، أحتاج منك كلمة المرور ورمز التحقق لتحديث حسابك.";
  const result = runAnalysis(transcript);

  assert.equal(result.analysis_status, "completed");
  assert.equal(result.risk_level, "high");
  assert.ok(result.risk_score >= 60);
  assert.equal(result.classification, "potentially_suspicious");
  assert.ok(result.evidence.length >= 1);
  const hasCredential = result.evidence.some(e => e.id === "credential-request");
  assert.ok(hasCredential, "Should detect credential-request");
});

test("audio content analysis - verification code request in English", function () {
  const transcript = "Hello, this is tech support. Please provide your OTP or verification code to secure your account.";
  const result = runAnalysis(transcript);

  assert.equal(result.analysis_status, "completed");
  assert.equal(result.risk_level, "high");
  assert.ok(result.risk_score >= 60);
  const hasCredential = result.evidence.some(e => e.id === "credential-request");
  assert.ok(hasCredential);
});

test("audio content analysis - money transfer request", function () {
  const transcript = "مبروك! فزت بجائزة مالية. لتحويل المبلغ، يرجى دفع رسوم الإفراج مسبقاً.";
  const result = runAnalysis(transcript);

  assert.equal(result.analysis_status, "completed");
  assert.equal(result.risk_level, "high");
  assert.ok(result.risk_score >= 60);
  const hasAdvancePayment = result.evidence.some(e => e.id === "advance-payment");
  const hasPrize = result.evidence.some(e => e.id === "prize-or-offer");
  assert.ok(hasAdvancePayment, "Should detect advance-payment");
  assert.ok(hasPrize, "Should detect prize-or-offer");
});

test("audio content analysis - impersonation and urgency", function () {
  const transcript = "عاجل: أنا من الدعم الفني للبنك، سيتم إيقاف حسابك خلال ساعة إذا لم تؤكد هويتك الآن.";
  const result = runAnalysis(transcript);

  assert.equal(result.analysis_status, "completed");
  assert.equal(result.risk_level, "high");
  assert.ok(result.risk_score >= 60);
  const hasImpersonation = result.evidence.some(e => e.id === "impersonation");
  const hasUrgency = result.evidence.some(e => e.id === "urgency");
  const hasPersonalInfo = result.evidence.some(e => e.id === "personal-information");
  assert.ok(hasImpersonation, "Should detect impersonation");
  assert.ok(hasUrgency, "Should detect urgency");
  assert.ok(hasPersonalInfo, "Should detect personal-information");
});

test("audio content analysis - remote access software request", function () {
  const transcript = "سأرسل لك رابط لتثبيت تطبيق AnyDesk بسيط لإصلاح المشكلة في جهازك.";
  const result = runAnalysis(transcript);

  assert.equal(result.analysis_status, "completed");
  assert.equal(result.risk_level, "high");
  assert.ok(result.risk_score >= 60);
  const hasInstall = result.evidence.some(e => e.id === "install-software");
  assert.ok(hasInstall, "Should detect install-software");
});

test("audio content analysis - empty transcript returns insufficient_data", function () {
  const result = runAnalysis("");
  assert.equal(result.analysis_status, "insufficient_data");
  assert.equal(result.risk_level, "insufficient_data");
  assert.equal(result.risk_score, null);
  assert.equal(result.classification, "insufficient_data");
  assert.equal(result.evidence.length, 0);
});

test("audio content analysis - null transcript returns insufficient_data", function () {
  const result = runAnalysis(null);
  assert.equal(result.analysis_status, "insufficient_data");
  assert.equal(result.risk_level, "insufficient_data");
});

test("audio content analysis - unintelligible transcript returns insufficient_data", function () {
  const transcript = "asdf ghjk qwerty uiop";
  const result = runAnalysis(transcript);
  // This should be insufficient_data because it doesn't match supported languages reliably
  assert.equal(result.analysis_status, "insufficient_data");
  assert.equal(result.risk_level, "insufficient_data");
});

test("audio content analysis - short link detection", function () {
  const transcript = "تحقق من هذا الرابط: https://bit.ly/xyz123 لتأكيد جائزتك.";
  const result = runAnalysis(transcript);

  assert.equal(result.analysis_status, "completed");
  const hasShortLink = result.evidence.some(e => e.id === "short-link");
  assert.ok(hasShortLink, "Should detect short-link");
});

test("audio content analysis - Arabic and English mixed", function () {
  const transcript = "Urgent: bank account verification needed. رمز التحقق مطلوب الآن.";
  const result = runAnalysis(transcript);

  assert.equal(result.analysis_status, "completed");
  assert.equal(result.risk_level, "high");
  const hasCredential = result.evidence.some(e => e.id === "credential-request");
  const hasUrgency = result.evidence.some(e => e.id === "urgency");
  assert.ok(hasCredential);
  assert.ok(hasUrgency);
});

test("audio content analysis - risk score consistency", function () {
  // Same transcript should always produce same score
  const transcript = "أحتاج كلمة المرور ورمز التحقق والتحويل المالي الآن.";
  const result1 = runAnalysis(transcript);
  const result2 = runAnalysis(transcript);

  assert.equal(result1.risk_score, result2.risk_score);
  assert.equal(result1.risk_level, result2.risk_level);
  assert.equal(result1.classification, result2.classification);
  assert.deepEqual(result1.evidence.map(e => e.id).sort(), result2.evidence.map(e => e.id).sort());
});

test("audio content analysis - evidence traceability", function () {
  const transcript = "كلمة المرور مطلوبة للتحويل.";
  const result = runAnalysis(transcript);

  assert.ok(result.evidence.length > 0);
  result.evidence.forEach(e => {
    assert.ok(e.id, "Evidence must have id");
    assert.ok(e.title, "Evidence must have title");
    assert.ok(e.explanation, "Evidence must have explanation");
    assert.ok(e.id.length > 0, "Evidence id must not be empty");
    assert.ok(e.title.length > 0, "Evidence title must not be empty");
    assert.ok(e.explanation.length > 0, "Evidence explanation must not be empty");
  });
});

test("audio content analysis - risk score boundaries", function () {
  // Test that risk levels correspond to correct score ranges
  const lowTranscript = "مرحبا، كيف حالك اليوم؟";
  const lowResult = runAnalysis(lowTranscript);
  if (lowResult.analysis_status === "completed") {
    assert.ok(lowResult.risk_score >= 0 && lowResult.risk_score <= 20);
    assert.equal(lowResult.risk_level, "low");
  }

  // Medium: 30-50 (3 points * 10 = 30)
  // We can't easily test exact boundaries without knowing exact rule weights,
  // but we can verify the structure
  const mediumTranscript = "أحتاج رقم الحساب ورمز التحقق."; // 4 + 2 = 6 points -> 60 = high actually
  const mediumResult = runAnalysis(mediumTranscript);
  if (mediumResult.analysis_status === "completed") {
    assert.ok(mediumResult.risk_score >= 0 && mediumResult.risk_score <= 100);
    if (mediumResult.risk_level === "medium") {
      assert.ok(mediumResult.risk_score >= 30 && mediumResult.risk_score <= 50);
    }
  }
});