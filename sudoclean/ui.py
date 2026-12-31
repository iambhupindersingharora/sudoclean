"""Native GTK 4 + Libadwaita GUI for SudoClean."""

from __future__ import annotations

import html
import os
from pathlib import Path
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

from . import (
    APP_DEVELOPER,
    APP_ID,
    APP_NAME,
    AUTHOR_GITHUB_URL,
    ISSUES_URL,
    RELEASE_NOTES,
    RELEASE_NOTES_VERSION,
    WEBSITE_URL,
    __version__,
)
from .cache import load_cached_apps, save_cached_apps
from .discovery import discover_apps_progressive
from .models import (
    InstalledApp,
    SourceKind,
    UninstallPlan,
    UninstallResult,
    format_install_date,
    format_size,
)
from .settings import (
    VALID_COLUMNS,
    VALID_SORTS,
    VALID_THEMES,
    AppSettings,
    load_settings,
    save_settings,
)
from .ui_compat import build_custom_css, create_spinner
from .uninstaller import build_uninstall_plan, execute_uninstall
from .updater import UpdateCheckResult, check_for_updates

CUSTOM_CSS = """
.source-pill {
    font-size: 11px;
    font-weight: 600;
    padding: 3px 9px;
    border-radius: 999px;
}
.source-flatpak {
    background-color: alpha(@accent_bg_color, 0.16);
    color: @accent_color;
}
.source-snap {
    background-color: alpha(#ed333b, 0.16);
    color: #e01b24;
}
.source-rpm {
    background-color: alpha(#e66100, 0.16);
    color: #e66100;
}
.source-deb {
    background-color: alpha(#e01b24, 0.16);
    color: #e01b24;
}
.source-pacman {
    background-color: alpha(#3584e4, 0.16);
    color: #3584e4;
}
.source-standalone {
    background-color: alpha(#9141ac, 0.18);
    color: #c061cb;
}
.source-local {
    background-color: alpha(#2ec27e, 0.16);
    color: #2ec27e;
}
.unsafe-pill {
    font-size: 11px;
    font-weight: 700;
    padding: 3px 9px;
    border-radius: 999px;
    background-color: alpha(@warning_bg_color, 0.22);
    color: @warning_color;
}
.filter-pill {
    border-radius: 999px;
    padding: 5px 15px;
}
.warning-card {
    background-color: alpha(@warning_bg_color, 0.16);
    border: 1px solid alpha(@warning_color, 0.45);
    border-radius: 14px;
    padding: 12px 14px;
}
.danger-card {
    background-color: alpha(@error_bg_color, 0.16);
    border: 1px solid alpha(@error_color, 0.45);
    border-radius: 14px;
    padding: 12px 14px;
}
.info-card {
    background-color: alpha(@accent_bg_color, 0.14);
    border: 1px solid alpha(@accent_color, 0.35);
    border-radius: 14px;
    padding: 12px 14px;
}
.about-version-pill {
    background-color: alpha(@accent_bg_color, 0.16);
    color: @accent_color;
    font-weight: 700;
    padding: 4px 16px;
    border-radius: 999px;
}
.dialog-rounded,
.sudo-rounded-sheet,
window.maximized .sudo-rounded-sheet,
window.fullscreen .sudo-rounded-sheet,
dialog-host floating-sheet > sheet {
    border-radius: 16px;
}
window.maximized .sudo-rounded-sheet > .background,
window.fullscreen .sudo-rounded-sheet > .background,
window.maximized .sudo-rounded-sheet-content,
window.fullscreen .sudo-rounded-sheet-content {
    border-radius: 16px;
}
window.maximized .sudo-rounded-sheet-top,
window.fullscreen .sudo-rounded-sheet-top,
toolbarview.sudo-rounded-sheet-content > .top-bar {
    border-top-left-radius: 16px;
    border-top-right-radius: 16px;
}
listbox.boxed-list {
    border-radius: 14px;
}
listbox.boxed-list > row:first-child {
    border-top-left-radius: 14px;
    border-top-right-radius: 14px;
}
listbox.boxed-list > row:last-child {
    border-bottom-left-radius: 14px;
    border-bottom-right-radius: 14px;
}
gridview.app-grid {
    background: transparent;
    padding: 2px 18px 20px 18px;
}
gridview.app-grid > child {
    background: transparent;
    padding: 5px 6px;
}
gridview.app-grid.grid-cols-1 > child {
    padding: 4px 2px;
}
.app-card {
    background-color: @card_bg_color;
    border: 1px solid alpha(@window_fg_color, 0.10);
    border-radius: 12px;
    padding: 10px 14px;
}
gridview.app-grid > child:hover .app-card,
.app-card:hover {
    background-image: image(alpha(@window_fg_color, 0.04));
}
gridview.app-grid.grid-cols-3 .app-card {
    padding: 9px 11px;
}
.grid-cols-3 .source-pill,
.grid-cols-3 .unsafe-pill {
    font-size: 10px;
    padding: 2px 7px;
}
.grid-cols-3 button.pill {
    font-size: 12px;
    padding: 4px 11px;
    min-height: 28px;
}
.safe-note {
    color: @success_color;
    font-size: 11px;
    font-weight: 600;
}
.unsafe-note {
    color: @warning_color;
    font-size: 11px;
    font-weight: 600;
}
"""


def _apply_color_scheme(theme_mode: str) -> None:
    mgr = Adw.StyleManager.get_default()
    mapping = {
        "system": Adw.ColorScheme.DEFAULT,
        "light": Adw.ColorScheme.FORCE_LIGHT,
        "dark": Adw.ColorScheme.FORCE_DARK,
    }
    mgr.set_color_scheme(mapping.get(theme_mode, Adw.ColorScheme.DEFAULT))


def _configure_icon_theme(display: Gdk.Display | None) -> Gtk.IconTheme | None:
    if display is None:
        return None
    theme = Gtk.IconTheme.get_for_display(display)
    extra_paths = [
        Path.home() / ".local" / "share" / "icons",
        Path.home() / ".icons",
        Path.home() / ".local" / "share" / "flatpak" / "exports" / "share" / "icons",
        Path("/var/lib/flatpak/exports/share/icons"),
        Path("/usr/share/icons"),
        Path("/usr/share/pixmaps"),
    ]
    appdir = os.environ.get("APPDIR")
    if appdir:
        extra_paths.insert(0, Path(appdir) / "usr" / "share" / "icons")
    existing = set(theme.get_search_path() or [])
    for p in extra_paths:
        s = str(p)
        if p.is_dir() and s not in existing:
            theme.add_search_path(s)
    return theme


def _resolve_icon_target(
    app: InstalledApp,
    icon_theme: Gtk.IconTheme | None,
    cache: dict[tuple[str, SourceKind], tuple[str, str]] | None = None,
) -> tuple[str, str]:
    key = (app.icon_name, app.source)
    if cache is not None and key in cache:
        return cache[key]
    icon = app.icon_name
    if icon and icon.startswith("/") and os.path.isfile(icon):
        target = ("file", icon)
    elif icon and icon_theme is not None and icon_theme.has_icon(icon):
        target = ("name", icon)
    elif app.source == SourceKind.WEB_APP:
        target = ("name", "applications-internet")
    elif app.source in (SourceKind.RPM_CLI, SourceKind.DEB_CLI, SourceKind.PACMAN_CLI):
        target = ("name", "utilities-terminal")
    else:
        target = ("name", "application-x-executable")
    if cache is not None:
        cache[key] = target
    return target


def _apply_icon_target(img: Gtk.Image, target: tuple[str, str], size: int) -> None:
    img.set_pixel_size(size)
    kind, value = target
    if kind == "file":
        img.set_from_file(value)
    else:
        img.set_from_icon_name(value)


def _build_app_icon(
    app: InstalledApp,
    icon_theme: Gtk.IconTheme | None,
    size: int = 40,
    cache: dict[tuple[str, SourceKind], tuple[str, str]] | None = None,
) -> Gtk.Image:
    img = Gtk.Image()
    _apply_icon_target(img, _resolve_icon_target(app, icon_theme, cache), size)
    return img


SOURCE_CSS_CLASSES: tuple[str, ...] = (
    "source-flatpak",
    "source-snap",
    "source-standalone",
    "source-rpm",
    "source-deb",
    "source-pacman",
    "source-local",
)


