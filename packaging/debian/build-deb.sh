#!/bin/sh
# Build a Debian/Ubuntu package from this repository: packaging/debian/build-deb.sh
# Writes ledbadge_<version>_all.deb into the repository root.
set -eu
cd "$(dirname "$0")/../.."

version=$(python3 -c "import ledbadge; print(ledbadge.__version__)")
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
site="$root/usr/lib/python3/dist-packages/ledbadge"

install -Dm644 ledbadge/*.py -t "$site/"
for name in ledbadge:cli ledbadge-studio:gui; do
  cmd=${name%%:*} module=${name#*:}
  install -Dm755 /dev/stdin "$root/usr/bin/$cmd" <<SCRIPT
#!/usr/bin/python3
import sys
from ledbadge.$module import main
sys.exit(main())
SCRIPT
done
install -Dm644 70-ledbadge.rules -t "$root/usr/lib/udev/rules.d/"
install -Dm644 data/ledbadge-studio.desktop -t "$root/usr/share/applications/"
install -Dm644 data/ledbadge-studio.svg -t "$root/usr/share/icons/hicolor/scalable/apps/"
install -Dm644 examples/*.json -t "$root/usr/share/doc/ledbadge/examples/"
install -Dm644 README.md -t "$root/usr/share/doc/ledbadge/"
install -Dm644 LICENSE "$root/usr/share/doc/ledbadge/copyright"

mkdir -p "$root/DEBIAN"
size=$(du -sk "$root/usr" | cut -f1)
cat > "$root/DEBIAN/control" <<CONTROL
Package: ledbadge
Version: $version
Architecture: all
Maintainer: Dennis Lehmann <https://github.com/dlehmann>
Installed-Size: $size
Depends: python3 (>= 3.10), python3-pil, python3-pyside6.qtcore, python3-pyside6.qtgui, python3-pyside6.qtwidgets, fontconfig, fonts-dejavu-core
Section: utils
Priority: optional
Homepage: https://github.com/dlehmann/ledbadge
Description: Program USB LED name badges with text, effects and frames
 LED badge studio is a graphical editor for cheap 11x44 pixel USB LED name
 badges (USB ID 0416:5020) with a live preview, fonts, letter spacing,
 frames, effects and a pixel editor. The ledbadge command does the same
 from the terminal.
CONTROL
cat > "$root/DEBIAN/postinst" <<'POSTINST'
#!/bin/sh
set -e
if [ "$1" = configure ] && command -v udevadm >/dev/null; then
  udevadm control --reload-rules || true
  udevadm trigger --subsystem-match=hidraw || true
fi
POSTINST
chmod 755 "$root/DEBIAN/postinst"

dpkg-deb --build --root-owner-group "$root" "ledbadge_${version}_all.deb"
