"""Unit tests for reverse-dependency dry-run checks, pkexec usage, and safe uninstalls."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from gi.repository import GLib

from sudoclean.models import CleanupItem, InstalledApp, SourceKind
from sudoclean.uninstaller import (
    _remove_cleanup_item,
    build_uninstall_plan,
    execute_uninstall,
    parse_apt_rdepends_output,
    parse_apt_remove_dry_run,
    parse_dnf5_remove_dry_run,
    parse_pactree_reverse_output,
)


def _make_fake_trash_factory(trashed_paths: list[str], trash_dir: Path):
    trash_dir.mkdir(parents=True, exist_ok=True)

    def fake_new_for_path(path_str: str):
        class _FakeGFile:
            def trash(self, _cancellable=None) -> bool:
                trashed_paths.append(path_str)
                src = Path(path_str)
                dst = trash_dir / f"{len(trashed_paths)}_{src.name}"
                shutil.move(str(src), str(dst))
                return True

        return _FakeGFile()

    return fake_new_for_path


class UninstallerTests(unittest.TestCase):
    def test_parse_dnf5_remove_dry_run(self) -> None:
        sample = """Package Arch Version Repository Size
Removing:
 dnfdragora noarch 0:2.99.4-3.fc45 fedora 2.2 MiB
Removing dependent packages:
 foo-plugin x86_64 0:1.0-1 fedora 100 KiB
Removing unused dependencies:
 qt6-qtcharts x86_64 0:6.11.2-1.fc45 fedora 3.5 MiB
 python3-manatools noarch 0:0.99.2-5.fc45 fedora 3.2 MiB

Transaction Summary:
 Removing: 4 packages

After this operation, 438 MiB will be freed (install 0 B, remove 438 MiB).
Operation aborted by the user.
"""
        rev, unused, freed = parse_dnf5_remove_dry_run(sample)
        self.assertEqual(rev, ["foo-plugin"])
        self.assertEqual(unused, ["qt6-qtcharts", "python3-manatools"])
        self.assertEqual(freed, 438 * 1024**2)

    def test_parse_apt_rdepends_and_dry_run(self) -> None:
        rdep_out = "vlc\nReverse Depends:\n  vlc-plugin-qt\n |gnome-shell\n"
        self.assertEqual(parse_apt_rdepends_output(rdep_out, "vlc"), ["gnome-shell", "vlc-plugin-qt"])

        sample = """The following packages will be REMOVED:
  vlc* libvlc5* libebml5*
