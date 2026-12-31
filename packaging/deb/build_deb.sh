#!/usr/bin/env bash
set -euo pipefail

# Build a native Debian/Ubuntu .deb package using dpkg-deb.
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VERSION="$(python3 -c "import tomllib; print(tomllib.load(open('$REPO_DIR/pyproject.toml', 'rb'))['project']['version'])")"
DIST_DIR="$REPO_DIR/dist"
STAGE="$DIST_DIR/deb-build"
PKG_OUT="$DIST_DIR/sudoclean_${VERSION}_all.deb"

rm -rf "$STAGE"
mkdir -p \
    "$STAGE/DEBIAN" \
    "$STAGE/usr/bin" \
    "$STAGE/usr/share/sudoclean" \
    "$STAGE/usr/share/applications" \
    "$STAGE/usr/share/icons/hicolor/scalable/apps" \
    "$STAGE/usr/share/metainfo"

cp -r "$REPO_DIR/sudoclean" "$STAGE/usr/share/sudoclean/sudoclean"
find "$STAGE/usr/share/sudoclean" -type d -name "__pycache__" -prune -exec rm -rf {} +

cat > "$STAGE/usr/bin/sudoclean" <<'EOF'
#!/bin/sh
export PYTHONPATH="/usr/share/sudoclean${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m sudoclean "$@"
EOF
chmod 755 "$STAGE/usr/bin/sudoclean"

cp "$REPO_DIR/data/io.github.sudoclean.desktop" "$STAGE/usr/share/applications/io.github.sudoclean.desktop"
cp "$REPO_DIR/data/io.github.sudoclean.svg" "$STAGE/usr/share/icons/hicolor/scalable/apps/io.github.sudoclean.svg"
cp "$REPO_DIR/data/io.github.sudoclean.metainfo.xml" "$STAGE/usr/share/metainfo/io.github.sudoclean.metainfo.xml"

cat > "$STAGE/DEBIAN/control" <<EOF
Package: sudoclean
Version: $VERSION
Section: utils
Priority: optional
Architecture: all
Depends: python3 (>= 3.11), python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1, polkitd | policykit-1
Maintainer: Bhupinder Singh <iambhupindersingharora@users.noreply.github.com>
Description: Clean Linux application uninstaller & leftover sweeper
 SudoClean lists user-installed applications across APT/DEB, RPM, Pacman/AUR,
 Snap, Flatpak, AppImage, and Web Apps, checks protected core packages and
 reverse dependencies before removal, and previews Home leftover files before
 moving selected items safely to the Trash.
EOF

cat > "$STAGE/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f --ignore-theme-index /usr/share/icons/hicolor >/dev/null 2>&1 || true
fi
EOF
chmod 755 "$STAGE/DEBIAN/postinst"
chmod 755 "$STAGE/DEBIAN"
chmod -R go-w "$STAGE"

dpkg-deb --build --root-owner-group "$STAGE" "$PKG_OUT"
rm -rf "$STAGE"
echo "Built Debian package: $PKG_OUT"
