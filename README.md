# SudoClean

[![GitHub Release](https://img.shields.io/github/v/release/iambhupindersingharora/sudoclean?style=flat-square&color=blue)](https://github.com/iambhupindersingharora/sudoclean/releases/latest)
[![GitHub Downloads](https://img.shields.io/github/downloads/iambhupindersingharora/sudoclean/total?style=flat-square&color=brightgreen)](https://github.com/iambhupindersingharora/sudoclean/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=flat-square)](LICENSE)
![Platform](https://img.shields.io/badge/Platform-Linux%20(GTK4%20%2F%20Libadwaita)-orange?style=flat-square)


A lightweight **Linux Application Uninstaller & Leftover Sweeper** built with **Python 3 + GTK 4 + Libadwaita** (`PyGObject`). It runs directly on the host across GNOME, KDE Plasma, XFCE, Cinnamon, and Hyprland (not sandboxed in Flatpak) so it can inspect native packages and invoke `pkexec` cleanly when removing system apps.

## Screenshots

SudoClean Main Window — Light & Dark Theme<img width="1110" height="1101" alt="main" src="https://github.com/user-attachments/assets/d9825c9f-0f40-437a-9c14-29f3bbd45f60" />


| App Details & Reverse Dependencies | Uninstall & Home Leftover Preview |
| :---: | :---: |
| <img width="1110" height="1101" alt="app-details" src="https://github.com/user-attachments/assets/452c99b0-f853-4159-8cd2-6c3cc996d0e0" /> | <img width="1110" height="1101" alt="uninstall-preview" src="https://github.com/user-attachments/assets/4d3241be-811a-44df-8cf3-f9388f26a462" />

## Supported Package Formats

- **RPM**: `dnf5`, `dnf`, `yum`, `zypper`, and standalone vendor `.rpm` packages (Fedora, RHEL, Rocky, Alma, openSUSE)
- **APT / DEB**: `dpkg`, `apt-mark`, `apt-get` (Debian, Ubuntu, Linux Mint, Pop!_OS)
- **Pacman / AUR**: `pacman` explicit and foreign/AUR packages (Arch Linux, Manjaro, EndeavourOS)
- **Snap**: Canonical Snap Store packages (`snap`)
- **Flatpak**: Flathub, FlatPark, Fedora Flatpaks, and custom user or system remotes
- **AppImages, Local Apps & Web Apps (PWAs)**: `~/.local/share/applications/*.desktop` and `~/Applications/*.AppImage`

## Safety Guardrails

1. **Protected Core List**: Flags and locks critical OS and desktop packages (`systemd`, `kernel*`, `glibc`, `gnome-shell`, `plasma-desktop`, `dnf`/`dnf5`, `apt`, `pacman`, `snapd`, etc.). Protected packages are hidden by default and can be inspected read-only by enabling **Show Unsafe** in Preferences.
2. **Reverse-Dependency Dry-Run Check**: Before removing any native package, SudoClean runs the host package manager's reverse-dependency and dry-run check (`dnf repoquery --installed --whatrequires` / `dnf remove --assumeno`, `apt-cache rdepends` / `apt-get -s purge`, `pactree -r` / `pacman -Rns --print`) and warns or blocks if other apps or core components depend on it.
3. **Home Leftover Previewer**: Scans `~/.config`, `~/.local/share`, `~/.cache`, `~/.var/app`, and `~/snap` for matching app directories and config files, showing exact sizes and individual checkboxes before moving selected items safely to the Trash..

Privileged elevation via `pkexec` is used **only** when removing system-level native packages—not for browsing, scanning, or removing user-level apps and leftovers.

## Features

- **Responsive Multi-Column Layout & Themes (`Preferences` / `Ctrl+,`)**: Switch between **Auto (1–3 Columns)**, **1 Column**, **2 Columns**, or **3 Columns** to fit narrow or wide windows, with **Follow System**, **Light**, and **Dark** theme modes.
- **Cross-App Dependency Tracking & Tooltips**: Hover any row for a summary card showing description, dependencies, install date, and reverse dependencies, or click any row to inspect **Apps & Packages Depending on This** (for example, viewing a browser lists all PWAs that rely on it).
- **Sort & Filters**: Filter by package source (`All Apps`, `Flatpak`, `Snap`, `RPM`, `APT / DEB`, `Pacman / AUR`, `Local / Web`), sort by **Name**, **Size**, **Source**, or **Date Installed**, and toggle CLI tools/libraries (`Show CLI & Deps`) or protected system packages (`Show Unsafe`).
- **Built-In Update Checker**: Check GitHub Releases directly from the app menu or About dialog.

## Installation

### Prebuilt Packages (Recommended)

Download the latest release from [GitHub Releases](https://github.com/iambhupindersingharora/sudoclean/releases/latest):

- **AppImage (`x86_64` & `aarch64`)**:
```bash
chmod +x SudoClean-*.AppImage
./SudoClean-*.AppImage
  ```
- **Fedora / RHEL / openSUSE (`.rpm`)**:
```bash
sudo dnf install ./sudoclean-*.noarch.rpm
```
- **Debian / Ubuntu / Linux Mint (`.deb`)**:
```bash
sudo apt install ./sudoclean_*_all.deb
```

### Run or Install from Source

```bash
# Run directly without installing
python3 -m sudoclean

# List safe discovered apps in terminal
python3 -m sudoclean --list

# Install locally for your user (creates sudoclean command, desktop entry, and icon)
chmod +x install.sh uninstall.sh
./install.sh
```

## Building Packages Locally

SudoClean does **not** distribute via Flatpak so it retains direct host package manager and `pkexec` access.

```bash
# AppImage
./packaging/appimage/build_appimage.sh

# Debian / Ubuntu (.deb)
./packaging/deb/build_deb.sh

# Fedora / RHEL / openSUSE (.rpm)
./packaging/rpm/build_rpm.sh
```

Pushing a `v*` tag triggers [release.yml](.github/workflows/release.yml) to run tests, build `x86_64`/`aarch64` AppImages, `.rpm`, and `.deb` packages, and publish them to GitHub Releases.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
