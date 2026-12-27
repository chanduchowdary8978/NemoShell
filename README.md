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

The architecture is organized as a controlled pipeline: language understanding proposes an action, deterministic application logic validates and resolves it, and capability-specific executors interact with Windows.

```mermaid
flowchart TB
    U(["User request<br/>English · Tenglish · Voice"])
    subgraph EXPERIENCE["Interaction layer"]
      UI["PySide6 desktop UI<br/>Command bar · Results · Voice"]
      MEM["Conversation context<br/>Bounded follow-up state"]
    end
    subgraph INTELLIGENCE["Planning layer"]
      ROUTE{"Deterministic route<br/>or AI interpretation?"}
      LLM["Hosted model provider<br/>Intent + structured plan"]
      PLAN["Typed action plan"]
    end
    subgraph CONTROL["Control and resolution layer"]
      CTX["Local context assembly<br/>Files · Apps · Services"]
      VALID["Schema validation<br/>Policy · Confirmation"]
      RESOLVE["Local target resolution<br/>Canonical paths · Real app/service"]
    end
    subgraph EXECUTION["Windows capability layer"]
      FILE["Filesystem operations"]
      PROC["Application / process control"]
      PS["PowerShell executor"]
      SYS["Windows system APIs"]
    end
    RESULT(["Observed outcome<br/>Exit code · Output · Error · Status"])
    U --> UI
    UI <--> MEM
    UI --> ROUTE
    ROUTE -->|Needs model| LLM
    ROUTE -->|Known command| PLAN
    LLM --> PLAN
    CTX --> PLAN
    PLAN --> VALID --> RESOLVE
    RESOLVE --> FILE
    RESOLVE --> PROC
    RESOLVE --> PS
    RESOLVE --> SYS
    FILE --> RESULT
    PROC --> RESULT
    PS --> RESULT
    SYS --> RESULT
    RESULT --> UI
    classDef entry fill:#e8f1ff,stroke:#356ac3,color:#142b4d,stroke-width:1.5px
    classDef brain fill:#f1eaff,stroke:#7952b3,color:#30204b
    classDef guard fill:#fff2d9,stroke:#b7791f,color:#4a3210
    classDef exec fill:#e6f5ed,stroke:#27835a,color:#153d2b
    classDef output fill:#e8f5f7,stroke:#277b86,color:#14383c,stroke-width:1.5px
    class U,UI entry
    class ROUTE,LLM,PLAN brain
    class CTX,VALID,RESOLVE guard
    class FILE,PROC,PS,SYS exec
    class RESULT output
```

**Critical boundary:** the model proposes; application code validates, resolves and executes. Only the executor's observed result is reported as completion.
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