def _source_css_class(source: SourceKind) -> str:
    if source == SourceKind.FLATPAK:
        return "source-flatpak"
    if source == SourceKind.SNAP:
        return "source-snap"
    if source in (SourceKind.RPM_STANDALONE, SourceKind.DEB_STANDALONE, SourceKind.AUR):
        return "source-standalone"
    if source in (SourceKind.RPM_GUI, SourceKind.RPM_CLI):
        return "source-rpm"
    if source in (SourceKind.DEB_GUI, SourceKind.DEB_CLI):
        return "source-deb"
    if source in (SourceKind.PACMAN_GUI, SourceKind.PACMAN_CLI):
        return "source-pacman"
    return "source-local"


def _make_spinner(size: int = 32) -> Gtk.Widget:
    """Create a spinning indicator compatible with both Libadwaita 1.5 and 1.6+."""
    return create_spinner(size, adw_module=Adw, gtk_module=Gtk)


def _add_kv_row(group: Adw.PreferencesGroup, title: str, value: str) -> None:
    row = Adw.ActionRow()
    row.set_title(GLib.markup_escape_text(title))
    row.set_subtitle(GLib.markup_escape_text(value))
    row.set_subtitle_selectable(True)
    row.set_subtitle_lines(4)
    group.add(row)


def _launch_uri(parent: Gtk.Window | None, uri: str) -> None:
    launcher = Gtk.UriLauncher.new(uri)
    launcher.launch(parent, None, None)


def _apply_rounded_sheet(widget: Gtk.Widget) -> None:
    """Apply rounded clipping once at the outermost dialog sheet container."""
    sheet_target: Gtk.Widget | None = None
    dialog_target: Gtk.Widget | None = None
    cur: Gtk.Widget | None = widget
    for _ in range(8):
        if cur is None:
            break
        css_name = cur.get_css_name()
        if css_name in ("dialog-host", "window"):
            break
        if css_name == "sheet":
            sheet_target = cur
        elif css_name == "dialog":
            dialog_target = cur
        cur = cur.get_parent()

    outer = sheet_target or dialog_target or widget
    outer.add_css_class("sudo-rounded-sheet")
    outer.set_overflow(Gtk.Overflow.HIDDEN)

    child = widget.get_child() if hasattr(widget, "get_child") else None
    if child is not None:
        child.add_css_class("sudo-rounded-sheet-content")


def _enable_rounded_dialog(dlg: Adw.Dialog) -> None:
    dlg.add_css_class("dialog-rounded")
    dlg.add_css_class("sudo-rounded-sheet")
    dlg.connect("map", _apply_rounded_sheet)


class _OperationDetailsDialog(Adw.Dialog):
    """Scrollable error/log dialog so truncated toasts never hide failed Trash paths."""

    def __init__(self, title: str, summary: str, details: str) -> None:
        super().__init__()
        self.set_title(title)
        self.set_content_width(560)
        self.set_content_height(360)
        _enable_rounded_dialog(self)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(16)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)

        lbl_sum = Gtk.Label(label=summary, xalign=0.0)
        lbl_sum.add_css_class("heading")
        lbl_sum.set_wrap(True)
        box.append(lbl_sum)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        txt = Gtk.Label(label=details, xalign=0.0, yalign=0.0)
        txt.set_wrap(True)
        txt.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        txt.set_selectable(True)
        txt.add_css_class("monospace")
        txt.add_css_class("caption")
        scroll.set_child(txt)
        box.append(scroll)

        btn_close = Gtk.Button(label="Close")
        btn_close.set_halign(Gtk.Align.END)
        btn_close.add_css_class("pill")
        btn_close.connect("clicked", lambda *_: self.close())
        box.append(btn_close)

        toolbar.set_content(box)
        self.set_child(toolbar)


class PreferencesDialog(Adw.PreferencesDialog):
    """Preferences / Settings dialog for layout columns, theme, and safety toggles."""

    def __init__(
        self,
        settings: AppSettings,
        on_changed: callable,
    ) -> None:
        super().__init__()
        self._settings = settings
        self._on_changed = on_changed
        self.set_title("Preferences")
        _enable_rounded_dialog(self)

        page = Adw.PreferencesPage()
        page.set_title("General")
        page.set_icon_name("preferences-system-symbolic")

        appearance = Adw.PreferencesGroup()
        appearance.set_title(GLib.markup_escape_text("Appearance & Layout"))
        appearance.set_description(GLib.markup_escape_text("Customize color scheme and multi-column grid density."))

        theme_row = Adw.ComboRow()
        theme_row.set_title(GLib.markup_escape_text("Theme"))
        theme_row.set_subtitle(GLib.markup_escape_text("Switch between Follow System, Light, and Dark mode"))
        theme_row.set_model(Gtk.StringList.new(["Follow System", "Light", "Dark"]))
        theme_row.set_selected(VALID_THEMES.index(settings.theme) if settings.theme in VALID_THEMES else 0)
        theme_row.connect("notify::selected", self._on_theme_selected)
        appearance.add(theme_row)

        cols_row = Adw.ComboRow()
        cols_row.set_title(GLib.markup_escape_text("Grid Columns"))
        cols_row.set_subtitle(GLib.markup_escape_text("Fill wide & fullscreen windows with 2 or 3 columns"))
        cols_row.set_model(Gtk.StringList.new(["Auto (1–3 Columns)", "1 Column (List)", "2 Columns", "3 Columns"]))
        cols_row.set_selected(VALID_COLUMNS.index(settings.columns) if settings.columns in VALID_COLUMNS else 1)
        cols_row.connect("notify::selected", self._on_columns_selected)
        appearance.add(cols_row)
        page.add(appearance)

        safety_group = Adw.PreferencesGroup()
        safety_group.set_title(GLib.markup_escape_text("Safety & Package Visibility"))
        safety_group.set_description(
            GLib.markup_escape_text("Keep critical OS components out of the main app list.")
        )

        unsafe_row = Adw.SwitchRow()
        unsafe_row.set_title(GLib.markup_escape_text("Show Unsafe-to-Uninstall Apps & Core Packages"))
        unsafe_row.set_subtitle(
            GLib.markup_escape_text(
                "View protected system components and dependencies (uninstall button stays locked)"
            )
        )
        unsafe_row.set_active(settings.show_unsafe)
        unsafe_row.connect("notify::active", self._on_unsafe_toggled)
        safety_group.add(unsafe_row)

        cli_row = Adw.SwitchRow()
        cli_row.set_title(GLib.markup_escape_text("Show CLI Tools & Low-Level Libraries"))
        cli_row.set_subtitle(
            GLib.markup_escape_text("Include terminal utilities, codecs, drivers, and developer packages")
        )
        cli_row.set_active(settings.show_cli)
        cli_row.connect("notify::active", self._on_cli_toggled)
        safety_group.add(cli_row)

        page.add(safety_group)
        self.add(page)

    def _on_theme_selected(self, row: Adw.ComboRow, _pspec: object) -> None:
        idx = row.get_selected()
        if 0 <= idx < len(VALID_THEMES):
            self._settings.theme = VALID_THEMES[idx]
            _apply_color_scheme(self._settings.theme)
            self._on_changed()

    def _on_columns_selected(self, row: Adw.ComboRow, _pspec: object) -> None:
        idx = row.get_selected()
        if 0 <= idx < len(VALID_COLUMNS):
            self._settings.columns = VALID_COLUMNS[idx]
            self._on_changed()

    def _on_unsafe_toggled(self, row: Adw.SwitchRow, _pspec: object) -> None:
        self._settings.show_unsafe = row.get_active()
        self._on_changed()

    def _on_cli_toggled(self, row: Adw.SwitchRow, _pspec: object) -> None:
        self._settings.show_cli = row.get_active()
        self._on_changed()


