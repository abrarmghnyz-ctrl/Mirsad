# Mirsad Audio Data Lifecycle Requirements v1.0

Document status: Draft requirements

## 1. Purpose and scope

This document specifies the technical and privacy requirements for a future Mirsad audio-analysis feature. The intended workflow is to accept an audio recording, transcribe it with a locally executed Whisper model, and analyze the resulting transcript for possible scam, phishing, and social-engineering indicators.

The default mode is temporary processing:

- Audio recordings are temporary and must not be retained after processing.
- Transcripts and analysis results are not persistently stored by default.
- External transcription services and external audio uploads are prohibited for the default design.
- Audio processing must occur on the local Mirsad host.
- The feature may return a user-facing report without creating a permanent record.

Research retention is out of scope for the default workflow. It requires a separate workflow with informed consent, responsible supervision, and applicable ethics approval. The project must not reuse temporary-processing data for research retention.

This document describes future requirements only. It does not assert that audio input, decoding, Whisper transcription, or audio reporting is implemented.

## 2. Current implementation status

Based on the existing source audit:

- Text and URL analysis are implemented through Python/FastAPI.
- Image upload and Tesseract OCR are implemented.
- The application does not implement audio file upload or audio file input.
- The application does not implement faster-whisper or any other Whisper integration.
- The project source does not reference a Whisper Base or Small model path or model-loading configuration.
- The source does not implement PyAV or an application-specific audio decoder.
- No application database, participant-ID system, audio retention mechanism, or transcript persistence mechanism was found.
- The default documented deployment binds Uvicorn to `127.0.0.1:8000` and Live Server to `127.0.0.1:5500`.
- The CORS configuration permits the documented local frontend origin only.

The presence of Whisper-related packages in a local virtual environment is not evidence that Mirsad integrates Whisper. No model performance, download behavior, or offline behavior is established by the existing code.

## 3. Audio processing lifecycle

### 3.1 File selection and upload

The user must receive an explicit description of local processing before selecting a file. The interface must provide:

- A local audio-file picker or a clearly approved recording mechanism.
- A statement that the default mode does not retain the recording or transcript.
- A statement that external transcription services are not used.
- A visible cancel action before processing begins.

The implementation must not begin processing until the user confirms selection or otherwise initiates analysis.

In the default local design, audio must be sent only to the local Mirsad backend when the backend is on the same authorized host. A remote backend must be treated as a deployment change requiring separate privacy review and explicit disclosure. This requirement does not authorize remote deployment.

### 3.2 File validation

Before decoding or transcription:

1. Validate the upload or file handle.
2. Enforce an application-approved format allowlist.
3. Verify the actual file signature and decoder compatibility.
4. Enforce approved size and duration limits.
5. Reject empty, unreadable, corrupted, mislabeled, or unsupported files.
6. Use only generic, non-sensitive error responses.

Filename-based format detection and MIME-type-only validation are insufficient. The implementation must distinguish an allowlisted container from a format that was actually decoded successfully.

### 3.3 Temporary decoding and preprocessing

Approved decoding and preprocessing must be implemented without persistent storage by default. The implementation must define:

- The selected decoder.
- Resampling to the model-required format.
- Mono/stereo handling.
- Channel-selection behavior.
- Integer-to-float conversion details.
- Maximum accepted duration and frame count.
- Memory and concurrency limits.

The selected decoding library and exact preprocessing pipeline remain `Pending verification`.

Temporary intermediates may include an upload buffer, decoded frames, resampled samples, model input tensors, and a temporary multipart representation. The implementation must minimize or avoid each where practical.

Temporary resource creation may involve framework-managed memory or disk spooling, including files or buffers created outside the application upload route. The implementation and tests must verify the framework behavior in the selected runtime and deployment environment before documenting the actual storage locations or cleanup behavior.

### 3.4 Local Whisper transcription

Before each run, the implementation must verify that:

- Whisper runs locally on the authorized host.
- The selected model is present locally.
- Offline mode is enforced.
- Automatic model downloads are disabled.
- The configured device and compute type are approved for the target host.
- The language, task, beam size, temperature, and VAD settings are recorded for the evaluation or run.

