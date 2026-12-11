"""User preferences persistence for SudoClean (~/.config/sudoclean/settings.json)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path

VALID_THEMES = ("system", "light", "dark")
VALID_COLUMNS = ("auto", "1", "2", "3")
VALID_SORTS = ("name", "size", "source", "date")


@dataclass
class AppSettings:
    """Persisted user UI preferences."""

    theme: str = "system"
    columns: str = "1"
    show_unsafe: bool = False
    show_cli: bool = False
    sort_mode: str = "name"

    def normalized(self) -> "AppSettings":
        return AppSettings(
            theme=self.theme if self.theme in VALID_THEMES else "system",
            columns=self.columns if self.columns in VALID_COLUMNS else "1",
            show_unsafe=bool(self.show_unsafe),
            show_cli=bool(self.show_cli),
            sort_mode=self.sort_mode if self.sort_mode in VALID_SORTS else "name",
        )


def settings_path(home: Path | None = None) -> Path:
    base = home or Path.home()
    return base / ".config" / "sudoclean" / "settings.json"


def load_settings(home: Path | None = None) -> AppSettings:
    """Load preferences from disk, returning defaults if missing or invalid."""
    path = settings_path(home)
    if not path.is_file():
        return AppSettings()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return AppSettings()
        return AppSettings(
            theme=str(data.get("theme", "system")),
            columns=str(data.get("columns", "1")),
            show_unsafe=bool(data.get("show_unsafe", False)),
            show_cli=bool(data.get("show_cli", False)),
            sort_mode=str(data.get("sort_mode", "name")),
        ).normalized()
    except (OSError, json.JSONDecodeError):
        return AppSettings()


def save_settings(settings: AppSettings, home: Path | None = None) -> None:
    """Save user preferences cleanly under ~/.config/sudoclean/settings.json."""
    clean = settings.normalized()
    path = settings_path(home)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(clean), indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass
