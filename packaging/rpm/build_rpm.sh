#!/usr/bin/env bash
set -euo pipefail

# Build a native noarch .rpm package using rpmbuild.
if ! command -v rpmbuild >/dev/null 2>&1; then
    echo "Error: rpmbuild is not installed (install rpm-build on Fedora/RHEL)." >&2
    exit 1
fi

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VERSION="$(python3 -c "import tomllib; print(tomllib.load(open('$REPO_DIR/pyproject.toml', 'rb'))['project']['version'])")"
TOPDIR="$REPO_DIR/dist/rpmbuild"
STAGE="$TOPDIR/STAGE/sudoclean-$VERSION"

rm -rf "$TOPDIR"
mkdir -p "$TOPDIR"/{BUILD,RPMS,SOURCES,SPECS,SRPMS,TMP} "$STAGE"

cp -r "$REPO_DIR/sudoclean" "$REPO_DIR/data" "$REPO_DIR/LICENSE" "$REPO_DIR/README.md" "$STAGE/"
find "$STAGE" -type d -name "__pycache__" -prune -exec rm -rf {} +

tar -C "$TOPDIR/STAGE" -czf "$TOPDIR/SOURCES/sudoclean-$VERSION.tar.gz" "sudoclean-$VERSION"
cp "$REPO_DIR/packaging/rpm/sudoclean.spec" "$TOPDIR/SPECS/sudoclean.spec"

TMPDIR="$TOPDIR/TMP" rpmbuild \
    --define "_topdir $TOPDIR" \
    --define "_tmppath $TOPDIR/TMP" \
    -bb "$TOPDIR/SPECS/sudoclean.spec"
cp "$TOPDIR/RPMS/noarch/"*.rpm "$REPO_DIR/dist/"
echo "Built RPM package(s) in $REPO_DIR/dist/"