class UpdateCheckDialog(Adw.Dialog):
    """GitHub Releases update checker dialog."""

    def __init__(self, parent_win: Gtk.Window | None) -> None:
        super().__init__()
        self._parent_win = parent_win
        self.set_title("Check for Updates")
        self.set_content_width(440)
        self.set_content_height(320)
        _enable_rounded_dialog(self)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())

        self._stage = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self._stage.set_margin_top(20)
        self._stage.set_margin_bottom(22)
        self._stage.set_margin_start(22)
        self._stage.set_margin_end(22)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        scroll.set_child(self._stage)
        toolbar.set_content(scroll)
        self.set_child(toolbar)

        self._start_check()

    def _clear_stage(self) -> None:
        while child := self._stage.get_first_child():
            self._stage.remove(child)

    def _start_check(self) -> None:
        self._clear_stage()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(36)
        box.set_halign(Gtk.Align.CENTER)
        spinner = _make_spinner(32)
        lbl = Gtk.Label(label="Checking for SudoClean updates…")
        lbl.add_css_class("dim-label")
        box.append(spinner)
        box.append(lbl)
        self._stage.append(box)
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self) -> None:
        res = check_for_updates()
        GLib.idle_add(self._render_result, res)

    def _render_result(self, res: UpdateCheckResult) -> bool:
        self._clear_stage()

        icon = Gtk.Image.new_from_icon_name(
            "software-update-available-symbolic"
            if res.status == "update_available"
            else ("emblem-ok-symbolic" if res.status == "up_to_date" else "dialog-information-symbolic")
        )
        icon.set_pixel_size(48)
        icon.set_halign(Gtk.Align.CENTER)
        self._stage.append(icon)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("info-card" if res.status != "unavailable" else "warning-card")
        heading_txt = (
            f"Update Available: v{res.latest_version}"
            if res.status == "update_available"
            else ("SudoClean Is Up to Date" if res.status == "up_to_date" else "Update Check Unavailable")
        )
        ht = Gtk.Label(label=heading_txt, xalign=0.0)
        ht.add_css_class("title-4")
        msg = Gtk.Label(label=res.message, xalign=0.0)
        msg.set_wrap(True)
        card.append(ht)
        card.append(msg)
        self._stage.append(card)

        if res.notes:
            notes_lbl = Gtk.Label(label=res.notes[:600], xalign=0.0)
            notes_lbl.set_wrap(True)
            notes_lbl.add_css_class("dim-label")
            notes_lbl.add_css_class("caption")
            self._stage.append(notes_lbl)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_row.set_halign(Gtk.Align.CENTER)
        recheck = Gtk.Button(label="Check Again")
        recheck.add_css_class("pill")
        recheck.connect("clicked", lambda *_: self._start_check())
        btn_row.append(recheck)

        if res.status == "update_available" and res.release_url:
            dl = Gtk.Button(label="Download Release")
            dl.add_css_class("suggested-action")
            dl.add_css_class("pill")
            dl.connect("clicked", lambda *_: _launch_uri(self._parent_win, res.release_url))
            btn_row.append(dl)
        self._stage.append(btn_row)
        return False


class SudoCleanAboutDialog(Adw.Dialog):
    """About dialog with What's New, Details, Website, Issues, Credits, and Legal."""

    def __init__(self, parent_win: Gtk.Window | None) -> None:
        super().__init__()
        self._parent_win = parent_win
        self.set_title("")
        self.set_content_width(400)
        self.set_content_height(660)
        _enable_rounded_dialog(self)

        self._nav = Adw.NavigationView()
        self._nav.add(self._build_main_page())
        self.set_child(self._nav)

    def _build_main_page(self) -> Adw.NavigationPage:
        toolbar = Adw.ToolbarView()
        toolbar.set_top_bar_style(Adw.ToolbarStyle.FLAT)
        header = Adw.HeaderBar()
        header.set_show_title(False)
        toolbar.add_top_bar(header)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(4)
        box.set_margin_bottom(20)
        box.set_margin_start(20)
        box.set_margin_end(20)

        icon = Gtk.Image.new_from_icon_name(APP_ID)
        icon.set_pixel_size(80)
        icon.set_halign(Gtk.Align.CENTER)
        box.append(icon)

        title = Gtk.Label(label=APP_NAME)
        title.add_css_class("title-1")
        box.append(title)

        summary = Gtk.Label(
            label="A lightweight Linux application uninstaller & leftover sweeper.",
            justify=Gtk.Justification.CENTER,
        )
        summary.add_css_class("dim-label")
        summary.set_wrap(True)
        box.append(summary)

        ver = Gtk.Label(label=__version__)
        ver.add_css_class("about-version-pill")
        ver.set_halign(Gtk.Align.CENTER)
        box.append(ver)

        grp1 = Adw.PreferencesGroup()
        grp1.add(self._nav_row("What's New", self._push_whats_new))
        grp1.add(self._nav_row("Details", self._push_details))
        grp1.add(self._nav_row("Check for Updates", self._open_updates))
        box.append(grp1)

        grp2 = Adw.PreferencesGroup()
        grp2.add(self._link_row("Website", WEBSITE_URL))
        grp2.add(self._link_row("Report an Issue", ISSUES_URL))
        box.append(grp2)

        grp3 = Adw.PreferencesGroup()
        grp3.add(self._nav_row("Credits", self._push_credits))
        grp3.add(self._nav_row("Legal", self._push_legal))
        box.append(grp3)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        scroll.set_child(box)
        toolbar.set_content(scroll)
        return Adw.NavigationPage.new(toolbar, f"About {APP_NAME}")

    def _nav_row(self, title: str, callback: callable) -> Adw.ActionRow:
        row = Adw.ActionRow()
        row.set_title(GLib.markup_escape_text(title))
        row.set_activatable(True)
        arrow = Gtk.Image.new_from_icon_name("go-next-symbolic")
        arrow.add_css_class("dim-label")
        row.add_suffix(arrow)
        row.connect("activated", lambda *_: callback())
        return row

    def _link_row(self, title: str, url: str, subtitle: str = "") -> Adw.ActionRow:
        row = Adw.ActionRow()
        row.set_title(GLib.markup_escape_text(title))
        if subtitle:
            row.set_subtitle(GLib.markup_escape_text(subtitle))
        row.set_activatable(True)
        ext = Gtk.Image.new_from_icon_name("adw-external-link-symbolic")
        ext.add_css_class("dim-label")
        row.add_suffix(ext)
        row.connect("activated", lambda *_: _launch_uri(self._parent_win, url))
        return row

    def _subpage(self, title: str, content_widget: Gtk.Widget) -> Adw.NavigationPage:
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        scroll.set_child(content_widget)
        tv.set_content(scroll)
        return Adw.NavigationPage.new(tv, title)

    def _push_whats_new(self) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(16)
        box.set_margin_bottom(20)
        box.set_margin_start(18)
        box.set_margin_end(18)

        grp = Adw.PreferencesGroup()
        grp.set_title(GLib.markup_escape_text(f"Version {RELEASE_NOTES_VERSION}"))
        for line in RELEASE_NOTES.splitlines():
            clean = html.unescape(
                line.replace("<ul>", "").replace("</ul>", "").replace("<li>", "").replace("</li>", "").strip()
            )
            if clean:
                row = Adw.ActionRow()
                row.set_title(GLib.markup_escape_text(clean))
                row.set_title_lines(3)
                grp.add(row)
        box.append(grp)
        self._nav.push(self._subpage("What's New", box))

    def _push_details(self) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(16)
        box.set_margin_bottom(20)
        box.set_margin_start(18)
        box.set_margin_end(18)
        grp = Adw.PreferencesGroup()
        grp.set_title(GLib.markup_escape_text("Technical Summary"))
        _add_kv_row(grp, "Application ID", APP_ID)
        _add_kv_row(grp, "Version", __version__)
        _add_kv_row(grp, "Tech Stack", "Python 3 + PyGObject + GTK 4 + Libadwaita")
        _add_kv_row(
            grp,
            "Supported Backends",
            "RPM (DNF5 / DNF / YUM / Zypper), APT / DEB, Pacman / AUR, Snap, Flatpak, AppImages, and Web Apps",
        )
        _add_kv_row(
            grp,
            "Security Model",
            "Protected core list, reverse-dependency checks, Home leftover previewer, and pkexec only for privileged package removal.",
        )
        box.append(grp)
        self._nav.push(self._subpage("Details", box))

    def _push_credits(self) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(16)
        box.set_margin_bottom(20)
        box.set_margin_start(18)
        box.set_margin_end(18)

        author_grp = Adw.PreferencesGroup()
        author_grp.set_title(GLib.markup_escape_text("Author"))
        author_grp.add(
            self._link_row(
                APP_DEVELOPER,
                AUTHOR_GITHUB_URL,
                subtitle="Creator & Maintainer — View on GitHub",
            )
        )
        box.append(author_grp)

        tech_grp = Adw.PreferencesGroup()
        tech_grp.set_title(GLib.markup_escape_text("Built With"))
        _add_kv_row(tech_grp, "Interface Toolkit", "GTK 4 & Libadwaita")
        _add_kv_row(tech_grp, "Package Backends", "RPM (DNF / YUM / Zypper), APT / DEB, Pacman / AUR, Snap, Flatpak")
        box.append(tech_grp)
        self._nav.push(self._subpage("Credits", box))

    def _push_legal(self) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(16)
        box.set_margin_bottom(20)
        box.set_margin_start(18)
        box.set_margin_end(18)
        grp = Adw.PreferencesGroup()
        grp.set_title(GLib.markup_escape_text("License & Legal"))
        _add_kv_row(grp, "Copyright", "© 2026 Bhupinder Singh")
        _add_kv_row(
            grp,
            "MIT License",
            "Permission is hereby granted, free of charge, to any person obtaining a copy "
            "of this software and associated documentation files, to deal in the Software "
            "without restriction, including without limitation the rights to use, copy, modify, "
            "merge, publish, distribute, sublicense, and/or sell copies of the Software.",
        )
        box.append(grp)
        self._nav.push(self._subpage("Legal", box))

    def _open_updates(self) -> None:
        self.close()
        dlg = UpdateCheckDialog(self._parent_win)
        dlg.present(self._parent_win)


