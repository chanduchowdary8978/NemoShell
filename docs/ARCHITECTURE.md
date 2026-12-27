# NemoShell — System Architecture

## 1. Design objective

NemoShell is designed as a Windows desktop agent that converts natural-language requests into controlled local operations. Its central architectural requirement is to keep the model's planning role separate from local target resolution, authorization and execution.

## 2. End-to-end request flow

\`\`\`text
GUI / command bar / voice input
              |
              v
     Agent and conversation context
              |
              v
       LLM provider adapter
              |
              v
       Typed JSON action plan
              |
              v
   Plan sanitization and policy checks
              |
              v
       Action dispatcher
        /     |      \
       v      v       v
    Files   Windows  Services
       \      |       /
        \     |      /
         Execution result
                |
                v
      GUI feedback + memory
\`\`\`

The agent receives local context such as configured roots, indexed matches, installed-application candidates, registered services and recent turns. The model returns a structured action. The application validates the plan and dispatches it to a dedicated local capability. A result object carries the actual operation outcome back to the interface.

## 3. Main components

| Module | Responsibility |
|---|---|
| \`nemoshell/app.py\`, \`gui.py\` | Application lifecycle and desktop interface |
| \`agent.py\` | Intent interpretation, context assembly, planning and follow-up handling |
| \`providers.py\` | Provider-specific HTTP requests and JSON action-plan parsing |
| \`router.py\` | Deterministic local routing for supported intents |
| \`indexer.py\` | Configured-root traversal, metadata indexing and search |
| \`applications.py\` | Installed application/game discovery and aliases |
| \`services.py\` | Registered service lifecycle and process identity tracking |
| \`policy.py\`, \`pscheck.py\`, \`security.py\` | Action sanitization and PowerShell safety checks |
| \`executor.py\`, \`pwsh.py\`, \`windows.py\` | Action execution and Windows integration |
| \`memory.py\` | Bounded local conversation context |
| \`cmdbar.py\`, \`commands.py\`, \`cmdcache.py\` | Command-bar interaction and user-defined command support |
| \`matrix.py\`, \`previews.py\` | Search-result presentation and local previews |
| \`watcher.py\` | Filesystem-change observation |
| \`metrics.py\`, \`analytics.py\` | Request traces and local diagnostics |
| \`voice.py\`, \`hotkey.py\`, \`startup.py\` | Optional input and desktop lifecycle features |

## 4. Planning and execution boundary

The provider returns a typed action plan rather than an arbitrary Python program. The local application then:
1. sanitizes the model response;
2. validates action type and parameters;
3. resolves paths, applications and services using local state;
4. applies action-specific policy;
5. requests confirmation where required;
6. executes through a dedicated capability;
7. reports real output and errors.

The model is not treated as a source of truth for installed paths, PIDs, ports, registered service configuration or operation success.

## 5. Data and persistence

- **File metadata:** SQLite-backed index for configured roots. It stores metadata such as names, paths, extensions, sizes and modification times—not the full contents of every document.
- **Conversation context:** bounded recent history stored in the user's local application data.
- **Service registry:** per-user JSON configuration; runtime tracking records launched process identity.
- **Provider credentials:** accessed through the OS credential-store abstraction via keyring, rather than written into ordinary settings JSON.
- **Command cache:** optional request-to-command mapping; output is not cached and validation is not skipped.
- **Settings:** user configuration managed by the application.

## 6. PowerShell execution design

PowerShell is a general capability surface for operations without a dedicated typed action. The planner supplies the exact command and a description. NemoShell displays it for review, validates it, applies confirmation rules and invokes Windows PowerShell 5.1 as the current user.

The execution result includes bounded output, errors, exit status, duration and timeout/cancellation behaviour. The process is not automatically elevated. Confirmation is not a sandbox; a reviewed command can still make consequential changes.

## 7. Reliability and safety choices

- Separate app launch from file/folder search to avoid semantic ambiguity.
- Resolve exact paths directly rather than substituting a fuzzy match.
- Require registered service definitions instead of inventing startup commands.
- Track process identity before stopping a managed service.
- Require user approval for state-changing operations.
- Keep model output typed and reject unsupported/dangerous actions.
- Bound conversation context, command duration and returned output.

## 8. Trade-offs and limits

The LLM handles flexible language but introduces network, latency, provider and schema failure modes. Deterministic routes are more predictable but cover fewer phrasings. SQLite metadata search is responsive for indexed roots but does not provide universal content search. PowerShell expands capability but also expands the impact of mistakes; preview and confirmation reduce risk but do not provide sandbox isolation.

## 9. Operating-system boundary

The system is designed for Windows. App discovery, process management, PowerShell, shell integration, credential storage and window control depend on Windows APIs and local machine configuration. Cross-machine portability is not claimed.
