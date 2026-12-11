"""Unit tests for multi-distro application discovery in SudoClean."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from sudoclean.discovery import (
    _link_cross_app_dependencies,
    discover_apps_progressive,
    discover_debs,
    discover_flatpaks,
    discover_local_and_web_apps,
    discover_pacman,
    discover_rpms,
    discover_snaps,
    parse_desktop_file,
)
from sudoclean.models import InstalledApp, SourceKind, parse_size_text


class DiscoveryTests(unittest.TestCase):
    def test_parse_size_text(self) -> None:
        self.assertEqual(parse_size_text("229.3\xa0MB"), int(229.3 * 1000**2))
        self.assertEqual(parse_size_text("718.0 MiB"), int(718.0 * 1024**2))
        self.assertEqual(parse_size_text("1.5 GB"), int(1.5 * 1000**3))
        self.assertEqual(parse_size_text("invalid"), 0)

    def test_parse_desktop_file_handles_placeholders_and_quotes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "test.desktop"
            p.write_text(
                '[Desktop Entry]\nType=Application\nName=My App\nExec="/opt/my app/bin" %F\nIcon=myapp\n',
                encoding="utf-8",
            )
            meta = parse_desktop_file(p)
            self.assertIsNotNone(meta)
            assert meta is not None
            self.assertEqual(meta.name, "My App")
            self.assertEqual(meta.exec_binary, Path("/opt/my app/bin"))

    @patch("sudoclean.discovery.shutil.which", return_value="/usr/bin/flatpak")
    @patch("sudoclean.discovery.subprocess.run")
    def test_discover_flatpaks_extracts_description_and_runtime(self, mock_run, _mock_which) -> None:
        mock_run.return_value = SimpleNamespace(
            returncode=0,
            stdout=(
                "io.github.HakanSeven12.OpenCadStudio\t2026.49\tflatpark\tsystem\t41.0\xa0kB\tOpen CAD Studio\t"
                "2D/3D CAD for DWG and DXF drawings\torg.freedesktop.Platform/x86_64/26.08\n"
                "org.videolan.VLC\t3.0.24\tflathub\tsystem\t149.8\xa0MB\tVLC\n"
            ),
        )
        apps = discover_flatpaks()
        self.assertEqual(len(apps), 2)
        self.assertEqual(apps[0].origin_label, "FlatPark (System)")
        self.assertEqual(apps[0].summary, "2D/3D CAD for DWG and DXF drawings")
        self.assertEqual(apps[0].dependencies, ["org.freedesktop.Platform/x86_64/26.08"])
        self.assertEqual(apps[1].origin_label, "Flathub (System)")
        self.assertEqual(apps[0].source, SourceKind.FLATPAK)

    @patch("sudoclean.discovery._query_rpm_dep_graph", return_value=({}, {}))
    @patch("sudoclean.discovery._map_system_desktops_to_rpms", return_value={})
    @patch("sudoclean.discovery.shutil.which", return_value="/usr/bin/dnf5")
    @patch("sudoclean.discovery.subprocess.run")
    def test_discover_rpms_filters_protected_and_surfaces_standalone(self, mock_run, _which, _m, _g) -> None:
        mock_run.return_value = SimpleNamespace(
            returncode=0,
            stdout=(
                "kernel-core\t0:6.14.0-1\tupdates\t100000\tUser\tThe Linux kernel\n"
                "bricscadv25\t0:25.2.05-1\t<unknown>\t3000000000\tExternal User\tCAD application\n"
                "fish\t0:4.0.0-1\tupdates\t17000000\tUser\tFriendly interactive shell\n"
                "systemd-shared\t0:257-1\tupdates\t5000000\tExternal User\tSystemd shared library\n"
            ),
        )
        apps = discover_rpms(include_unsafe=False)
        ids = {a.package_id: a for a in apps}
        self.assertNotIn("kernel-core", ids)
        self.assertNotIn("systemd-shared", ids)
        self.assertIn("bricscadv25", ids)
        self.assertFalse(ids["bricscadv25"].is_cli_or_advanced)
        self.assertEqual(ids["bricscadv25"].source, SourceKind.RPM_STANDALONE)
        self.assertIn("fish", ids)
        self.assertTrue(ids["fish"].is_cli_or_advanced)

    @patch("sudoclean.discovery._query_rpm_dep_graph", return_value=({"simdutf": ["glibc"]}, {"simdutf": {"vte291"}}))
    @patch("sudoclean.discovery._map_system_desktops_to_rpms", return_value={})
    @patch("sudoclean.discovery.shutil.which", return_value="/usr/bin/dnf5")
    @patch("sudoclean.discovery.subprocess.run")
    def test_discover_rpms_hides_unsafe_by_default_and_includes_with_flag(self, mock_run, _w, _m, _g) -> None:
        mock_run.return_value = SimpleNamespace(
            returncode=0,
            stdout="simdutf\t0:7.2.1-3.fc44\t<unknown>\t625000\tExternal User\tUnicode validation library\n",
        )
        self.assertEqual(discover_rpms(include_unsafe=False), [])
        unsafe_list = discover_rpms(include_unsafe=True)
        self.assertEqual(len(unsafe_list), 1)
        self.assertTrue(unsafe_list[0].is_unsafe)
        self.assertIn("vte291", unsafe_list[0].protected_reason or "")

    @patch("sudoclean.discovery._list_desktop_files", return_value=[])
    @patch("sudoclean.discovery.shutil.which", return_value="/usr/bin/snap")
    @patch("sudoclean.discovery.subprocess.run")
    def test_discover_snaps_filters_core_snaps(self, mock_run, _w, _df) -> None:
        mock_run.return_value = SimpleNamespace(
            returncode=0,
            stdout=(
                "Name       Version    Rev   Tracking       Publisher   Notes\n"
                "bare       1.0        5     latest/stable  canonical*  base\n"
                "core22     20260101   99    latest/stable  canonical*  base\n"
                "spotify    1.2.3      80    latest/stable  spotify*    -\n"
            ),
        )
        safe = discover_snaps(include_unsafe=False)
        self.assertEqual([a.package_id for a in safe], ["spotify"])
        self.assertEqual(safe[0].source, SourceKind.SNAP)
        all_snaps = discover_snaps(include_unsafe=True)
        self.assertEqual(len(all_snaps), 3)

    @patch("sudoclean.discovery._list_desktop_files", return_value=[])
    @patch(
        "sudoclean.discovery.shutil.which",
        side_effect=lambda x: f"/usr/bin/{x}" if x in ("dpkg-query", "apt-get", "apt-mark") else None,
    )
    @patch("sudoclean.discovery.subprocess.run")
    def test_discover_debs_parses_manual_and_protects_core(self, mock_run, _w, _df) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            status_file = Path(tmp) / "status"
            status_file.write_text("Package: vlc\nStatus: install ok installed\n", encoding="utf-8")

            def fake_run(cmd, **_kwargs):
                if cmd[0] == "apt-mark":
                    return SimpleNamespace(returncode=0, stdout="vlc\napt\n")
                if cmd[0] == "dpkg-query":
                    return SimpleNamespace(
                        returncode=0,
                        stdout=(
                            "vlc\t3.0.20\t50000\tinstalled\tlibc6, libvlc5\tmultimedia player\n"
                            "apt\t2.7.14\t4000\tinstalled\tlibc6\tcommandline package manager\n"
                        ),
                    )
                return SimpleNamespace(returncode=1, stdout="")

            mock_run.side_effect = fake_run
            apps = discover_debs(include_unsafe=False, dpkg_status_path=status_file)
            self.assertEqual([a.package_id for a in apps], ["vlc"])
            self.assertEqual(apps[0].dependencies, ["libc6", "libvlc5"])
            self.assertEqual(apps[0].source, SourceKind.DEB_CLI)

    @patch("sudoclean.discovery._list_desktop_files", return_value=[])
    @patch("sudoclean.discovery.shutil.which", return_value="/usr/bin/pacman")
    @patch("sudoclean.discovery.subprocess.run")
    def test_discover_pacman_distinguishes_aur(self, mock_run, _w, _df) -> None:
        def fake_run(cmd, **_kwargs):
            if cmd == ["pacman", "-Qqe"]:
                return SimpleNamespace(returncode=0, stdout="yay-bin\nhtop\n")
            if cmd == ["pacman", "-Qqm"]:
                return SimpleNamespace(returncode=0, stdout="yay-bin\n")
            if cmd == ["pacman", "-Qi"]:
                return SimpleNamespace(
                    returncode=0,
                    stdout=(
                        "Name            : yay-bin\n"
                        "Version         : 12.4.2-1\n"
                        "Description     : Yet another yogurt. An AUR Helper written in Go.\n"
                        "Depends On      : pacman  git\n"
                        "Required By     : None\n"
                        "Installed Size  : 9.5 MiB\n\n"
                        "Name            : htop\n"
                        "Version         : 3.3.0-2\n"
                        "Description     : Interactive process viewer\n"
                        "Depends On      : ncurses\n"
                        "Required By     : None\n"
                        "Installed Size  : 420.0 KiB\n"
                    ),
                )
            return SimpleNamespace(returncode=1, stdout="")

        mock_run.side_effect = fake_run
        apps = discover_pacman(include_unsafe=False)
        by_id = {a.package_id: a for a in apps}
        self.assertEqual(by_id["yay-bin"].source, SourceKind.AUR)
        self.assertEqual(by_id["yay-bin"].origin_label, "AUR")
        self.assertEqual(by_id["yay-bin"].dependencies, ["pacman", "git"])
        self.assertEqual(by_id["htop"].source, SourceKind.PACMAN_CLI)

    def test_discover_local_and_web_apps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            apps_dir = home / ".local" / "share" / "applications"
            apps_dir.mkdir(parents=True)
            opt_dir = home / ".local" / "opt" / "myeditor"
            opt_dir.mkdir(parents=True)
            bin_path = opt_dir / "myeditor"
            bin_path.write_bytes(b"ELF")

            (apps_dir / "myeditor.desktop").write_text(
                f"[Desktop Entry]\nType=Application\nName=MyEditor\nExec={bin_path} %F\nIcon=myeditor\n",
                encoding="utf-8",
            )
            (apps_dir / "myimage.desktop").write_text(
                f"[Desktop Entry]\nType=Application\nName=MyImage\nExec={home}/Applications/Tool.AppImage\nIcon=myapp\n",
                encoding="utf-8",
            )
            (apps_dir / "FFPWA-1.desktop").write_text(
                "[Desktop Entry]\nType=Application\nName=WhatsApp\nExec=/usr/bin/firefoxpwa site launch 1\n",
                encoding="utf-8",
            )
            (apps_dir / "org.videolan.VLC.desktop").write_text(
                "[Desktop Entry]\nType=Application\nName=VLC\nExec=flatpak run org.videolan.VLC\nX-Flatpak=org.videolan.VLC\n",
                encoding="utf-8",
            )

            apps = discover_local_and_web_apps(home=home)
            by_name = {a.name: a for a in apps}
            self.assertEqual(set(by_name.keys()), {"MyEditor", "MyImage", "WhatsApp"})
            self.assertEqual(by_name["MyEditor"].source, SourceKind.LOCAL_APP)
            self.assertEqual(by_name["MyEditor"].origin_label, "Local Binary")
            self.assertEqual(by_name["MyImage"].origin_label, "Local AppImage")
            self.assertEqual(by_name["WhatsApp"].source, SourceKind.WEB_APP)

    @patch("sudoclean.discovery.shutil.which", return_value="/usr/bin/flatpak")
    @patch("sudoclean.discovery.subprocess.run")
    def test_custom_flatpak_origin_standardized_badge(self, mock_run, _w) -> None:
        mock_run.return_value = SimpleNamespace(
            returncode=0,
            stdout="ai.storyteller.deckcraft\t0.20.0\tdeckcraft-origin\tuser\t218.7\xa0MB\tDeckCraft\n",
        )
        apps = discover_flatpaks()
        self.assertEqual(apps[0].origin_label, "Flatpak (User)")

    def test_cross_app_dependency_linking_chrome_pwas_and_firefox(self) -> None:
        chrome = InstalledApp(
            id="flatpak:system:com.google.Chrome",
            name="Google Chrome",
            version="159.0",
            summary="Browser",
            source=SourceKind.FLATPAK,
            origin_label="Flathub (System)",
            size_bytes=20000,
            icon_name="com.google.Chrome",
            package_id="com.google.Chrome",
        )
        tradingview = InstalledApp(
            id="local:tv.desktop",
            name="TradingView",
            version="Local",
            summary="Web App",
            source=SourceKind.WEB_APP,
            origin_label="Chrome Web App",
            size_bytes=0,
            icon_name="tv",
            package_id="/home/u/.local/share/applications/tv.desktop",
            dependencies=["com.google.Chrome"],
        )
        whatsapp = InstalledApp(
            id="local:wa.desktop",
            name="WhatsApp",
            version="Local",
            summary="Web App",
            source=SourceKind.WEB_APP,
            origin_label="Firefox Web App",
            size_bytes=0,
            icon_name="wa",
            package_id="/home/u/.local/share/applications/FFPWA-1.desktop",
            dependencies=["firefoxpwa", "firefox"],
        )
        firefox = InstalledApp(
            id="rpm:firefox",
            name="Firefox",
            version="162.0",
            summary="Browser",
            source=SourceKind.RPM_GUI,
            origin_label="Fedora RPM",
            size_bytes=300000,
            icon_name="firefox",
            package_id="firefox",
        )
        all_apps = [chrome, tradingview, whatsapp, firefox]
        _link_cross_app_dependencies(all_apps)
        self.assertEqual(chrome.dependent_apps, ["TradingView (Chrome Web App)"])
        self.assertEqual(firefox.dependent_apps, ["WhatsApp (Firefox Web App)"])
        self.assertEqual(chrome.all_dependents, ["TradingView (Chrome Web App)"])

    def test_progressive_discovery_streams_and_links_without_duplicates(self) -> None:
        chrome = InstalledApp(
            id="flatpak:system:com.google.Chrome",
            name="Google Chrome",
            version="159.0",
            summary="Browser",
            source=SourceKind.FLATPAK,
            origin_label="Flathub (System)",
            size_bytes=20000,
            icon_name="com.google.Chrome",
            package_id="com.google.Chrome",
        )
        tradingview = InstalledApp(
            id="local:tv.desktop",
            name="TradingView",
            version="Local",
            summary="Web App",
            source=SourceKind.WEB_APP,
            origin_label="Chrome Web App",
            size_bytes=0,
            icon_name="tv",
            package_id="/home/u/.local/share/applications/tv.desktop",
            dependencies=["com.google.Chrome"],
        )
        emitted: list[tuple[int, bool]] = []

        def on_update(apps: list[InstalledApp], is_final: bool) -> None:
            emitted.append((len(apps), is_final))

        with (
            patch("sudoclean.discovery.discover_flatpaks", return_value=[chrome]),
            patch("sudoclean.discovery.discover_snaps", return_value=[]),
            patch("sudoclean.discovery.discover_local_and_web_apps", return_value=[tradingview]),
            patch("sudoclean.discovery.discover_debs", return_value=[]),
            patch("sudoclean.discovery.discover_pacman", return_value=[]),
            patch("sudoclean.discovery._list_rpm_rows", return_value=[("fish", "0:4.0-1", "updates", 1000, "User", 10, "Shell")]),
            patch("sudoclean.discovery._map_system_desktops_to_rpms", return_value={}),
            patch("sudoclean.discovery._query_rpm_dep_graph", return_value=({"fish": ["glibc"]}, {})),
        ):
            final = discover_apps_progressive(on_update, include_unsafe=True, emit_partial=True)

        self.assertTrue(any(is_final for _, is_final in emitted))
        self.assertTrue(emitted[-1][1])
        self.assertEqual(len(final), 3)
        by_id = {a.id: a for a in final}
        self.assertEqual(by_id["flatpak:system:com.google.Chrome"].dependent_apps, ["TradingView (Chrome Web App)"])
        self.assertEqual(by_id["rpm:fish"].dependencies, ["glibc"])


if __name__ == "__main__":
    unittest.main()
