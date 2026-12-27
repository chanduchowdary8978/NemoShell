"""Shared request pipeline used by the main window and the global command bar.

    input -> classify (local router, LLM only if needed) -> policy -> execute -> result

The engine is UI-free so both surfaces behave identically and it can be tested headless.
"""
from __future__ import annotations

import copy
import logging
import ntpath
import os
from dataclasses import dataclass

from nemoshell.agent import Agent
from nemoshell import cmdcache
from nemoshell.commands import CommandStore, compile_command
from nemoshell.config import AppConfig
from nemoshell.executor import ActionExecutor
from nemoshell.indexer import FileIndex
from nemoshell.metrics import Metrics, RequestTrace
from nemoshell.policy import validate_action
from nemoshell.providers import LLMProvider
from nemoshell.result import CapabilityResult
from nemoshell.security import get_api_key

log = logging.getLogger("nemoshell.engine")


class Engine:
    def __init__(self, config: AppConfig, index: FileIndex, metrics: Metrics | None = None,
                 commands: CommandStore | None = None, clipboard=None):
        self.config = config
        self.index = index
        self.metrics = metrics or Metrics(None)
        self.commands = commands or CommandStore(config.config_dir / "commands.json")
        self.clipboard = clipboard
        self.cache = cmdcache.CommandCache(config.data_dir / "command_cache.json", config.command_cache_enabled)
        self.agent: Agent | None = None
        self.executor: ActionExecutor | None = None
        self.rebuild()

    def rebuild(self) -> None:
        """Re-create agent and executor after settings, provider or roots change."""
        p = self.config.provider
        p.api_key = get_api_key(p.provider) or p.api_key
        handler = self.executor.app_control if self.executor else None
        self.agent = Agent(LLMProvider(p), self.index, self.config.indexed_roots, self.config.grid_rows,
                           self.config.grid_columns, memory_path=self.config.data_dir / "conversation_memory.json",
                           commands=self.commands, clipboard=self.clipboard)
        self.executor = ActionExecutor(self.index, self.config.indexed_roots, self.config.grid_rows, self.config.grid_columns)
        self.executor.app_control = handler

    @property
    def llm_ready(self) -> bool:
        return bool(self.agent and self.agent.provider.api_key)

    def new_trace(self, text: str) -> RequestTrace:
        return RequestTrace(text)

    def _fingerprint(self) -> str:
        from nemoshell.services import load_services
        p = self.config.provider
        return cmdcache.fingerprint(p.provider, p.model, self.config.indexed_roots, list(load_services()),
                                    sorted(self.commands.commands))

    async def plan(self, text: str, trace: RequestTrace | None = None) -> dict:
        self.commands.load()  # pick up edits made in the Commands tab or by hand
        assert self.agent is not None
        self.cache.enabled = self.config.command_cache_enabled
        if self.config.routing_mode == "local_first":
            return await self._plan_local_first(text, trace)
        return await self._plan_ai_first(text, trace)

    async def _plan_local_first(self, text: str, trace: RequestTrace | None) -> dict:
        local = self.agent.route_local(text)
        if local is None and not self.llm_ready:
            return self._no_provider(trace)
        plan = await self.agent.plan(text, trace)
        return self._finalize(plan, text, trace)

    def _no_provider(self, trace: RequestTrace | None) -> dict:
        if trace:
            trace.route, trace.intent = "local", "CLARIFICATION_REQUIRED"
        return {"summary": "I could not map that to a local action and no AI provider is configured.",
                "actions": [{"type": "ask_user",
                             "question": "No AI provider is configured. Add one in Settings → AI Provider (AI-first mode sends every request to it)."}],
                "intent": "CLARIFICATION_REQUIRED", "route": "local"}

    async def _plan_ai_first(self, text: str, trace: RequestTrace | None) -> dict:
        """Every request goes to the AI first (or to the plan cache, which only ever holds earlier AI plans).

        The local router is used only after the AI could not be consulted: no provider configured, or the call failed.
        """
        fp = self._fingerprint()
        cached = self.cache.get(text, fp)
        if cached is not None:
            cached["route"] = "cache"
            if trace:
                trace.route, trace.intent = "cache", cached.get("intent") or "CACHED"
                trace.cache_hit = True
            return self._finalize(cached, text, trace)
        if not self.llm_ready:
            local = self.agent.route_local(text)
            if local is not None:
                local["summary"] = "(No AI provider configured — handled locally.) " + str(local.get("summary", ""))
                return self._finalize(local, text, trace)
            return self._no_provider(trace)
        try:
            plan = await self.agent.plan(text, trace, local_first=False)
        except Exception as exc:  # noqa: BLE001 - network/provider failures must not make NemoShell unusable
            log.warning("AI planning failed: %s", exc)
            local = self.agent.route_local(text)
            if local is None:
                raise
            local["summary"] = f"(The AI provider could not be reached: {exc}. Handled locally.) " + str(local.get("summary", ""))
            return self._finalize(local, text, trace)
        if trace is not None and plan.get("route") == "llm" and cmdcache.cacheable(text, plan):
            trace.cache_plan = copy.deepcopy(plan)
            trace.cache_fp = fp
        return self._finalize(plan, text, trace)

    def _finalize(self, plan: dict, text: str, trace: RequestTrace | None = None) -> dict:
        """Local, deterministic post-processing of a plan: expand custom commands, mark user-typed paths."""
        typed = _flat(text)
        actions: list[dict] = []
        for action in plan.get("actions", []):
            typ = action.get("type")
            if typ == "run_custom_command":
                actions.extend(self._expand_custom(action, plan))
                continue
            if typ in {"open_path", "open_relative_path"}:
                raw = str(action.get("path", "")).strip().strip('"')
                if raw and ntpath.isabs(raw) and _flat(raw) in typed:
                    action["_trusted"] = True  # the user typed exactly this path; the model did not invent it
            actions.append(action)
        plan["actions"] = actions
        return plan

    def _expand_custom(self, action: dict, plan: dict) -> list[dict]:
        name = str(action.get("name") or "").strip().lower()
        cmd = self.commands.commands.get(name) or next(
            (c for c in self.commands.commands.values() if name in [a.lower() for a in c.aliases]), None)
        if cmd is None:
            return [{"type": "ask_user", "question": f"There is no custom command named '{name}'."}]
        values = {}
        given = action.get("args") if isinstance(action.get("args"), list) else []
        for key, value in zip(cmd.args, given):
            values[key] = str(value)
        try:
            steps = compile_command(cmd, values)
        except (ValueError, KeyError) as exc:
            return [{"type": "ask_user", "question": f"Custom command '{cmd.name}' needs more input: {exc}"}]
        plan["command"] = cmd.name
        if cmd.confirm:
            plan["confirm_all"] = True
        return steps

    def check(self, action: dict, plan: dict | None = None) -> tuple[str, str]:
        mode, reason = validate_action(action, self.config.indexed_roots, self.config.grid_rows, self.config.grid_columns)
        if mode == "auto" and plan and plan.get("confirm_all"):
            return "confirm", f"The custom command '{plan.get('command')}' is set to require confirmation."
        return mode, reason

    def execute(self, action: dict, trace: RequestTrace | None = None) -> CapabilityResult:
        assert self.executor is not None
        result = self.executor.run(action)
        if trace is not None:
            trace.exec_ms += result.duration_ms
            trace.steps += 1
        if not result.success:
            log.warning("Action %s failed: %s", action.get("type"), result.error)
        return result

    def cancel(self) -> None:
        if self.executor:
            self.executor.cancel()

    def finish(self, trace: RequestTrace, ok: bool, message: str) -> dict:
        trace.ok, trace.message = ok, message
        try:
            if ok and getattr(trace, "cache_plan", None) is not None:
                self.cache.put(trace.text, trace.cache_fp, trace.cache_plan)   # validated and ran successfully
            elif not ok and getattr(trace, "cache_hit", False):
                self.cache.invalidate(trace.text)                              # a stale mapping must not repeat
        except Exception:  # noqa: BLE001
            log.exception("command cache update failed")
        return self.metrics.record(trace)

    def remember_result(self, text: str) -> None:
        text = str(text)
        if len(text) > 700:  # command output is not sent back to the provider wholesale
            text = text[:700] + " …(output truncated for the conversation context)"
        if self.agent:
            self.agent.record_result(text)


def _flat(value: str) -> str:
    return str(value).replace("/", "\\").casefold().strip().strip('"')