class AppDetailsDialog(Adw.Dialog):
    """Inspection dialog showing what an app does, dependent apps (PWAs), and dependencies."""

    def __init__(
        self,
        app: InstalledApp,
        icon_theme: Gtk.IconTheme | None,
        on_uninstall: callable,
    ) -> None:
        super().__init__()
        self._app = app
        self._on_uninstall = on_uninstall

        self.set_title(app.name)
        self.set_content_width(560)
        self.set_content_height(580)
        _enable_rounded_dialog(self)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        body.set_margin_top(16)
        body.set_margin_bottom(18)
        body.set_margin_start(18)
        body.set_margin_end(18)

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        head.append(_build_app_icon(app, icon_theme, size=48))
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        title_box.set_hexpand(True)
        lbl_name = Gtk.Label(label=app.name, xalign=0.0)
        lbl_name.add_css_class("title-2")
        lbl_name.set_wrap(True)
        sub_parts = [app.origin_label, f"Version {app.version}"]
        if app.size_bytes > 0:
            sub_parts.append(format_size(app.size_bytes))
        if app.install_timestamp > 0:
            sub_parts.append(f"Installed {format_install_date(app.install_timestamp)}")
        lbl_sub = Gtk.Label(label="  •  ".join(sub_parts), xalign=0.0)
        lbl_sub.add_css_class("dim-label")
        lbl_sub.add_css_class("caption")
        lbl_sub.set_wrap(True)
        title_box.append(lbl_name)
        title_box.append(lbl_sub)
        head.append(title_box)

        if app.is_unsafe:
            prot_btn = Gtk.Button(label="Protected")
            prot_btn.add_css_class("pill")
            prot_btn.set_sensitive(False)
            prot_btn.set_valign(Gtk.Align.CENTER)
            prot_btn.set_tooltip_text(app.protected_reason or "Protected core package")
            head.append(prot_btn)
        else:
            rm_btn = Gtk.Button(label="Uninstall")
            rm_btn.add_css_class("destructive-action")
            rm_btn.add_css_class("pill")
            rm_btn.set_valign(Gtk.Align.CENTER)
            rm_btn.connect("clicked", self._handle_uninstall)
            head.append(rm_btn)

        body.append(head)

        if app.protected_reason:
            banner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            banner.add_css_class("warning-card")
            bt = Gtk.Label(label="Protected / Unsafe to Uninstall", xalign=0.0)
            bt.add_css_class("heading")
            bd = Gtk.Label(label=app.protected_reason, xalign=0.0)
            bd.set_wrap(True)
            banner.append(bt)
            banner.append(bd)
            body.append(banner)

        desc_group = Adw.PreferencesGroup()
        desc_group.set_title(GLib.markup_escape_text("What This Application Does"))
        _add_kv_row(desc_group, "Description", app.summary or "No description provided.")
        _add_kv_row(desc_group, "Package / Identifier", app.package_id)
        if app.install_timestamp > 0:
            _add_kv_row(desc_group, "Date Installed", format_install_date(app.install_timestamp))
        if app.desktop_files:
            _add_kv_row(desc_group, "Desktop Entry", ", ".join(str(p) for p in app.desktop_files))
        if app.exec_paths:
            _add_kv_row(desc_group, "Executable", ", ".join(str(p) for p in app.exec_paths))
        body.append(desc_group)

        deps_group = Adw.PreferencesGroup()
        deps_group.set_title(GLib.markup_escape_text("Dependencies & Relationships"))

        dependents = app.all_dependents
        if dependents:
            dep_apps_preview = ", ".join(dependents[:30])
            if len(dependents) > 30:
                dep_apps_preview += f" (+{len(dependents) - 30} more)"
            _add_kv_row(
                deps_group,
                f"Apps & Packages Depending on This ({len(dependents)})",
                dep_apps_preview,
            )
        else:
            _add_kv_row(deps_group, "Apps & Packages Depending on This", "None detected")

        if app.dependencies:
            preview = ", ".join(app.dependencies[:30])
            if len(app.dependencies) > 30:
                preview += f" (+{len(app.dependencies) - 30} more)"
            _add_kv_row(deps_group, f"Depends On ({len(app.dependencies)})", preview)
        else:
            _add_kv_row(deps_group, "Depends On", "None or self-contained")
        body.append(deps_group)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        scroll.set_child(body)
        toolbar.set_content(scroll)
        self.set_child(toolbar)

    def _handle_uninstall(self, *_: object) -> None:
        self.close()
        self._on_uninstall(self._app)


