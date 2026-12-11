"""Multi-distro application & dependency discovery across Flatpak, Snap, RPM, APT/DEB, Pacman/AUR, AppImage, and Web Apps."""

from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor, wait
import configparser
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
import glob
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
from typing import Callable

from .models import InstalledApp, SourceKind, parse_size_text
from .safety import (
    NON_APP_SYSTEM_RPMS,
    PROTECTED_CORE_EXACT,
    get_package_unsafe_reason,
    get_protected_reason,
    path_size_bytes,
)

LOW_LEVEL_SUFFIXES: tuple[str, ...] = (
    "-common",
    "-data",
    "-debuginfo",
    "-devel",
    "-doc",
    "-driver",
    "-extra",
    "-firmware",
    "-fonts",
    "-headers",
    "-langpack",
    "-libs",
    "-modules",
    "-modules-core",
    "-modules-extra",
    "-plugin",
    "-plugins",
    "-release",
    "-selinux",
    "-theme",
    "-themes",
)


@dataclass(slots=True)
class DesktopMeta:
    """Parsed metadata from an XDG .desktop entry."""

    path: Path
    name: str
    comment: str
    exec_line: str
    exec_binary: Path | None
    icon: str
    no_display: bool
    hidden: bool
    wm_class: str
    is_flatpak_export: bool
    is_snap_export: bool = False
    flatpak_part_of: str = ""


def _stat_mtime(path: Path | None) -> int:
    if path is None:
        return 0
    try:
        return int(os.stat(path).st_mtime)
    except OSError:
        return 0


