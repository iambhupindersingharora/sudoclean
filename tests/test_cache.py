"""Unit tests for the SudoClean on-disk discovery cache."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from sudoclean.cache import cache_path, load_cached_apps, save_cached_apps
from sudoclean.models import InstalledApp, SourceKind


class CacheTests(unittest.TestCase):
    def test_cache_roundtrip_and_invalid_payload_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cdir = Path(tmp)
            self.assertEqual(load_cached_apps(cache_dir=cdir), [])

            app = InstalledApp(
                id="rpm:firefox",
                name="Firefox",
                version="162.0-1.fc45",
                summary="Web Browser",
                source=SourceKind.RPM_GUI,
                origin_label="Fedora RPM",
                size_bytes=300_000_000,
                icon_name="firefox",
                package_id="firefox",
                installation="rpm",
                desktop_files=[Path("/usr/share/applications/firefox.desktop")],
                exec_paths=[Path("/usr/bin/firefox")],
                wm_class="firefox",
                dependencies=["gtk3"],
                required_by=[],
                dependent_apps=["WhatsApp (Firefox Web App)"],
                install_timestamp=1796716922,
            )
            save_cached_apps([app], cache_dir=cdir)
            loaded = load_cached_apps(cache_dir=cdir)
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0], app)

            cache_path(cdir).write_text("{broken json", encoding="utf-8")
            self.assertEqual(load_cached_apps(cache_dir=cdir), [])

            cache_path(cdir).write_text('{"schema": 999, "apps": []}', encoding="utf-8")
            self.assertEqual(load_cached_apps(cache_dir=cdir), [])


if __name__ == "__main__":
    unittest.main()
