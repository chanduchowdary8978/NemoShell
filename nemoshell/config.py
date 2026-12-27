from __future__ import annotations
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from platformdirs import user_config_dir, user_data_dir

APP_NAME = "NemoShell"

def normalize_roots(roots: list[str]) -> list[str]:
    """Normalize and deduplicate roots while preserving their display casing.

    Windows paths are case-insensitive, but ``os.path.normcase`` lowercases them.
    Use normcase only for comparisons; keep the normalized original path for UI and
    persistence so paths remain readable and match the user's configured spelling.
    """
    import os
    clean: list[str] = []
    for raw in roots or []:
        value = str(raw or "").strip().strip('"')
        if not value:
            continue
        path = os.path.abspath(os.path.normpath(os.path.expanduser(value)))
        if any(_is_under(path, existing) for existing in clean):
            continue
        clean = [existing for existing in clean if not _is_under(existing, path)]
        clean.append(path)
    return clean

def _is_under(path: str, root: str) -> bool:
    import os
    try:
        normalized_path = os.path.normcase(os.path.abspath(path))
        normalized_root = os.path.normcase(os.path.abspath(root))
        return os.path.commonpath([normalized_path, normalized_root]) == normalized_root
    except ValueError:
        return False

@dataclass
class ProviderConfig:
    provider: str = "openai_compatible"
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-4.1-mini"
    api_key: str = ""
    temperature: float = 0.1
    max_tokens: int = 1800
    timeout_seconds: int = 45

@dataclass
class AppConfig:
    provider: ProviderConfig = field(default_factory=ProviderConfig)
    indexed_roots: list[str] = field(default_factory=list)
    grid_rows: int = 6
    grid_columns: int = 5
    start_with_windows: bool = False
    speak_responses: bool = False
    auto_index_on_start: bool = True
    # --- added in 0.7.0 -------------------------------------------------
    theme: str = "dark"                    # "dark" or "light"
    background_mode: bool = False          # closing the main window keeps NemoShell running
    show_tray_icon: bool = False           # off by default; the hotkey is the primary entry point
    hotkey: str = "Ctrl+Alt+Space"         # global shortcut that opens the command bar
    bar_close_on_blur: bool = True
    voice_enabled: bool = False            # microphone features stay off until the user opts in
    voice_auto_listen: bool = False        # start listening when the bar opens (requires voice_enabled)
    voice_push_to_talk: bool = True        # hold the mic button / F4 to record
    # --- added in 0.7.3 -------------------------------------------------
    routing_mode: str = "ai_first"         # "ai_first": every request goes to the AI first; "local_first": 0.7.0 router first
    command_cache_enabled: bool = True     # reuse validated AI plans (never results) for identical requests

    @classmethod
    def load(cls) -> "AppConfig":
        path = Path(user_config_dir(APP_NAME)) / "settings.json"
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("settings.json must contain an object")
            provider_fields = ProviderConfig.__dataclass_fields__
            provider_raw = raw.get("provider", {})
            # Ignore keys from other versions instead of discarding the whole file.
            raw["provider"] = ProviderConfig(**{k: v for k, v in provider_raw.items() if k in provider_fields})
            config = cls(**{k: v for k, v in raw.items() if k in cls.__dataclass_fields__})
            config.indexed_roots = normalize_roots(config.indexed_roots)
            if config.theme not in {"dark", "light"}:
                config.theme = "dark"
            if config.routing_mode not in {"ai_first", "local_first"}:
                config.routing_mode = "ai_first"
            return config
        except Exception:
            # Keep the unreadable file so a later save() cannot silently destroy it.
            try:
                import shutil
                shutil.copy2(path, path.with_suffix(".json.bak"))
            except OSError:
                pass
            return cls()

    def save(self) -> None:
        path = Path(user_config_dir(APP_NAME))
        path.mkdir(parents=True, exist_ok=True)
        self.indexed_roots = normalize_roots(self.indexed_roots)
        raw = asdict(self)
        # Secret is stored separately in Windows Credential Manager where possible.
        raw["provider"]["api_key"] = ""
        target = path / "settings.json"
        temporary = path / "settings.json.tmp"
        temporary.write_text(json.dumps(raw, indent=2), encoding="utf-8")
        import os
        os.replace(temporary, target)

    @property
    def data_dir(self) -> Path:
        p = Path(user_data_dir(APP_NAME))
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def config_dir(self) -> Path:
        p = Path(user_config_dir(APP_NAME))
        p.mkdir(parents=True, exist_ok=True)
        return p
