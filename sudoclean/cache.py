"""Lightweight on-disk discovery cache for instant SudoClean startup."""

from __future__ import annotations

import json
import os
from pathlib import Path
import time

from .models import InstalledApp, SourceKind

CACHE_SCHEMA_VERSION = 1


def cache_path(cache_dir: Path | None = None) -> Path:
    base = cache_dir or (Path.home() / ".cache" / "sudoclean")
    return base / "apps-v1.json"


def _serialize_app(app: InstalledApp) -> dict[str, object]:
    return {
        "id": app.id,
        "name": app.name,
        "version": app.version,
        "summary": app.summary,
        "source": app.source.value,
        "origin_label": app.origin_label,
        "size_bytes": app.size_bytes,
        "icon_name": app.icon_name,
        "package_id": app.package_id,
        "installation": app.installation,
        "desktop_files": [str(p) for p in app.desktop_files],
        "exec_paths": [str(p) for p in app.exec_paths],
        "wm_class": app.wm_class,
        "is_cli_or_advanced": app.is_cli_or_advanced,
        "protected_reason": app.protected_reason,
        "dependencies": list(app.dependencies),
        "required_by": list(app.required_by),
        "dependent_apps": list(app.dependent_apps),
        "install_timestamp": app.install_timestamp,
    }


def _deserialize_app(raw: object) -> InstalledApp | None:
    if not isinstance(raw, dict):
        return None
    try:
        source = SourceKind(str(raw["source"]))
        app_id = str(raw["id"])
        name = str(raw["name"])
        package_id = str(raw["package_id"])
    except (KeyError, ValueError):
        return None

    return InstalledApp(
        id=app_id,
        name=name,
        version=str(raw.get("version", "—")),
        summary=str(raw.get("summary", "")),
        source=source,
        origin_label=str(raw.get("origin_label", "")),
        size_bytes=int(raw.get("size_bytes", 0) or 0),
        icon_name=str(raw.get("icon_name", "application-x-executable")),
        package_id=package_id,
        installation=str(raw.get("installation", "")),
        desktop_files=[Path(str(p)) for p in raw.get("desktop_files", []) if p],
        exec_paths=[Path(str(p)) for p in raw.get("exec_paths", []) if p],
        wm_class=str(raw.get("wm_class", "")),
        is_cli_or_advanced=bool(raw.get("is_cli_or_advanced", False)),
        protected_reason=(str(raw["protected_reason"]) if raw.get("protected_reason") else None),
        dependencies=[str(d) for d in raw.get("dependencies", []) if d],
        required_by=[str(r) for r in raw.get("required_by", []) if r],
        dependent_apps=[str(d) for d in raw.get("dependent_apps", []) if d],
        install_timestamp=int(raw.get("install_timestamp", 0) or 0),
    )


def load_cached_apps(cache_dir: Path | None = None) -> list[InstalledApp]:
    """Load the most recent cached app scan if valid, else return an empty list."""
    path = cache_path(cache_dir)
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get("schema") != CACHE_SCHEMA_VERSION:
            return []
        raw_apps = payload.get("apps")
        if not isinstance(raw_apps, list):
            return []
        apps: list[InstalledApp] = []
        for entry in raw_apps:
            parsed = _deserialize_app(entry)
            if parsed is not None:
                apps.append(parsed)
        return apps
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return []


def save_cached_apps(apps: list[InstalledApp], cache_dir: Path | None = None) -> None:
    """Atomically persist the latest app scan for fast subsequent startups."""
    path = cache_path(cache_dir)
    payload = {
        "schema": CACHE_SCHEMA_VERSION,
        "updated_at": int(time.time()),
        "apps": [_serialize_app(app) for app in apps],
    }
    tmp_path = path.with_suffix(".json.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp_path, path)
    except OSError:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
