from __future__ import annotations
import json
import httpx
from dataclasses import dataclass
from nemoshell.config import ProviderConfig

SYSTEM_SUFFIX = """
Return ONLY one JSON object matching this schema:
{
  "summary": "short user-facing explanation",
  "actions": [
    {
      "type": "search_files|open_path|open_relative_path|open_app|run_script|close_app|arrange_window|list_directory|ask_user|no_action|start_service|stop_service|restart_service|service_status|open_url|open_matching_file|windows_operation|run_powershell|app_control|run_custom_command",
      "query": "optional search query",
      "path": "optional absolute path or path relative to a configured root",
      "app": "application/game name or alias; may be a locally installed game not in the built-in alias list",
      "kind": "optional file or directory filter",
      "script": "optional script path",
      "args": ["optional", "script", "args"],
      "row": 1,
      "column": 1,
      "target": "optional window title/process hint",
      "question": "optional clarification question",
      "choices": ["optional choice 1", "optional choice 2"],
      "service": "registered service name",
      "url": "HTTP/HTTPS URL",
      "browser": "optional browser alias",
      "operation": "list_processes|disk_space|system_info|memory_info|network_info|battery_status|list_ports|create_folder|copy_file|move_file|delete_path",
      "name": "new folder name",
      "parent": "parent directory",
      "source": "source path",
      "destination": "destination path",
      "command": "complete PowerShell 5.1 command (run_powershell), or app_control command show|hide|status|exit",
      "output_type": "text|table|list|files|folders|json  (files/folders: the command must print one full path per line)",
      "description": "one line describing what the command does and what its output means",
      "open_single": false,
      "timeout_seconds": 60
    }
  ]
}
Rules:
- Never put shell text in an action other than run_powershell. Never pass shell command text to open_app or windows_operation.
- run_powershell is permitted when the user requests a Windows/PowerShell-capable task that has no dedicated typed capability; convert the natural-language task into a concise, complete PowerShell command. This general fallback can use installed Windows/.NET cmdlets and modules for filesystem, process, service, registry, networking, scheduled-task, event-log, package, developer-tool, WSL/Docker and system-configuration tasks. NemoShell validates the command: read-only commands run immediately; anything that changes state is shown to the user for confirmation first.
- Prefer non-interactive commands and useful bounded output. Do not assume a module or external CLI is installed. Do not silently request administrator elevation. For destructive changes, make the scope explicit in the command so the user can review it.
- Use only the action types listed above.
- Distinguish app/game launch from file/folder opening. "Open GTA V" means launch the installed game when it appears in installed_application_candidates; "open GTA V folder" means search for a folder; "find GTA V files" means file search. Never route every unknown open request into file search.
- If a filename/project is ambiguous, return ask_user with choices that refer to the supplied matching_indexed_entries, not invented paths.
- For open_app, use the supplied application/game name as app. The local resolver searches Start Menu shortcuts, installed-app registry entries, Steam manifests and Epic manifests.
- For exact or root-relative paths, use open_relative_path.
- Use stop_service/restart_service/service_status only for names in registered_services. Stopping is limited to processes launched and tracked by NemoShell.
- For a file to open, use open_path for a known absolute path, open_relative_path for a configured-root relative path, otherwise open_matching_file.
- For running a script, use run_script and the exact script path.
- For window placement, row/column are 1-based integers.
- For a registered backend, use start_service with its exact service name; never invent its startup command.
- Use windows_operation for process listing, disk-space checks, folder creation, copy, move, and delete; copy/move/delete/create require confirmation.
- Use open_matching_file for a named file or folder when the exact path is unknown.
- Use open_url only with HTTP/HTTPS URLs.
- Do not invent paths, applications, or successful outcomes.
- Use ask_user if essential information is missing.
"""

@dataclass
class LLMResult:
    raw: str
    parsed: dict

class ProviderError(RuntimeError):
    pass

