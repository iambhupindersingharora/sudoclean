#!/usr/bin/env bash
set -euo pipefail

# Primary distribution builder for SudoClean: builds dist/SudoClean-<arch>.AppImage.
# Inside CI (or when linuxdeploy + linuxdeploy-plugin-gtk + appimagetool are installed),
# this produces a standalone portable AppImage; otherwise it prepares dist/SudoClean.AppDir.

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DIST_DIR="$REPO_DIR/dist"
APPDIR="$DIST_DIR/SudoClean.AppDir"
ARCH="$(uname -m)"

rm -rf "$APPDIR"
mkdir -p \
    "$APPDIR/usr/bin" \
    "$APPDIR/usr/lib/python3" \
    "$APPDIR/usr/share/applications" \
    "$APPDIR/usr/share/icons/hicolor/scalable/apps" \
    "$APPDIR/usr/share/icons/hicolor/256x256/apps" \
    "$APPDIR/usr/share/metainfo"

cp -r "$REPO_DIR/sudoclean" "$APPDIR/usr/lib/python3/sudoclean"
find "$APPDIR/usr/lib/python3" -type d -name "__pycache__" -prune -exec rm -rf {} +

cp "$REPO_DIR/data/io.github.sudoclean.desktop" "$APPDIR/io.github.sudoclean.desktop"
cp "$REPO_DIR/data/io.github.sudoclean.desktop" "$APPDIR/usr/share/applications/io.github.sudoclean.desktop"
cp "$REPO_DIR/data/io.github.sudoclean.svg" "$APPDIR/usr/share/icons/hicolor/scalable/apps/io.github.sudoclean.svg"

PNG_ICON="$APPDIR/io.github.sudoclean.png"
if command -v rsvg-convert >/dev/null 2>&1; then
    rsvg-convert -w 256 -h 256 "$REPO_DIR/data/io.github.sudoclean.svg" -o "$PNG_ICON"
elif command -v magick >/dev/null 2>&1; then
    magick -background none -density 256 "$REPO_DIR/data/io.github.sudoclean.svg" -resize 256x256 "$PNG_ICON"
elif command -v convert >/dev/null 2>&1; then
    convert -background none -density 256 "$REPO_DIR/data/io.github.sudoclean.svg" -resize 256x256 "$PNG_ICON"
else
    python3 -c "import gi; gi.require_version('GdkPixbuf', '2.0'); from gi.repository import GdkPixbuf; pb = GdkPixbuf.Pixbuf.new_from_file_at_scale('$REPO_DIR/data/io.github.sudoclean.svg', 256, 256, True); pb.savev('$PNG_ICON', 'png', [], [])"
fi
cp "$PNG_ICON" "$APPDIR/usr/share/icons/hicolor/256x256/apps/io.github.sudoclean.png"

cp "$REPO_DIR/data/io.github.sudoclean.metainfo.xml" "$APPDIR/usr/share/metainfo/io.github.sudoclean.metainfo.xml"
cp "$REPO_DIR/data/io.github.sudoclean.metainfo.xml" "$APPDIR/usr/share/metainfo/io.github.sudoclean.appdata.xml"

if command -v appstreamcli >/dev/null 2>&1; then
    appstreamcli validate --no-net "$APPDIR/usr/share/metainfo/io.github.sudoclean.metainfo.xml"
fi

install -m 755 "$REPO_DIR/packaging/appimage/AppRun" "$APPDIR/AppRun"

if [[ "${BUNDLE_HOST_PYTHON:-0}" == "1" ]]; then
    PY_BIN="$(command -v python3)"
    cp -L "$PY_BIN" "$APPDIR/usr/bin/python3"
    # Copy host GTK4 + Libadwaita GIR typelibs & PyGObject site-packages when requested.
    for mod in gi cairo; do
        mod_path="$(python3 -c "import $mod, pathlib; print(pathlib.Path($mod.__file__).parent)" 2>/dev/null || true)"
        if [[ -n "$mod_path" && -d "$mod_path" ]]; then
            cp -r "$mod_path" "$APPDIR/usr/lib/python3/"
        fi
    done
    if [[ -d /usr/lib64/girepository-1.0 ]]; then
        cp -r /usr/lib64/girepository-1.0 "$APPDIR/usr/lib/"
    elif [[ -d /usr/lib/girepository-1.0 ]]; then
        cp -r /usr/lib/girepository-1.0 "$APPDIR/usr/lib/"
    fi
fi

APPIMAGETOOL_BIN="$(command -v appimagetool || command -v "$HOME/.local/bin/appimagetool" || command -v /tmp/appimagetool || true)"

if command -v linuxdeploy >/dev/null 2>&1 && [[ -x "${LINUXDEPLOY_PLUGIN_GTK:-}" || "$(command -v linuxdeploy-plugin-gtk || true)" != "" ]]; then
    linuxdeploy --appdir "$APPDIR" --plugin gtk --output appimage
    echo "Built AppImage in $PWD"
elif [[ -n "$APPIMAGETOOL_BIN" ]]; then
    if [[ ! -e /dev/fuse ]] || { [[ ! -e /usr/lib64/libfuse.so.2 ]] && [[ ! -e /usr/lib/x86_64-linux-gnu/libfuse.so.2 ]] && [[ ! -e /usr/lib/aarch64-linux-gnu/libfuse.so.2 ]]; }; then
        export APPIMAGE_EXTRACT_AND_RUN=1
    fi
    ARCH="$ARCH" "$APPIMAGETOOL_BIN" --no-appstream "$APPDIR" "$DIST_DIR/SudoClean-${ARCH}.AppImage"
    echo "Built $DIST_DIR/SudoClean-${ARCH}.AppImage"
else
    echo "Prepared portable AppDir at: $APPDIR"
    echo "Install appimagetool (or place it in ~/.local/bin/appimagetool) to pack $DIST_DIR/SudoClean-${ARCH}.AppImage"
fi