class UninstallConfirmDialog(Adw.Dialog):
    """Pre-uninstall dry-run confirmation dialog showing leftover files & reverse dependencies."""

    def __init__(
        self,
        app: InstalledApp,
        icon_theme: Gtk.IconTheme | None,
        on_done: callable,
    ) -> None:
        super().__init__()
        self._app = app
        self._on_done = on_done
        self._plan: UninstallPlan | None = None
        self._item_checks: list[tuple[Gtk.CheckButton, object]] = []
        self._unused_check: Gtk.CheckButton | None = None

        self.set_title(f"Uninstall {app.name}")
        self.set_content_width(560)
        self.set_content_height(520)
        _enable_rounded_dialog(self)

        self._toolbar = Adw.ToolbarView()
        self._toolbar.add_top_bar(Adw.HeaderBar())

        self._body_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self._body_box.set_margin_top(16)
        self._body_box.set_margin_bottom(20)
        self._body_box.set_margin_start(18)
        self._body_box.set_margin_end(18)

        summary_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        summary_row.append(_build_app_icon(app, icon_theme))
        title_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title_col.set_hexpand(True)
        lbl_name = Gtk.Label(label=app.name, xalign=0.0)
        lbl_name.add_css_class("title-3")
        lbl_name.set_ellipsize(Pango.EllipsizeMode.END)
        lbl_meta = Gtk.Label(
            label=f"{app.origin_label}  •  Version {app.version}  •  {app.package_id}",
            xalign=0.0,
        )
        lbl_meta.add_css_class("dim-label")
        lbl_meta.add_css_class("caption")
        lbl_meta.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        title_col.append(lbl_name)
        title_col.append(lbl_meta)
        summary_row.append(title_col)

        self._btn_confirm = Gtk.Button(label="Uninstall & Clean")
        self._btn_confirm.add_css_class("destructive-action")
        self._btn_confirm.add_css_class("pill")
        self._btn_confirm.set_valign(Gtk.Align.CENTER)
        self._btn_confirm.set_sensitive(False)
        self._btn_confirm.connect("clicked", self._on_confirm_clicked)
        summary_row.append(self._btn_confirm)

        self._body_box.append(summary_row)

        self._stage_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self._body_box.append(self._stage_box)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        scroll.set_child(self._body_box)
        self._toolbar.set_content(scroll)
        self.set_child(self._toolbar)

        self._show_loading("Running reverse-dependency dry-run & scanning Home leftovers…")
        threading.Thread(target=self._load_plan_worker, daemon=True).start()

    def _clear_stage(self) -> None:
        while child := self._stage_box.get_first_child():
            self._stage_box.remove(child)

    def _show_loading(self, message: str) -> None:
        self._clear_stage()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(36)
        box.set_margin_bottom(36)
        box.set_halign(Gtk.Align.CENTER)
        spinner = _make_spinner(32)
        lbl = Gtk.Label(label=message)
        lbl.add_css_class("dim-label")
        box.append(spinner)
        box.append(lbl)
        self._stage_box.append(box)

    def _load_plan_worker(self) -> None:
        plan = build_uninstall_plan(self._app)
        GLib.idle_add(self._render_plan, plan)

    def _render_plan(self, plan: UninstallPlan) -> bool:
        self._plan = plan
        self._clear_stage()

        if plan.blocked_reason:
            banner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            banner.add_css_class("danger-card")
            t = Gtk.Label(label="Protected Core Package", xalign=0.0)
            t.add_css_class("heading")
            d = Gtk.Label(label=plan.blocked_reason, xalign=0.0)
            d.set_wrap(True)
            banner.append(t)
            banner.append(d)
            self._stage_box.append(banner)
            self._btn_confirm.set_sensitive(False)
            return False

        freed_lbl = Gtk.Label(
            label=f"Estimated space to be freed: {format_size(plan.total_freed_bytes)}",
            xalign=0.0,
        )
        freed_lbl.add_css_class("heading")
        self._stage_box.append(freed_lbl)

        for warn in plan.warnings:
            wbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            wbox.add_css_class("warning-card")
            wlbl = Gtk.Label(label=warn, xalign=0.0)
            wlbl.set_wrap(True)
            wbox.append(wlbl)
            self._stage_box.append(wbox)

        if plan.dependencies:
            exp_deps = Gtk.Expander(label=f"View app dependencies ({len(plan.dependencies)})")
            dep_lbl = Gtk.Label(label=", ".join(plan.dependencies), xalign=0.0)
            dep_lbl.set_wrap(True)
            dep_lbl.add_css_class("dim-label")
            dep_lbl.add_css_class("caption")
            exp_deps.set_child(dep_lbl)
            self._stage_box.append(exp_deps)

        if plan.extra_packages or plan.supports_unused_runtime_cleanup:
            dep_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            label = (
                f"Also remove {len(plan.extra_packages)} unused dependency package(s)"
                if plan.extra_packages
                else "Also remove unused Flatpak runtimes afterward"
            )
            chk = Gtk.CheckButton(label=label)
            chk.set_active(True)
            self._unused_check = chk
            dep_box.append(chk)

            if plan.extra_packages:
                exp = Gtk.Expander(label="View unused dependencies to remove")
                dep_txt = Gtk.Label(label=", ".join(plan.extra_packages), xalign=0.0)
                dep_txt.set_wrap(True)
                dep_txt.add_css_class("dim-label")
                dep_txt.add_css_class("caption")
                exp.set_child(dep_txt)
                dep_box.append(exp)
            self._stage_box.append(dep_box)

        if plan.cleanup_items:
            group = Adw.PreferencesGroup()
            group.set_title(GLib.markup_escape_text("Home Leftover Preview"))
            group.set_description(
                GLib.markup_escape_text(
                    "Check the ~/.config, ~/.local/share, ~/.cache, or ~/.var/app items to move to Trash."
                )
            )
            for item in plan.cleanup_items:
                row = Adw.ActionRow()
                row.set_title(GLib.markup_escape_text(item.note or item.kind.title()))
                row.set_subtitle(GLib.markup_escape_text(f"{item.path}  ({format_size(item.size_bytes)})"))
                row.set_subtitle_lines(2)
                chk = Gtk.CheckButton()
                chk.set_active(item.selected)
                chk.set_valign(Gtk.Align.CENTER)
                chk.connect("toggled", lambda *_: self._update_confirm_sensitivity())
                row.add_prefix(chk)
                row.set_activatable_widget(chk)
                self._item_checks.append((chk, item))
                group.add(row)
            self._stage_box.append(group)
        else:
            no_left = Gtk.Label(
                label="No leftover user config or data directories were detected in your Home folder.",
                xalign=0.0,
            )
            no_left.add_css_class("dim-label")
            no_left.set_wrap(True)
            self._stage_box.append(no_left)

        if self._app.is_rpm or self._app.is_deb or self._app.is_pacman or self._app.source == SourceKind.SNAP:
            auth_note = Gtk.Label(
                label="pkexec authentication will be requested to remove this system package.",
                xalign=0.0,
            )
            auth_note.add_css_class("caption")
            auth_note.add_css_class("dim-label")
            auth_note.set_wrap(True)
            self._stage_box.append(auth_note)

        self._update_confirm_sensitivity()
        return False

    def _update_confirm_sensitivity(self) -> None:
        if self._plan is None or self._plan.blocked_reason:
            self._btn_confirm.set_sensitive(False)
            return
        if self._app.source in (SourceKind.LOCAL_APP, SourceKind.WEB_APP):
            has_selected = any(chk.get_active() for chk, _item in self._item_checks)
            self._btn_confirm.set_sensitive(has_selected)
            return
        self._btn_confirm.set_sensitive(True)

    def _on_confirm_clicked(self, *_: object) -> None:
        if self._plan is None:
            return
        if self._unused_check is not None:
            self._plan.remove_unused_deps = self._unused_check.get_active()
        for chk, item in self._item_checks:
            item.selected = chk.get_active()
        self._plan.delete_user_data = any(item.selected for item in self._plan.cleanup_items)

        self.set_can_close(False)
        self._btn_confirm.set_sensitive(False)
        self._show_loading(f"Uninstalling {self._app.name} and moving leftovers to Trash…")
        threading.Thread(target=self._run_uninstall_worker, daemon=True).start()

    def _run_uninstall_worker(self) -> None:
        assert self._plan is not None
        result = execute_uninstall(self._plan)
        GLib.idle_add(self._finish, result)

    def _finish(self, result: UninstallResult) -> bool:
        self.set_can_close(True)
        self.close()
        self._on_done(result)
        return False


class _AppRowModel(GObject.Object):
    """Lightweight GObject wrapper with precomputed search & sort keys."""

    __gtype_name__ = "SudoCleanAppRowModel"

    def __init__(self, app: InstalledApp) -> None:
        super().__init__()
        self.app = app
        self.name_lower = app.name.lower()
        self.origin_lower = app.origin_label.lower()
        deps_txt = " ".join(app.dependencies + app.all_dependents)
        self.search_haystack = (
            f"{app.name} {app.package_id} {app.origin_label} {app.summary} {deps_txt}".lower()
        )


class _CardHolder:
    """Recycled widget references for a single virtualized GridView cell."""

    __slots__ = (
        "card",
        "img",
        "lbl_name",
        "lbl_sub",
        "upill",
        "pill",
        "action_btn",
        "app",
        "source_cls",
    )

    def __init__(
        self,
        card: Gtk.Box,
        img: Gtk.Image,
        lbl_name: Gtk.Label,
        lbl_sub: Gtk.Label,
        upill: Gtk.Label,
        pill: Gtk.Label,
        action_btn: Gtk.Button,
    ) -> None:
        self.card = card
        self.img = img
        self.lbl_name = lbl_name
        self.lbl_sub = lbl_sub
        self.upill = upill
        self.pill = pill
        self.action_btn = action_btn
        self.app: InstalledApp | None = None
        self.source_cls: str = ""


