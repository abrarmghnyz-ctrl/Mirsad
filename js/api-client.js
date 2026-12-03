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
      },
      analyzeVideo: async function (file, filename) {
        if (!file) {
          throw new ApiClientError("invalid_request", "No video file was provided.");
        }

        const submittedFilename = typeof filename === "string" ? filename.trim() : "";
        if (!submittedFilename
          || submittedFilename.length > 255
          || /[\/\\\u0000-\u001f\u007f-\u009f]/.test(submittedFilename)) {
          throw new ApiClientError("invalid_filename", "A valid video filename is required.");
        }

        const extensionStart = submittedFilename.lastIndexOf(".");
        if (extensionStart === 0 || (extensionStart > 0 && !submittedFilename.slice(0, extensionStart).trim())) {
          throw new ApiClientError("invalid_filename", "A valid video filename is required.");
        }
        const extension = extensionStart > 0
          ? submittedFilename.slice(extensionStart).toLowerCase()
          : "";
        if (![".mp4", ".m4v", ".mov", ".3gp", ".3g2", ".mkv", ".webm", ".avi", ".flv"]
          .includes(extension)) {
          throw new ApiClientError("unsupported_extension", "The video filename extension is not supported.");
        }

        const formData = new FormData();
        formData.append("file", file, submittedFilename);

        let response;
        try {
          response = await fetchImpl(baseUrl + "/api/v1/analyze/media/video", {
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

        const videoFields = [
          "media_type",
          "analysis_status",
          "container_format",
          "duration_seconds",
          "width",
          "height",
          "frame_rate",
          "video_codec",
          "has_audio",
          "audio_codec",
          "audio_sample_rate",
          "audio_channel_count",
          "audio_channel_layout",
          "frame_count",
          "analyzed_frame_count",
          "frame_results",
          "audio_result",
          "overall_risk_level",
          "overall_risk_score",
          "evidence",
          "limitations",
          "recommendations",
          "analysis_status_detail"
        ];
        const riskLevels = ["low", "medium", "high", "insufficient_data"];
        const analysisStatuses = ["completed", "insufficient_data"];
        const ocrStatuses = ["completed", "no_text", "failed"];
        const audioAnalysisStatuses = ["completed", "no_audio", "unavailable", "failed"];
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
        if (!hasExactKeys(result, videoFields)
          || result.media_type !== "video"
          || !analysisStatuses.includes(result.analysis_status)
          || typeof result.container_format !== "string"
          || typeof result.duration_seconds !== "number"
          || !Number.isFinite(result.duration_seconds)
          || result.duration_seconds < 0
          || (result.width !== null && (!Number.isInteger(result.width) || result.width <= 0))
          || (result.height !== null && (!Number.isInteger(result.height) || result.height <= 0))
          || (result.frame_rate !== null && (typeof result.frame_rate !== "number" || !Number.isFinite(result.frame_rate) || result.frame_rate <= 0))
          || (result.video_codec !== null && typeof result.video_codec !== "string")
          || typeof result.has_audio !== "boolean"
          || (result.audio_codec !== null && typeof result.audio_codec !== "string")
          || (result.audio_sample_rate !== null && (!Number.isInteger(result.audio_sample_rate) || result.audio_sample_rate <= 0))
          || (result.audio_channel_count !== null && (!Number.isInteger(result.audio_channel_count) || result.audio_channel_count <= 0))
          || (result.audio_channel_layout !== null && typeof result.audio_channel_layout !== "string")
          || !Number.isInteger(result.frame_count)
          || result.frame_count < 0
          || !Number.isInteger(result.analyzed_frame_count)
          || result.analyzed_frame_count < 0
          || !Array.isArray(result.frame_results)
          || (result.audio_result !== null && typeof result.audio_result !== "object")
          || !riskLevels.includes(result.overall_risk_level)
          || (result.overall_risk_score !== null && (!Number.isInteger(result.overall_risk_score) || result.overall_risk_score < 0 || result.overall_risk_score > 100))
          || !Array.isArray(result.evidence)
          || !Array.isArray(result.limitations)
          || result.limitations.length === 0
          || !result.limitations.every(isNonEmptyString)
          || !Array.isArray(result.recommendations)
          || result.recommendations.length === 0
          || !result.recommendations.every(isNonEmptyString)
          || (result.analysis_status_detail !== null && typeof result.analysis_status_detail !== "string")) {
          throw new ApiClientError("invalid_response", "The Mirsad API returned an invalid response.");
        }

        for (const frame of result.frame_results) {
          const frameFields = ["index", "timestamp_seconds", "ocr_status", "extracted_text", "text_analysis", "ocr_error"];
          if (!hasExactKeys(frame, frameFields)
            || !Number.isInteger(frame.index)
            || frame.index < 0
            || typeof frame.timestamp_seconds !== "number"
            || !Number.isFinite(frame.timestamp_seconds)
            || frame.timestamp_seconds < 0
            || !ocrStatuses.includes(frame.ocr_status)
            || typeof frame.extracted_text !== "string"
            || (frame.text_analysis !== null && !isAnalysisResponse(frame.text_analysis, "text"))
            || (frame.ocr_error !== null && typeof frame.ocr_error !== "string")) {
            throw new ApiClientError("invalid_response", "The Mirsad API returned an invalid response.");
          }
        }

        if (result.audio_result !== null) {
          const audioFields = ["analysis_status", "speech_status", "noise_status", "language_code", "transcript", "error"];
          if (!hasExactKeys(result.audio_result, audioFields)
            || !audioAnalysisStatuses.includes(result.audio_result.analysis_status)
            || (result.audio_result.speech_status !== null && !speechStatuses.includes(result.audio_result.speech_status))
            || (result.audio_result.noise_status !== null && !noiseStatuses.includes(result.audio_result.noise_status))
            || (result.audio_result.language_code !== null && (typeof result.audio_result.language_code !== "string" || !/^[a-z]{2,3}$/.test(result.audio_result.language_code)))
            || (result.audio_result.transcript !== null && (typeof result.audio_result.transcript !== "string" || result.audio_result.transcript.length > 50000))
            || (result.audio_result.error !== null && typeof result.audio_result.error !== "string")) {
            throw new ApiClientError("invalid_response", "The Mirsad API returned an invalid response.");
          }
        }

        for (const ev of result.evidence) {
          if (!hasExactKeys(ev, EVIDENCE_FIELDS)
            || !isNonEmptyString(ev.id)
            || !isNonEmptyString(ev.title)
            || !isNonEmptyString(ev.explanation)) {
            throw new ApiClientError("invalid_response", "The Mirsad API returned an invalid response.");
          }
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
