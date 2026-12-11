"""Safety rules, protected OS package guards, and strict Home leftover scanner."""

from __future__ import annotations

import os
from pathlib import Path

from .models import CleanupItem, InstalledApp, SourceKind

# Critical OS, init, package manager, kernel, and desktop packages that must never
# be uninstalled from SudoClean.
PROTECTED_CORE_EXACT: frozenset[str] = frozenset(
    {
        "apt",
        "apt-utils",
        "base",
        "base-devel",
        "base-files",
        "bash",
        "basesystem",
        "biosdevname",
        "btrfs-progs",
        "ca-certificates",
        "cinnamon",
        "cinnamon-session",
        "coreutils",
        "cryptsetup",
        "dbus",
        "dbus-broker",
        "dbus-daemon",
        "dnf",
        "dnf5",
        "dnf5daemon-server",
        "dpkg",
        "dracut",
        "dracut-live",
        "e2fsprogs",
        "fedora-release",
        "fedora-release-common",
        "fedora-release-workstation",
        "filesystem",
        "firewalld",
        "gdm",
        "gdm3",
        "glib2",
        "glibc",
        "glibc-common",
        "gnome-control-center",
        "gnome-initial-setup",
        "gnome-session",
        "gnome-shell",
        "gnome-software",
        "gnome-terminal",
        "grub-common",
        "grub-efi",
        "gtk3",
        "gtk4",
        "init",
        "initscripts",
        "iproute",
        "iproute2",
        "kde-plasma-desktop",
        "kernel",
        "kwin-common",
        "kwin-wayland",
        "kwin-x11",
        "libadwaita",
        "libadwaita-1-0",
        "libc6",
        "libdnf5",
        "libgtk-4-1",
        "lightdm",
        "linux",
        "linux-firmware",
        "linux-image-generic",
        "linux-lts",
        "livesys-scripts",
        "login",
        "lvm2",
        "mkinitcpio",
        "nautilus",
        "netplan.io",
        "network-manager",
        "networkmanager",
        "openssh-clients",
        "openssl",
        "openssl-libs",
        "pacman",
        "plasma-desktop",
        "plasma-workspace",
        "plymouth",
        "policycoreutils",
        "polkit",
        "polkitd",
        "ptyxis",
        "python3",
        "python3-gi",
        "python3-gobject",
        "rpm",
        "rpmfusion-free-release",
        "rpmfusion-nonfree-release",
        "sddm",
        "selinux-policy",
        "setup",
        "shadow",
        "shadow-utils",
        "snapd",
        "sudo",
        "systemd",
        "ubuntu-desktop",
        "ubuntu-minimal",
        "ubuntu-standard",
        "udev",
        "util-linux",
        "vte291",
        "vte291-gtk4",
        "wpa_supplicant",
        "wpasupplicant",
        "xdg-desktop-portal",
        "xfce4-session",
        "xorg",
        "xserver-xorg",
        "yum",
        "zypper",
    }
)

PROTECTED_CORE_PREFIXES: tuple[str, ...] = (
    "archlinux-",
    "debian-",
    "fedora-",
    "glibc-",
    "gnome-session-",
    "gnome-shell-",
    "grub-",
    "grub2",
    "ibus-",
    "kernel",
    "libsystemd",
    "linux-headers-",
    "linux-image-",
    "linux-modules-",
    "mesa-",
    "modemmanager",
    "network-manager-",
    "networkmanager",
    "pipewire",
    "plasma-",
    "shim",
    "systemd",
    "ubuntu-",
    "wayland",
    "wireplumber",
    "xdg-desktop-portal-",
    "xorg-x11-server",
)

PROTECTED_RPM_EXACT = PROTECTED_CORE_EXACT
PROTECTED_RPM_PREFIXES = PROTECTED_CORE_PREFIXES

PROTECTED_SNAP_EXACT: frozenset[str] = frozenset(
    {
        "bare",
        "core",
        "core18",
        "core20",
        "core22",
        "core24",
        "desktop-security-center",
        "firmware-updater",
        "gtk-common-themes",
        "icon-themes",
        "prompting-client",
        "snap-store",
        "snapd",
        "snapd-desktop-integration",
    }
)

PROTECTED_SNAP_PREFIXES: tuple[str, ...] = (
    "core",
    "gnome-",
    "gtk-common-",
    "kf5-",
    "kf6-",
    "mesa-",
)