Whisper Base and Small are separate evaluation candidates. This document does not select or recommend a final model.

The implementation must not silently fall back to a remote model API or an external transcription provider.

### 3.5 Transcript analysis

The transcript must be passed to the existing local text-analysis service or an equivalent local rules implementation.

The analysis must:

- Preserve risk score, risk level, evidence, limitations, recommendations, and analysis status.
- Treat Whisper transcription uncertainty as a source of possible false positives and false negatives.
- Not convert a risk score into a statement that fraud or wrongdoing occurred.
- Avoid interpretation of an unsupported or unintelligible transcript as a risk category.

### 3.6 User-facing report

The report must display:

- The analysis status.
- Risk level and risk score.
- A clear explanation that the risk score is a heuristic.
- Model-generated transcript text for user review, if the implementation is approved to display it.
- Evidence or indicators found.
- Limitations and recommended next verification steps.
- A notice that the recording and transcript are temporary under the default mode.
- Any cleanup or retention state known by the application.

The report must not claim that local processing is sufficient to prove or disprove fraud.

### 3.7 Temporary data cleanup

After success or failure, the application must attempt cleanup of all application-owned temporary audio, decoded audio, and transcript representations.

Cleanup must occur:

- After successful report generation.
- After a validation or decoding failure.
- After transcription failure.
- After analysis failure.
- When the user cancels processing.
- When the user navigates away from the audio-analysis page.
- On page close or reload.
- After an unexpected exception.
- After a backend interruption or timeout.
- During service shutdown when application-owned temporary data is still present.

The implementation must separately dispose of application-managed UI and JavaScript state:

- Visible transcript text must be removed or cleared from the report container and any other application-managed UI element.
- Visible analysis report content must be removed or cleared when the report is dismissed or the audio-processing view is ended.
- Partial transcript state held by JavaScript or returned incrementally must be discarded.
- Partial analysis state or pending report objects must be discarded.
- Application variables, references, event handlers, pending-task references, and request state associated with the canceled or completed run must be released.

Clearing UI and JavaScript state does not control browser history entries, browser back-forward cache state, browser memory snapshots, operating-system memory or temporary storage, antivirus copies, endpoint-protection traces, crash dumps, backups, or host infrastructure logs.

Navigation, page close, and reload behavior must be implemented and tested separately. Closing or reloading a page may allow browser-managed history or back-forward cache behavior outside the application cleanup path. The project must not claim that UI clearing guarantees removal of browser history, bfcache, memory snapshots, or system-level storage.

Cleanup is an application requirement, not proof of secure deletion or complete removal from operating-system, runtime, browser, antivirus, backup, swap, crash-dump, or host infrastructure traces.

Any claimed cleanup guarantee is `Pending implementation and independent verification`.

## 4. File validation requirements

### 4.1 Supported formats

No audio format is currently accepted. The initial allowlist is `Decision required` and must be defined after technical verification.

Candidate formats for technical evaluation only:

| Format | Initial status | Requirement before support |
|---|---|---|
| WAV | `Pending verification` | Verify Windows/Python decoder support, channel handling, and corruption checks. |
| MP3 | `Pending verification` | Verify metadata, corruption, duration, and decoder behavior. |
| FLAC | `Pending verification` | Verify decoder support and resource limits. |
| M4A/AAC | `Pending verification` | Verify licensing, container support, and Windows decoder availability. |
| OGG/Opus | `Pending verification` | Verify container and codec support. |
| WebM | `Pending verification` | Verify whether Opus/Vorbis streams are supported and select channel behavior. |
| AMR | `Pending verification` | Verify decoder support and duration behavior. |

Support requires verification of actual container and codec decoding, not merely an extension match.

### 4.2 Size and duration limits

- Maximum file size: `Decision required`.
- Maximum encoded duration: `Decision required`.
- Maximum decoded duration: `Decision required`.
- Maximum decoded sample count: `Decision required`.
- Maximum channels or channel layout: `Decision required`.
- Maximum memory and concurrent processing: `Decision required`.

