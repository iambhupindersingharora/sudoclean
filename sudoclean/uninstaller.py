"""Native dry-run dependency analysis, pkexec removal, and leftover cleanup for SudoClean."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from .models import CleanupItem, InstalledApp, SourceKind, UninstallPlan, UninstallResult, parse_size_text
from .safety import (
    find_user_leftovers,
    get_package_unsafe_reason,
    get_protected_reason,
    is_safe_appimage_or_local_target,
    is_safe_cleanup_path,
)

_FREED_RE = re.compile(r"After this operation,\s+([0-9.,]+\s+\S+)\s+will be freed", re.IGNORECASE)
_APT_FREED_RE = re.compile(r"After this operation,\s+([0-9.,]+\s+\S+)\s+disk space will be freed", re.IGNORECASE)


def parse_dnf5_remove_dry_run(output: str) -> tuple[list[str], list[str], int]:
    """Parse dnf5/dnf remove --assumeno output into (reverse_deps, unused_deps, freed_bytes)."""
    section: str | None = None
    reverse_deps: list[str] = []
    unused_deps: list[str] = []
    freed_bytes = 0

    for raw in output.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("Removing:"):
            section = "target"
            continue
        if line.startswith("Removing dependent packages:"):
            section = "dependent"
            continue
        if line.startswith("Removing unused dependencies:"):
            section = "unused"
            continue
        if line.startswith("Transaction Summary:") or line.startswith("Operation aborted"):
            section = None
            continue
        m = _FREED_RE.search(line)
        if m:
            freed_bytes = parse_size_text(m.group(1))
            continue

        if raw.startswith((" ", "\t")) and section in ("dependent", "unused"):
            pkg_name = line.split()[0]
            if section == "dependent":
                reverse_deps.append(pkg_name)
            else:
                unused_deps.append(pkg_name)

    return reverse_deps, unused_deps, freed_bytes


def parse_apt_remove_dry_run(output: str, target_pkg: str) -> tuple[list[str], int]:
    """Parse `apt-get -s remove` output into (dependent_and_removed_pkgs, freed_bytes)."""
    removed: list[str] = []
    freed_bytes = 0
    in_removed = False
    for raw in output.splitlines():
        line = raw.strip()
        if line.startswith("The following packages will be REMOVED:"):
            in_removed = True
            continue
        if in_removed:
            if raw.startswith((" ", "\t")):
                for tok in line.split():
                    cleaned = tok.rstrip("*")
                    if cleaned and cleaned != target_pkg:
                        removed.append(cleaned)
                continue
            in_removed = False
        m = _APT_FREED_RE.search(line)
        if m:
            freed_bytes = parse_size_text(m.group(1))
    return removed, freed_bytes


def parse_apt_rdepends_output(output: str, target_pkg: str) -> list[str]:
    """Parse `apt-cache rdepends --installed` output into sorted package names."""
    deps: list[str] = []
    for raw in output.splitlines():
        line = raw.strip()
        if not line or line == target_pkg or line.startswith("Reverse Depends:"):
            continue
        pkg = line.lstrip("| ").split(":")[0].strip()
        if pkg and pkg not in deps and pkg != target_pkg:
            deps.append(pkg)
    return sorted(deps)


def parse_pactree_reverse_output(output: str, target_pkg: str) -> list[str]:
    """Parse `pactree -r` output into sorted reverse-dependent package names."""
    deps: set[str] = set()
    for raw in output.splitlines():
        cleaned = re.sub(r"^[|`\-\s─├─└│]+", "", raw).strip()
        pkg = cleaned.split()[0] if cleaned else ""
        if pkg and pkg != target_pkg and not pkg.startswith("provides"):
            deps.add(pkg)
    return sorted(deps)


def _merge_unique(first: list[str], second: list[str]) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for item in (*first, *second):
        if item and item not in seen:
            seen.add(item)
            merged.append(item)
    return merged


def build_uninstall_plan(app: InstalledApp, home: Path | None = None) -> UninstallPlan:
    """Run reverse-dependency checks and leftover scan before asking confirmation."""
    home_dir = home or Path.home()
    plan = UninstallPlan(
        app=app,
        dependencies=list(app.dependencies),
        reverse_dependents=list(app.required_by),
        total_freed_bytes=app.size_bytes,
    )

    if app.protected_reason:
        plan.blocked_reason = app.protected_reason
        return plan

    if app.is_rpm:
        blocked = get_package_unsafe_reason(app.package_id, app.required_by, source=app.source)
        if blocked:
            plan.blocked_reason = blocked
            return plan

        dnf_bin = shutil.which("dnf5") or shutil.which("dnf") or shutil.which("yum")
        if dnf_bin:
            whatreq_pkgs: list[str] = []
            if Path(dnf_bin).name in ("dnf5", "dnf"):
                rq = subprocess.run(
                    [dnf_bin, "repoquery", "--installed", "--qf", "%{name}\n", "--whatrequires", app.package_id],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if rq.returncode == 0:
                    whatreq_pkgs = [
                        line.strip()
                        for line in rq.stdout.splitlines()
                        if line.strip() and line.strip() != app.package_id and " " not in line.strip()
                    ]

            dry = subprocess.run([dnf_bin, "remove", "--assumeno", app.package_id], capture_output=True, text=True, check=False)
            combined = f"{dry.stdout}\n{dry.stderr}"
            rev_deps, unused_deps, freed = parse_dnf5_remove_dry_run(combined)
            plan.reverse_dependents = _merge_unique(rev_deps, _merge_unique(whatreq_pkgs, app.required_by))
            plan.extra_packages = unused_deps
            if freed > 0:
                plan.total_freed_bytes = freed

            for dep in plan.reverse_dependents:
                if get_protected_reason(dep, source=app.source):
                    plan.blocked_reason = (
                        f"Unsafe to uninstall: core package '{dep}' depends on '{app.package_id}'."
                    )
                    return plan

            if plan.reverse_dependents:
                preview = ", ".join(plan.reverse_dependents[:6])
                suffix = f" (+{len(plan.reverse_dependents) - 6} more)" if len(plan.reverse_dependents) > 6 else ""
                plan.warnings.append(
                    f"Reverse dependency warning: removing this may affect or remove {preview}{suffix}."
                )

    elif app.is_deb:
        blocked = get_package_unsafe_reason(app.package_id, app.required_by, source=app.source)
        if blocked:
            plan.blocked_reason = blocked
            return plan

        rdepends_pkgs: list[str] = []
        if shutil.which("apt-cache"):
            rc = subprocess.run(
                ["apt-cache", "rdepends", "--installed", app.package_id],
                capture_output=True,
                text=True,
                check=False,
            )
            if rc.returncode == 0:
                rdepends_pkgs = parse_apt_rdepends_output(rc.stdout, app.package_id)

        apt_bin = shutil.which("apt-get")
        if apt_bin:
            dry = subprocess.run([apt_bin, "-s", "--auto-remove", "purge", app.package_id], capture_output=True, text=True, check=False)
            other_pkgs, freed = parse_apt_remove_dry_run(f"{dry.stdout}\n{dry.stderr}", app.package_id)
            if freed > 0:
                plan.total_freed_bytes = freed
            rev_set = set(app.required_by) | set(rdepends_pkgs)
            plan.reverse_dependents = _merge_unique(sorted(rev_set), [p for p in other_pkgs if p in rev_set])
            plan.extra_packages = [p for p in other_pkgs if p not in rev_set]
            for dep in _merge_unique(other_pkgs, plan.reverse_dependents):
                if get_protected_reason(dep, source=app.source):
                    plan.blocked_reason = (
                        f"Unsafe to uninstall: core package '{dep}' depends on '{app.package_id}'."
                    )
                    return plan
            if plan.reverse_dependents:
                preview = ", ".join(plan.reverse_dependents[:6])
                plan.warnings.append(f"Reverse dependency warning: other package(s) depend on this app ({preview}).")

    elif app.is_pacman:
        blocked = get_package_unsafe_reason(app.package_id, app.required_by, source=app.source)
        if blocked:
            plan.blocked_reason = blocked
            return plan

        pactree_revs: list[str] = []
        if shutil.which("pactree"):
            pt = subprocess.run(["pactree", "-r", app.package_id], capture_output=True, text=True, check=False)
            if pt.returncode == 0:
                pactree_revs = parse_pactree_reverse_output(pt.stdout, app.package_id)

        if shutil.which("pacman"):
            dry = subprocess.run(["pacman", "-Rns", "--print-format", "%n", app.package_id], capture_output=True, text=True, check=False)
            print_pkgs = (
                [ln.strip() for ln in dry.stdout.splitlines() if ln.strip() and ln.strip() != app.package_id]
                if dry.returncode == 0
                else []
            )
            plan.reverse_dependents = _merge_unique(pactree_revs, app.required_by)
            plan.extra_packages = [p for p in print_pkgs if p not in set(plan.reverse_dependents)]
            for dep in _merge_unique(print_pkgs, plan.reverse_dependents):
                if get_protected_reason(dep, source=app.source):
                    plan.blocked_reason = (
                        f"Unsafe to uninstall: core package '{dep}' depends on '{app.package_id}'."
                    )
                    return plan
            if plan.reverse_dependents:
                preview = ", ".join(plan.reverse_dependents[:6])
                plan.warnings.append(f"Reverse dependency warning: required by {preview}.")

    elif app.source == SourceKind.SNAP:
        blocked = get_protected_reason(app.package_id, source=SourceKind.SNAP)
        if blocked:
            plan.blocked_reason = blocked
            return plan

    elif app.source == SourceKind.FLATPAK:
        plan.supports_unused_runtime_cleanup = True

    if app.dependent_apps:
        plan.reverse_dependents = _merge_unique(app.dependent_apps, plan.reverse_dependents)
        preview = ", ".join(app.dependent_apps[:6])
        suffix = f" (+{len(app.dependent_apps) - 6} more)" if len(app.dependent_apps) > 6 else ""
        plan.warnings.append(
            f"Installed app(s) that depend on {app.name} and may stop working: {preview}{suffix}."
        )

    plan.cleanup_items = find_user_leftovers(app, home=home_dir)
    has_binary_cleanup = any(item.kind == "binary" and item.selected for item in plan.cleanup_items)
    if has_binary_cleanup and app.source == SourceKind.LOCAL_APP:
        plan.total_freed_bytes = 0
    plan.total_freed_bytes += sum(item.size_bytes for item in plan.cleanup_items if item.selected)
    return plan


def _remove_cleanup_item(item: CleanupItem, home_dir: Path) -> tuple[bool, str | None]:
    target = item.path
    if not os.path.lexists(str(target)):
        return True, None
    allowed = (
        is_safe_appimage_or_local_target(target, home=home_dir)
        if item.kind == "binary"
        else is_safe_cleanup_path(target, home=home_dir)
    )
    if not allowed:
        return False, f"Blocked unsafe cleanup path: {target}"
    try:
        if not Gio.File.new_for_path(str(target)).trash(None):
            return False, f"{target}: could not move to Trash"
        return True, None
    except GLib.Error as exc:
        return False, f"{target}: could not move to Trash ({exc.message})"


def _refresh_user_caches(home_dir: Path) -> None:
    apps_dir = home_dir / ".local" / "share" / "applications"
    mime_dir = home_dir / ".local" / "share" / "mime"
    icon_dir = home_dir / ".local" / "share" / "icons" / "hicolor"
    if shutil.which("update-desktop-database") and apps_dir.is_dir():
        subprocess.run(["update-desktop-database", str(apps_dir)], capture_output=True, check=False)
    if shutil.which("update-mime-database") and mime_dir.is_dir():
        subprocess.run(["update-mime-database", str(mime_dir)], capture_output=True, check=False)
    if shutil.which("gtk-update-icon-cache") and icon_dir.is_dir():
        subprocess.run(
            ["gtk-update-icon-cache", "-f", "--ignore-theme-index", str(icon_dir)],
            capture_output=True,
            check=False,
        )


def _run_privileged_remove(cmd: list[str], app_name: str, logs: list[str]) -> UninstallResult | None:
    """Invoke pkexec ONLY when executing a privileged native package removal."""
    pkexec_bin = shutil.which("pkexec")
    if not pkexec_bin:
        return UninstallResult(success=False, message="Privilege helper 'pkexec' was not found on this system.")
    res = subprocess.run([pkexec_bin, *cmd], capture_output=True, text=True, check=False)
    logs.append((res.stdout + "\n" + res.stderr).strip())
    if res.returncode != 0:
        err = res.stderr.strip() or res.stdout.strip()
        if res.returncode in (126, 127) and not err:
            err = "Authentication cancelled or failed."
        return UninstallResult(success=False, message=f"Failed to remove {app_name}: {err}", details="\n".join(logs))
    return None


def execute_uninstall(plan: UninstallPlan, home: Path | None = None) -> UninstallResult:
    """Execute the approved uninstall plan safely and remove selected leftover files."""
    if plan.blocked_reason:
        return UninstallResult(success=False, message=plan.blocked_reason)

    home_dir = home or Path.home()
    app = plan.app
    logs: list[str] = []

    if app.source == SourceKind.FLATPAK:
        cmd = ["flatpak", "uninstall", "-y"]
        cmd.append("--user" if app.installation == "user" else "--system")
        cmd.append(app.package_id)

        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        logs.append((res.stdout + "\n" + res.stderr).strip())
        if res.returncode != 0:
            err = res.stderr.strip() or res.stdout.strip() or f"flatpak exited with code {res.returncode}"
            return UninstallResult(success=False, message=f"Failed to uninstall {app.name}: {err}", details="\n".join(logs))

        if plan.remove_unused_deps:
            scope_flag = "--user" if app.installation == "user" else "--system"
            unused_res = subprocess.run(["flatpak", "uninstall", "--unused", "-y", scope_flag], capture_output=True, text=True, check=False)
            if unused_res.stdout.strip() or unused_res.stderr.strip():
                logs.append((unused_res.stdout + "\n" + unused_res.stderr).strip())

    elif app.source == SourceKind.SNAP:
        if get_protected_reason(app.package_id, source=SourceKind.SNAP):
            return UninstallResult(success=False, message=f"Blocked removal of protected Snap '{app.package_id}'.")
        snap_bin = shutil.which("snap")
        if not snap_bin:
            return UninstallResult(success=False, message="Required tool 'snap' was not found.")
        fail = _run_privileged_remove([snap_bin, "remove", "--purge", app.package_id], app.name, logs)
        if fail is not None:
            return fail

    elif app.is_rpm:
        if get_package_unsafe_reason(app.package_id, app.required_by, source=app.source):
            return UninstallResult(success=False, message=f"Blocked removal of protected package '{app.package_id}'.")
        dnf_bin = shutil.which("dnf5") or shutil.which("dnf") or shutil.which("yum")
        zypper_bin = shutil.which("zypper")
        if dnf_bin:
            cmd = [dnf_bin, "remove", "-y"]
            if not plan.remove_unused_deps:
                cmd.append("--no-autoremove")
            cmd.append(app.package_id)
        elif zypper_bin:
            cmd = [zypper_bin, "--non-interactive", "remove"]
            if plan.remove_unused_deps:
                cmd.append("--clean-deps")
            cmd.append(app.package_id)
        else:
            return UninstallResult(success=False, message="No supported RPM package manager ('dnf5', 'dnf', 'yum', or 'zypper') found.")

        fail = _run_privileged_remove(cmd, app.name, logs)
        if fail is not None:
            return fail

        verify = subprocess.run(["rpm", "-q", app.package_id], capture_output=True, text=True, check=False)
        if verify.returncode == 0:
            return UninstallResult(
                success=False,
                message=f"Package '{app.package_id}' still appears in the RPM database after removal.",
                details="\n".join(logs),
            )

    elif app.is_deb:
        if get_package_unsafe_reason(app.package_id, app.required_by, source=app.source):
            return UninstallResult(success=False, message=f"Blocked removal of protected package '{app.package_id}'.")
        apt_bin = shutil.which("apt-get")
        if not apt_bin:
            return UninstallResult(success=False, message="Required tool 'apt-get' was not found.")
        cmd = [apt_bin, "purge", "-y"]
        if plan.remove_unused_deps:
            cmd.append("--auto-remove")
        cmd.append(app.package_id)
        fail = _run_privileged_remove(cmd, app.name, logs)
        if fail is not None:
            return fail

    elif app.is_pacman:
        if get_package_unsafe_reason(app.package_id, app.required_by, source=app.source):
            return UninstallResult(success=False, message=f"Blocked removal of protected package '{app.package_id}'.")
        pac_bin = shutil.which("pacman")
        if not pac_bin:
            return UninstallResult(success=False, message="Required tool 'pacman' was not found.")
        flag = "-Rns" if plan.remove_unused_deps else "-Rn"
        fail = _run_privileged_remove([pac_bin, flag, "--noconfirm", app.package_id], app.name, logs)
        if fail is not None:
            return fail

    removed: list[str] = []
    failed: list[str] = []
    if plan.delete_user_data:
        for item in plan.cleanup_items:
            if not item.selected:
                continue
            ok, err = _remove_cleanup_item(item, home_dir)
            if ok:
                removed.append(str(item.path))
            elif err:
                failed.append(err)

    _refresh_user_caches(home_dir)

    if failed:
        if app.source in (SourceKind.LOCAL_APP, SourceKind.WEB_APP) and not removed:
            return UninstallResult(
                success=False,
                message=f"Could not move {app.name} leftover item(s) to Trash: {failed[0]}",
                details="\n".join(logs + failed),
                removed_paths=removed,
                failed_paths=failed,
            )
        return UninstallResult(
            success=True,
            message=f"Uninstalled {app.name}, but {len(failed)} leftover item(s) could not be moved to Trash.",
            details="\n".join(logs + failed),
            removed_paths=removed,
            failed_paths=failed,
        )

    if app.source in (SourceKind.LOCAL_APP, SourceKind.WEB_APP) and not removed:
        return UninstallResult(
            success=False,
            message=f"No files were selected to remove for {app.name}.",
            details="\n".join(logs),
        )

    suffix = f" and moved {len(removed)} leftover item(s) to Trash" if removed else ""
    return UninstallResult(
        success=True,
        message=f"Successfully uninstalled {app.name}{suffix}.",
        details="\n".join(logs),
        removed_paths=removed,
    )
