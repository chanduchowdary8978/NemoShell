# PowerShell capability model

NemoShell has two complementary execution paths:

1. **Typed local actions** for common, predictable operations (file search/open, app launch, registered services, diagnostics, folder/file mutations).
2. **General PowerShell fallback** for Windows tasks that do not have a typed handler.

## Request-to-command flow

1. The planner infers the task and target.
2. If a typed local action fits, it uses that action.
3. Otherwise, it generates one concise PowerShell command or a bounded multi-step script in `run_powershell`.
4. The local policy checks the action and rejects selected unsafe patterns.
5. The GUI shows the exact command and asks for confirmation.
6. If confirmed, PowerShell 5.1 executes under the current user, without automatic elevation.
7. NemoShell returns the process exit code, stdout tail and stderr tail.

## Common capability areas

- Files and folders: enumerate, filter, rename, copy, move, compress, compare and inspect metadata.
- Processes: inspect, start and stop processes.
- Services: inspect and manage Windows services.
- Registry: query values and make reviewed changes.
- Network: adapters, IP configuration, routes, DNS, connections, ports and reachability.
- Scheduled tasks: enumerate and manage tasks.
- Event logs: query diagnostic entries.
- Packages and software: inspect installed apps, modules and package managers; install/update/uninstall after review.
- Development: Git, Python, Node.js, Docker, WSL, CUDA and installed CLIs.
- Windows configuration: inspect and change permitted system settings after review.
- Automation: run reviewed scripts and command sequences.

## Safety and operational boundaries

- No generated PowerShell runs without confirmation.
- Commands execute as the current Windows user; there is no silent UAC elevation.
- Commands are non-interactive. A command requiring `Read-Host`, a password prompt, interactive installer UI or terminal selection may fail or time out.
- Output is spooled to temporary files to avoid retaining unlimited output in RAM; only the last 20 KB of each stream is shown.
- Execution is time-bounded (maximum 300 seconds in this build).
- Selected credential-access, obfuscation, security-disable and event-log-wiping patterns are blocked. This is a policy layer, not a complete security sandbox.
- A missing cmdlet/module, unsupported Windows edition, insufficient permissions or absent external tool will cause a normal PowerShell error.
- For admin-only work, the user must deliberately launch an appropriately elevated NemoShell process or use another explicit administrative workflow.

Do not describe this as "every PowerShell cmdlet is built into NemoShell." PowerShell itself provides the broad surface; NemoShell handles natural-language planning, review, execution and result reporting around it.