class SudoCleanWindow(Adw.ApplicationWindow):
    """Main SudoClean uninstaller window."""

    auto_cols = GObject.Property(type=int, default=1)

    def __init__(self, app: Adw.Application, settings: AppSettings) -> None:
        super().__init__(application=app)
        self._settings = settings
        self.set_title(APP_NAME)
        self.set_default_size(1060, 720)
        self.set_size_request(560, 440)

        self._all_apps: list[InstalledApp] = []
        self._filter_kind: str = "all"
        self._active_query: str = ""
        self._sort_mode: str = settings.sort_mode if settings.sort_mode in VALID_SORTS else "name"
        self._icon_theme = _configure_icon_theme(self.get_display())
        self._icon_cache: dict[tuple[str, SourceKind], tuple[str, str]] = {}
        self._available_filter_keys: set[str] = set()
        self._bound_holders: set[_CardHolder] = set()
        self._search_timer_id: int = 0
        self._resize_timer_id: int = 0
        self._scan_generation: int = 0
        self._refresh_in_progress: bool = False
        self._last_applied_cols: int = -1

        # Responsive breakpoints for Auto multi-column mode
        bp_two = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("min-width: 980sp"))
        bp_two.add_setter(self, "auto-cols", 2)
        self.add_breakpoint(bp_two)

        bp_three = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("min-width: 1460sp"))
        bp_three.add_setter(self, "auto-cols", 3)
        self.add_breakpoint(bp_three)
        self.connect("notify::auto-cols", self._on_auto_cols_changed)
        self.connect("close-request", self._on_close_request)

        self._toast_overlay = Adw.ToastOverlay()
        self.set_content(self._toast_overlay)

        toolbar_view = Adw.ToolbarView()
        self._toast_overlay.set_child(toolbar_view)

        header = Adw.HeaderBar()
        self._btn_refresh = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        self._btn_refresh.set_tooltip_text("Refresh installed applications")
        self._btn_refresh.connect("clicked", lambda *_: self.refresh_apps(background_only=False))
        header.pack_start(self._btn_refresh)

        self._btn_search = Gtk.ToggleButton()
        self._btn_search.set_icon_name("edit-find-symbolic")
        self._btn_search.set_tooltip_text("Search applications (Ctrl+F)")
        header.pack_start(self._btn_search)

        menu_btn = Gtk.MenuButton()
        menu_btn.set_icon_name("open-menu-symbolic")
        menu_btn.set_tooltip_text("Menu (Preferences, Updates, About)")
        menu = Gio.Menu()
        menu.append("Preferences", "app.preferences")
        menu.append("Check for Updates", "app.check_updates")
        menu.append("About SudoClean", "app.about")
        menu_btn.set_menu_model(menu)
        header.pack_end(menu_btn)

        sort_model = Gtk.StringList.new(["Sort: Name", "Sort: Size", "Sort: Source", "Sort: Date Installed"])
        self._sort_dd = Gtk.DropDown(model=sort_model)
        self._sort_dd.set_selected(VALID_SORTS.index(self._sort_mode))
        self._sort_dd.connect("notify::selected", self._on_sort_changed)
        header.pack_end(self._sort_dd)

        toolbar_view.add_top_bar(header)

        self._search_entry = Gtk.SearchEntry()
        self._search_entry.set_placeholder_text("Search apps, package IDs, descriptions, or dependencies…")
        self._search_entry.set_hexpand(True)
        self._search_entry.connect("search-changed", self._on_search_changed)

        self._search_bar = Gtk.SearchBar()
        self._search_bar.set_child(self._search_entry)
        self._search_bar.connect_entry(self._search_entry)
        self._search_bar.bind_property(
            "search-mode-enabled",
            self._btn_search,
            "active",
            GObject.BindingFlags.BIDIRECTIONAL,
        )
        toolbar_view.add_top_bar(self._search_bar)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_ctrl)

        body_root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        controls_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        controls_box.set_margin_top(12)
        controls_box.set_margin_bottom(8)
        controls_box.set_margin_start(22)
        controls_box.set_margin_end(22)

        controls_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._pills_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        controls_row.append(self._pills_box)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        controls_row.append(spacer)

        cli_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        cli_lbl = Gtk.Label(label="Show CLI & Deps")
        cli_lbl.add_css_class("dim-label")
        cli_lbl.add_css_class("caption")
        self._cli_switch = Gtk.Switch()
        self._cli_switch.set_valign(Gtk.Align.CENTER)
        self._cli_switch.set_active(self._settings.show_cli)
        self._cli_switch.set_tooltip_text("Include CLI tools, drivers, codecs, and lower-level libraries")
        self._cli_switch.connect("notify::active", self._on_cli_toggled)
        cli_box.append(cli_lbl)
        cli_box.append(self._cli_switch)
        controls_row.append(cli_box)

        controls_box.append(controls_row)

        self._summary_lbl = Gtk.Label(label="Loading installed applications…", xalign=0.0)
        self._summary_lbl.add_css_class("dim-label")
        self._summary_lbl.add_css_class("caption")
        controls_box.append(self._summary_lbl)

        self._controls_clamp = Adw.Clamp()
        self._controls_clamp.set_tightening_threshold(900)
        self._controls_clamp.set_child(controls_box)
        body_root.append(self._controls_clamp)

        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.NONE)
        self._stack.set_vexpand(True)

        load_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        load_box.set_margin_top(60)
        load_box.set_halign(Gtk.Align.CENTER)
        sp = _make_spinner(36)
        load_box.append(sp)
        load_box.append(Gtk.Label(label="Scanning applications and dependency graph…"))
        self._stack.add_named(load_box, "loading")

        self._empty_page = Adw.StatusPage()
        self._empty_page.set_icon_name("system-search-symbolic")
        self._empty_page.set_title("No Matching Applications")
        self._empty_page.set_description("Try clearing the search query or switching source filters.")
        self._stack.add_named(self._empty_page, "empty")

        self._list_store = Gio.ListStore.new(_AppRowModel)
        self._filter = Gtk.CustomFilter.new(self._filter_match)
        self._filter_model = Gtk.FilterListModel.new(self._list_store, self._filter)
        self._selection_model = Gtk.NoSelection.new(self._filter_model)

        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._on_factory_setup)
        factory.connect("bind", self._on_factory_bind)
        factory.connect("unbind", self._on_factory_unbind)
        factory.connect("teardown", self._on_factory_teardown)

        self._grid_view = Gtk.GridView.new(self._selection_model, factory)
        self._grid_view.add_css_class("app-grid")
        self._grid_view.set_single_click_activate(False)
        self._grid_view.connect("activate", self._on_grid_activate)

        self._grid_clamp = Adw.ClampScrollable()
        self._grid_clamp.set_tightening_threshold(900)
        self._grid_clamp.set_child(self._grid_view)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        scroll.set_child(self._grid_clamp)
        self._stack.add_named(scroll, "grid")

        body_root.append(self._stack)
        toolbar_view.set_content(body_root)

        self._update_column_layout(rebind=False)

        cached = load_cached_apps()
        if cached:
            self._all_apps = cached
            self._rebuild_filter_pills()
            self._rebuild_sorted_store()
            self._update_summary_and_visibility()
            self.refresh_apps(background_only=True)
        else:
            self.refresh_apps(background_only=False)

    def _on_close_request(self, *_args: object) -> bool:
        if self._search_timer_id > 0:
            GLib.source_remove(self._search_timer_id)
            self._search_timer_id = 0
        if self._resize_timer_id > 0:
            GLib.source_remove(self._resize_timer_id)
            self._resize_timer_id = 0
        return False

    def _effective_columns(self) -> int:
        if self._settings.columns in ("1", "2", "3"):
            return int(self._settings.columns)
        return max(1, min(3, int(self.auto_cols)))

    def _update_column_layout(self, rebind: bool = True) -> None:
        cols = self._effective_columns()
        if cols == self._last_applied_cols:
            return
        self._last_applied_cols = cols

        max_w = 1100 if cols <= 1 else 2400
        self._controls_clamp.set_maximum_size(max_w)
        self._grid_clamp.set_maximum_size(max_w)

        for cls in ("grid-cols-1", "grid-cols-2", "grid-cols-3"):
            self._grid_view.remove_css_class(cls)
        self._grid_view.add_css_class(f"grid-cols-{cols}")
        self._grid_view.set_min_columns(cols)
        self._grid_view.set_max_columns(cols)

        if rebind:
            for holder in list(self._bound_holders):
                if holder.app is not None:
                    self._bind_holder(holder, holder.app)

    def _on_auto_cols_changed(self, *_args: object) -> None:
        if self._settings.columns != "auto":
            return
        if self._resize_timer_id > 0:
            GLib.source_remove(self._resize_timer_id)
        self._resize_timer_id = GLib.timeout_add(80, self._flush_resize_debounce)

    def _flush_resize_debounce(self) -> bool:
        self._resize_timer_id = 0
        if self._settings.columns == "auto":
            self._update_column_layout(rebind=True)
        return False

    def _on_search_changed(self, *_args: object) -> None:
        if self._search_timer_id > 0:
            GLib.source_remove(self._search_timer_id)
        self._search_timer_id = GLib.timeout_add(110, self._flush_search_debounce)

    def _flush_search_debounce(self) -> bool:
        self._search_timer_id = 0
        query = self._search_entry.get_text().strip().lower()
        if query != self._active_query:
            self._active_query = query
            self._apply_filters()
        return False

    def open_preferences(self) -> None:
        dlg = PreferencesDialog(self._settings, self._on_settings_updated)
        dlg.present(self)

    def _on_settings_updated(self) -> None:
        if self._cli_switch.get_active() != self._settings.show_cli:
            self._cli_switch.set_active(self._settings.show_cli)
        save_settings(self._settings)
        self._update_column_layout(rebind=True)
        self._apply_filters()

    def _rebuild_filter_pills(self) -> None:
        available_keys = {a.source_filter_key for a in self._all_apps}
        if available_keys == self._available_filter_keys and self._pills_box.get_first_child() is not None:
            return
        self._available_filter_keys = available_keys

        while child := self._pills_box.get_first_child():
            self._pills_box.remove(child)

        candidates = [
            ("all", "All Apps"),
            ("flatpak", "Flatpak"),
            ("snap", "Snap"),
            ("rpm", "RPM"),
            ("deb", "APT / DEB"),
            ("pacman", "Pacman / AUR"),
            ("local", "Local / Web"),
        ]
        if self._filter_kind != "all" and self._filter_kind not in available_keys:
            self._filter_kind = "all"

        first_btn: Gtk.ToggleButton | None = None
        for key, title in candidates:
            if key != "all" and key not in available_keys:
                continue
            btn = Gtk.ToggleButton(label=title)
            btn.add_css_class("filter-pill")
            if first_btn is None:
                first_btn = btn
            else:
                btn.set_group(first_btn)
            if key == self._filter_kind:
                btn.set_active(True)
            btn.connect("toggled", self._on_filter_toggled, key)
            self._pills_box.append(btn)

    def _on_key_pressed(self, _ctrl: object, keyval: int, _keycode: int, state: Gdk.ModifierType) -> bool:
        if (state & Gdk.ModifierType.CONTROL_MASK) and keyval in (Gdk.KEY_f, Gdk.KEY_F):
            self._search_bar.set_search_mode(not self._search_bar.get_search_mode())
            return True
        if (state & Gdk.ModifierType.CONTROL_MASK) and keyval == Gdk.KEY_comma:
            self.open_preferences()
            return True
        if keyval == Gdk.KEY_Escape and self._search_bar.get_search_mode():
            self._search_bar.set_search_mode(False)
            return True
        return False

    def _on_filter_toggled(self, btn: Gtk.ToggleButton, key: str) -> None:
        if btn.get_active():
            self._filter_kind = key
            self._apply_filters()

    def _on_sort_changed(self, dd: Gtk.DropDown, _pspec: object) -> None:
        idx = dd.get_selected()
        new_mode = VALID_SORTS[idx] if 0 <= idx < len(VALID_SORTS) else "name"
        if new_mode == self._sort_mode:
            return
        self._sort_mode = new_mode
        self._settings.sort_mode = self._sort_mode
        save_settings(self._settings)
        self._rebuild_sorted_store()
        self._update_summary_and_visibility()

    def _on_cli_toggled(self, sw: Gtk.Switch, _pspec: object) -> None:
        self._settings.show_cli = sw.get_active()
        save_settings(self._settings)
        self._apply_filters()

    def refresh_apps(self, background_only: bool = False) -> None:
        self._scan_generation += 1
        gen = self._scan_generation
        self._refresh_in_progress = True
        self._btn_refresh.set_sensitive(False)

        emit_partial = not background_only and not self._all_apps
        if not self._all_apps:
            self._stack.set_visible_child_name("loading")
            self._summary_lbl.set_text("Scanning installed applications and dependencies…")
        else:
            self._update_summary_and_visibility()

        threading.Thread(
            target=self._discover_worker,
            args=(gen, emit_partial),
            daemon=True,
        ).start()

    def _discover_worker(self, gen: int, emit_partial: bool) -> None:
        def on_update(apps: list[InstalledApp], is_final: bool) -> None:
            if is_final:
                save_cached_apps(apps)
            GLib.idle_add(self._on_apps_loaded, gen, apps, is_final)

        discover_apps_progressive(on_update, include_unsafe=True, emit_partial=emit_partial)

    def _on_apps_loaded(self, gen: int, apps: list[InstalledApp], is_final: bool) -> bool:
        if gen != self._scan_generation:
            return False
        self._all_apps = apps
        if is_final:
            self._refresh_in_progress = False
            self._btn_refresh.set_sensitive(True)
        self._rebuild_filter_pills()
        self._rebuild_sorted_store()
        self._update_summary_and_visibility()
        return False

    def _sort_key_fn(self):
        if self._sort_mode == "size":
            return lambda m: (-m.app.size_bytes, m.name_lower)
        if self._sort_mode == "source":
            return lambda m: (m.origin_lower, m.name_lower)
        if self._sort_mode == "date":
            return lambda m: (-m.app.install_timestamp, m.name_lower)
        return lambda m: (m.name_lower, m.origin_lower)

    def _rebuild_sorted_store(self) -> None:
        wrapped = [_AppRowModel(app) for app in self._all_apps]
        wrapped.sort(key=self._sort_key_fn())
        self._list_store.splice(0, self._list_store.get_n_items(), wrapped)

    def _filter_match(self, item: object, *_args: object) -> bool:
        if not isinstance(item, _AppRowModel):
            return False
        app = item.app
        if app.is_unsafe and not self._settings.show_unsafe:
            return False
        if app.is_cli_or_advanced and not self._settings.show_cli:
            return False
        if self._filter_kind != "all" and app.source_filter_key != self._filter_kind:
            return False
        if self._active_query and self._active_query not in item.search_haystack:
            return False
        return True

    def _apply_filters(self) -> None:
        self._filter.changed(Gtk.FilterChange.DIFFERENT)
        self._update_summary_and_visibility()

    def _update_summary_and_visibility(self) -> None:
        show_unsafe = self._settings.show_unsafe
        unsafe_hidden = 0 if show_unsafe else sum(1 for a in self._all_apps if a.is_unsafe)
        n_visible = self._filter_model.get_n_items()
        total_bytes = 0
        for idx in range(n_visible):
            item = self._filter_model.get_item(idx)
            if isinstance(item, _AppRowModel):
                total_bytes += item.app.size_bytes

        extra_note = (
            f"  •  {unsafe_hidden} unsafe/core hidden (toggle in Preferences)"
            if unsafe_hidden and not show_unsafe
            else ""
        )
        sync_note = "  •  Refreshing…" if self._refresh_in_progress else ""
        self._summary_lbl.set_text(
            f"Showing {n_visible} item(s)  •  {format_size(total_bytes)} reported size{extra_note}{sync_note}"
        )

        if not self._all_apps and self._refresh_in_progress:
            self._stack.set_visible_child_name("loading")
        elif n_visible == 0:
            self._stack.set_visible_child_name("empty")
        else:
            self._stack.set_visible_child_name("grid")

    def _on_factory_setup(self, _factory: Gtk.SignalListItemFactory, list_item: Gtk.ListItem) -> None:
        list_item.set_activatable(True)
        list_item.set_selectable(False)

        card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        card.add_css_class("app-card")
        card.set_hexpand(True)

        click_area = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        click_area.set_hexpand(True)

        img = Gtk.Image()
        img.set_valign(Gtk.Align.CENTER)
        click_area.append(img)

        text_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text_col.set_hexpand(True)
        text_col.set_valign(Gtk.Align.CENTER)

        lbl_name = Gtk.Label(xalign=0.0)
        lbl_name.add_css_class("heading")
        lbl_name.set_single_line_mode(True)
        lbl_name.set_ellipsize(Pango.EllipsizeMode.END)
        lbl_name.set_width_chars(6)

        lbl_sub = Gtk.Label(xalign=0.0)
        lbl_sub.add_css_class("dim-label")
        lbl_sub.add_css_class("caption")
        lbl_sub.set_single_line_mode(True)
        lbl_sub.set_ellipsize(Pango.EllipsizeMode.END)
        lbl_sub.set_width_chars(8)

        text_col.append(lbl_name)
        text_col.append(lbl_sub)
        click_area.append(text_col)

        upill = Gtk.Label(label="Unsafe")
        upill.add_css_class("unsafe-pill")
        upill.set_valign(Gtk.Align.CENTER)
        click_area.append(upill)

        pill = Gtk.Label()
        pill.add_css_class("source-pill")
        pill.set_valign(Gtk.Align.CENTER)
        click_area.append(pill)

        card.append(click_area)

        action_btn = Gtk.Button()
        action_btn.add_css_class("pill")
        action_btn.set_valign(Gtk.Align.CENTER)
        card.append(action_btn)

        holder = _CardHolder(card, img, lbl_name, lbl_sub, upill, pill, action_btn)

        click_gesture = Gtk.GestureClick.new()
        click_gesture.set_button(1)
        click_gesture.connect("released", self._on_card_released, holder)
        click_area.add_controller(click_gesture)

        action_btn.connect("clicked", self._on_action_btn_clicked, holder)

        card.set_has_tooltip(True)
        card.connect("query-tooltip", self._on_card_query_tooltip, holder)

        list_item._card_holder = holder
        list_item.set_child(card)

    def _on_factory_bind(self, _factory: Gtk.SignalListItemFactory, list_item: Gtk.ListItem) -> None:
        item = list_item.get_item()
        holder: _CardHolder = list_item._card_holder
        if isinstance(item, _AppRowModel):
            self._bind_holder(holder, item.app)
            self._bound_holders.add(holder)

    def _on_factory_unbind(self, _factory: Gtk.SignalListItemFactory, list_item: Gtk.ListItem) -> None:
        holder: _CardHolder = list_item._card_holder
        self._bound_holders.discard(holder)
        holder.app = None

    def _on_factory_teardown(self, _factory: Gtk.SignalListItemFactory, list_item: Gtk.ListItem) -> None:
        if hasattr(list_item, "_card_holder"):
            self._bound_holders.discard(list_item._card_holder)
            list_item._card_holder.app = None
            del list_item._card_holder

    def _bind_holder(self, holder: _CardHolder, app: InstalledApp) -> None:
        holder.app = app
        cols = self._effective_columns()
        icon_size = 40 if cols <= 1 else (36 if cols == 2 else 32)
        _apply_icon_target(holder.img, _resolve_icon_target(app, self._icon_theme, self._icon_cache), icon_size)

        holder.lbl_name.set_text(app.name)

        sub_parts = [f"v{app.version}" if app.version not in ("—", "Local") else app.version]
        if app.size_bytes > 0:
            sub_parts.append(format_size(app.size_bytes))
        if self._sort_mode == "date" and app.install_timestamp > 0:
            sub_parts.append(format_install_date(app.install_timestamp))
        elif app.all_dependents:
            sub_parts.append(f"used by {len(app.all_dependents)}")
        elif app.dependencies:
            sub_parts.append(f"{len(app.dependencies)} dep(s)")
        if cols <= 1 and app.summary:
            sub_parts.append(app.summary)
        holder.lbl_sub.set_text("  •  ".join(sub_parts))

        holder.upill.set_visible(app.is_unsafe)

        new_src_cls = _source_css_class(app.source)
        if holder.source_cls != new_src_cls:
            if holder.source_cls:
                holder.pill.remove_css_class(holder.source_cls)
            holder.pill.add_css_class(new_src_cls)
            holder.source_cls = new_src_cls
        holder.pill.set_text(app.origin_label)
        if cols >= 3:
            holder.pill.set_max_width_chars(16)
            holder.pill.set_ellipsize(Pango.EllipsizeMode.END)
        else:
            holder.pill.set_max_width_chars(-1)
            holder.pill.set_ellipsize(Pango.EllipsizeMode.NONE)

        if app.is_unsafe:
            holder.action_btn.set_label("Protected")
            holder.action_btn.remove_css_class("destructive-action")
            holder.action_btn.set_sensitive(False)
            holder.action_btn.set_tooltip_text(app.protected_reason or "Protected core package")
        else:
            holder.action_btn.set_label("Uninstall")
            holder.action_btn.add_css_class("destructive-action")
            holder.action_btn.set_sensitive(True)
            holder.action_btn.set_tooltip_text(f"Uninstall {app.name} and clean leftovers")

    def _on_card_released(
        self,
        gesture: Gtk.GestureClick,
        _n_press: int,
        x: float,
        y: float,
        holder: _CardHolder,
    ) -> None:
        widget = gesture.get_widget()
        if widget is None or holder.app is None:
            return
        if 0 <= x <= widget.get_width() and 0 <= y <= widget.get_height():
            self._show_details(holder.app)

    def _on_action_btn_clicked(self, _btn: Gtk.Button, holder: _CardHolder) -> None:
        if holder.app is not None and not holder.app.is_unsafe:
            self._prompt_uninstall(holder.app)

    def _on_grid_activate(self, _view: Gtk.GridView, position: int) -> None:
        item = self._selection_model.get_item(position)
        if isinstance(item, _AppRowModel):
            self._show_details(item.app)

    def _on_card_query_tooltip(
        self,
        _widget: Gtk.Widget,
        _x: int,
        _y: int,
        _keyboard_mode: bool,
        tooltip: Gtk.Tooltip,
        holder: _CardHolder,
    ) -> bool:
        app = holder.app
        if app is None:
            return False

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.set_margin_top(6)
        card.set_margin_bottom(6)
        card.set_margin_start(8)
        card.set_margin_end(8)

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        head.append(_build_app_icon(app, self._icon_theme, size=24, cache=self._icon_cache))
        name_lbl = Gtk.Label(label=app.name, xalign=0.0)
        name_lbl.add_css_class("heading")
        name_lbl.set_hexpand(True)
        head.append(name_lbl)

        pill = Gtk.Label(label=app.origin_label)
        pill.add_css_class("source-pill")
        pill.add_css_class(_source_css_class(app.source))
        head.append(pill)
        card.append(head)

        desc = Gtk.Label(label=app.summary or "No description available.", xalign=0.0)
        desc.set_wrap(True)
        desc.set_max_width_chars(48)
        card.append(desc)

        if app.install_timestamp > 0:
            dl = Gtk.Label(label=f"Installed: {format_install_date(app.install_timestamp)}", xalign=0.0)
            dl.add_css_class("dim-label")
            dl.add_css_class("caption")
            card.append(dl)

        if app.dependencies:
            dep_preview = ", ".join(app.dependencies[:5])
            if len(app.dependencies) > 5:
                dep_preview += f" (+{len(app.dependencies) - 5} more)"
            dlbl = Gtk.Label(label=f"Depends on: {dep_preview}", xalign=0.0)
            dlbl.set_wrap(True)
            dlbl.set_max_width_chars(48)
            dlbl.add_css_class("dim-label")
            dlbl.add_css_class("caption")
            card.append(dlbl)

        dependents = app.all_dependents
        if dependents:
            rev_preview = ", ".join(dependents[:5])
            if len(dependents) > 5:
                rev_preview += f" (+{len(dependents) - 5} more)"
            rlbl = Gtk.Label(label=f"Used by: {rev_preview}", xalign=0.0)
            rlbl.set_wrap(True)
            rlbl.set_max_width_chars(48)
            rlbl.add_css_class("dim-label")
            rlbl.add_css_class("caption")
            card.append(rlbl)

        if app.protected_reason:
            status = Gtk.Label(label=app.protected_reason, xalign=0.0)
            status.set_wrap(True)
            status.set_max_width_chars(48)
            status.add_css_class("unsafe-note")
        else:
            status = Gtk.Label(
                label="Safe to uninstall  •  Click row to inspect dependencies & files",
                xalign=0.0,
            )
            status.add_css_class("safe-note")
        card.append(status)

        tooltip.set_custom(card)
        return True

    def _show_details(self, app: InstalledApp) -> None:
        dlg = AppDetailsDialog(app, self._icon_theme, self._prompt_uninstall)
        dlg.present(self)

    def _prompt_uninstall(self, app: InstalledApp) -> None:
        dlg = UninstallConfirmDialog(app, self._icon_theme, self._on_uninstall_finished)
        dlg.present(self)

    def _on_uninstall_finished(self, result: UninstallResult) -> None:
        toast = Adw.Toast.new(result.message)
        toast.set_timeout(7 if (result.failed_paths or not result.success) else 5)
        detail_text = "\n".join(result.failed_paths) if result.failed_paths else result.details
        if detail_text.strip():
            toast.set_button_label("Details")
            toast.connect(
                "button-clicked",
                lambda *_: _OperationDetailsDialog(
                    "Uninstall Details" if result.success else "Uninstall Failed",
                    result.message,
                    detail_text,
                ).present(self),
            )
        self._toast_overlay.add_toast(toast)
        if (result.failed_paths or not result.success) and detail_text.strip():
            _OperationDetailsDialog(
                "Leftovers Could Not Be Moved to Trash" if result.failed_paths else "Uninstall Failed",
                result.message,
                detail_text,
            ).present(self)
        if result.success:
            self.refresh_apps(background_only=False)


