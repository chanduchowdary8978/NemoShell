# NemoShell 0.7.3 — Human-Designed Desktop Automation, AI-Assisted Implementation

**A working Windows desktop assistant designed around natural-language intent, local context, policy-controlled actions and observable execution.**

> **Engineering approach:** Product direction, system design, feature requirements, user workflows, component boundaries, safety expectations and iterative validation were directed by the project owner. AI coding tools generated the source code under that direction. This is an AI-assisted implementation of a human-directed system design—not a claim of manually authored source code.

## What the system does

NemoShell turns English and Telugu-English (Tenglish) requests into Windows desktop and development actions. It can resolve local files and folders, launch applications and games, manage registered development services, inspect Windows state, and run reviewed PowerShell commands.

The core design problem is not simply sending a prompt to an LLM. It is translating ambiguous user intent into a typed action, resolving the correct local target, applying policy, executing the operation and reporting the real result.

## System design at a glance

\`\`\`text
User request (English / Tenglish)
             |
             v
     Intent interpretation
       (AI provider)
             |
             v
 Local context + target resolution
 files | apps | services | history
             |
             v
       Typed action plan
             |
             v
     Validation / policy
             |
             v
     Windows execution
             |
             v
 Actual result + follow-up context
\`\`\`

The architecture deliberately separates planning from execution. The model does not get to invent executable paths or claim an operation succeeded. Local components resolve targets, policy checks the action, and the executor returns the observed outcome.

## Designed capabilities

- **File and folder intelligence:** configured-root indexing, SQLite metadata, exact-path resolution, ranked filename matching, ambiguity handling and incremental filesystem updates.
- **Application and game launch:** Windows Start Menu and installed-app metadata, plus Steam and Epic manifest discovery.
- **Development-service lifecycle:** user-registered executable, arguments, working directory and optional health-check/browser URL; start, status, stop and restart.
- **Windows operations:** process, memory, disk, network, battery, port and system information; selected filesystem and window actions.
- **PowerShell as a general execution surface:** typed command generation, command preview, policy checks, confirmation for state changes, bounded execution and real stdout/stderr/exit-code reporting.
- **Desktop interaction:** PySide6 GUI, command bar, result matrix, keyboard workflows, background/tray mode and optional voice input.
- **AI provider abstraction:** OpenAI-compatible endpoints, NVIDIA, Groq, OpenRouter, Gemini and Anthropic request paths are implemented in the provider layer.

## Key engineering decisions

1. **Intent is distinct from entity resolution.** “Open GTA V” should launch a game; “open GTA V folder” should search for a directory.
2. **Typed actions instead of free-form execution.** The planner emits a constrained action schema.
3. **Local state is authoritative for local targets.** Files, installed applications and registered services are resolved on the machine.
4. **Policy sits between model and operating system.** State-changing operations require review/confirmation; dangerous patterns are rejected.
5. **Execution results are observable.** The assistant reports the process result rather than repeating the model's prediction.
6. **Local data stays local where designed.** File contents are not sent to the model; metadata and selected context are used for resolution.

## Technology

Python 3.11+, PySide6, httpx, platformdirs, keyring, watchdog and psutil. See [Development](docs/DEVELOPMENT.md) and [Architecture](docs/ARCHITECTURE.md).

## Run from source

\`\`\`powershell
python -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install pytest
python -m nemoshell
\`\`\`

For the Windows-specific setup, configuration and build steps, see [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

## Documentation

- [Architecture and component boundaries](docs/ARCHITECTURE.md)
- [Feature implementation map](docs/IMPLEMENTATION.md)
- [AI-assisted development and project-owner contribution](docs/AI_ASSISTED_DEVELOPMENT.md)
- [Development setup](docs/DEVELOPMENT.md)
- [Testing and verification boundaries](docs/TESTING.md)
- [Roadmap](docs/ROADMAP.md)
- [Release history](docs/CHANGELOG.md)

## Current scope and limitations

NemoShell is Windows-focused. PowerShell commands run with the current user's permissions and are not a security sandbox. Voice recognition uses an online service when enabled. Full document-content indexing is not included. Windows-specific GUI, app discovery, credential-store, service and PowerShell behaviour must be validated on the target PC.

This repository contains the source and tests for version 0.7.3. The presence of tests does not by itself mean every Windows integration scenario has passed. See [Testing](docs/TESTING.md).

## Project positioning

**Human-directed system design. AI-generated code. Working software, with explicit verification boundaries.**
