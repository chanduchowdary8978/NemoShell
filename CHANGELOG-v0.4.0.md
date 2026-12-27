# NemoShell 0.4.0

- Added deterministic natural-language YouTube search intent (`play <title> in youtube in brave`).
- Added deterministic Google web-search intent (`search web for <query>` / `google <query>`).
- Expanded known website aliases (Reddit, Stack Overflow, Spotify, Google Drive).
- Clarified the typed-action security model: everyday language maps to validated capabilities; arbitrary LLM-generated PowerShell is not executed.
- Preserved existing app launch, SQLite search, approved-root fallback, service registry and worker-based execution architecture.

YouTube requests currently open search results; automatic video selection and playback are not implemented.
