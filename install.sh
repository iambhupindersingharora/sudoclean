#!/bin/sh
set -eu

REPO_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
APP_SHARE="$HOME/.local/share/sudoclean"
BIN_DIR="$HOME/.local/bin"
DESKTOP_DIR="$HOME/.local/share/applications"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"

mkdir -p "$APP_SHARE" "$BIN_DIR" "$DESKTOP_DIR" "$ICON_DIR"

rm -rf "$APP_SHARE/sudoclean"
cp -r "$REPO_DIR/sudoclean" "$APP_SHARE/sudoclean"

cat > "$BIN_DIR/sudoclean" <<EOF
#!/bin/sh
export PYTHONPATH="$APP_SHARE\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -m sudoclean "\$@"
EOF
chmod +x "$BIN_DIR/sudoclean"

sed "s|^Exec=sudoclean\$|Exec=$BIN_DIR/sudoclean|" \
    "$REPO_DIR/data/io.github.sudoclean.desktop" > "$DESKTOP_DIR/io.github.sudoclean.desktop"

cp "$REPO_DIR/data/io.github.sudoclean.svg" "$ICON_DIR/io.github.sudoclean.svg"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f --ignore-theme-index "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
fi

echo "SudoClean installed cleanly."
echo "Launch from your app menu as 'SudoClean' or run: $BIN_DIR/sudoclean"
