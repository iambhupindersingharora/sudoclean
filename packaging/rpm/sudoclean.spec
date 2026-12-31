Name:           sudoclean
Version:        1.2.0
Release:        1%{?dist}
Summary:        Clean Linux application uninstaller & leftover sweeper
License:        MIT
URL:            https://github.com/iambhupindersingharora/sudoclean
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch

Requires:       python3 >= 3.11
Requires:       python3-gobject
Requires:       gtk4
Requires:       libadwaita
Requires:       polkit

%description
SudoClean lists installed applications across RPM (DNF5/DNF/YUM/Zypper),
APT/DEB, Pacman/AUR, Snap, Flatpak, AppImages, and Web Apps, enforces core OS
package protection and reverse-dependency checks before uninstalling, and lets
you preview and clean leftover Home config/cache/data directories.

%prep
%autosetup -n %{name}-%{version}

%build

%install
rm -rf %{buildroot}
mkdir -p %{buildroot}%{_datadir}/sudoclean
cp -r sudoclean %{buildroot}%{_datadir}/sudoclean/sudoclean
find %{buildroot}%{_datadir}/sudoclean -type d -name "__pycache__" -prune -exec rm -rf {} +

mkdir -p %{buildroot}%{_bindir}
cat > %{buildroot}%{_bindir}/sudoclean <<'EOF'
#!/bin/sh
export PYTHONPATH="%{_datadir}/sudoclean${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m sudoclean "$@"
EOF
chmod 0755 %{buildroot}%{_bindir}/sudoclean

install -Dm0644 data/io.github.sudoclean.desktop %{buildroot}%{_datadir}/applications/io.github.sudoclean.desktop
install -Dm0644 data/io.github.sudoclean.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/io.github.sudoclean.svg
install -Dm0644 data/io.github.sudoclean.metainfo.xml %{buildroot}%{_datadir}/metainfo/io.github.sudoclean.metainfo.xml

%files
%license LICENSE
%doc README.md
%{_bindir}/sudoclean
%{_datadir}/sudoclean
%{_datadir}/applications/io.github.sudoclean.desktop
%{_datadir}/icons/hicolor/scalable/apps/io.github.sudoclean.svg
%{_datadir}/metainfo/io.github.sudoclean.metainfo.xml

%changelog
* Wed Dec 30 2026 Bhupinder Singh - 1.2.0-1
- Add Gtk.Spinner fallback helper (_make_spinner) for Libadwaita < 1.6 (Issue #2)
- Move leftover files and Flatpak user data to Trash safely via Gio.File.trash() (Issue #3)

* Sat Dec 26 2026 Bhupinder Singh - 1.1.1-1
- Add Gtk.Spinner and GTK 4.14 CSS fallbacks for Ubuntu 24.04 LTS / Mint 22

* Fri Dec 11 2026 Bhupinder Singh - 1.1-1
- SudoClean 1.1 release
