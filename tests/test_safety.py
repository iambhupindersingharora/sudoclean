"""Unit tests for core OS guards and strict Home leftover rules in SudoClean."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest

from sudoclean.models import InstalledApp, SourceKind
from sudoclean.safety import (
    find_user_leftovers,
    get_package_unsafe_reason,
    get_protected_reason,
    is_safe_appimage_or_local_target,
    is_safe_cleanup_path,
)


class SafetyTests(unittest.TestCase):
    def test_core_packages_are_protected(self) -> None:
        for pkg in (
            "systemd",
            "kernel",
            "kernel-core",
            "glibc",
            "gnome-shell",
            "plasma-desktop",
            "dnf",
            "dnf5",
            "apt",
            "pacman",
            "sudo",
        ):
            self.assertIsNotNone(get_protected_reason(pkg), pkg)

    def test_user_apps_and_extensions_are_allowed(self) -> None:
        for pkg in ("zoom", "bricscadv25", "firefox", "gparted", "gnome-shell-extension-dash-to-dock"):
            self.assertIsNone(get_protected_reason(pkg), pkg)

    def test_safe_cleanup_path_blocks_system_and_parent_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "user"
            home.mkdir()
            for forbidden in (
                home,
                home / ".config",
                home / ".cache",
                home / ".local",
                home / ".local" / "share",
                home / ".local" / "share" / "applications",
                home / ".local" / "share" / "icons" / "hicolor",
                home / ".var" / "app",
                home / ".ssh",
                home / "Documents",
                home / "snap",
                Path("/usr/bin"),
                Path("/opt"),
            ):
                self.assertFalse(is_safe_cleanup_path(forbidden, home=home), str(forbidden))

            self.assertTrue(is_safe_cleanup_path(home / ".var" / "app" / "org.videolan.VLC", home=home))
            self.assertTrue(is_safe_cleanup_path(home / ".config" / "zoomus.conf", home=home))
            self.assertTrue(is_safe_cleanup_path(home / ".zoom", home=home))

    def test_symlink_does_not_escape_home(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "user"
            home.mkdir()
            outside = Path(tmp) / "outside"
            outside.mkdir()
            link = home / ".config" / "evil"
            link.parent.mkdir(parents=True)
            os.symlink(outside, link)
            self.assertTrue(is_safe_cleanup_path(link, home=home))
            self.assertFalse(is_safe_cleanup_path(outside, home=home))

    def test_find_flatpak_leftovers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            app_id = "io.example.TestCad"
            (home / ".var" / "app" / app_id).mkdir(parents=True)
            (home / ".var" / "app" / app_id / "data.txt").write_text("abc", encoding="utf-8")
            (home / ".local" / "share" / "flatpak" / "overrides").mkdir(parents=True)
            (home / ".local" / "share" / "flatpak" / "overrides" / app_id).write_text("[Context]\n", encoding="utf-8")
            (home / ".local" / "share" / "mime" / "packages").mkdir(parents=True)
            (home / ".local" / "share" / "mime" / "packages" / f"{app_id}-icons.xml").write_text("<mime/>", encoding="utf-8")
            (home / ".var" / "app" / "org.other.App").mkdir(parents=True)

            app = InstalledApp(
                id=f"flatpak:system:{app_id}",
                name="TestCad",
                version="1.0",
                summary="",
                source=SourceKind.FLATPAK,
                origin_label="Flathub",
                size_bytes=1024,
                icon_name=app_id,
                package_id=app_id,
                installation="system",
            )
            found = find_user_leftovers(app, home=home)
            found_paths = {item.path for item in found}
            self.assertEqual(
                found_paths,
                {
                    home / ".var" / "app" / app_id,
                    home / ".local" / "share" / "flatpak" / "overrides" / app_id,
                    home / ".local" / "share" / "mime" / "packages" / f"{app_id}-icons.xml",
                },
            )

    def test_pwa_never_marks_browser_binary_for_deletion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            df = home / ".local" / "share" / "applications" / "FFPWA-123.desktop"
            df.parent.mkdir(parents=True)
            df.write_text("[Desktop Entry]\nName=WhatsApp\nExec=/usr/bin/firefoxpwa site launch 123\n", encoding="utf-8")
            icon = home / ".icons" / "whatsapp.png"
            icon.parent.mkdir(parents=True)
            icon.write_bytes(b"png")

            app = InstalledApp(
                id="local:FFPWA-123.desktop",
                name="WhatsApp",
                version="Local",
                summary="Web App",
                source=SourceKind.WEB_APP,
                origin_label="Firefox Web App",
                size_bytes=0,
                icon_name=str(icon),
                package_id=str(df),
                installation="user",
                desktop_files=[df],
                exec_paths=[Path("/usr/bin/firefoxpwa")],
            )
            items = find_user_leftovers(app, home=home)
            paths = [i.path for i in items]
            self.assertIn(df, paths)
            self.assertNotIn(Path("/usr/bin/firefoxpwa"), paths)
            self.assertFalse(is_safe_appimage_or_local_target(Path("/usr/bin/firefoxpwa"), home=home))

    def test_reverse_dependent_marks_library_unsafe_and_snap_leftover_safe(self) -> None:
        self.assertIsNotNone(get_package_unsafe_reason("simdutf", ["vte291-gtk4"], SourceKind.RPM_CLI))
        self.assertIsNotNone(get_protected_reason("core22", source=SourceKind.SNAP))
        self.assertIsNone(get_protected_reason("spotify", source=SourceKind.SNAP))

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "snap" / "spotify" / "common").mkdir(parents=True)
            app = InstalledApp(
                id="snap:spotify",
                name="Spotify",
                version="1.2.3",
                summary="",
                source=SourceKind.SNAP,
                origin_label="Snap",
                size_bytes=0,
                icon_name="spotify",
                package_id="spotify",
            )
            items = find_user_leftovers(app, home=home)
            self.assertIn(home / "snap" / "spotify", [i.path for i in items])


if __name__ == "__main__":
    unittest.main()