# Hidden / OS-support desktop packages kept out of the clean default list.
NON_APP_SYSTEM_RPMS: frozenset[str] = frozenset(
    {
        "anaconda",
        "anaconda-core",
        "anaconda-install-env-deps",
        "anaconda-live",
        "anaconda-webui",
        "evolution-data-server",
        "gcr3",
        "geoclue2",
        "gnome-bluetooth",
        "gnome-browser-connector",
        "gnome-color-manager",
        "gnome-initial-setup",
        "gnome-online-accounts",
        "gnome-user-share",
        "orca",
        "sushi",
        "xdg-user-dirs-gtk",
    }
)

FORBIDDEN_DOT_DIRS: frozenset[str] = frozenset(
    {
        ".cache",
        ".config",
        ".dbus",
        ".gnupg",
        ".icons",
        ".local",
        ".mozilla",
        ".pki",
        ".ssh",
        ".themes",
        ".var",
    }
)

SHARED_BIN_STEMS: frozenset[str] = frozenset(
    {
        "app",
        "bash",
        "bin",
        "chrome",
        "env",
        "firefox",
        "firefoxpwa",
        "flatpak",
        "gnome",
        "google-chrome",
        "gtk",
        "linux",
        "main",
        "python",
        "python3",
        "sh",
        "tool",
        "xdg-open",
    }
)


def get_protected_reason(pkg_name: str, source: SourceKind | None = None) -> str | None:
    """Return a human-readable protection reason if pkg_name is core OS."""
    lower = pkg_name.strip().lower()
    if not lower:
        return "Empty package name"
    if source == SourceKind.SNAP:
        if lower in PROTECTED_SNAP_EXACT or lower.startswith(PROTECTED_SNAP_PREFIXES):
            return f"'{pkg_name}' is a core Snap runtime/base package and cannot be removed here."
        return None
    # Allow user-installed GNOME Shell extensions even though prefix is gnome-shell-.
    if lower.startswith("gnome-shell-extension-"):
        return None
    if lower in PROTECTED_CORE_EXACT:
        return f"'{pkg_name}' is a protected core OS / desktop package and cannot be removed."
    for prefix in PROTECTED_CORE_PREFIXES:
        if lower.startswith(prefix):
            return f"'{pkg_name}' is a protected core system package ({prefix}*) and cannot be removed."
    return None


def get_package_unsafe_reason(
    pkg_name: str,
    required_by: list[str] | tuple[str, ...] = (),
    source: SourceKind | None = None,
) -> str | None:
    """Return a reason if removing pkg_name directly or transitively breaks core packages."""
    direct = get_protected_reason(pkg_name, source=source)
    if direct:
        return direct
    blocking = [dep for dep in required_by if get_protected_reason(dep, source=source) is not None]
    if blocking:
        preview = ", ".join(blocking[:3])
        extra = f" (+{len(blocking) - 3} more)" if len(blocking) > 3 else ""
        return f"Unsafe to remove: required by core system component(s) {preview}{extra}."
    return None


def _abs_no_follow(path: Path) -> Path:
    return Path(os.path.abspath(str(path)))


