"""Data models and formatting helpers for SudoClean."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path


class SourceKind(str, Enum):
    """Package or launcher backend for an installed application."""

    FLATPAK = "flatpak"
    SNAP = "snap"
    RPM_GUI = "rpm_gui"
    RPM_STANDALONE = "rpm_standalone"
    RPM_CLI = "rpm_cli"
    DEB_GUI = "deb_gui"
    DEB_STANDALONE = "deb_standalone"
    DEB_CLI = "deb_cli"
    PACMAN_GUI = "pacman_gui"
    AUR = "aur"
    PACMAN_CLI = "pacman_cli"
    LOCAL_APP = "local_app"
    WEB_APP = "web_app"


@dataclass(slots=True)
class CleanupItem:
    """One leftover user file or directory that can be deleted on uninstall."""

    path: Path
    kind: str  # "data", "config", "cache", "override", "desktop", "mime", "icon", "binary"
    size_bytes: int
    selected: bool = True
    note: str = ""


@dataclass(slots=True)
class InstalledApp:
    """Normalized representation of an installed application or package."""

    id: str
    name: str
    version: str
    summary: str
    source: SourceKind
    origin_label: str
    size_bytes: int
    icon_name: str
    package_id: str
    installation: str = ""
    desktop_files: list[Path] = field(default_factory=list)
    exec_paths: list[Path] = field(default_factory=list)
    wm_class: str = ""
    is_cli_or_advanced: bool = False
    protected_reason: str | None = None
    dependencies: list[str] = field(default_factory=list)
    required_by: list[str] = field(default_factory=list)
    dependent_apps: list[str] = field(default_factory=list)
    install_timestamp: int = 0

    @property
    def is_unsafe(self) -> bool:
        """True when uninstalling this package is blocked to protect the system."""
        return bool(self.protected_reason)

    @property
    def is_rpm(self) -> bool:
        return self.source in (SourceKind.RPM_GUI, SourceKind.RPM_STANDALONE, SourceKind.RPM_CLI)

    @property
    def is_deb(self) -> bool:
        return self.source in (SourceKind.DEB_GUI, SourceKind.DEB_STANDALONE, SourceKind.DEB_CLI)

    @property
    def is_pacman(self) -> bool:
        return self.source in (SourceKind.PACMAN_GUI, SourceKind.AUR, SourceKind.PACMAN_CLI)

    @property
    def all_dependents(self) -> list[str]:
        """Combined list of apps and system packages that depend on this entry."""
        seen: set[str] = set()
        merged: list[str] = []
        for item in (*self.dependent_apps, *self.required_by):
            if item and item not in seen:
                seen.add(item)
                merged.append(item)
        return merged

    @property
    def source_filter_key(self) -> str:
        """Category key used by top filter pills in the UI."""
        if self.source == SourceKind.FLATPAK:
            return "flatpak"
        if self.source == SourceKind.SNAP:
            return "snap"
        if self.is_rpm:
            return "rpm"
        if self.is_deb:
            return "deb"
        if self.is_pacman:
            return "pacman"
        return "local"


@dataclass(slots=True)
class UninstallPlan:
    """Dry-run analysis and cleanup plan shown before confirming uninstall."""

    app: InstalledApp
    dependencies: list[str] = field(default_factory=list)
    extra_packages: list[str] = field(default_factory=list)
    reverse_dependents: list[str] = field(default_factory=list)
    blocked_reason: str | None = None
    warnings: list[str] = field(default_factory=list)
    cleanup_items: list[CleanupItem] = field(default_factory=list)
    total_freed_bytes: int = 0
    supports_unused_runtime_cleanup: bool = False
    remove_unused_deps: bool = True
    delete_user_data: bool = True


@dataclass(slots=True)
class UninstallResult:
    """Outcome of executing an uninstall plan."""

    success: bool
    message: str
    details: str = ""
    removed_paths: list[str] = field(default_factory=list)
    failed_paths: list[str] = field(default_factory=list)


def format_size(num_bytes: int) -> str:
    """Format byte count into human-readable KB/MB/GB string."""
    if num_bytes <= 0:
        return "—"
    units = ("B", "KB", "MB", "GB", "TB")
    val = float(num_bytes)
    for unit in units:
        if val < 1024.0 or unit == units[-1]:
            if unit in ("B", "KB"):
                return f"{val:.0f} {unit}"
            return f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{num_bytes} B"


def format_install_date(timestamp: int) -> str:
    """Format a Unix epoch timestamp into a short readable local date."""
    if timestamp <= 0:
        return "Unknown"
    try:
        return datetime.fromtimestamp(timestamp).strftime("%b %d, %Y")
    except (OSError, ValueError, OverflowError):
        return "Unknown"


def parse_size_text(text: str) -> int:
    """Parse sizes like '229.3 MB' or '718.0 MiB' (including NBSP) to bytes."""
    cleaned = text.replace("\xa0", " ").strip()
    if not cleaned:
        return 0
    parts = cleaned.split()
    if not parts:
        return 0
    try:
        num = float(parts[0].replace(",", ""))
    except ValueError:
        return 0
    unit = parts[1].upper() if len(parts) > 1 else "B"
    scales = {
        "B": 1,
        "K": 1024,
        "KB": 1000,
        "KIB": 1024,
        "M": 1024**2,
        "MB": 1000**2,
        "MIB": 1024**2,
        "G": 1024**3,
        "GB": 1000**3,
        "GIB": 1024**3,
        "T": 1024**4,
        "TB": 1000**4,
        "TIB": 1024**4,
    }
    return int(num * scales.get(unit, 1))