The implementation must enforce limits in streaming or before allocation where possible. Duration limits must not be derived from filename metadata alone.

### 4.3 Invalid data

The implementation must reject:

- Zero-byte files.
- Files with a missing or incompatible audio stream.
- Unsupported containers or codecs.
- Truncated or corrupted data.
- Files that cannot be decoded safely.
- Files exceeding approved size or duration limits.
- Ambiguous or inconsistent metadata.
- Empty or silent recordings that do not produce a usable transcript.

The implementation must use generic HTTP or UI errors that do not expose the sensitive filename, transcript, file content, or internal exception.

## 5. Temporary storage requirements

### 5.1 Possible temporary locations

An implementation audit must identify and account for every actual location used, including:

- Browser memory and browser-managed multipart or upload buffers.
- Operating-system temporary folders.
- Application-owned temporary directories.
- Server memory.
- Decoded audio frame buffers.
- Resampled audio buffers.
- Model input tensors.
- Process memory.
- Framework-managed upload-spooling paths.
- Crash dumps, swap, and host backups, where applicable.

If no upload file is written to disk, the implementation must document why and verify the framework or decoder does not introduce spooling outside application control.

Framework-managed memory or disk spooling is part of the possible temporary storage model. The implementation must test the selected browser, multipart parser, decoder, runtime, operating system, and deployment configuration. Disk spooling or browser behavior must not be assumed from application code alone.

### 5.2 Persistent storage prohibition

In the default mode:

- Audio files must not be placed in project data directories or durable databases.
- Transcripts must not be written to files or databases.
- Analysis results must not be written to evaluation or participant records.
- Backups and caches must not become a persistent copy of temporary processing data.
- Telemetry must not include audio, transcript text, sensitive filenames, or user-entered metadata.

### 5.3 Cleanup matrix

| Scenario | Application requirement |
|---|---|
| Successful report | Remove application-owned audio and intermediate representations. Clear visible transcript text and visible analysis report from application-managed UI state if the report is not intentionally held open. Release JavaScript run state, references, partial transcript state, and partial analysis state. |
| User cancellation | Stop upload or processing when possible, clear visible transcript/report and pending JavaScript state, and initiate backend cleanup of received audio and partial intermediates. |
| Navigation away | Clear UI and JavaScript state for the current run. Evaluate and, if approved, use `AbortController` or another appropriate mechanism to stop or invalidate outstanding browser requests, while initiating backend cleanup through a separate approved cancellation or abandonment mechanism. |
| Page close or reload | Browser-managed UI state and JavaScript state end with the page context, subject to browser history and back-forward cache behavior. The implementation must define and test server-side abandonment cleanup; application cleanup must not assume browser memory has been erased. |
| Validation failure | Remove any bytes already received or parsed. |
| Corrupted file | Remove received data and decoded partial output. |
| Cancelled upload | Stop receipt if possible and remove partial buffers and files. |
| Transcription error | Remove audio intermediates and any partial transcript. |
| Analysis error | Remove transcript state and transient analysis inputs. |
| Processing exception | Execute the cleanup path, discard partial transcript and analysis state, clear application-managed report state if possible, and return a generic error. |
| Backend interruption or timeout | Invalidate the run, stop or abandon inference and analysis if possible, clear UI pending state, and remove application-owned backend resources. Verify whether framework-managed resources require additional cleanup. |
| Unexpected exception | Execute the cleanup path, clear application-managed UI and JavaScript state if reachable, and return a generic error. |
| Process shutdown | Best-effort cleanup of registered application-owned temporary resources. |

Cleanup logic must be verified with tests covering success, failure, cancellation, and process exceptions. The project must not advertise secure deletion unless implementation and platform-specific verification support that claim.

## 6. Privacy and logging

The application must not log:

- Audio content or decoded samples.
- Whisper transcripts.
- OCR or analysis text derived from participant or user audio.
- Sensitive original filenames.
- Temporary file paths.
- Participant identity keys.
- Full request bodies containing audio or transcripts.

