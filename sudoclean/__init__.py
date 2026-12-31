"""SudoClean — Lightweight Linux Application Uninstaller & Leftover Sweeper."""

__version__ = "1.2.0"
APP_ID = "io.github.sudoclean"
APP_NAME = "SudoClean"
APP_DEVELOPER = "Bhupinder Singh"
AUTHOR_GITHUB_URL = "https://github.com/iambhupindersingharora"
WEBSITE_URL = "https://github.com/iambhupindersingharora/sudoclean"
ISSUES_URL = "https://github.com/iambhupindersingharora/sudoclean/issues"
RELEASES_API_URL = "https://api.github.com/repos/iambhupindersingharora/sudoclean/releases/latest"
RELEASE_NOTES_VERSION = "1.2.0"
RELEASE_NOTES = """<ul>
<li>Compatibility fix for Libadwaita &lt; 1.6 (Ubuntu 24.04 LTS, Linux Mint 22.x, Zorin OS 18) with automatic Gtk.Spinner fallback (Issue #2)</li>
<li>Move leftover user files, folders, and Flatpak data safely to the Trash via Gio instead of permanent deletion (Issue #3)</li>
<li>Drop --delete-data during Flatpak removal so ~/.var/app sandboxes follow Trash-safe leftover cleanup with clear error reporting</li>
<li>Retained GTK 4.14 CSS compatibility fallbacks for older GNOME runtimes</li>
</ul>"""