def path_size_bytes(path: Path) -> int:
    """Compute file/directory disk footprint without following symlinks."""
    try:
        st = os.lstat(path)
    except OSError:
        return 0
    if not os.path.isdir(path) or os.path.islink(path):
        return st.st_size

    total = 0
    stack = [str(path)]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            total += entry.stat(follow_symlinks=False).st_size
                        elif entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def is_safe_cleanup_path(path: Path, home: Path | None = None) -> bool:
    """Verify a candidate leftover path can be deleted without touching core dirs."""
    home_dir = _abs_no_follow(home or Path.home())
    target = _abs_no_follow(path)

    if target == home_dir:
        return False
    try:
        rel = target.relative_to(home_dir)
    except ValueError:
        return False

    if not rel.parts:
        return False

    forbidden_rel_dirs = {
        (".config",),
        (".cache",),
        (".local",),
        (".local", "share"),
        (".local", "share", "applications"),
        (".local", "share", "icons"),
        (".local", "share", "icons", "hicolor"),
        (".local", "share", "mime"),
        (".local", "share", "mime", "packages"),
        (".local", "share", "flatpak"),
        (".local", "share", "flatpak", "overrides"),
        (".local", "bin"),
        (".local", "opt"),
        (".var",),
        (".var", "app"),
        (".icons",),
        ("Applications",),
        ("Desktop",),
        ("Documents",),
        ("Downloads",),
        ("snap",),
    }
    if rel.parts in forbidden_rel_dirs:
        return False

    top = rel.parts[0]
    if len(rel.parts) == 1:
        return top.startswith(".") and len(top) >= 4 and top.lower() not in FORBIDDEN_DOT_DIRS

    if top in (".config", ".cache", ".icons"):
        return len(rel.parts) >= 2 and bool(rel.parts[1])
    if rel.parts[:2] == (".var", "app"):
        return len(rel.parts) >= 3 and "." in rel.parts[2]
    if rel.parts[:2] == (".local", "share"):
        if rel.parts[:3] == (".local", "share", "applications"):
            return len(rel.parts) == 4 and rel.parts[3].endswith(".desktop")
        if rel.parts[:3] == (".local", "share", "flatpak"):
            return rel.parts[:4] == (".local", "share", "flatpak", "overrides") and len(rel.parts) == 5
        if rel.parts[:3] == (".local", "share", "icons"):
            return len(rel.parts) >= 5 and os.path.isfile(str(target))
        if rel.parts[:3] == (".local", "share", "mime"):
            return rel.parts[:4] == (".local", "share", "mime", "packages") and len(rel.parts) == 5
        return len(rel.parts) >= 3
    if rel.parts[:2] == (".local", "opt"):
        return len(rel.parts) >= 3
    if rel.parts[:2] == (".local", "bin"):
        return len(rel.parts) == 3 and not os.path.isdir(str(target))
    if top == "Applications":
        return len(rel.parts) >= 2
    if top == "snap":
        return len(rel.parts) >= 2 and bool(rel.parts[1])
    return str(target).lower().endswith(".appimage") and os.path.isfile(str(target))


def is_safe_appimage_or_local_target(path: Path, home: Path | None = None) -> bool:
    """True if path is a standalone AppImage or self-contained user-local install."""
    target = _abs_no_follow(path)
    stem = target.stem.lower()
    if stem in SHARED_BIN_STEMS:
        return False
    system_prefixes = ("/usr/", "/bin/", "/sbin/", "/lib/", "/lib64/", "/var/lib/flatpak/", "/etc/", "/snap/")
    if str(target).startswith(system_prefixes):
        return False
    if str(target).lower().endswith(".appimage") and os.path.isfile(str(target)):
        return True
    return is_safe_cleanup_path(target, home=home)


def _match_entries_in_dir(directory: Path, exact_names: set[str], home: Path) -> list[Path]:
    found: list[Path] = []
    if not directory.is_dir():
        return found
    lowered = {n.lower() for n in exact_names if len(n) >= 3 and n.lower() not in SHARED_BIN_STEMS}
    if not lowered:
        return found
    try:
        for entry in directory.iterdir():
            ename = entry.name.lower()
            stem = entry.stem.lower() if entry.is_file() else ename
            if ename in lowered or stem in lowered or any(
                ename.startswith(f"{tok}.") or ename.startswith(f"{tok}-")
                for tok in lowered
                if len(tok) >= 4
            ):
                if is_safe_cleanup_path(entry, home=home):
                    found.append(entry)
    except OSError:
        pass
    return found


