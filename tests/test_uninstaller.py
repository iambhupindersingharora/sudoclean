"""Unit tests for reverse-dependency dry-run checks, pkexec usage, and safe uninstalls."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from sudoclean.models import InstalledApp, SourceKind
from sudoclean.uninstaller import (
    build_uninstall_plan,
    execute_uninstall,
    parse_apt_rdepends_output,
    parse_apt_remove_dry_run,
    parse_dnf5_remove_dry_run,
    parse_pactree_reverse_output,
)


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
            result = execute_uninstall(plan, home=home)
            self.assertTrue(result.success, result.message)
            self.assertFalse(df.exists())
            self.assertFalse(opt_dir.exists())
            self.assertFalse(cfg_dir.exists())
            self.assertTrue(other_dir.exists())

    @patch("sudoclean.uninstaller.subprocess.run")
    def test_execute_flatpak_uninstall_runs_without_pkexec(self, mock_run) -> None:
        mock_run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            app_id = "org.example.Demo"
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
            res = execute_uninstall(plan, home=home)
            self.assertTrue(res.success)
            self.assertFalse(ovr.exists())
            called_cmds = [c.args[0] for c in mock_run.call_args_list]
            self.assertIn(["flatpak", "uninstall", "-y", "--user", "--delete-data", app_id], called_cmds)
            self.assertIn(["flatpak", "uninstall", "--unused", "-y", "--user"], called_cmds)


if __name__ == "__main__":
    unittest.main()
