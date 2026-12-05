"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const apiClientModule = require("../js/api-client.js");

const RESPONSE_FIELDS = [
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

function validResponse(contentType, overrides) {
  return Object.assign({
    content_type: contentType,
    risk_level: "low",
    risk_score: 0,
    confidence: null,
    classification: "no_strong_indicators",
    evidence: [],
    limitations: ["Local heuristic analysis cannot guarantee safety."],
    recommendations: ["Verify the sender independently."],
    analysis_status: "completed"
  }, overrides || {});
}

function clientWithFetch(fetchImpl) {
  return apiClientModule.createApiClient({
    baseUrl: "http://api.test/",
    fetchImpl: fetchImpl
  });
}

function responseWithJson(jsonValue) {
  return { ok: true, status: 200, json: async function () { return jsonValue; } };
}

test("analyzeText posts the exact text request and accepts the nine-field response", async function () {
  const expected = validResponse("text");
  let captured;
  const client = clientWithFetch(async function (url, options) {
    captured = { url: url, options: options };
    return responseWithJson(expected);
  });

  const result = await client.analyzeText("A suspicious message.");

  assert.equal(captured.url, "http://api.test/api/v1/analyze/text");
  assert.equal(captured.options.method, "POST");
  assert.equal(captured.options.headers["Content-Type"], "application/json");
  assert.deepEqual(JSON.parse(captured.options.body), { text: "A suspicious message." });
  assert.deepEqual(Object.keys(result).sort(), RESPONSE_FIELDS.slice().sort());
  assert.deepEqual(result, expected);
});

test("analyzeUrl posts the exact URL request and accepts the nine-field response", async function () {
  const expected = validResponse("url", {
    risk_level: "medium",
    risk_score: 30,
    classification: "potentially_suspicious",
    evidence: [{
      id: "ip-host",
      title: "IP host",
      explanation: "The hostname is an IP address."
    }]
  });
  let captured;
  const client = clientWithFetch(async function (url, options) {
    captured = { url: url, options: options };
    return responseWithJson(expected);
  });

  const result = await client.analyzeUrl("https://192.0.2.10/");

  assert.equal(captured.url, "http://api.test/api/v1/analyze/url");
  assert.equal(captured.options.method, "POST");
  assert.deepEqual(JSON.parse(captured.options.body), { url: "https://192.0.2.10/" });
  assert.deepEqual(result, expected);
});

test("nullable scores and confidence values permitted by the response contract are accepted", async function () {
  const insufficient = validResponse("url", {
    risk_level: "insufficient_data",
    risk_score: null,
    confidence: null,
    classification: "insufficient_data",
    analysis_status: "insufficient_data"
  });
  const calibrated = validResponse("text", { confidence: 1 });
  const responses = [insufficient, calibrated];
  const client = clientWithFetch(async function () {
    return responseWithJson(responses.shift());
  });

  assert.equal((await client.analyzeUrl("ftp://example.com/")).risk_score, null);
  assert.equal((await client.analyzeText("Normal message.")).confidence, 1);
});

test("network failures return a safe typed error without automatic fallback", async function () {
  const sensitiveValue = "https://private.example/path";
  global.MirsadAnalyzer = {
    analyzeUrl: function () { throw new Error("must not be called"); }
  };
  const client = clientWithFetch(async function () {
    throw new Error(sensitiveValue);
  });

  await assert.rejects(client.analyzeUrl(sensitiveValue), function (error) {
    assert.equal(error.code, "network_error");
    assert.equal(error.message, "Unable to reach the Mirsad API.");
    assert.equal(error.message.includes(sensitiveValue), false);
    return true;
  });
  delete global.MirsadAnalyzer;
});

test("non-success HTTP responses do not expose response bodies", async function () {
  const client = clientWithFetch(async function () {
    return {
      ok: false,
      status: 500,
      json: async function () { return { detail: "private response body" }; }
    };
  });

  await assert.rejects(client.analyzeText("Message"), function (error) {
    assert.equal(error.code, "http_error");
    assert.equal(error.status, 500);
    assert.equal(error.message.includes("private response body"), false);
    return true;
  });
});

test("invalid JSON returns a typed error", async function () {
  const client = clientWithFetch(async function () {
    return {
      ok: true,
      status: 200,
      json: async function () { throw new SyntaxError("invalid JSON"); }
    };
  });

  await assert.rejects(client.analyzeText("Message"), function (error) {
    assert.equal(error.code, "invalid_json");
    assert.equal(error.message, "The Mirsad API returned invalid JSON.");
    return true;
  });
});

test("invalid response fields, types, and inconsistent statuses are rejected", async function () {
  const invalidResponses = [
    Object.assign(validResponse("text"), { extra: true }),
    Object.assign(validResponse("text"), { risk_score: null }),
    Object.assign(validResponse("text"), { risk_score: "0" }),
    Object.assign(validResponse("text"), { confidence: 1.1 }),
    Object.assign(validResponse("text"), { evidence: [{ id: "x", title: "y" }] }),
    Object.assign(validResponse("text"), { content_type: "url" }),
    Object.assign(validResponse("text"), {
      risk_level: "insufficient_data",
      risk_score: null,
      classification: "insufficient_data",
      analysis_status: "insufficient_data"
    }, { risk_score: 0 })
  ];

  for (const invalid of invalidResponses) {
    const client = clientWithFetch(async function () {
      return responseWithJson(invalid);
    });
    await assert.rejects(client.analyzeText("Message"), function (error) {
      assert.equal(error.code, "invalid_response");
      return true;
    });
  }
});

test("all approved response fields are required", async function () {
  const missingConfidence = validResponse("text");
  delete missingConfidence.confidence;
  const client = clientWithFetch(async function () {
    return responseWithJson(missingConfidence);
  });

  await assert.rejects(client.analyzeText("Message"), function (error) {
    assert.equal(error.code, "invalid_response");
    return true;
  });
});

test("validateAudio posts a WAV as multipart data without setting Content-Type", async function () {
  const expected = {
    feature: "audio_security_analysis",
    status: "completed",
    technical_validation: {
      format: "WAV",
      codec: "pcm_s16le",
      sample_rate_hz: 8000,
      channel_count: 1,
      channel_layout: "mono",
      duration_seconds: 0.25,
      samples_per_channel: 2000,
      data_bytes: 4000,
      file_size_bytes: 4044,
      speech_status: "processed",
      noise_status: "not_significant",
      language_code: "en",
      transcript: "A synthetic example."
    },
    content_analysis: {
      risk_level: "low",
      risk_score: 0,
      classification: "no_strong_indicators",
      evidence: [],
      limitations: ["Test limitation."],
      recommendations: ["Test recommendation."],
      analysis_status: "completed",
      transcript_used: "A synthetic example."
    },
    authenticity: {
      status: "unavailable",
      detail: "Test detail.",
      limitations: ["Test limitation."]
    }
  };
  const previousFormData = global.FormData;
  const appended = [];
  class FakeFormData {
    append(name, value, filename) {
      appended.push([name, value, filename]);
    }
  }
  global.FormData = FakeFormData;

  try {
    let captured;
    const client = clientWithFetch(async function (url, options) {
      captured = { url: url, options: options };
      return responseWithJson(expected);
    });
    const wavFile = { name: "sample.wav" };

    const result = await client.validateAudio(wavFile, "edited-name.wav");

    assert.equal(captured.url, "http://api.test/api/v1/analyze/media/audio");
    assert.equal(captured.options.method, "POST");
    assert.equal(captured.options.body instanceof FakeFormData, true);
    assert.equal(Object.hasOwn(captured.options, "headers"), false);
    assert.deepEqual(appended, [["file", wavFile, "edited-name.wav"]]);
    assert.deepEqual(result, expected);
  } finally {
    global.FormData = previousFormData;
  }
});

test("validateAudio rejects invalid response shapes and hides HTTP error bodies", async function () {
  const invalid = {
    feature: "experimental_audio_input_validation",
    status: "validated",
    format: "MP3",
    codec: "mp3float",
    sample_rate_hz: 8000,
    channel_count: 2,
    channel_layout: "mono",
    duration_seconds: 0.25,
    samples_per_channel: 2000,
    data_bytes: 4000,
    file_size_bytes: 4044,
    speech_status: "undetermined",
    noise_status: "undetermined",
    language_code: null,
    transcript: null
  };
  const invalidClient = clientWithFetch(async function () {
    return responseWithJson(invalid);
  });
  await assert.rejects(invalidClient.validateAudio(new Blob(["x"]), "bad.mp3"), function (error) {
    assert.equal(error.code, "invalid_response");
    return true;
  });

  const errorClient = clientWithFetch(async function () {
    return {
      ok: false,
      status: 422,
      json: async function () { return { detail: "private decoder path" }; }
    };
  });
  await assert.rejects(errorClient.validateAudio(new Blob(["x"]), "bad.wav"), function (error) {
    assert.equal(error.code, "http_error");
    assert.equal(error.status, 422);
    assert.equal(error.message.includes("private decoder path"), false);
    return true;
  });
});

test("validateAudio rejects empty filenames and unsupported extensions before sending", async function () {
  let fetchCalls = 0;
  const client = apiClientModule.createApiClient({
    baseUrl: "http://api.test",
    fetchImpl: async function () {
      fetchCalls += 1;
      return responseWithJson({});
    }
  });
  const file = { name: "recording.wav" };

  await assert.rejects(client.validateAudio(file, ""), function (error) {
    assert.equal(error.code, "invalid_filename");
    return true;
  });
  await assert.rejects(client.validateAudio(file, "recording"), function (error) {
    assert.equal(error.code, "unsupported_extension");
    return true;
  });
  await assert.rejects(client.validateAudio(file, "recording.exe"), function (error) {
    assert.equal(error.code, "unsupported_extension");
    return true;
  });
  assert.equal(fetchCalls, 0);
});

function validVideoResponse(overrides) {
  return Object.assign({
    media_type: "video",
    analysis_status: "completed",
    container_format: "mp4",
    duration_seconds: 2.5,
    width: 160,
    height: 120,
    frame_rate: 30,
    video_codec: "h264",
    has_audio: true,
    audio_codec: "aac",
    audio_sample_rate: 16000,
    audio_channel_count: 1,
    audio_channel_layout: "mono",
    frame_count: 10,
    analyzed_frame_count: 10,
    frame_results: [
      {
        index: 0,
        timestamp_seconds: 0,
        ocr_status: "no_text",
        extracted_text: "",
        text_analysis: null,
        ocr_error: null
      }
    ],
    audio_result: {
      analysis_status: "completed",
      speech_status: "processed",
      noise_status: "not_significant",
      language_code: "ar",
      transcript: "نص تجريبي",
      content_analysis: {
        risk_level: "low",
        risk_score: 0,
        classification: "no_strong_indicators",
        evidence: [],
        limitations: ["Local transcript analysis cannot guarantee safety."],
        recommendations: ["Verify the speaker independently."],
        analysis_status: "completed",
        transcript_used: "نص تجريبي"
      },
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

test("analyzeVideo posts a video as multipart data without setting Content-Type", async function () {
  const expected = validVideoResponse();
  let captured;
  const previousFormData = global.FormData;
  const appended = [];
  class FakeFormData {
    append(name, value, filename) {
      appended.push([name, value, filename]);
    }
  }
  global.FormData = FakeFormData;

  try {
    const client = clientWithFetch(async function (url, options) {
      captured = { url: url, options: options };
      return responseWithJson(expected);
    });
    const videoFile = { name: "sample.mp4" };

    const result = await client.analyzeVideo(videoFile, "edited-name.mp4");

    assert.equal(captured.url, "http://api.test/api/v1/analyze/media/video");
    assert.equal(captured.options.method, "POST");
    assert.equal(captured.options.body instanceof FakeFormData, true);
    assert.equal(Object.hasOwn(captured.options, "headers"), false);
    assert.deepEqual(appended, [["file", videoFile, "edited-name.mp4"]]);
    assert.deepEqual(result, expected);
  } finally {
    global.FormData = previousFormData;
  }
});

test("analyzeVideo accepts audio content_analysis evidence in the response", async function () {
  const expected = validVideoResponse({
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
        limitations: ["التحليل المحلي للنص الصوتي محدود."],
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
  const client = clientWithFetch(async function () {
    return responseWithJson(expected);
  });
  const result = await client.analyzeVideo(new Blob(["fake-video"], { type: "video/mp4" }), "sample.mp4");
  assert.deepEqual(result, expected);
  assert.equal(result.audio_result.content_analysis.risk_level, "high");
  assert.equal(result.evidence[0].id, "credential-request");
});

test("analyzeVideo rejects audio_result with an undeclared extra field", async function () {
  const invalid = Object.assign(validVideoResponse(), {
    audio_result: Object.assign(validVideoResponse().audio_result, { undeclared: true })
  });
  const client = clientWithFetch(async function () {
    return responseWithJson(invalid);
  });
  await assert.rejects(client.analyzeVideo(new Blob(["fake-video"], { type: "video/mp4" }), "sample.mp4"), function (error) {
    assert.equal(error.code, "invalid_response");
    return true;
  });
});

test("analyzeVideo rejects invalid content_analysis shape", async function () {
  const invalid = Object.assign(validVideoResponse(), {
    audio_result: Object.assign(validVideoResponse().audio_result, {
      content_analysis: Object.assign(validVideoResponse().audio_result.content_analysis, { extra: true })
    })
  });
  const client = clientWithFetch(async function () {
    return responseWithJson(invalid);
  });
  await assert.rejects(client.analyzeVideo(new Blob(["fake-video"], { type: "video/mp4" }), "sample.mp4"), function (error) {
    assert.equal(error.code, "invalid_response");
    return true;
  });
});

test("analyzeVideo accepts unavailable OCR frame status", async function () {
  const expected = validVideoResponse({
    frame_results: [
      {
        index: 0,
        timestamp_seconds: 0,
        ocr_status: "unavailable",
        extracted_text: "",
        text_analysis: null,
        ocr_error: "أداة استخراج النصوص غير متاحة."
      }
    ]
  });
  const client = clientWithFetch(async function () {
    return responseWithJson(expected);
  });
  const result = await client.analyzeVideo(new Blob(["fake-video"], { type: "video/mp4" }), "sample.mp4");
  assert.equal(result.frame_results[0].ocr_status, "unavailable");
});

function validFileResponse(overrides) {
  return Object.assign({
    media_type: "file",
    file_name: "note.txt",
    file_size_bytes: 24,
    content_type: "text",
    analysis_status: "completed",
    risk_level: "low",
    risk_score: 0,
    classification: "no_strong_indicators",
    evidence: [],
    limitations: ["Local heuristic analysis cannot guarantee safety."],
    recommendations: ["Verify the sender independently."],
    extracted_text: "A safe note.",
    analysis_status_detail: null
  }, overrides || {});
}

test("analyzeFile posts a file as multipart data without setting Content-Type", async function () {
  const expected = validFileResponse();
  let captured;
  const previousFormData = global.FormData;
  const appended = [];
  class FakeFormData {
    append(name, value, filename) {
      appended.push([name, value, filename]);
    }
  }
  global.FormData = FakeFormData;

  try {
    const client = clientWithFetch(async function (url, options) {
      captured = { url: url, options: options };
      return responseWithJson(expected);
    });
    const file = { name: "note.txt" };

    const result = await client.analyzeFile(file);

    assert.equal(captured.url, "http://api.test/api/v1/analyze/file");
    assert.equal(captured.options.method, "POST");
    assert.equal(captured.options.body instanceof FakeFormData, true);
    assert.equal(Object.hasOwn(captured.options, "headers"), false);
    assert.deepEqual(appended, [["file", file, "note.txt"]]);
    assert.deepEqual(result, expected);
  } finally {
    global.FormData = previousFormData;
  }
});

test("analyzeFile rejects unsupported extension", async function () {
  const client = clientWithFetch(async function () {
    return responseWithJson(validFileResponse());
  });
  await assert.rejects(client.analyzeFile({ name: "script.exe" }), function (error) {
    assert.equal(error.code, "unsupported_extension");
    return true;
  });
});

test("analyzeFile rejects invalid filename", async function () {
  const client = clientWithFetch(async function () {
    return responseWithJson(validFileResponse());
  });
  await assert.rejects(client.analyzeFile({ name: "../evil.txt" }), function (error) {
    assert.equal(error.code, "invalid_filename");
    return true;
  });
});

test("analyzeFile rejects missing file", async function () {
  const client = clientWithFetch(async function () {
    return responseWithJson(validFileResponse());
  });
  await assert.rejects(client.analyzeFile(null), function (error) {
    assert.equal(error.code, "invalid_request");
    return true;
  });
});