class SudoCleanApplication(Adw.Application):
    """GTK4/Libadwaita application entry point."""

    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self._settings = load_settings()
        self._window: SudoCleanWindow | None = None

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        _apply_color_scheme(self._settings.theme)

        display = Gdk.Display.get_default()
        if display is not None:
            provider = Gtk.CssProvider()
            css = build_custom_css(
                CUSTOM_CSS,
                (Gtk.get_major_version(), Gtk.get_minor_version()),
            )
            provider.load_from_string(css)
            Gtk.StyleContext.add_provider_for_display(
                display,
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_USER + 1,
            )

        for name, cb in (
            ("preferences", self._on_preferences),
            ("check_updates", self._on_check_updates),
            ("about", self._on_about),
        ):
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", cb)
            self.add_action(act)

    def do_activate(self) -> None:
        if self._window is None:
            self._window = SudoCleanWindow(self, self._settings)
        self._window.present()

    def _on_preferences(self, _action: Gio.SimpleAction, _param: object) -> None:
        if self._window is not None:
            self._window.open_preferences()

    def _on_check_updates(self, _action: Gio.SimpleAction, _param: object) -> None:
        dlg = UpdateCheckDialog(self._window)
        dlg.present(self._window)

    def _on_about(self, _action: Gio.SimpleAction, _param: object) -> None:
        dlg = SudoCleanAboutDialog(self._window)
        dlg.present(self._window)


def run_gui() -> int:
    app = SudoCleanApplication()
    return app.run(None)