def find_user_leftovers(app: InstalledApp, home: Path | None = None) -> list[CleanupItem]:
    """Scan ~/.config, ~/.local/share, ~/.cache, ~/.var/app, and ~/snap for leftovers."""
    home_dir = _abs_no_follow(home or Path.home())
    items: list[CleanupItem] = []
    seen: set[Path] = set()

    def add_item(path: Path, kind: str, selected: bool = True, note: str = "") -> None:
        norm = _abs_no_follow(path)
        if norm in seen or not os.path.lexists(str(norm)):
            return
        if kind == "binary":
            if not is_safe_appimage_or_local_target(norm, home=home_dir):
                return
        elif not is_safe_cleanup_path(norm, home=home_dir):
            return
        seen.add(norm)
        items.append(
            CleanupItem(
                path=norm,
                kind=kind,
                size_bytes=path_size_bytes(norm),
                selected=selected,
                note=note,
            )
        )

    if app.source == SourceKind.FLATPAK:
        app_id = app.package_id
        add_item(home_dir / ".var" / "app" / app_id, "data", note="Sandbox config & data")
        add_item(
            home_dir / ".local" / "share" / "flatpak" / "overrides" / app_id,
            "override",
            note="User Flatpak permissions override",
        )
        apps_dir = home_dir / ".local" / "share" / "applications"
        if apps_dir.is_dir():
            for p in apps_dir.glob(f"{app_id}*.desktop"):
                add_item(p, "desktop", note="Custom desktop override")
        mime_dir = home_dir / ".local" / "share" / "mime" / "packages"
        if mime_dir.is_dir():
            for p in mime_dir.glob(f"{app_id}*.xml"):
                add_item(p, "mime", note="User MIME package")
        thumb_dir = home_dir / ".local" / "share" / "thumbnailers"
        if thumb_dir.is_dir():
            for p in thumb_dir.glob(f"{app_id}*.thumbnailer"):
                add_item(p, "cache", note="User thumbnailer")
        hicolor_dir = home_dir / ".local" / "share" / "icons" / "hicolor"
        if hicolor_dir.is_dir():
            for p in hicolor_dir.glob(f"*/apps/{app_id}.*"):
                add_item(p, "icon", note="Custom app icon")
        return items

    if app.is_rpm or app.is_deb or app.is_pacman or app.source == SourceKind.SNAP:
        if app.source == SourceKind.SNAP and len(app.package_id) >= 2:
            add_item(home_dir / "snap" / app.package_id, "data", note="Snap user data & config")

        tokens: set[str] = {app.package_id}
        if app.wm_class:
            tokens.add(app.wm_class)
        for df in app.desktop_files:
            tokens.add(df.stem)
            override_df = home_dir / ".local" / "share" / "applications" / df.name
            if override_df.exists():
                add_item(override_df, "desktop", note="User desktop override")
        for ex in app.exec_paths:
            tokens.add(ex.stem)

        for p in _match_entries_in_dir(home_dir / ".config", tokens, home_dir):
            add_item(p, "config", note="User configuration")
        for p in _match_entries_in_dir(home_dir / ".cache", tokens, home_dir):
            add_item(p, "cache", note="User cache")
        for p in _match_entries_in_dir(home_dir / ".local" / "share", tokens, home_dir):
            add_item(p, "data", note="User app data")
        for tok in tokens:
            if len(tok) >= 4 and tok.lower() not in SHARED_BIN_STEMS:
                dot_dir = home_dir / f".{tok.lower()}"
                if dot_dir.exists():
                    add_item(dot_dir, "data", note="Home dot-directory")
        return items

    for df in app.desktop_files:
        add_item(df, "desktop", note="Launcher (.desktop)")

    if app.source == SourceKind.LOCAL_APP:
        for ex in app.exec_paths:
            ex_abs = _abs_no_follow(ex)
            local_opt = home_dir / ".local" / "opt"
            try:
                rel_opt = ex_abs.relative_to(local_opt)
                if len(rel_opt.parts) >= 2:
                    add_item(local_opt / rel_opt.parts[0], "binary", note="Local app directory")
                    continue
            except ValueError:
                pass
            if is_safe_appimage_or_local_target(ex_abs, home=home_dir):
                add_item(ex_abs, "binary", note="AppImage / local executable")

        local_tokens = {df.stem for df in app.desktop_files}
        if app.wm_class:
            local_tokens.add(app.wm_class)
        for p in _match_entries_in_dir(home_dir / ".config", local_tokens, home_dir):
            add_item(p, "config", note="User configuration")
        for p in _match_entries_in_dir(home_dir / ".cache", local_tokens, home_dir):
            add_item(p, "cache", note="User cache")
        for p in _match_entries_in_dir(home_dir / ".local" / "share", local_tokens, home_dir):
            add_item(p, "data", note="User app data")
    elif app.source == SourceKind.WEB_APP:
        if app.icon_name.startswith("/"):
            icon_p = Path(app.icon_name)
            if is_safe_cleanup_path(icon_p, home=home_dir):
                add_item(icon_p, "icon", selected=False, note="Custom web app icon")

    return items
