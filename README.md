# SudoClean

A lightweight **Linux Application Uninstaller & Leftover Sweeper** built with **Python 3 + GTK 4 + Libadwaita** (`PyGObject`). Works natively across GNOME, KDE Plasma, XFCE, Cinnamon, Hyprland, and other Linux desktop environments — with direct host access (never sandboxed in Flatpak) so it can inspect native packages and invoke `pkexec` cleanly when uninstalling system apps.

## Supported Package Formats

- **RPM**: `dnf5`, `dnf`, `yum`, `zypper`, and standalone vendor `.rpm` packages (Fedora, RHEL, Rocky, Alma, openSUSE)
- **APT / DEB**: `dpkg`, `apt-mark`, `apt-get` (Debian, Ubuntu, Linux Mint, Pop!_OS)
- **Pacman / AUR**: `pacman` explicit & foreign/AUR packages (Arch Linux, Manjaro, EndeavourOS)
- **Snap**: Canonical Snap Store packages (`snap`)
- **Flatpak**: Flathub, FlatPark, Fedora Flatpaks, custom user/system remotes
- **AppImages, Local Apps & Web Apps (PWAs)**: `~/.local/share/applications/*.desktop` and `~/Applications/*.AppImage`

## Three Core Safety Guarantees

1. **Protected Core List**: Flags and blocks removal of critical OS and desktop packages (`systemd`, `kernel*`, `glibc`, `gnome-shell`, `plasma-desktop`, `dnf`/`dnf5`, `apt`, `pacman`, `snapd`, etc.). Unsafe packages are hidden from the default list — flip **Show Unsafe** to inspect them with removal locked.
2. **Reverse-Dependency Dry-Run Check**: Before removing any native package, SudoClean runs the host package manager's reverse-dependency and dry-run check (`dnf repoquery --installed --whatrequires` / `dnf remove --assumeno`, `apt-cache rdepends` / `apt-get -s purge`, `pactree -r` / `pacman -Rns --print`) and warns or blocks if other apps or core components would break.
3. **Home Leftover Previewer**: Scans `~/.config`, `~/.local/share`, `~/.cache`, `~/.var/app`, and `~/snap` for matching app directories/configs and displays checkboxes with exact sizes before moving selected items safely to the Trash.

Privileged elevation via `pkexec` is used **only** when executing privileged native package removals — never for browsing, scanning, or removing user-level apps/leftovers.

## Features

- **Responsive Multi-Column Layout & Themes (`Preferences` / `Ctrl+,`)**: Choose **Auto (1–3 Columns)**, **1 Column**, **2 Columns**, or **3 Columns** to fill wide/fullscreen windows cleanly, and switch between **Follow System**, **Light**, and **Dark** themes.
- **Cross-App Dependency Tracking & Tooltips**: Hover any row for a rich mini-card showing what the app does, dependencies, install date, and what uses it — or click any row to inspect **Apps & Packages Depending on This** (for example, clicking **Google Chrome** lists all Chrome PWAs like **Photopea** and **TradingView** that depend on it).
- **Sort & Filters**: Filter by package source (`All Apps`, `Flatpak`, `Snap`, `RPM`, `APT / DEB`, `Pacman / AUR`, `Local / Web`), sort by **Name**, **Size**, **Source**, or **Date Installed**, and toggle CLI tools/libraries (`Show CLI & Deps`) or protected system packages (`Show Unsafe` in Preferences).
- **Check for Updates & GNOME About Dialog**: Check GitHub Releases directly from the app menu or About dialog (**What's New**, **Details**, **Website**, **Report an Issue**, **Credits**, and **Legal**).

## Install or Run Natively

**System requirements:** Linux with **Python 3.11+**, **GTK 4 (`>= 4.12`)**, and **Libadwaita (`>= 1.5`)** (for example **Ubuntu 24.04 LTS+**, **Linux Mint 22+**, **Fedora 40+**, **Debian 13+**, **Arch Linux**, or **openSUSE Tumbleweed**). Older GTK 3-only releases such as Ubuntu 18.04 / elementary OS 5.1 are not supported.

```bash
# Run directly without installing
python3 -m sudoclean

# List safe discovered apps in terminal
python3 -m sudoclean --list

# Install locally for your user (creates sudoclean command, desktop entry, and GNOME icon)
chmod +x install.sh uninstall.sh
./install.sh
```

## Distribution Packaging (GitHub Releases)

SudoClean does **not** use Flatpak packaging so it keeps full host package manager + `pkexec` access.

Pushing a version tag (for example `git tag v1.2.0 && git push origin v1.2.0`) triggers [release.yml](.github/workflows/release.yml) in GitHub Actions to run tests, build `SudoClean-x86_64.AppImage`, `SudoClean-aarch64.AppImage`, `.rpm`, and `.deb`, and publish them to a GitHub Release automatically.

### Primary: AppImage

```bash
./packaging/appimage/build_appimage.sh
```

### Secondary: Native `.deb` & `.rpm`

```bash
# Debian / Ubuntu (.deb)
./packaging/deb/build_deb.sh

# Fedora / RHEL / openSUSE (.rpm)
./packaging/rpm/build_rpm.sh
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Capturing Window Screenshots for GitHub

To capture clean previews of SudoClean (main window, App Details, About dialog, and Uninstall confirmation) before pushing:
- In GNOME / Fedora, press `Alt + PrintScreen` (or select **Window** in Screenshot) to crop just the active SudoClean window cleanly, and save them under `docs/screenshots/`.

## License

MIT — see [LICENSE](LICENSE).
