# NemoShell — Human-Designed Desktop Automation, AI-Assisted Implementation

**I designed the system, its architecture, feature behaviour and end-to-end workflows. AI coding tools generated the implementation under my direction.**

NemoShell is a working Windows desktop assistant that turns natural-language requests—including English and Tenglish—into local desktop and development actions. My focus in this project was designing how an AI assistant should interact with a real operating system without treating an LLM response as an executable truth.

## What I designed

I approached the problem as an end-to-end action system rather than a chat interface. A user should be able to ask for a file, application, game, development service or Windows operation in ordinary language. The system must understand the intent, identify the correct local target, decide whether the action is allowed, execute it through the appropriate Windows capability and report what actually happened.

I defined the feature set and the interaction flows around:
- Natural-language command input, including English and Tenglish.
- File and folder discovery across configured roots, with exact-path handling, ranked matches and ambiguity resolution.
- Application and game discovery using Windows application metadata, Start Menu shortcuts and supported game manifests.
- Registration and lifecycle management of development services, including executable, arguments, working directory and optional health checks.
- Windows system inspection and selected filesystem/window operations.
- PowerShell as a general-purpose execution path for tasks without a dedicated action.
- Desktop interaction through a PySide6 GUI, command bar, result matrix, keyboard workflows and optional voice input.

## System architecture

```text
User request
    |
    v
Intent interpretation / deterministic routing
    |
    v
Local context assembly
(files, apps, services, recent conversation)
    |
    v
Structured action plan
    |
    v
Plan validation and policy checks
    |
    v
Local target resolution
    |
    v
Capability-specific executor
    |
    v
Observed result, errors and follow-up context
```

The key boundary I designed is between **planning** and **execution**. The language model can interpret intent and propose a structured action, but local application code remains responsible for resolving real paths, installed applications and registered services. The executor—not the model—determines whether an operation succeeded.

## Engineering decisions and why they matter

### 1. Typed actions instead of model-generated arbitrary code
I chose a constrained action representation so the application can validate action types and parameters before dispatch. This makes the model a planner, not an unrestricted operating-system process.

### 2. Separate intent recognition from local entity resolution
“Open an application” and “open its folder” are different operations even when they contain the same name. I designed distinct resolution paths so a fuzzy filename match cannot accidentally become an application launch.

### 3. Local machine state is authoritative
The model should not invent executable paths, process IDs, ports or service configurations. The application resolves these from Windows and the user's registered local configuration.

### 4. Policy between AI and the operating system
State-changing operations pass through validation and confirmation rules. PowerShell commands are previewed and checked before execution. This reduces accidental actions, while remaining explicit that policy checks are not a security sandbox.

### 5. Observable execution rather than conversational success claims
The system returns actual stdout, stderr, exit code, timeout and operation result. A model saying “done” is not treated as proof that Windows completed the operation.

### 6. Metadata-first local search
I designed file discovery around indexed metadata and configured roots rather than uploading document contents. SQLite stores searchable file metadata; exact paths take precedence, and ambiguous matches can be surfaced to the user.

### 7. Provider abstraction
Provider-specific request handling is separated from agent orchestration so the application can work with supported hosted model APIs without coupling the action system to one vendor.

## Implementation structure

| Area | Responsibility |
|---|---|
| `agent.py`, `providers.py`, `router.py` | Intent interpretation, provider calls, structured plans and deterministic routes |
| `indexer.py`, `watcher.py` | Local file metadata index and filesystem updates |
| `applications.py` | Application and game discovery |
| `services.py` | Registered development-service lifecycle |
| `policy.py`, `pscheck.py`, `security.py` | Plan and command validation |
| `executor.py`, `pwsh.py`, `windows.py` | Windows action execution |
| `memory.py` | Bounded conversational context and follow-up handling |
| `gui.py`, `app.py`, `cmdbar.py`, `matrix.py` | Desktop experience and result presentation |

## Technology choices

Python 3.11+, PySide6, httpx, platformdirs, keyring, watchdog and psutil. The application uses SQLite for local indexing and the operating-system credential-store abstraction for provider secrets.

## AI-assisted implementation

I directed the product requirements, architecture, module responsibilities, action schemas, user flows, safety expectations and iterative corrections. AI coding tools generated the source code from those specifications. I used the running application, test cases and observed failures to refine the design and implementation. This is an accurate description of my contribution; I do not claim to have manually authored every line.

## Build and run

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m nemoshell
```

## Verification and limits

The repository includes tests for planning, indexing, path resolution, policy, execution, services, Windows operations and GUI flows. The presence of tests is not evidence that every Windows integration scenario has passed. PowerShell runs with the current user's permissions and is not a sandbox; voice recognition uses an online service when enabled; full document-content indexing is outside the current scope. See [Testing](docs/TESTING.md) and [Architecture](docs/ARCHITECTURE.md).

## Detailed engineering notes

- [System architecture](docs/ARCHITECTURE.md)
- [Feature implementation map](docs/IMPLEMENTATION.md)
- [AI-assisted development and my contribution](docs/AI_ASSISTED_DEVELOPMENT.md)
- [Development guide](docs/DEVELOPMENT.md)
- [Testing and verification](docs/TESTING.md)

**Portfolio theme: I design AI-enabled systems and their operating workflows; AI coding tools help translate that design into working software.**