def _parse_install_date(text: str) -> int:
    raw = text.strip()
    if not raw:
        return 0
    try:
        return int(parsedate_to_datetime(raw).timestamp())
    except (TypeError, ValueError):
        pass
    for fmt in ("%a %d %b %Y %I:%M:%S %p %Z", "%a %b %d %H:%M:%S %Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return int(datetime.strptime(raw, fmt).timestamp())
        except ValueError:
            continue
    return 0


def _clean_exec_command(exec_line: str) -> tuple[str, Path | None]:
    if not exec_line:
        return "", None
    try:
        tokens = shlex.split(exec_line)
    except ValueError:
        tokens = exec_line.split()
    cleaned = [t for t in tokens if not t.startswith("%")]
    if not cleaned:
        return "", None
    idx = 0
    if Path(cleaned[0]).name == "env":
        idx = 1
        while idx < len(cleaned) and "=" in cleaned[idx]:
            idx += 1
    if idx >= len(cleaned):
        return exec_line, None
    first = cleaned[idx]
    p = Path(first)
    if p.is_absolute():
        return exec_line, p
    resolved = shutil.which(first)
    return exec_line, Path(resolved) if resolved else p


def parse_desktop_file(path: Path) -> DesktopMeta | None:
    """Parse a .desktop file cleanly without failing on %F/%U placeholders."""
    parser = configparser.RawConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
        parser.read_string(content)
    except (OSError, configparser.Error):
        return None
    if not parser.has_section("Desktop Entry"):
        return None
    sec = parser["Desktop Entry"]
    if sec.get("Type", "Application").strip() != "Application":
        return None
    name = sec.get("Name", "").strip()
    if not name:
        return None
    no_display = sec.get("NoDisplay", "").strip().lower() == "true"
    hidden = sec.get("Hidden", "").strip().lower() == "true"
    exec_raw = sec.get("Exec", "").strip()
    exec_cmd, exec_bin = _clean_exec_command(exec_raw)
    is_flatpak = "X-Flatpak" in sec or "X-Flatpak-Part-Of" in sec
    flatpak_part_of = sec.get("X-Flatpak-Part-Of", "").strip() or sec.get("X-Flatpak", "").strip()
    is_snap = "X-SnapInstanceName" in sec or "/snap/bin/" in exec_raw
    return DesktopMeta(
        path=path,
        name=name,
        comment=sec.get("Comment", "").strip() or sec.get("GenericName", "").strip(),
        exec_line=exec_cmd,
        exec_binary=exec_bin,
        icon=sec.get("Icon", "").strip(),
        no_display=no_display,
        hidden=hidden,
        wm_class=sec.get("StartupWMClass", "").strip(),
        is_flatpak_export=is_flatpak,
        is_snap_export=is_snap,
        flatpak_part_of=flatpak_part_of,
    )


def _format_flatpak_origin(origin: str, installation: str) -> str:
    known = {
        "flathub": "Flathub",
        "flatpark": "FlatPark",
        "fedora": "Fedora Flatpak",
    }
    base = known.get(origin.lower(), "Flatpak")
    scope = "User" if installation == "user" else "System"
    return f"{base} ({scope})"


def _find_flatpak_desktop(app_id: str, installation: str) -> DesktopMeta | None:
    candidates = (
        [Path.home() / ".local" / "share" / "flatpak" / "exports" / "share" / "applications" / f"{app_id}.desktop"]
        if installation == "user"
        else [Path("/var/lib/flatpak/exports/share/applications") / f"{app_id}.desktop"]
    )
    for p in candidates:
        if p.is_file():
            return parse_desktop_file(p)
    return None


def discover_flatpaks() -> list[InstalledApp]:
    """List installed Flatpak applications on the host (Flathub, FlatPark, custom remotes)."""
    if not shutil.which("flatpak"):
        return []
    res = subprocess.run(
        [
            "flatpak",
            "list",
            "--app",
            "--columns=application:f,version:f,origin:f,installation:f,size:f,name:f,description:f,runtime:f",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        return []
    apps: list[InstalledApp] = []
    for line in res.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 6:
            continue
        app_id, version, origin, installation, size_txt, name = [p.strip() for p in parts[:6]]
        flatpak_desc = parts[6].strip() if len(parts) >= 7 else ""
        runtime = parts[7].strip() if len(parts) >= 8 else ""

        meta = _find_flatpak_desktop(app_id, installation)
        meta_comment = meta.comment if meta and meta.comment else ""
        if flatpak_desc and len(flatpak_desc) >= len(meta_comment):
            summary = flatpak_desc
        elif meta_comment:
            summary = meta_comment
        else:
            summary = f"Flatpak app ({origin or 'local'})"

        icon_name = meta.icon if meta and meta.icon else app_id
        desktop_files = [meta.path] if meta else []
        deps = [runtime] if runtime else []
        active_dir = (
            Path.home() / ".local" / "share" / "flatpak" / "app" / app_id / "current" / "active"
            if installation == "user"
            else Path("/var/lib/flatpak/app") / app_id / "current" / "active"
        )
        install_ts = _stat_mtime(active_dir) or _stat_mtime(meta.path if meta else None)
        apps.append(
            InstalledApp(
                id=f"flatpak:{installation}:{app_id}",
                name=name or app_id,
                version=version or "—",
                summary=summary,
                source=SourceKind.FLATPAK,
                origin_label=_format_flatpak_origin(origin, installation),
                size_bytes=parse_size_text(size_txt),
                icon_name=icon_name,
                package_id=app_id,
                installation=installation or "system",
                desktop_files=desktop_files,
                wm_class=meta.wm_class if meta else app_id,
                dependencies=deps,
                install_timestamp=install_ts,
            )
        )
    return apps


def _list_desktop_files(directory: str) -> list[Path]:
    d = Path(directory)
    if not d.is_dir():
        return []
    return sorted(Path(p) for p in glob.glob(str(d / "*.desktop")))


def _build_desktop_map(desktop_paths: list[Path], owner_lookup_cmd: list[str]) -> dict[str, list[DesktopMeta]]:
    if not desktop_paths:
        return {}
    res = subprocess.run(owner_lookup_cmd + [str(p) for p in desktop_paths], capture_output=True, text=True, check=False)
    owners: dict[str, list[DesktopMeta]] = {}
    lines = res.stdout.splitlines()
    if len(lines) == len(desktop_paths):
        pairs = list(zip(desktop_paths, lines))
    else:
        pairs = []
        for p in desktop_paths:
            r = subprocess.run(owner_lookup_cmd + [str(p)], capture_output=True, text=True, check=False)
            if r.returncode == 0 and r.stdout.strip():
                pairs.append((p, r.stdout.splitlines()[0].strip()))

    for path, pkg in pairs:
        pkg = pkg.strip()
        if not pkg or "is not owned" in pkg or "file " in pkg:
            continue
        meta = parse_desktop_file(path)
        if meta is None or meta.no_display or meta.hidden:
            continue
        owners.setdefault(pkg, []).append(meta)
    return owners


def _map_system_desktops_to_rpms() -> dict[str, list[DesktopMeta]]:
    desktop_paths = _list_desktop_files("/usr/share/applications")
    if not desktop_paths or not shutil.which("rpm"):
        return {}
    return _build_desktop_map(desktop_paths, ["rpm", "-qf", "--qf", "%{NAME}\n"])


def _query_rpm_dep_graph() -> tuple[dict[str, list[str]], dict[str, set[str]]]:
    """Return (direct_deps, direct_rev_deps) across all installed RPMs."""
    if not shutil.which("rpm"):
        return {}, {}
    res = subprocess.run(
        ["rpm", "-qa", "--qf", "%{NAME}\t[%{PROVIDENAME},]\t[%{REQUIRENAME},]\n"],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0 or not res.stdout:
        return {}, {}

    cap_to_pkgs: dict[str, set[str]] = {}
    pkg_raw_reqs: dict[str, list[str]] = {}
    for line in res.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        pkg = parts[0].strip()
        if not pkg:
            continue
        cap_to_pkgs.setdefault(pkg, set()).add(pkg)
        for prov in parts[1].split(","):
            p = prov.strip()
            if p and not p.startswith("rpmlib("):
                cap_to_pkgs.setdefault(p, set()).add(pkg)
        pkg_raw_reqs[pkg] = [
            req.strip()
            for req in parts[2].split(",")
            if req.strip() and not req.strip().startswith(("rpmlib(", "/", "rtld(", "config("))
        ]

    direct_deps: dict[str, list[str]] = {}
    rev_deps: dict[str, set[str]] = {}
    for pkg, reqs in pkg_raw_reqs.items():
        deps_set: set[str] = set()
        for cap in reqs:
            for prov_pkg in cap_to_pkgs.get(cap, ()):
                if prov_pkg != pkg:
                    deps_set.add(prov_pkg)
                    rev_deps.setdefault(prov_pkg, set()).add(pkg)
        if deps_set:
            direct_deps[pkg] = sorted(deps_set)
    return direct_deps, rev_deps


def _collect_transitive_rev_deps(pkg: str, rev_deps: dict[str, set[str]], limit: int = 80) -> list[str]:
    direct = rev_deps.get(pkg, set())
    if not direct:
        return []
    visited: set[str] = set(direct)
    queue: deque[str] = deque(direct)
    while queue and len(visited) < limit:
        cur = queue.popleft()
        for nxt in rev_deps.get(cur, ()):
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    return sorted(visited)


def _is_low_level_package(name: str, summary: str) -> bool:
    lower = name.lower()
    if lower.endswith(LOW_LEVEL_SUFFIXES) or lower.startswith(
        ("langpacks-", "python3-", "lib", "xorg-", "gstreamer1-", "perl-", "texlive-")
    ):
        return True
    sum_l = summary.lower()
    low_tokens = (
        "meta-package",
        "header files",
        "development files",
        "font family",
        "shared library",
        "unicode validation",
        "codec support",
        "driver for",
        "extra themes",
        "icon theme",
    )
    return any(tok in sum_l for tok in low_tokens)


def _is_low_level_rpm(name: str, summary: str) -> bool:
    return _is_low_level_package(name, summary)


def _format_rpm_origin(from_repo: str) -> str:
    if from_repo in ("<unknown>", "@commandline", ""):
        return "Standalone RPM"
    if from_repo in ("fedora", "updates", "updates-testing"):
        return "Fedora RPM"
    if from_repo.startswith("copr:"):
        parts = from_repo.split(":")
        return f"COPR ({parts[-1]})" if parts else "COPR RPM"
    return f"RPM ({from_repo})"


def _list_rpm_rows() -> list[tuple[str, str, str, int, str, int, str]]:
    """Query user-installed RPM rows via dnf5/dnf/yum, or fallback to rpm -qa."""
    dnf_bin = shutil.which("dnf5") or shutil.which("dnf") or shutil.which("yum")
    if dnf_bin:
        res = subprocess.run(
            [
                dnf_bin,
                "repoquery",
                "--userinstalled",
                "--queryformat",
                "%{name}\t%{epoch}:%{version}-%{release}\t%{from_repo}\t%{installsize}\t%{reason}\t%{installtime}\t%{summary}\n",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            rows: list[tuple[str, str, str, int, str, int, str]] = []
            for line in res.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) < 6:
                    continue
                if len(parts) >= 7:
                    name, ver, from_repo, size_str, reason, ts_str, summary = [p.strip() for p in parts[:7]]
                else:
                    name, ver, from_repo, size_str, reason, summary = [p.strip() for p in parts[:6]]
                    ts_str = "0"
                try:
                    size_bytes = int(size_str)
                except ValueError:
                    size_bytes = 0
                try:
                    install_ts = int(ts_str)
                except ValueError:
                    install_ts = 0
                rows.append((name, ver, from_repo, size_bytes, reason, install_ts, summary))
            return rows

    if shutil.which("rpm"):
        res = subprocess.run(
            ["rpm", "-qa", "--qf", "%{NAME}\t%{EPOCH}:%{VERSION}-%{RELEASE}\t%{VENDOR}\t%{SIZE}\tUser\t%{INSTALLTIME}\t%{SUMMARY}\n"],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            rows = []
            for line in res.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) < 6:
                    continue
                if len(parts) >= 7:
                    name, ver, vendor, size_str, reason, ts_str, summary = [p.strip() for p in parts[:7]]
                else:
                    name, ver, vendor, size_str, reason, summary = [p.strip() for p in parts[:6]]
                    ts_str = "0"
                from_repo = "" if vendor in ("(none)", "") else vendor
                try:
                    size_bytes = int(size_str)
                except ValueError:
                    size_bytes = 0
                try:
                    install_ts = int(ts_str)
                except ValueError:
                    install_ts = 0
                rows.append((name, ver, from_repo, size_bytes, reason, install_ts, summary))
            return rows
    return []


def _assemble_rpm_apps(
    raw_rows: list[tuple[str, str, str, int, str, int, str]],
    desktop_map: dict[str, list[DesktopMeta]],
    direct_deps: dict[str, list[str]],
    rev_deps: dict[str, set[str]],
    include_unsafe: bool,
) -> list[InstalledApp]:
    seen_names: set[str] = set()
    apps: list[InstalledApp] = []

    for name, ver, from_repo, size_bytes, reason, install_ts, summary in raw_rows:
        if not name or name in seen_names:
            continue
        seen_names.add(name)

        metas = desktop_map.get(name, [])
        pkg_direct_rev = sorted(rev_deps.get(name, ()))
        trans_rev = _collect_transitive_rev_deps(name, rev_deps)
        unsafe_reason = get_package_unsafe_reason(name, trans_rev, SourceKind.RPM_GUI)

        if unsafe_reason is not None and not include_unsafe:
            continue

        ver_clean = ver.removeprefix("0:").removeprefix("(none):")
        pkg_deps = direct_deps.get(name, [])
        is_standalone = from_repo in ("<unknown>", "@commandline", "") or from_repo not in (
            "fedora",
            "updates",
            "updates-testing",
        )

        if metas and (name.lower() not in NON_APP_SYSTEM_RPMS or unsafe_reason is not None):
            primary = metas[0]
            kind = SourceKind.RPM_STANDALONE if from_repo in ("<unknown>", "@commandline", "") else SourceKind.RPM_GUI
            apps.append(
                InstalledApp(
                    id=f"rpm:{name}",
                    name=primary.name,
                    version=ver_clean,
                    summary=primary.comment or summary,
                    source=kind,
                    origin_label=_format_rpm_origin(from_repo),
                    size_bytes=size_bytes,
                    icon_name=primary.icon or "application-x-executable",
                    package_id=name,
                    installation="rpm",
                    desktop_files=[m.path for m in metas],
                    exec_paths=[m.exec_binary for m in metas if m.exec_binary is not None],
                    wm_class=primary.wm_class or name,
                    is_cli_or_advanced=False,
                    protected_reason=unsafe_reason,
                    dependencies=pkg_deps,
                    required_by=pkg_direct_rev,
                    install_timestamp=install_ts,
                )
            )
            continue

        low_level = _is_low_level_package(name, summary)
        if is_standalone and not low_level:
            apps.append(
                InstalledApp(
                    id=f"rpm:{name}",
                    name=name,
                    version=ver_clean,
                    summary=summary or "Third-party / standalone RPM package",
                    source=SourceKind.RPM_STANDALONE,
                    origin_label=_format_rpm_origin(from_repo),
                    size_bytes=size_bytes,
                    icon_name="package-x-generic",
                    package_id=name,
                    installation="rpm",
                    is_cli_or_advanced=False,
                    protected_reason=unsafe_reason,
                    dependencies=pkg_deps,
                    required_by=pkg_direct_rev,
                    install_timestamp=install_ts,
                )
            )
            continue

        is_key_protected = name.lower() in PROTECTED_CORE_EXACT
        if reason == "User" or (include_unsafe and unsafe_reason is not None and (not low_level or is_key_protected or pkg_direct_rev)):
            if not low_level or unsafe_reason is not None or reason == "User":
                is_cli_pkg = not (
                    unsafe_reason is not None
                    and (is_key_protected or reason == "External User")
                )
                apps.append(
                    InstalledApp(
                        id=f"rpm:{name}",
                        name=name,
                        version=ver_clean,
                        summary=summary or "User-installed RPM package",
                        source=SourceKind.RPM_CLI,
                        origin_label=_format_rpm_origin(from_repo),
                        size_bytes=size_bytes,
                        icon_name="utilities-terminal",
                        package_id=name,
                        installation="rpm",
                        is_cli_or_advanced=is_cli_pkg,
                        protected_reason=unsafe_reason,
                        dependencies=pkg_deps,
                        required_by=pkg_direct_rev,
                        install_timestamp=install_ts,
                    )
                )
    return apps


def discover_rpms(include_unsafe: bool = False) -> list[InstalledApp]:
    """List user-installed GUI, standalone, CLI, and optionally protected RPM packages."""
    with ThreadPoolExecutor(max_workers=3) as pool:
        fut_rows = pool.submit(_list_rpm_rows)
        fut_desk = pool.submit(_map_system_desktops_to_rpms)
        fut_graph = pool.submit(_query_rpm_dep_graph)
        raw_rows = fut_rows.result()
        if not raw_rows:
            return []
        desktop_map = fut_desk.result()
        direct_deps, rev_deps = fut_graph.result()
    return _assemble_rpm_apps(raw_rows, desktop_map, direct_deps, rev_deps, include_unsafe)


def _read_snap_yaml_meta(snap_name: str) -> tuple[str, list[str]]:
    """Read summary and base dependency from local snap.yaml if present."""
    yaml_path = Path(f"/snap/{snap_name}/current/meta/snap.yaml")
    if not yaml_path.is_file():
        return "", []
    summary = ""
    deps: list[str] = []
    try:
        for line in yaml_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("summary:") and not summary:
                summary = line.split(":", 1)[1].strip().strip("'\"")
            elif line.startswith("base:"):
                base = line.split(":", 1)[1].strip().strip("'\"")
                if base:
                    deps.append(f"snap:{base}")
    except OSError:
        pass
    return summary, deps


def discover_snaps(include_unsafe: bool = False) -> list[InstalledApp]:
    """List installed Snap packages if `snap` is available."""
    if not shutil.which("snap"):
        return []
    res = subprocess.run(["snap", "list"], capture_output=True, text=True, check=False)
    if res.returncode != 0 or not res.stdout.strip():
        return []

    snap_desktops: dict[str, DesktopMeta] = {}
    for p in _list_desktop_files("/var/lib/snapd/desktop/applications"):
        meta = parse_desktop_file(p)
        if meta and not meta.no_display and not meta.hidden:
            snap_prefix = p.name.split("_", 1)[0]
            snap_desktops.setdefault(snap_prefix, meta)

    apps: list[InstalledApp] = []
    lines = res.stdout.splitlines()
    for line in lines[1:]:
        cols = line.split()
        if len(cols) < 5:
            continue
        pkg_name, version, _rev, tracking, publisher = cols[:5]
        notes = " ".join(cols[5:]).lower() if len(cols) > 5 else ""
        unsafe_reason = get_protected_reason(pkg_name, source=SourceKind.SNAP)
        if unsafe_reason is None and ("base" in notes or "snapd" in notes):
            unsafe_reason = f"'{pkg_name}' is a core Snap runtime package."
        if unsafe_reason is not None and not include_unsafe:
            continue

        meta = snap_desktops.get(pkg_name)
        yaml_summary, deps = _read_snap_yaml_meta(pkg_name)
        summary = (
            (meta.comment if meta and meta.comment else "")
            or yaml_summary
            or f"Snap package from {publisher.rstrip('*')} ({tracking})"
        )
        snap_ts = _stat_mtime(Path(f"/snap/{pkg_name}/current")) or _stat_mtime(meta.path if meta else None)
        apps.append(
            InstalledApp(
                id=f"snap:{pkg_name}",
                name=meta.name if meta else pkg_name,
                version=version,
                summary=summary,
                source=SourceKind.SNAP,
                origin_label=f"Snap ({tracking})" if tracking not in ("-", "") else "Snap",
                size_bytes=0,
                icon_name=(meta.icon if meta and meta.icon else "package-x-generic"),
                package_id=pkg_name,
                installation="snap",
                desktop_files=[meta.path] if meta else [],
                exec_paths=[meta.exec_binary] if meta and meta.exec_binary else [],
                wm_class=meta.wm_class if meta else pkg_name,
                protected_reason=unsafe_reason,
                dependencies=deps,
                install_timestamp=snap_ts,
            )
        )
    return apps


def _parse_deb_depends_field(field_text: str) -> list[str]:
    deps: list[str] = []
    for chunk in field_text.split(","):
        first = chunk.strip().split("|")[0].strip()
        if not first:
            continue
        pkg = first.split()[0].split(":")[0].strip()
        if pkg:
            deps.append(pkg)
    return deps


def discover_debs(
    include_unsafe: bool = False,
    dpkg_status_path: Path = Path("/var/lib/dpkg/status"),
) -> list[InstalledApp]:
    """List manually installed APT / standalone .deb applications on Debian/Ubuntu systems."""
    if not shutil.which("dpkg-query") or not (shutil.which("apt-get") or shutil.which("apt-mark")):
        return []
    if not dpkg_status_path.is_file() or dpkg_status_path.stat().st_size == 0:
        return []

    manual_pkgs: set[str] = set()
    if shutil.which("apt-mark"):
        mr = subprocess.run(["apt-mark", "showmanual"], capture_output=True, text=True, check=False)
        if mr.returncode == 0:
            manual_pkgs = {line.strip().split(":")[0] for line in mr.stdout.splitlines() if line.strip()}

    dq = subprocess.run(
        [
            "dpkg-query",
            "-W",
            "-f=${Package}\t${Version}\t${Installed-Size}\t${db:Status-Status}\t${Depends}\t${binary:Summary}\n",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if dq.returncode != 0 or not dq.stdout.strip():
        return []

    all_deps: dict[str, list[str]] = {}
    rev_deps: dict[str, set[str]] = {}
    pkg_rows: dict[str, tuple[str, int, str]] = {}
    for line in dq.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 6:
            continue
        pkg, ver, size_kb, status, deps_raw, summary = [p.strip() for p in parts[:6]]
        if status != "installed":
            continue
        deps = _parse_deb_depends_field(deps_raw)
        all_deps[pkg] = deps
        for dep in deps:
            if dep != pkg:
                rev_deps.setdefault(dep, set()).add(pkg)
        try:
            size_bytes = int(size_kb) * 1024
        except ValueError:
            size_bytes = 0
        pkg_rows[pkg] = (ver, size_bytes, summary)

    desktop_map: dict[str, list[DesktopMeta]] = {}
    desktop_paths = _list_desktop_files("/usr/share/applications")
    if desktop_paths and shutil.which("dpkg"):
        sr = subprocess.run(["dpkg", "-S"] + [str(p) for p in desktop_paths], capture_output=True, text=True, check=False)
        if sr.returncode == 0 or sr.stdout:
            by_path: dict[str, DesktopMeta] = {}
            for p in desktop_paths:
                meta = parse_desktop_file(p)
                if meta and not meta.no_display and not meta.hidden:
                    by_path[str(p)] = meta
            for line in sr.stdout.splitlines():
                if ":" not in line:
                    continue
                owner, fpath = line.split(":", 1)
                owner_pkg = owner.split(",")[0].split(":")[0].strip()
                meta = by_path.get(fpath.strip())
                if meta and owner_pkg:
                    desktop_map.setdefault(owner_pkg, []).append(meta)

    apps: list[InstalledApp] = []
    for pkg, (ver, size_bytes, summary) in pkg_rows.items():
        metas = desktop_map.get(pkg, [])
        is_manual = pkg in manual_pkgs if manual_pkgs else bool(metas)
        direct_rev = sorted(rev_deps.get(pkg, ()))
        trans_rev = _collect_transitive_rev_deps(pkg, rev_deps)
        unsafe_reason = get_package_unsafe_reason(pkg, trans_rev, SourceKind.DEB_GUI)

        if unsafe_reason is not None and not include_unsafe:
            continue
        if not is_manual and not metas and unsafe_reason is None:
            continue
        if not metas and _is_low_level_package(pkg, summary) and unsafe_reason is None:
            continue

        deb_ts = _stat_mtime(Path(f"/var/lib/dpkg/info/{pkg}.list"))
        if deb_ts <= 0 and metas:
            deb_ts = _stat_mtime(metas[0].path)

        if metas and (pkg.lower() not in NON_APP_SYSTEM_RPMS or unsafe_reason is not None):
            primary = metas[0]
            apps.append(
                InstalledApp(
                    id=f"deb:{pkg}",
                    name=primary.name,
                    version=ver,
                    summary=primary.comment or summary,
                    source=SourceKind.DEB_GUI,
                    origin_label="APT Package",
                    size_bytes=size_bytes,
                    icon_name=primary.icon or "application-x-executable",
                    package_id=pkg,
                    installation="apt",
                    desktop_files=[m.path for m in metas],
                    exec_paths=[m.exec_binary for m in metas if m.exec_binary is not None],
                    wm_class=primary.wm_class or pkg,
                    protected_reason=unsafe_reason,
                    dependencies=all_deps.get(pkg, []),
                    required_by=direct_rev,
                    install_timestamp=deb_ts,
                )
            )
        elif is_manual or (include_unsafe and unsafe_reason is not None):
            low_level = _is_low_level_package(pkg, summary)
            apps.append(
                InstalledApp(
                    id=f"deb:{pkg}",
                    name=pkg,
                    version=ver,
                    summary=summary or "APT / Debian package",
                    source=SourceKind.DEB_CLI,
                    origin_label="APT Package",
                    size_bytes=size_bytes,
                    icon_name="utilities-terminal",
                    package_id=pkg,
                    installation="apt",
                    is_cli_or_advanced=low_level or not metas,
                    protected_reason=unsafe_reason,
                    dependencies=all_deps.get(pkg, []),
                    required_by=direct_rev,
                    install_timestamp=deb_ts,
                )
            )
    return apps


def discover_pacman(include_unsafe: bool = False) -> list[InstalledApp]:
    """List explicitly installed Arch / Pacman & AUR packages if `pacman` is available."""
    if not shutil.which("pacman"):
        return []
    exp_res = subprocess.run(["pacman", "-Qqe"], capture_output=True, text=True, check=False)
    if exp_res.returncode != 0 or not exp_res.stdout.strip():
        return []
    explicit_set = {line.strip() for line in exp_res.stdout.splitlines() if line.strip()}

    foreign_res = subprocess.run(["pacman", "-Qqm"], capture_output=True, text=True, check=False)
    foreign_set = (
        {line.strip() for line in foreign_res.stdout.splitlines() if line.strip()}
        if foreign_res.returncode == 0
        else set()
    )

    qi_res = subprocess.run(["pacman", "-Qi"], capture_output=True, text=True, check=False)
    if qi_res.returncode != 0:
        return []

    desktop_paths = _list_desktop_files("/usr/share/applications")
    desktop_map: dict[str, list[DesktopMeta]] = {}
    if desktop_paths:
        qo = subprocess.run(["pacman", "-Qo"] + [str(p) for p in desktop_paths], capture_output=True, text=True, check=False)
        for line in qo.stdout.splitlines():
            m = re.match(r"^(.*)\s+is owned by\s+(\S+)\s+", line)
            if m:
                fpath, owner = Path(m.group(1).strip()), m.group(2).strip()
                meta = parse_desktop_file(fpath)
                if meta and not meta.no_display and not meta.hidden:
                    desktop_map.setdefault(owner, []).append(meta)

    apps: list[InstalledApp] = []
    for block in qi_res.stdout.strip().split("\n\n"):
        fields: dict[str, str] = {}
        for line in block.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                fields[k.strip()] = v.strip()
        pkg = fields.get("Name", "")
        if not pkg:
            continue
        deps = [d.split("<")[0].split(">")[0].split("=")[0] for d in fields.get("Depends On", "").split() if d != "None"]
        rev = [r for r in fields.get("Required By", "").split() if r != "None"]
        unsafe_reason = get_package_unsafe_reason(pkg, rev, SourceKind.PACMAN_GUI)
        if unsafe_reason is not None and not include_unsafe:
            continue
        if pkg not in explicit_set and unsafe_reason is None:
            continue

        metas = desktop_map.get(pkg, [])
        is_aur = pkg in foreign_set
        summary = (metas[0].comment if metas and metas[0].comment else "") or fields.get("Description", "")
        if not metas and _is_low_level_package(pkg, summary) and not is_aur and unsafe_reason is None:
            continue

        if is_aur:
            kind = SourceKind.AUR
            origin = "AUR"
        elif metas:
            kind = SourceKind.PACMAN_GUI
            origin = "Arch / Pacman"
        else:
            kind = SourceKind.PACMAN_CLI
            origin = "Arch / Pacman"

        apps.append(
            InstalledApp(
                id=f"pacman:{pkg}",
                name=metas[0].name if metas else pkg,
                version=fields.get("Version", "—"),
                summary=summary or "Pacman package",
                source=kind,
                origin_label=origin,
                size_bytes=parse_size_text(fields.get("Installed Size", "")),
                icon_name=(metas[0].icon if metas and metas[0].icon else ("utilities-terminal" if not metas else "application-x-executable")),
                package_id=pkg,
                installation="pacman",
                desktop_files=[m.path for m in metas],
                exec_paths=[m.exec_binary for m in metas if m.exec_binary is not None],
                wm_class=metas[0].wm_class if metas else pkg,
                is_cli_or_advanced=(not metas and not is_aur and unsafe_reason is None),
                protected_reason=unsafe_reason,
                dependencies=deps,
                required_by=rev,
                install_timestamp=_parse_install_date(fields.get("Install Date", "")),
            )
        )
    return apps


def _classify_local_desktop(meta: DesktopMeta, home_dir: Path) -> tuple[SourceKind, str] | None:
    exec_l = meta.exec_line.lower()
    fname = meta.path.name
    if (
        "--app-id=" in exec_l
        or "--app=" in exec_l
        or "firefoxpwa " in exec_l
        or fname.startswith(("FFPWA-", "chrome-", "com.google.Chrome.flextop."))
        or meta.wm_class.startswith(("FFPWA-", "chrome-"))
    ):
        if "firefox" in exec_l or fname.startswith("FFPWA-"):
            return SourceKind.WEB_APP, "Firefox Web App"
        if "chrome" in exec_l or "chromium" in exec_l or fname.startswith("com.google.Chrome"):
            return SourceKind.WEB_APP, "Chrome Web App"
        return SourceKind.WEB_APP, "Web App"

    if meta.is_flatpak_export or meta.is_snap_export or "flatpak run" in exec_l:
        return None
    if fname.startswith(("userapp-", "shell-recent-opened")):
        return None

    ex = meta.exec_binary
    if ex is None:
        return None
    ex_str = str(ex)
    if ex_str.lower().endswith(".appimage"):
        return SourceKind.LOCAL_APP, "Local AppImage"
    home_str = str(home_dir)
    if ex_str.startswith(home_str) or ex_str.startswith("/opt/"):
        return SourceKind.LOCAL_APP, "Local Binary"
    return None


def discover_local_and_web_apps(home: Path | None = None) -> list[InstalledApp]:
    """List user-local AppImages, custom local apps, and Web Apps (PWAs)."""
    home_dir = home or Path.home()
    apps_dir = home_dir / ".local" / "share" / "applications"
    apps: list[InstalledApp] = []
    tracked_appimages: set[Path] = set()

    if apps_dir.is_dir():
        for path in sorted(apps_dir.glob("*.desktop")):
            meta = parse_desktop_file(path)
            if meta is None or meta.no_display or meta.hidden:
                continue
            classified = _classify_local_desktop(meta, home_dir)
            if classified is None:
                continue
            kind, label = classified
            size_bytes = 0
            deps: list[str] = []
            if kind == SourceKind.LOCAL_APP and meta.exec_binary and os.path.lexists(str(meta.exec_binary)):
                tracked_appimages.add(Path(os.path.abspath(str(meta.exec_binary))))
                local_opt = home_dir / ".local" / "opt"
                try:
                    rel = Path(os.path.abspath(str(meta.exec_binary))).relative_to(local_opt)
                    target = local_opt / rel.parts[0] if len(rel.parts) >= 2 else meta.exec_binary
                except ValueError:
                    target = meta.exec_binary
                size_bytes = path_size_bytes(target)
            elif kind == SourceKind.WEB_APP:
                deps = _extract_webapp_dependencies(meta, label)

            install_ts = _stat_mtime(path)
            if kind == SourceKind.LOCAL_APP and meta.exec_binary and os.path.lexists(str(meta.exec_binary)):
                exec_ts = _stat_mtime(meta.exec_binary)
                if exec_ts > 0:
                    install_ts = exec_ts

            summary = meta.comment
            if not summary:
                if kind == SourceKind.WEB_APP:
                    summary = f"{meta.name} — {label} launched in its own window"
                elif meta.exec_binary:
                    summary = f"{label} installed at {meta.exec_binary}"
                else:
                    summary = label

            apps.append(
                InstalledApp(
                    id=f"local:{path.name}",
                    name=meta.name,
                    version="Local",
                    summary=summary,
                    source=kind,
                    origin_label=label,
                    size_bytes=size_bytes,
                    icon_name=meta.icon or "application-x-executable",
                    package_id=str(path),
                    installation="user",
                    desktop_files=[path],
                    exec_paths=[meta.exec_binary] if meta.exec_binary else [],
                    wm_class=meta.wm_class or path.stem,
                    dependencies=deps,
                    install_timestamp=install_ts,
                )
            )

    user_apps_dir = home_dir / "Applications"
    if user_apps_dir.is_dir():
        for ai in sorted(user_apps_dir.glob("*.AppImage")):
            abs_ai = Path(os.path.abspath(str(ai)))
            if abs_ai in tracked_appimages or not ai.is_file():
                continue
            apps.append(
                InstalledApp(
                    id=f"appimage:{abs_ai.name}",
                    name=ai.stem.replace("-", " ").replace("_", " ").strip(),
                    version="AppImage",
                    summary=f"Portable AppImage stored at {abs_ai}",
                    source=SourceKind.LOCAL_APP,
                    origin_label="Local AppImage",
                    size_bytes=path_size_bytes(abs_ai),
                    icon_name="application-x-executable",
                    package_id=str(abs_ai),
                    installation="user",
                    exec_paths=[abs_ai],
                    install_timestamp=_stat_mtime(abs_ai),
                )
            )
    return apps


def _extract_webapp_dependencies(meta: DesktopMeta, label: str) -> list[str]:
    """Identify which host browser / Flatpak app / helper runtime launches a PWA."""
    deps: list[str] = []
    if meta.flatpak_part_of:
        deps.append(meta.flatpak_part_of)
    try:
        tokens = shlex.split(meta.exec_line)
    except ValueError:
        tokens = meta.exec_line.split()
    for tok in tokens:
        if "." in tok and not tok.startswith(("-", "/")) and tok.count(".") >= 2:
            if tok not in deps:
                deps.append(tok)
    exec_l = meta.exec_line.lower()
    if "firefoxpwa" in exec_l:
        for b in ("firefoxpwa", "firefox"):
            if b not in deps:
                deps.append(b)
    elif label == "Chrome Web App" or "chrome" in exec_l:
        for b in ("com.google.Chrome", "google-chrome", "google-chrome-stable", "chromium"):
            if b not in deps:
                deps.append(b)
    elif label == "Firefox Web App" or "firefox" in exec_l:
        if "firefox" not in deps:
            deps.append("firefox")
    return deps


def _link_cross_app_dependencies(apps: list[InstalledApp]) -> None:
    """Propagate app dependencies (such as Chrome/Firefox PWAs) back onto host browser apps."""
    key_map: dict[str, list[InstalledApp]] = {}

    def register(key: str, target: InstalledApp) -> None:
        norm = key.strip().lower()
        if not norm:
            return
        bucket = key_map.setdefault(norm, [])
        if target not in bucket:
            bucket.append(target)

    for app in apps:
        if app.source == SourceKind.WEB_APP:
            continue
        register(app.package_id, app)
        for ex in app.exec_paths:
            register(ex.name, app)
        if app.package_id == "com.google.Chrome":
            register("google-chrome", app)
        if app.source == SourceKind.FLATPAK:
            # Also register e.g. org.mozilla.firefox under generic id if exact matches
            register(app.package_id.rsplit(".", 1)[-1], app)

    for child in apps:
        if not child.dependencies:
            continue
        child_label = f"{child.name} ({child.origin_label})"
        for dep in child.dependencies:
            for parent in key_map.get(dep.lower(), ()):
                if parent.id == child.id:
                    continue
                if child_label not in parent.dependent_apps and child.package_id not in parent.required_by:
                    parent.dependent_apps.append(child_label)


def _finalize_apps(groups: list[list[InstalledApp]]) -> list[InstalledApp]:
    apps: list[InstalledApp] = []
    for grp in groups:
        for app in grp:
            app.dependent_apps.clear()
            apps.append(app)
    _link_cross_app_dependencies(apps)
    apps.sort(key=lambda a: (a.name.lower(), a.origin_label.lower()))
    return apps


def discover_all_apps(include_unsafe: bool = True) -> list[InstalledApp]:
    """Discover installed apps concurrently across Flatpak, Snap, RPM, APT/DEB, Pacman/AUR, AppImage, and Web Apps."""
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [
            pool.submit(discover_flatpaks),
            pool.submit(discover_snaps, include_unsafe),
            pool.submit(discover_rpms, include_unsafe),
            pool.submit(discover_debs, include_unsafe),
            pool.submit(discover_pacman, include_unsafe),
            pool.submit(discover_local_and_web_apps),
        ]
        groups = [f.result() for f in futs]
    return _finalize_apps(groups)


def discover_apps_progressive(
    on_update: Callable[[list[InstalledApp], bool], None],
    include_unsafe: bool = True,
    emit_partial: bool = True,
) -> list[InstalledApp]:
    """Run all discovery queries concurrently and stream partial updates before heavy dep graphs finish."""
    with ThreadPoolExecutor(max_workers=8) as pool:
        fut_flatpak = pool.submit(discover_flatpaks)
        fut_local = pool.submit(discover_local_and_web_apps)
        fut_snap = pool.submit(discover_snaps, include_unsafe)
        fut_deb = pool.submit(discover_debs, include_unsafe)
        fut_pacman = pool.submit(discover_pacman, include_unsafe)
        fut_rpm_rows = pool.submit(_list_rpm_rows)
        fut_rpm_desk = pool.submit(_map_system_desktops_to_rpms)
        fut_rpm_graph = pool.submit(_query_rpm_dep_graph)

        fast_groups: list[list[InstalledApp]] = []
        if emit_partial:
            wait([fut_flatpak, fut_local, fut_snap])
            fast_groups = [fut_flatpak.result(), fut_snap.result(), fut_local.result()]
            if any(fast_groups) and not fut_rpm_rows.done():
                on_update(_finalize_apps(fast_groups), False)

            wait([fut_rpm_rows, fut_rpm_desk, fut_deb, fut_pacman])
            if not fast_groups:
                fast_groups = [fut_flatpak.result(), fut_snap.result(), fut_local.result()]
            deb_apps = fut_deb.result()
            pac_apps = fut_pacman.result()
            rpm_rows = fut_rpm_rows.result()
            rpm_desk = fut_rpm_desk.result()

            if fut_rpm_graph.done() or not rpm_rows:
                direct_deps, rev_deps = fut_rpm_graph.result() if rpm_rows else ({}, {})
                rpm_apps = _assemble_rpm_apps(rpm_rows, rpm_desk, direct_deps, rev_deps, include_unsafe)
                final_apps = _finalize_apps([*fast_groups, rpm_apps, deb_apps, pac_apps])
                on_update(final_apps, True)
                return final_apps

            rpm_fast = _assemble_rpm_apps(rpm_rows, rpm_desk, {}, {}, include_unsafe)
            on_update(_finalize_apps([*fast_groups, rpm_fast, deb_apps, pac_apps]), False)

            direct_deps, rev_deps = fut_rpm_graph.result()
            rpm_apps = _assemble_rpm_apps(rpm_rows, rpm_desk, direct_deps, rev_deps, include_unsafe)
            final_apps = _finalize_apps([*fast_groups, rpm_apps, deb_apps, pac_apps])
            on_update(final_apps, True)
            return final_apps

        wait([fut_flatpak, fut_local, fut_snap, fut_deb, fut_pacman, fut_rpm_rows, fut_rpm_desk, fut_rpm_graph])
        rpm_rows = fut_rpm_rows.result()
        rpm_apps = (
            _assemble_rpm_apps(rpm_rows, fut_rpm_desk.result(), *fut_rpm_graph.result(), include_unsafe)
            if rpm_rows
            else []
        )
        final_apps = _finalize_apps(
            [
                fut_flatpak.result(),
                fut_snap.result(),
                rpm_apps,
                fut_deb.result(),
                fut_pacman.result(),
                fut_local.result(),
            ]
        )
        on_update(final_apps, True)
        return final_apps
