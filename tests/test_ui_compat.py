"""Unit tests for GTK 4.14 / Libadwaita 1.5 compatibility helpers."""

from __future__ import annotations

import ast
import html
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import sudoclean.ui as ui
from sudoclean.ui_compat import build_custom_css, create_spinner


class _FakeWidget:
    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.started = False
        self.spinning = False
        self.size: tuple[int, int] | None = None

    def start(self) -> None:
        self.started = True
        self.spinning = True

    def set_spinning(self, value: bool) -> None:
        self.spinning = value

    def set_size_request(self, width: int, height: int) -> None:
        self.size = (width, height)


class _AdwSpinner(_FakeWidget):
    def __init__(self) -> None:
        super().__init__("adw")


class _GtkSpinner(_FakeWidget):
    def __init__(self) -> None:
        super().__init__("gtk")


class UiCompatTests(unittest.TestCase):
    def test_create_spinner_prefers_adw_spinner_when_available(self) -> None:
        adw_mod = SimpleNamespace(Spinner=_AdwSpinner)
        gtk_mod = SimpleNamespace(Spinner=_GtkSpinner)

        sp = create_spinner(36, adw_module=adw_mod, gtk_module=gtk_mod)
        self.assertEqual(sp.kind, "adw")
        self.assertEqual(sp.size, (36, 36))

    def test_create_spinner_falls_back_to_gtk_spinner_on_adw_1_5(self) -> None:
        adw_mod = SimpleNamespace()  # Libadwaita <= 1.5 (Ubuntu 24.04 / Mint 22) has no Adw.Spinner
        gtk_mod = SimpleNamespace(Spinner=_GtkSpinner)

        sp = create_spinner(32, adw_module=adw_mod, gtk_module=gtk_mod)
        self.assertEqual(sp.kind, "gtk")
        self.assertTrue(sp.started)
        self.assertTrue(sp.spinning)
        self.assertEqual(sp.size, (32, 32))

    def test_make_spinner_uses_adw_or_falls_back_to_gtk_spinner(self) -> None:
        with (
            patch.object(ui, "Adw", SimpleNamespace(Spinner=_AdwSpinner)),
            patch.object(ui, "Gtk", SimpleNamespace(Spinner=_GtkSpinner)),
        ):
            sp_adw = ui._make_spinner()
            self.assertEqual(sp_adw.kind, "adw")
            self.assertEqual(sp_adw.size, (32, 32))

        with (
            patch.object(ui, "Adw", SimpleNamespace()),
            patch.object(ui, "Gtk", SimpleNamespace(Spinner=_GtkSpinner)),
        ):
            sp_gtk = ui._make_spinner()
            self.assertEqual(sp_gtk.kind, "gtk")
            self.assertTrue(sp_gtk.started)
            self.assertEqual(sp_gtk.size, (32, 32))

    def test_build_custom_css_gates_window_radius_variable_to_gtk_4_16_plus(self) -> None:
        base = ".demo { border-radius: 16px; }\n"
        css_414 = build_custom_css(base, (4, 14))
        css_416 = build_custom_css(base, (4, 16))

        self.assertNotIn("--window-radius", css_414)
        self.assertIn("--window-radius: 16px;", css_416)

    def test_ui_module_has_no_bare_adw_1_6_or_gtk_4_16_symbols(self) -> None:
        ui_path = Path(__file__).resolve().parent.parent / "sudoclean" / "ui.py"
        src = ui_path.read_text(encoding="utf-8")
        self.assertNotIn("Adw.Spinner", src)
        self.assertNotIn("--window-radius", src)

        tree = ast.parse(src, filename=str(ui_path))
        disallowed_adw_16 = {
            "Spinner",
            "BottomSheet",
            "ShortcutsDialog",
            "WrapBox",
            "MultiLayoutView",
            "ToggleGroup",
            "InlineViewSwitcher",
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "Adw":
                self.assertNotIn(node.attr, disallowed_adw_16, f"Adw.{node.attr} requires Libadwaita >= 1.6")

    def test_release_notes_unescape_before_pango_escape(self) -> None:
        from sudoclean import RELEASE_NOTES

        for line in RELEASE_NOTES.splitlines():
            clean = html.unescape(
                line.replace("<ul>", "").replace("</ul>", "").replace("<li>", "").replace("</li>", "").strip()
            )
            self.assertNotIn("&lt;", clean)
            self.assertNotIn("&amp;", clean)


if __name__ == "__main__":
    unittest.main()