class LLMProvider:
    def __init__(self, config: ProviderConfig):
        self.config = config
        self.api_key = config.api_key

    async def complete(self, system: str, user: str) -> LLMResult:
        p = self.config.provider
        if p == "gemini":
            raw = await self._gemini(system, user)
        elif p == "anthropic":
            raw = await self._anthropic(system, user)
        else:
            raw = await self._openai_compatible(system, user)
        return LLMResult(raw=raw, parsed=self._extract_json(raw))

    async def _openai_compatible(self, system: str, user: str) -> str:
        if not self.api_key:
            raise ProviderError("Add an API key in Settings → AI Provider.")
        base = self.config.base_url.rstrip("/")
        if not base.endswith("/v1") and self.config.provider in {"openai", "nvidia", "groq", "openrouter"}:
            base += "/v1"
        url = base + "/chat/completions"
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        payload = {
            "model": self.config.model,
            "messages": [{"role":"system","content":system + SYSTEM_SUFFIX},
                         {"role":"user","content":user}],
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
            "response_format": {"type":"json_object"}
        }
        async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
            r = await client.post(url, headers=headers, json=payload)
            if r.status_code >= 400:
                # Some compatible providers do not implement response_format.
                if r.status_code in (400, 422):
                    payload.pop("response_format", None)
                    r = await client.post(url, headers=headers, json=payload)
            r.raise_for_status()
            data = r.json()
        try:
            content = data["choices"][0]["message"].get("content")
            if not isinstance(content, str) or not content.strip():
                raise ProviderError("The model returned an empty message content.")
            return content
        except ProviderError:
            raise
        except (KeyError, IndexError, TypeError, AttributeError) as e:
            finish = data.get("choices", [{}])[0].get("finish_reason", "unknown") if isinstance(data, dict) and data.get("choices") else "unknown"
            raise ProviderError(f"Unexpected chat-completion response (finish_reason={finish}): {e}")

    async def _gemini(self, system: str, user: str) -> str:
        if not self.api_key:
            raise ProviderError("Add a Gemini API key in Settings → AI Provider.")
        model = self.config.model.removeprefix("models/")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {
            "systemInstruction":{"parts":[{"text":system + SYSTEM_SUFFIX}]},
            "contents":[{"role":"user","parts":[{"text":user}]}],
            "generationConfig":{"temperature":self.config.temperature,"maxOutputTokens":self.config.max_tokens,
                                "responseMimeType":"application/json"}
        }
        async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
            r = await client.post(url, params={"key":self.api_key}, json=payload)
            r.raise_for_status()
            data = r.json()
        try:
            return data["candidates"][0]["content"]["parts"][0]["text"]
        except Exception as e:
            raise ProviderError(f"Unexpected Gemini response: {e}")

    async def _anthropic(self, system: str, user: str) -> str:
        if not self.api_key:
            raise ProviderError("Add an Anthropic API key in Settings → AI Provider.")
        url = self.config.base_url.rstrip("/") or "https://api.anthropic.com/v1"
        if not url.endswith("/v1"):
            url += "/v1"
        payload = {
            "model":self.config.model, "max_tokens":self.config.max_tokens,
            "temperature":self.config.temperature,
            "system":system + SYSTEM_SUFFIX,
            "messages":[{"role":"user","content":user}]
        }
        headers = {"x-api-key":self.api_key, "anthropic-version":"2023-06-01","content-type":"application/json"}
        async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
            r = await client.post(url + "/messages", headers=headers, json=payload)
            r.raise_for_status()
            data = r.json()
        try:
            return "".join(x.get("text","") for x in data["content"] if x.get("type")=="text")
        except Exception as e:
            raise ProviderError(f"Unexpected Anthropic response: {e}")

    @staticmethod
    def _extract_json(raw: str | None) -> dict:
        if not isinstance(raw, str) or not raw.strip():
            raise ProviderError("The AI provider returned an empty response. Check the selected model, API key and provider response format.")
        text = raw.strip()
        if text.startswith("```"):
            text = text.split("\n",1)[-1].rsplit("```",1)[0].strip()
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end < start:
            raise ProviderError("The model did not return a JSON action plan.")
        try:
            value = json.loads(text[start:end+1])
        except json.JSONDecodeError as e:
            raise ProviderError(f"Could not parse model action plan: {e}")
        if not isinstance(value, dict) or not isinstance(value.get("actions", []), list):
            raise ProviderError("Invalid action-plan structure.")
        return value
