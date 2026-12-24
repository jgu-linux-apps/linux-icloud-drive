#!/bin/bash
# Builds dist/linux-icloud-drive_<version>_all.deb; refuses to overwrite an existing file.
set -euo pipefail
cd "$(dirname "$0")"
PKG=linux-icloud-drive ID=io.github.jaro.LinuxIcloudDrive
VER=$(python3 -c 'import linux_icloud_drive as a; print(a.VERSION)')
OUT=dist/${PKG}_${VER}_all.deb
[ -e "$OUT" ] && { echo "$OUT already exists: raise VERSION first" >&2; exit 1; }
B=build/deb
rm -rf build && mkdir -p $B/DEBIAN dist
install -Dm755 packaging/$PKG $B/usr/bin/$PKG
install -d $B/usr/lib/$PKG/linux_icloud_drive $B/usr/share/$PKG/icons
install -m644 linux_icloud_drive/*.py $B/usr/lib/$PKG/linux_icloud_drive/
install -Dm644 packaging/$ID.desktop $B/usr/share/applications/$ID.desktop
install -Dm644 packaging/$PKG-icon.desktop $B/etc/xdg/autostart/$PKG-icon.desktop
install -m755 packaging/icon-watch.sh $B/usr/share/$PKG/
install -m644 packaging/requirements.txt packaging/constraints.txt $B/usr/share/$PKG/
install -m644 data/icons/*.svg $B/usr/share/$PKG/icons/
for v in "" -dark; do
  install -Dm644 data/icons/$ID$v.svg $B/usr/share/icons/hicolor/scalable/apps/$ID$v.svg
  for s in 16 24 32 48 64 128 256 512; do
    mkdir -p $B/usr/share/icons/hicolor/${s}x${s}/apps
    rsvg-convert -w $s -h $s data/icons/$ID$v.svg -o $B/usr/share/icons/hicolor/${s}x${s}/apps/$ID$v.png
  done
done
install -Dm644 ../LICENSE $B/usr/share/doc/$PKG/copyright
install -Dm644 ../README.md $B/usr/share/doc/$PKG/README.md
install -m755 packaging/postinst packaging/postrm $B/DEBIAN/
install -m644 packaging/triggers $B/DEBIAN/triggers
echo /etc/xdg/autostart/$PKG-icon.desktop > $B/DEBIAN/conffiles
cat > $B/DEBIAN/control <<CTL
Package: $PKG
Version: $VER
Section: net
Priority: optional
Architecture: all
Installed-Size: $(du -sk $B/usr | cut -f1)
Depends: python3 (>= 3.12), python3-venv, python3-gi, gir1.2-gtk-4.0 (>= 4.12), gir1.2-adw-1 (>= 1.6), python3-pyfuse3, fuse3, python3-keyring, python3-secretstorage, libglib2.0-bin, librsvg2-common
Recommends: gnome-shell-extension-appindicator
Maintainer: JGu <noreply@localhost>
Homepage: https://github.com/jgu-linux-apps/linux-icloud-drive
Description: View-only iCloud Drive folder for GNOME (unofficial)
 Shows your iCloud Drive files as a normal folder in Files. A file is
 downloaded when it is opened or copied. Nothing in iCloud can be changed.
 .
 The unofficial pyicloud library is installed from PyPI into
 /opt/linux-icloud-drive/venv during installation. Not affiliated with Apple.
CTL
find $B -type d -exec chmod 755 {} +
dpkg-deb --root-owner-group -Zxz --build $B "$OUT"
