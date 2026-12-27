# NemoShell — Development Guide

## Requirements

- Windows 10/11 (Windows-specific features are designed for Windows).
- Python 3.11 or later.
- A supported LLM provider account and API key for AI planning.
- Windows PowerShell 5.1 for the general PowerShell execution path.
- Optional voice recognition requires network access to its recognition service.

Runtime dependencies are declared in \`pyproject.toml\` and \`requirements.txt\`: PySide6, httpx, platformdirs, keyring, watchdog and psutil.

## Create an environment

\`\`\`powershell
Set-Location <NemoShell-source-directory>
py -3.11 -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install pytest
\`\`\`

## Run

\`\`\`powershell
python -m nemoshell
\`\`\`

The repository also includes \`run_nemoshell.py\` and PowerShell scripts under \`scripts/\` for build/background lifecycle tasks.

## Provider configuration

Configure provider, model, base URL and credentials in the application's AI Provider settings. The provider layer supports Gemini, Anthropic and OpenAI-compatible APIs, including NVIDIA-compatible endpoints. Do not commit API keys or real user configuration. \`.env.example\` and \`services.example.json\` are examples, not production credentials.

## File roots and services

Add only the folders/drives that should be indexed. Register each development service with its exact executable, argument array, working directory and optional health/browser URLs. Do not rely on guessed ports or paths.

## Build and package

Inspect \`scripts/build.ps1\` and \`pyproject.toml\` for the current packaging workflow. Build on the target Windows environment because GUI, shell, credential-store and application-discovery behaviour is OS-specific.

## Useful checks

\`\`\`powershell
python -m compileall -q .\\nemoshell
python -m pytest -q
\`\`\`

A successful syntax check or unit-test run does not prove every Windows integration works. Follow the test matrix in [TESTING.md](TESTING.md).
