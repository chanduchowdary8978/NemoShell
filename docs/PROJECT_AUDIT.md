# NemoShell - Source Audit

Generated: 2026-12-27 16:30:36

## Project source inventory
.env.example
.gitignore
CHANGELOG-v0.2.1-corrected.md
CHANGELOG-v0.3.0.md
CHANGELOG-v0.3.1.md
CHANGELOG-v0.4.0.md
CHANGELOG-v0.4.1.md
CHANGELOG-v0.5.0.md
CHANGELOG-v0.6.0.md
CHANGELOG-v0.6.1.md
CHANGELOG-v0.7.0.md
CHANGELOG-v0.7.1.md
CHANGELOG-v0.7.2.md
CHANGELOG-v0.7.3-windows-fixes.md
CHANGELOG-v0.7.3.md
commands.example.json
pyproject.toml
README.md
requirements-build.txt
requirements-voice.txt
requirements.txt
run_nemoshell.py
services.example.json
data\.gitkeep
docs\ARCHITECTURE.md
docs\CHANGELOG.md
docs\DEVELOPMENT.md
docs\IMPLEMENTATION.md
docs\INSTALL_WINDOWS.md
docs\POWER_SHELL_CAPABILITIES.md
docs\ROADMAP.md
docs\SECURITY.md
docs\TESTING.md
nemoshell\agent.py
nemoshell\analytics.py
nemoshell\app.py
nemoshell\applications.py
nemoshell\cmdbar.py
nemoshell\cmdcache.py
nemoshell\commands.py
nemoshell\config.py
nemoshell\engine.py
nemoshell\executor.py
nemoshell\gui.py
nemoshell\hotkey.py
nemoshell\indexer.py
nemoshell\matrix.py
nemoshell\memory.py
nemoshell\metrics.py
nemoshell\policy.py
nemoshell\previews.py
nemoshell\providers.py
nemoshell\pscheck.py
nemoshell\pwsh.py
nemoshell\result.py
nemoshell\router.py
nemoshell\security.py
nemoshell\services.py
nemoshell\startup.py
nemoshell\sysinfo.py
nemoshell\theme.py
nemoshell\voice.py
nemoshell\watcher.py
nemoshell\windows.py
nemoshell\__init__.py
nemoshell\__main__.py
scripts\build.ps1
scripts\run_background.ps1
scripts\stop_nemoshell.ps1
tests\conftest.py
tests\test_agent_intents.py
tests\test_agent_v060.py
tests\test_ai_first_v073.py
tests\test_analytics_v070.py
tests\test_applications.py
tests\test_commands_v070.py
tests\test_e2e_v073.py
tests\test_executor_fallback.py
tests\test_executor_v060.py
tests\test_gui_v070.py
tests\test_indexer.py
tests\test_indexer_migration.py
tests\test_indexer_v060.py
tests\test_infra_v070.py
tests\test_matrix_v073.py
tests\test_memory.py
tests\test_misc_v070.py
tests\test_path_resolution.py
tests\test_policy.py
tests\test_policy_extended.py
tests\test_policy_v070.py
tests\test_provider.py
tests\test_pscheck_v073.py
tests\test_pwsh_v073.py
tests\test_router_v070.py
tests\test_service_intents.py
tests\test_windows_discovery.py
tests\test_windows_operations.py

## Dependency and build manifests
### pyproject.toml
[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[project]
name = "nemoshell"
version = "0.7.3"
description = "Lightweight provider-independent AI desktop command assistant"
requires-python = ">=3.11"
dependencies = ["PySide6>=6.7,<7", "httpx>=0.27,<1", "platformdirs>=4,<5", "keyring>=25,<26", "watchdog>=4,<7", "psutil>=6,<8"]

[tool.setuptools.packages.find]
where = ["."]
include = ["nemoshell*"]

### requirements.txt
PySide6>=6.7,<7
httpx>=0.27,<1
platformdirs>=4,<5
keyring>=25,<26
watchdog>=4,<7
psutil>=6,<8


## Documentation requirements
Document actual entry points, modules, component responsibilities, feature implementations, data flow, APIs, persistence, error handling, configuration, build process, tests, engineering decisions and limitations. Only claim behaviour verified from source.