0 upgraded, 0 newly installed, 3 to remove and 0 not upgraded.
After this operation, 128 MB disk space will be freed.
"""
        removed, freed = parse_apt_remove_dry_run(sample, "vlc")
        self.assertEqual(removed, ["libvlc5", "libebml5"])
        self.assertEqual(freed, 128 * 1000**2)

    def test_parse_pactree_reverse_output(self) -> None:
        sample = "simdutf\n└─vte-common\n  └─ptyxis\n"
        self.assertEqual(parse_pactree_reverse_output(sample, "simdutf"), ["ptyxis", "vte-common"])

    @patch("sudoclean.uninstaller.shutil.which", return_value="/usr/bin/dnf5")
    @patch("sudoclean.uninstaller.subprocess.run")
    def test_build_plan_blocks_when_protected_reverse_dependent(self, mock_run, _which) -> None:
        def fake_run(cmd, **_kwargs):
            if "repoquery" in cmd:
                return SimpleNamespace(returncode=0, stdout="gnome-shell\n", stderr="")
            return SimpleNamespace(
                returncode=1,
                stdout=(
                    "Removing:\n some-lib x86_64 1.0 fedora 1 MiB\n"
                    "Removing dependent packages:\n gnome-shell x86_64 51.1 fedora 20 MiB\n"
                ),
                stderr="",
            )

        mock_run.side_effect = fake_run
        app = InstalledApp(
            id="rpm:some-lib",
            name="some-lib",
            version="1.0",
            summary="",
            source=SourceKind.RPM_CLI,
            origin_label="Fedora RPM",
            size_bytes=1024,
            icon_name="utilities-terminal",
            package_id="some-lib",
        )
        plan = build_uninstall_plan(app)
        self.assertIsNotNone(plan.blocked_reason)
        self.assertIn("gnome-shell", plan.blocked_reason or "")
        # pkexec must never be invoked during dry-run checks
        for call in mock_run.call_args_list:
            self.assertNotIn("pkexec", call.args[0][0])

    @patch("sudoclean.uninstaller.shutil.which", side_effect=lambda x: f"/usr/bin/{x}")
    @patch("sudoclean.uninstaller.subprocess.run")
    def test_execute_rpm_uses_pkexec_only_for_privileged_removal(self, mock_run, _w) -> None:
        def fake_run(cmd, **_kwargs):
            if cmd[0] == "/usr/bin/pkexec":
                return SimpleNamespace(returncode=0, stdout="Removed.", stderr="")
            if cmd[:2] == ["rpm", "-q"]:
                return SimpleNamespace(returncode=1, stdout="not installed", stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        mock_run.side_effect = fake_run
        app = InstalledApp(
            id="rpm:zoom",
            name="Zoom",
            version="6.0",
            summary="",
            source=SourceKind.RPM_STANDALONE,
            origin_label="Standalone RPM",
            size_bytes=500,
            icon_name="zoom",
            package_id="zoom",
        )
        with tempfile.TemporaryDirectory() as tmp:
            plan = build_uninstall_plan(app, home=Path(tmp))
            res = execute_uninstall(plan, home=Path(tmp))
            self.assertTrue(res.success)
            pkexec_calls = [c.args[0] for c in mock_run.call_args_list if "pkexec" in c.args[0][0]]
            self.assertEqual(pkexec_calls, [["/usr/bin/pkexec", "/usr/bin/dnf5", "remove", "-y", "zoom"]])

    def test_execute_uninstall_local_app_cleans_files_and_keeps_unrelated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            apps_dir = home / ".local" / "share" / "applications"
            apps_dir.mkdir(parents=True)
            df = apps_dir / "myapp.desktop"
            df.write_text("[Desktop Entry]\nName=MyApp\n", encoding="utf-8")

            opt_dir = home / ".local" / "opt" / "myapp"
            opt_dir.mkdir(parents=True)
            bin_file = opt_dir / "myapp"
            bin_file.write_bytes(b"binarydata")

            cfg_dir = home / ".config" / "myapp"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "prefs.json").write_text("{}", encoding="utf-8")

            other_dir = home / ".config" / "keepme"
            other_dir.mkdir(parents=True)

            app = InstalledApp(
                id="local:myapp.desktop",
                name="MyApp",
                version="Local",
                summary="",
                source=SourceKind.LOCAL_APP,
                origin_label="Local App",
                size_bytes=10,
                icon_name="application-x-executable",
                package_id=str(df),
                installation="user",
                desktop_files=[df],
                exec_paths=[bin_file],
                wm_class="MyApp",
            )
            plan = build_uninstall_plan(app, home=home)
            self.assertEqual(plan.total_freed_bytes, len(df.read_bytes()) + len(bin_file.read_bytes()) + 2)
            trashed: list[str] = []
            with patch(
                "sudoclean.uninstaller.Gio.File.new_for_path",
                side_effect=_make_fake_trash_factory(trashed, home / ".Trash-sim"),
            ):
                result = execute_uninstall(plan, home=home)
            self.assertTrue(result.success, result.message)
            self.assertFalse(df.exists())
            self.assertFalse(opt_dir.exists())
            self.assertFalse(cfg_dir.exists())
            self.assertTrue(other_dir.exists())
            self.assertEqual(set(trashed), {str(df), str(opt_dir), str(cfg_dir)})

    @patch("sudoclean.uninstaller.subprocess.run")
    def test_execute_flatpak_uninstall_runs_without_pkexec(self, mock_run) -> None:
        mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            app_id = "org.example.Demo"
            var_app = home / ".var" / "app" / app_id
            var_app.mkdir(parents=True)
            (var_app / "settings.ini").write_text("k=v", encoding="utf-8")
            (home / ".local" / "share" / "flatpak" / "overrides").mkdir(parents=True)
            ovr = home / ".local" / "share" / "flatpak" / "overrides" / app_id
            ovr.write_text("[Context]\n", encoding="utf-8")

            app = InstalledApp(
                id=f"flatpak:user:{app_id}",
                name="Demo",
                version="1.0",
                summary="",
                source=SourceKind.FLATPAK,
                origin_label="Flathub (User)",
                size_bytes=1000,
                icon_name=app_id,
                package_id=app_id,
                installation="user",
            )
            plan = build_uninstall_plan(app, home=home)
            trashed: list[str] = []
            with patch(
                "sudoclean.uninstaller.Gio.File.new_for_path",
                side_effect=_make_fake_trash_factory(trashed, home / ".Trash-sim"),
            ):
                res = execute_uninstall(plan, home=home)
            self.assertTrue(res.success)
            self.assertFalse(var_app.exists())
            self.assertFalse(ovr.exists())
            self.assertEqual(set(trashed), {str(var_app), str(ovr)})
            called_cmds = [c.args[0] for c in mock_run.call_args_list]
            self.assertIn(["flatpak", "uninstall", "-y", "--user", app_id], called_cmds)
            for cmd in called_cmds:
                self.assertNotIn("--delete-data", cmd)
            self.assertIn(["flatpak", "uninstall", "--unused", "-y", "--user"], called_cmds)

    def test_remove_cleanup_item_trash_failure_returns_error_without_deleting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            cfg_dir = home / ".config" / "demoapp"
            cfg_dir.mkdir(parents=True)
            marker = cfg_dir / "user.db"
            marker.write_text("important", encoding="utf-8")
            item = CleanupItem(path=cfg_dir, kind="config", size_bytes=9, note="User configuration")

            def fail_trash(_path_str: str):
                class _FailGFile:
                    def trash(self, _cancellable=None) -> bool:
                        raise GLib.Error("Trash unsupported across mount")

                return _FailGFile()

            with patch("sudoclean.uninstaller.Gio.File.new_for_path", side_effect=fail_trash):
                ok, err = _remove_cleanup_item(item, home)

            self.assertFalse(ok)
            self.assertIsNotNone(err)
            self.assertIn("could not move to Trash", err or "")
            self.assertIn("Trash unsupported across mount", err or "")
            self.assertTrue(marker.exists())

            def false_trash(_path_str: str):
                class _FalseGFile:
                    def trash(self, _cancellable=None) -> bool:
                        return False

                return _FalseGFile()

            with patch("sudoclean.uninstaller.Gio.File.new_for_path", side_effect=false_trash):
                ok2, err2 = _remove_cleanup_item(item, home)

            self.assertFalse(ok2)
            self.assertIn("could not move to Trash", err2 or "")
            self.assertTrue(marker.exists())

    @patch("sudoclean.uninstaller.subprocess.run")
    def test_partial_trash_failure_broken_symlink_and_all_unchecked_local_app(self, mock_run) -> None:
        mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            app_id = "org.example.Partial"
            var_app = home / ".var" / "app" / app_id
            var_app.mkdir(parents=True)
            (var_app / "blob.bin").write_bytes(b"data")
            ovr_dir = home / ".local" / "share" / "flatpak" / "overrides"
            ovr_dir.mkdir(parents=True)
            ovr = ovr_dir / app_id
            ovr.write_text("[Context]\n", encoding="utf-8")

            app = InstalledApp(
                id=f"flatpak:user:{app_id}",
                name="Partial",
                version="1.0",
                summary="",
                source=SourceKind.FLATPAK,
                origin_label="Flathub (User)",
                size_bytes=500,
                icon_name=app_id,
                package_id=app_id,
                installation="user",
            )
            plan = build_uninstall_plan(app, home=home)

            def partial_trash(path_str: str):
                class _GFile:
                    def trash(self, _cancellable=None) -> bool:
                        if path_str == str(var_app):
                            shutil.rmtree(path_str)
                            return True
                        raise GLib.Error("Denied on override")

                return _GFile()

            with patch("sudoclean.uninstaller.Gio.File.new_for_path", side_effect=partial_trash):
                res = execute_uninstall(plan, home=home)
            self.assertTrue(res.success)
            self.assertEqual(res.removed_paths, [str(var_app)])
            self.assertEqual(len(res.failed_paths), 1)
            self.assertIn(str(ovr), res.failed_paths[0])
            self.assertTrue(ovr.exists())

            # Broken symlink item should fail safely without unlinking if trash fails, and succeed via Gio.File.trash
            broken_link = home / ".local" / "share" / "applications" / "broken.desktop"
            broken_link.parent.mkdir(parents=True, exist_ok=True)
            os.symlink("/nonexistent/bin/app", broken_link)
            sym_item = CleanupItem(path=broken_link, kind="desktop", size_bytes=0)

            def fail_link(_path_str: str):
                class _FailGFile:
                    def trash(self, _cancellable=None) -> bool:
                        raise GLib.Error("Trash denied")

                return _FailGFile()

            with patch("sudoclean.uninstaller.Gio.File.new_for_path", side_effect=fail_link):
                ok_link, _err_link = _remove_cleanup_item(sym_item, home)
            self.assertFalse(ok_link)
            self.assertTrue(os.path.lexists(str(broken_link)))

            # LOCAL_APP with all items unchecked must fail honestly rather than reporting Uninstalled
            local_app = InstalledApp(
                id="local:broken.desktop",
                name="Broken",
                version="Local",
                summary="",
                source=SourceKind.LOCAL_APP,
                origin_label="Local App",
                size_bytes=0,
                icon_name="application-x-executable",
                package_id=str(broken_link),
                desktop_files=[broken_link],
            )
            local_plan = build_uninstall_plan(local_app, home=home)
            for item in local_plan.cleanup_items:
                item.selected = False
            local_res = execute_uninstall(local_plan, home=home)
            self.assertFalse(local_res.success)
            self.assertIn("No files were selected", local_res.message)


if __name__ == "__main__":
    unittest.main()
