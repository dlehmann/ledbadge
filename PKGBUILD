# Local PKGBUILD: build from this repository with `makepkg -si`.
pkgname=ledbadge
pkgver=1.0.1
pkgrel=1
pkgdesc="Program USB LED name badges (11x44, 0416:5020) with text, effects and frames"
url="https://github.com/dlehmann/ledbadge"
arch=('any')
license=('MIT')
depends=('python' 'pyside6' 'python-pillow' 'fontconfig' 'ttf-dejavu')
source=()

package() {
  cd "$startdir"
  local site
  site=$(python -c "import sysconfig; print(sysconfig.get_path('purelib'))")

  install -Dm644 ledbadge/*.py -t "$pkgdir$site/ledbadge/"
  python -m compileall -q -d "$site/ledbadge" "$pkgdir$site/ledbadge"

  install -Dm755 /dev/stdin "$pkgdir/usr/bin/ledbadge" <<'SCRIPT'
#!/usr/bin/python3
import sys
from ledbadge.cli import main
sys.exit(main())
SCRIPT
  install -Dm755 /dev/stdin "$pkgdir/usr/bin/ledbadge-studio" <<'SCRIPT'
#!/usr/bin/python3
import sys
from ledbadge.gui import main
sys.exit(main())
SCRIPT

  # Gives the logged-in user access to the badge; pacman reloads udev rules itself.
  install -Dm644 70-ledbadge.rules -t "$pkgdir/usr/lib/udev/rules.d/"
  install -Dm644 data/ledbadge-studio.desktop -t "$pkgdir/usr/share/applications/"
  install -Dm644 data/ledbadge-studio.svg -t "$pkgdir/usr/share/icons/hicolor/scalable/apps/"
  install -Dm644 examples/*.json -t "$pkgdir/usr/share/doc/$pkgname/examples/"
  install -Dm644 README.md -t "$pkgdir/usr/share/doc/$pkgname/"
  install -Dm644 LICENSE -t "$pkgdir/usr/share/licenses/$pkgname/"
}
