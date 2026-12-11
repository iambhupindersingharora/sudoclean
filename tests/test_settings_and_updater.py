"""Unit tests for user settings persistence, GitHub update checks, and date formatting."""

from __future__ import annotations

import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

from sudoclean.models import format_install_date
from sudoclean.settings import AppSettings, load_settings, save_settings
from sudoclean.updater import check_for_updates, parse_version_tuple


class SettingsAndUpdaterTests(unittest.TestCase):
    def test_settings_roundtrip_and_normalization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            default = load_settings(home=home)
            self.assertEqual(default.theme, "system")
            self.assertEqual(default.columns, "1")
            self.assertFalse(default.show_unsafe)

            custom = AppSettings(theme="dark", columns="3", show_unsafe=True, show_cli=True, sort_mode="date")
            save_settings(custom, home=home)
            loaded = load_settings(home=home)
            self.assertEqual(loaded, custom)

            bad = AppSettings(theme="invalid", columns="99", sort_mode="bad").normalized()
            self.assertEqual(bad.theme, "system")
            self.assertEqual(bad.columns, "1")
            self.assertEqual(bad.sort_mode, "name")

    def test_parse_version_and_format_install_date(self) -> None:
        self.assertGreater(parse_version_tuple("v0.2.0"), parse_version_tuple("0.1.9"))
        self.assertEqual(parse_version_tuple("v1.0.0"), (1, 0, 0))
        self.assertEqual(format_install_date(0), "Unknown")
        self.assertNotEqual(format_install_date(1796716922), "Unknown")

    @patch("sudoclean.updater.urllib.request.urlopen")
    def test_check_for_updates_states(self, mock_urlopen) -> None:
        mock_urlopen.return_value.__enter__.return_value = io.BytesIO(
            json.dumps(
                {
                    "tag_name": "v0.3.0",
                    "html_url": "https://github.com/sudoclean/sudoclean/releases/tag/v0.3.0",
                    "body": "Added grid layout",
                }
            ).encode("utf-8")
        )
        res = check_for_updates(api_url="https://example.invalid/latest", current_version="0.1.0")
        self.assertEqual(res.status, "update_available")
        self.assertEqual(res.latest_version, "0.3.0")

        mock_urlopen.return_value.__enter__.return_value = io.BytesIO(
            json.dumps({"tag_name": "v0.1.0", "html_url": "https://example.invalid"}).encode("utf-8")
        )
        res_same = check_for_updates(api_url="https://example.invalid/latest", current_version="0.1.0")
        self.assertEqual(res_same.status, "up_to_date")

        mock_urlopen.side_effect = urllib.error.URLError("offline")
        res_err = check_for_updates(api_url="https://example.invalid/latest", current_version="0.1.0")
        self.assertEqual(res_err.status, "unavailable")


if __name__ == "__main__":
    unittest.main()
