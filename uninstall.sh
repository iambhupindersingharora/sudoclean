#!/bin/sh
set -eu

rm -rf "$HOME/.local/share/sudoclean"
rm -f "$HOME/.local/bin/sudoclean"
rm -f "$HOME/.local/share/applications/io.github.sudoclean.desktop"
rm -f "$HOME/.local/share/icons/hicolor/scalable/apps/io.github.sudoclean.svg"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f --ignore-theme-index "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
fi

echo "SudoClean removed."
