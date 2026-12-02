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
    feature: "experimental_audio_input_validation",
    status: "validated",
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