Generic events may be logged, for example:

- Request type.
- Validation outcome category.
- Duration category.
- Sanitized error class.
- Model name and model status, if no private metadata is exposed.

Application cleanup does not control traces created by:

- Operating-system temporary-file systems.
- Browser cache or crash recovery.
- Runtime or framework memory spooling.
- Antivirus or endpoint protection scanning.
- Host or cloud infrastructure logs and backups.
- Swap or crash dumps.
- OS or process monitoring.

Privacy documentation must distinguish application-owned cleanup from those possible host-level traces. No browser, host, or platform is guaranteed to provide secure deletion solely by application cleanup.

## 7. Local model requirements

The future implementation must:

- Execute Whisper on the local Mirsad host.
- Use offline model loading for analysis.
- Prevent automatic model downloads during analysis.
- Verify model availability before accepting audio jobs.
- Document the model ID, local path or cache key, compute type, device, and runtime version used for a run.
- Fail safely if the local model is unavailable.
- Not silently substitute a remote API or download a model.

Offline behavior and model availability remain `Pending verification`.

Whisper Base and Small are research/evaluation candidates only. Their selection, performance, and repetition behavior require further controlled evaluation. No final model choice may be inferred from this requirements document.

## 8. Error handling and interruption scenarios

The implementation must handle:

- Missing file.
- Empty file.
- Unsupported format.
- Corrupted file.
- Oversized file.
- Excessive duration.
- Missing local model.
- Offline mode failure.
- Decoder failure.
- Insufficient memory or disk capacity.
- Model initialization timeout or crash.
- Inference interruption.
- Analysis timeout.
- User cancellation.
- Browser or network interruption.
- Unexpected application exception.

All errors must return an application-safe message and a generic error code where appropriate. Partial transcripts must not be presented as complete transcripts or results after cancellation or failure.

Interruption handling must stop further processing and initiate the cleanup path. Cancelled work must not continue in a background task after the user-facing request is ended.

## 9. User interface and report requirements

The user interface must:

- Label audio analysis as future or not implemented until integration is complete.
- Explain temporary processing before file selection.
- State that external transcription is not used by the default design.
- Give a clear file-selection and processing status.
- Provide cancellation when the processing stage supports it.
- Return a generic error for invalid or failed processing.
- Not show internal paths or filenames in errors.
- Not imply that recording or transcript storage is permanent.

The report must:

- Separate transcript quality observations from measured accuracy.
- Display the heuristic risk score separately from model confidence.
- Explain that the risk score is not a probability of wrongdoing.
- Preserve the risk score in the report object and display.
- Display model confidence only if it is actually produced or independently calculated and properly labeled.
- Never label absent model confidence as zero or as the risk score.
- Display limitations for transcription, rule-based analysis, and dialect coverage.
- Avoid unsupported claims about identity, intent, consent, or fraud.

### 9.1 Risk score versus model confidence

The Mirsad risk score is a rule-based heuristic from 0 to 100 used to indicate the presence of configured risk indicators. It is not a calibrated probability and must not be presented as model confidence.

Model confidence, if available, is a separate value that describes or summarizes uncertainty in a model prediction or configuration. It must not be substituted for or relabeled as the Mirsad risk score.

The implementation must preserve both fields independently:

- `risk_score`
- `risk_level`
- `model_confidence` only when measured or produced by the implementation

Both fields require separate definitions and limitations in the user-facing report.

## 10. Security and privacy test plan

The implementation must verify at least:

