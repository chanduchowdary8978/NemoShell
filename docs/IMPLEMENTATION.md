# NemoShell — Feature and Implementation Map

This document maps user-visible behaviour to the implementation areas that own it. It describes the repository structure and documented behaviour; it does not claim every possible Windows environment has been integration-tested.

## 1. Natural-language action planning

**User experience:** requests can be phrased in English or Tenglish.

**Implementation:** \`agent.py\` assembles the request with local context and conversation history, calls the provider abstraction, parses a structured action plan and sanitizes it. \`providers.py\` supports several provider API shapes. \`router.py\` handles selected deterministic routes.

**Flow:** request → intent → entity context → typed action → validation → execution → result.

## 2. File and folder intelligence

**User experience:** index configured roots, search by name, open exact paths and resolve ambiguous matches.

**Implementation areas:** \`indexer.py\`, \`watcher.py\`, \`matrix.py\`, \`previews.py\`.

**Design:** metadata-first indexing into SQLite; exact paths bypass fuzzy matching; ranked candidates support ambiguity prompts; filesystem events update the index. Document content extraction is outside the current scope.

## 3. Application and game discovery

**User experience:** launch an application or game by its natural-language name.

**Implementation area:** \`applications.py\`.

**Resolution sources described by the project:** Start Menu shortcuts, installed-app registry metadata, Steam library manifests, Epic manifests and built-in aliases. The design separates application launch from folder search.

## 4. Registered development services

**User experience:** start, stop, restart or check a locally registered development backend.

**Implementation area:** \`services.py\`.

**Configuration:** executable, argument array, working directory, optional health-check URL and optional browser URL. Startup uses an argument list and \`shell=False\`. Runtime state records process identity; stop operations are limited to tracked processes.

## 5. Windows operations

**User experience:** inspect processes, system information, RAM, disks, network, battery and listening ports; perform selected file and window operations.

**Implementation areas:** \`windows.py\`, \`sysinfo.py\`, \`executor.py\`.

Dedicated typed actions are preferred where available because they constrain the operation and make the result easier to interpret.

## 6. General PowerShell capability

**User experience:** ask for Windows tasks not represented by a dedicated action.

**Implementation areas:** \`pwsh.py\`, \`pscheck.py\`, \`policy.py\`, \`security.py\`.

**Flow:** generate exact PowerShell 5.1 command → display command and description → classify/validate → request confirmation for state changes → execute with timeout → return actual stdout, stderr and exit status.

PowerShell runs as the current user and is not automatically elevated. The policy checks are defensive filters, not a sandbox.

## 7. Conversation context

**Implementation area:** \`memory.py\` plus agent history.

Recent turns help resolve follow-ups and numbered selections. Context is bounded and can be cleared through the application. It is not an unlimited transcript.

## 8. Desktop experience

**Implementation areas:** \`gui.py\`, \`app.py\`, \`cmdbar.py\`, \`hotkey.py\`, \`matrix.py\`, \`theme.py\`, \`startup.py\`.

The desktop layer coordinates request entry, result rendering, search-result selection, command bar interaction and optional background behaviour.

## 9. Provider and configuration handling

**Implementation areas:** \`providers.py\`, \`config.py\`.

The provider adapter handles request construction, response parsing and provider-specific error paths. Credentials are obtained through keyring; users must configure a supported provider, model, endpoint and key.

## 10. Diagnostics and telemetry boundary

**Implementation areas:** \`metrics.py\`, \`analytics.py\`.

Request traces and diagnostics support understanding routing and latency. They are not represented as externally audited performance measurements.

## 11. Key design choices

- Typed plans over arbitrary model-generated code.
- Local resolution over guessed paths.
- Explicit service registration over invented process commands.
- User confirmation for mutations.
- Real execution feedback over model-generated success claims.
- Metadata indexing over silently uploading document contents.
- Provider abstraction over coupling the application to one LLM vendor.
