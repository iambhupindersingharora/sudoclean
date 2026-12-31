"""Toolkit compatibility helpers for GTK 4.14+ and Libadwaita 1.5+."""

from __future__ import annotations

from typing import Any

_GTK416_WINDOW_RADIUS_CSS = """
.dialog-rounded,
.sudo-rounded-sheet,
window.maximized .sudo-rounded-sheet,
window.fullscreen .sudo-rounded-sheet,
dialog-host floating-sheet > sheet {
    --window-radius: 16px;
}
"""


def create_spinner(
    size: int = 32,
    *,
    adw_module: Any,
    gtk_module: Any,
) -> Any:
    """Use Adw.Spinner on Libadwaita 1.6+, falling back to Gtk.Spinner on 1.5 (Ubuntu 24.04 / Mint 22)."""
    spinner_cls = getattr(adw_module, "Spinner", None)
    if spinner_cls is not None:
        spinner = spinner_cls()
    else:
        spinner = gtk_module.Spinner()
        if hasattr(spinner, "start"):
            spinner.start()
        elif hasattr(spinner, "set_spinning"):
            spinner.set_spinning(True)
    spinner.set_size_request(size, size)
    return spinner


def build_custom_css(base_css: str, gtk_version: tuple[int, int]) -> str:
    """Append GTK 4.16+ CSS custom properties only when supported so GTK 4.14 skips unknown-property warnings."""
    if gtk_version >= (4, 16):
        return f"{base_css.rstrip()}\n{_GTK416_WINDOW_RADIUS_CSS}"
    return base_css