- Supported and unsupported formats.
- Corrupted and truncated files.
- Empty files and empty/silent transcripts.
- Maximum size and duration boundaries after limits are decided.
- Format-signature and extension mismatch.
- Cancellation during upload and transcription.
- Success and failure cleanup.
- Unexpected exceptions.
- Missing model and offline-mode failure.
- No network egress to transcription providers or model repositories during analysis.
- No audio or transcript text in application logs.
- No sensitive filename or temporary path in HTTP errors.
- No persistent storage created for temporary mode.
- No third-party telemetry receiving audio or transcript content.
- Framework or multipart behavior for temporary spooling.
- Operating-system temporary storage locations under the selected implementation.
- Browser memory and cache behavior.
- Browser history entries and back-forward cache behavior, including navigation, reload, and page-close scenarios.
- Browser history and cache behavior must be inspected without assuming that UI or JavaScript clearing removes retained browser data.
- Frontend request cancellation using `AbortController` or another appropriate mechanism must be evaluated separately from backend cancellation. Aborting a browser request does not by itself prove that backend processing stops or that backend resources are released.
- Memory and concurrency limits.
- Process restart and interrupted process behavior.

Tests must not use participant recordings until the research-data workflow and applicable approvals are in place.

## 11. Open decisions and unresolved risks

The following items remain unresolved:

- Approved audio formats and codec allowlist.
- Maximum file size.
- Maximum duration.
- Maximum decoded sample count.
- Whisper model choice.
- CPU, device, and compute-type configuration.
- Language and task settings.
- Beam size, temperature, VAD settings, and repetitions policy.
- Decoder and resampling library.
- Exact temporary storage locations.
- Whether browser multipart spooling occurs.
- Whether transcript text should remain visible after the report is dismissed.
- The exact UI clearing behavior on navigation, page close, and reload.
- Whether minimal sanitized run metadata is necessary and justified.
- If any sanitized run metadata is approved, whether that metadata may include only an optional random run ID and optional timestamps that are not linkable to the recording, transcript, filename, or participant. This remains subject to privacy review and must not introduce persistent logging of recordings, transcripts, filenames, participant identity, or sensitive content.
- Optional run metadata must not be stored or logged until a privacy review approves its necessity, exact fields, retention behavior, access controls, and storage location.
- Whether host-level antivirus or endpoint protection retains copies.
- Whether HTTPS or remote deployment may ever be used.
- Retention period for a separately approved research workflow.
- Participant consent language and withdrawal procedure.
- Ethics approval and responsible-supervisor details.
- Whether transcript display is appropriate for the default temporary workflow.
- Whether local model-confidence values are available or meaningful.
- Whether existing FastAPI/Uvicorn logging exposes access metadata or filenames.

No open decision may be silently resolved with a default that creates external access or persistent storage.

## 12. Implementation phases and acceptance criteria

### Phase 0: Requirements and privacy approval

Acceptance criteria:

- Audio-format and limit decisions are documented.
- Research retention separation is approved if required.
- Local/offline model configuration is verified.
- The data-flow and temporary-storage model is reviewed.
- Existing logging and deployment behavior is reassessed.

### Phase 1: Local decoder and temporary lifecycle

Acceptance criteria:

- A safe allowlist and validation pipeline are implemented.
- Decoding and preprocessing are completed locally.
- Temporary resources are created only as needed.
- Cleanup succeeds in success, failure, cancellation, and exception tests.
- No persistent audio copy is created by the application.

### Phase 2: Local Whisper integration

Acceptance criteria:

- Base and Small remain separately configurable for evaluation.
- Offline mode is enforced.
- No automatic model download occurs.
- Missing models produce a safe configuration error.
- Transcription settings are recorded without logging audio or transcripts.

### Phase 3: Transcript analysis and report

Acceptance criteria:

- Transcript text is passed only to local analysis.
- The report preserves risk score and risk level independently from model confidence.
- Risk-score limitations are visible.
- Partial or cancelled transcription is not reported as complete.
- No transcript or analysis record is persisted by default.

### Phase 4: Privacy verification

Acceptance criteria:

- Privacy and logging tests pass.
- No external transcription provider or model download is contacted.
- No application logs contain audio content, transcript content, or sensitive filenames.
- Temporary cleanup is tested and documented.
- Remaining platform-specific traces are disclosed rather than claimed as removed.

### Phase 5: Evaluation and release review

Acceptance criteria:

- A university cybersecurity or ethics reviewer approves the selected deployment.
- Base and Small results are documented from a separate evaluation.
- No final model choice is made solely from this document.
- Deployment instructions preserve local-only default behavior.
