(function (root, factory) {
  "use strict";

  const api = factory(root);

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.MirsadApiClient = api;
  }
}(typeof window !== "undefined" ? window : globalThis, function (root) {
  "use strict";

  const DEFAULT_API_BASE_URL = "http://127.0.0.1:8000";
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
  const EVIDENCE_FIELDS = ["id", "title", "explanation"];
  const RISK_SCORE_RANGES = {
    low: [0, 20],
    medium: [30, 50],
    high: [60, 100]
  };

  class ApiClientError extends Error {
    constructor(code, message, status) {
      super(message);
      this.name = "ApiClientError";
      this.code = code;
      if (status !== undefined) this.status = status;
    }
  }

  function hasExactKeys(value, expectedKeys) {
    if (!value || typeof value !== "object" || Array.isArray(value)) return false;
    const keys = Object.keys(value).sort();
    return keys.length === expectedKeys.length
      && keys.every(function (key, index) {
        return key === expectedKeys.slice().sort()[index];
      });
  }

  function isNonEmptyString(value) {
    return typeof value === "string" && value.trim().length > 0;
  }

  function isAnalysisResponse(value, expectedContentType) {
    if (!hasExactKeys(value, RESPONSE_FIELDS)) return false;
    if (value.content_type !== expectedContentType) return false;
    if (!["low", "medium", "high", "insufficient_data"].includes(value.risk_level)) return false;
    if (!["completed", "insufficient_data"].includes(value.analysis_status)) return false;
    if (!["no_strong_indicators", "potentially_suspicious", "insufficient_data"].includes(value.classification)) return false;
    if (value.confidence !== null
      && (typeof value.confidence !== "number"
        || !Number.isFinite(value.confidence)
        || value.confidence < 0
        || value.confidence > 1)) return false;
    if (!Array.isArray(value.evidence)
      || !value.evidence.every(function (item) {
        return hasExactKeys(item, EVIDENCE_FIELDS)
          && isNonEmptyString(item.id)
          && isNonEmptyString(item.title)
          && isNonEmptyString(item.explanation);
      })) return false;
    if (!Array.isArray(value.limitations)
      || value.limitations.length === 0
      || !value.limitations.every(isNonEmptyString)) return false;
    if (!Array.isArray(value.recommendations)
      || value.recommendations.length === 0
      || !value.recommendations.every(isNonEmptyString)) return false;

    if (value.analysis_status === "insufficient_data") {
      return value.risk_level === "insufficient_data"
        && value.risk_score === null
        && value.classification === "insufficient_data";
    }

    if (value.risk_level === "insufficient_data"
      || !Number.isInteger(value.risk_score)
      || value.risk_score < 0
      || value.risk_score > 100) return false;

    const scoreRange = RISK_SCORE_RANGES[value.risk_level];
    if (value.risk_score < scoreRange[0] || value.risk_score > scoreRange[1]) return false;
    const expectedClassification = value.risk_level === "low"
      ? "no_strong_indicators"
      : "potentially_suspicious";
    return value.classification === expectedClassification;
  }

  function createApiClient(options) {
    const settings = options || {};
    const baseUrl = (settings.baseUrl || DEFAULT_API_BASE_URL).replace(/\/+$/, "");
    const fetchImpl = settings.fetchImpl || function () {
      if (!root || typeof root.fetch !== "function") {
        throw new Error("Fetch is not available.");
      }
      return root.fetch.apply(root, arguments);
    };

    async function post(path, payload, expectedContentType) {
      let response;
      try {
        response = await fetchImpl(baseUrl + path, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });
      } catch (_error) {
        throw new ApiClientError("network_error", "Unable to reach the Mirsad API.");
      }

      if (!response || !response.ok) {
        const status = response && Number.isInteger(response.status)
          ? response.status
          : undefined;
        throw new ApiClientError(
          "http_error",
          status === undefined
            ? "The Mirsad API returned an unsuccessful response."
            : "The Mirsad API returned HTTP " + status + ".",
          status
        );
      }

      let result;
      try {
        result = await response.json();
      } catch (_error) {
        throw new ApiClientError("invalid_json", "The Mirsad API returned invalid JSON.");
      }

      if (!isAnalysisResponse(result, expectedContentType)) {
        throw new ApiClientError("invalid_response", "The Mirsad API returned an invalid response.");
      }
      return result;
    }

    return {
      analyzeText: function (text) {
        return post("/api/v1/analyze/text", { text: text }, "text");
      },
      analyzeUrl: function (url) {
        return post("/api/v1/analyze/url", { url: url }, "url");
      },
      analyzeImage: async function (file) {
        if (!file) {
          throw new ApiClientError("invalid_request", "No image file was provided.");
        }

        const formData = new FormData();
        formData.append("file", file);

        let response;
        try {
          response = await fetchImpl(baseUrl + "/api/v1/analyze/media/image", {
            method: "POST",
            body: formData
          });
        } catch (_error) {
          throw new ApiClientError("network_error", "Unable to reach the Mirsad API.");
        }

        if (!response || !response.ok) {
          const status = response && Number.isInteger(response.status)
            ? response.status
            : undefined;
          throw new ApiClientError(
            "http_error",
            status === undefined
              ? "The Mirsad API returned an unsuccessful response."
              : "The Mirsad API returned HTTP " + status + ".",
            status
          );
        }

        let result;
        try {
          result = await response.json();
        } catch (_error) {
          throw new ApiClientError("invalid_json", "The Mirsad API returned invalid JSON.");
        }

        const mediaFields = [
          "media_type",
          "analysis_status",
          "ocr_status",
          "extracted_text",
          "text_analysis",
          "analysis_status_detail"
        ];
        if (!hasExactKeys(result, mediaFields)
          || result.media_type !== "image"
          || !["completed", "insufficient_data"].includes(result.analysis_status)
          || !["completed", "no_text"].includes(result.ocr_status)
          || typeof result.extracted_text !== "string"
          || (result.analysis_status_detail !== null
            && typeof result.analysis_status_detail !== "string")
          || (result.text_analysis !== null
            && !isAnalysisResponse(result.text_analysis, "text"))) {
          throw new ApiClientError("invalid_response", "The Mirsad API returned an invalid response.");
        }

        return result;
      },
      validateAudio: async function (file, filename) {
        if (!file) {
          throw new ApiClientError("invalid_request", "No audio file was provided.");
        }

        const submittedFilename = typeof filename === "string" ? filename.trim() : "";
        if (!submittedFilename
          || submittedFilename.length > 255
          || /[\/\\\u0000-\u001f\u007f-\u009f]/.test(submittedFilename)) {
          throw new ApiClientError("invalid_filename", "A valid audio filename is required.");
        }

        const extensionStart = submittedFilename.lastIndexOf(".");
        if (extensionStart === 0 || (extensionStart > 0 && !submittedFilename.slice(0, extensionStart).trim())) {
          throw new ApiClientError("invalid_filename", "A valid audio filename is required.");
        }
        const extension = extensionStart > 0
          ? submittedFilename.slice(extensionStart).toLowerCase()
          : "";
        if (![".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma"]
          .includes(extension)) {
          throw new ApiClientError("unsupported_extension", "The audio filename extension is not supported.");
        }

        const formData = new FormData();
        formData.append("file", file, submittedFilename);

        let response;
        try {
          response = await fetchImpl(baseUrl + "/api/v1/analyze/media/audio", {
            method: "POST",
            body: formData
          });
        } catch (_error) {
          throw new ApiClientError("network_error", "Unable to reach the Mirsad API.");
        }

        if (!response || !response.ok) {
          const status = response && Number.isInteger(response.status)
            ? response.status
            : undefined;
          throw new ApiClientError(
            "http_error",
            status === undefined
              ? "The Mirsad API returned an unsuccessful response."
              : "The Mirsad API returned HTTP " + status + ".",
            status
          );
        }

        let result;
        try {
          result = await response.json();
        } catch (_error) {
          throw new ApiClientError("invalid_json", "The Mirsad API returned invalid JSON.");
        }

        const audioFields = [
          "feature",
          "status",
          "format",
          "codec",
          "sample_rate_hz",
          "channel_count",
          "channel_layout",
          "duration_seconds",
          "samples_per_channel",
          "data_bytes",
          "file_size_bytes",
          "speech_status",
          "noise_status",
          "language_code",
          "transcript"
        ];
        const speechStatuses = [
          "processed",
          "silence",
          "no_speech",
          "unintelligible",
          "unsupported_language",
          "undetermined"
        ];
        const noiseStatuses = [
          "significant_noise",
          "not_significant",
          "undetermined"
        ];
        if (!hasExactKeys(result, audioFields)
          || result.feature !== "experimental_audio_input_validation"
          || result.status !== "validated"
          || !["WAV", "MP3", "M4A", "AAC", "FLAC", "OGG", "Opus", "WMA"]
            .includes(result.format)
          || typeof result.codec !== "string"
          || !result.codec
          || ![8000, 16000, 22050, 24000, 32000, 44100, 48000].includes(result.sample_rate_hz)
          || ![1, 2].includes(result.channel_count)
          || result.channel_layout !== (result.channel_count === 1 ? "mono" : "stereo")
          || typeof result.duration_seconds !== "number"
          || !Number.isFinite(result.duration_seconds)
          || result.duration_seconds <= 0
          || !Number.isInteger(result.samples_per_channel)
          || result.samples_per_channel <= 0
          || (result.data_bytes !== null
            && (!Number.isInteger(result.data_bytes) || result.data_bytes <= 0))
          || (result.file_size_bytes !== null
            && (!Number.isInteger(result.file_size_bytes) || result.file_size_bytes <= 0))) {
          throw new ApiClientError("invalid_response", "The Mirsad API returned an invalid response.");
        }
        if (!speechStatuses.includes(result.speech_status)
          || !noiseStatuses.includes(result.noise_status)
          || (result.language_code !== null
            && (typeof result.language_code !== "string"
              || !/^[a-z]{2,3}$/.test(result.language_code)))
          || (result.transcript !== null
            && (typeof result.transcript !== "string" || result.transcript.length > 50000))) {
          throw new ApiClientError("invalid_response", "The Mirsad API returned an invalid response.");
        }

        return result;
      }
    };
  }

  const defaultClient = createApiClient();
  defaultClient.createApiClient = createApiClient;
  defaultClient.ApiClientError = ApiClientError;
  return defaultClient;
}));
