#!/usr/bin/env python3
"""Build LED badge studio for macOS (.dmg) or Windows (.exe) with PyInstaller.

Usage (on the target system, from anywhere):

    pip install -r packaging/desktop/requirements.txt
    python packaging/desktop/build.py

The result is written to dist/ in the repository root:
    ledbadge-studio-<version>-macos-<arch>.dmg
    ledbadge-studio-<version>-windows-x64.exe
"""

import os
import platform
import plistlib
import shutil
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)

from ledbadge import __version__  # noqa: E402

APP_NAME = "LED badge studio"
BUNDLE_ID = "io.github.dlehmann.ledbadge"
BUILD = os.path.join(ROOT, "build", "pyinstaller")
DIST = os.path.join(ROOT, "dist")


def pyinstaller(*extra):
    args = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--windowed",
        "--workpath", BUILD, "--distpath", os.path.join(BUILD, "dist"),
        "--specpath", BUILD,
        "--icon", os.path.join(ROOT, "data", "ledbadge-studio.png"),
        # The GUI loads its icon from data/ next to the package.
        "--add-data", os.path.join(ROOT, "data", "ledbadge-studio.svg") + os.pathsep + "data",
        "--hidden-import", "hid",
        "--paths", ROOT,
        *extra,
        os.path.join(ROOT, "packaging", "desktop", "ledbadge-studio.py"),
    ]
    subprocess.run(args, check=True)


def smoke_test(executable):
    """Start the built app once; it quits by itself with --smoke-test."""
    subprocess.run([executable, "--smoke-test"], check=True, timeout=120)
    print("smoke test passed:", executable)


def build_macos():
    pyinstaller("--name", APP_NAME, "--osx-bundle-identifier", BUNDLE_ID)
    app = os.path.join(BUILD, "dist", APP_NAME + ".app")

    plist_path = os.path.join(app, "Contents", "Info.plist")
    with open(plist_path, "rb") as f:
        plist = plistlib.load(f)
    plist.update(CFBundleShortVersionString=__version__, CFBundleVersion=__version__,
                 NSHumanReadableCopyright="MIT License")
    with open(plist_path, "wb") as f:
        plistlib.dump(plist, f)
    # Changing Info.plist breaks PyInstaller's ad-hoc signature; sign again.
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", app], check=True)

    smoke_test(os.path.join(app, "Contents", "MacOS", APP_NAME))

    stage = os.path.join(BUILD, "dmg")
    shutil.rmtree(stage, ignore_errors=True)
    os.makedirs(stage)
    shutil.copytree(app, os.path.join(stage, APP_NAME + ".app"), symlinks=True)
    os.symlink("/Applications", os.path.join(stage, "Applications"))
    arch = "arm64" if platform.machine() == "arm64" else "x86_64"
    dmg = os.path.join(DIST, f"ledbadge-studio-{__version__}-macos-{arch}.dmg")
    subprocess.run(["hdiutil", "create", "-volname", APP_NAME, "-srcfolder", stage,
                    "-ov", "-format", "UDZO", dmg], check=True)
    return dmg


def build_windows():
    pyinstaller("--name", "ledbadge-studio", "--onefile")
    exe = os.path.join(BUILD, "dist", "ledbadge-studio.exe")
    smoke_test(exe)
    target = os.path.join(DIST, f"ledbadge-studio-{__version__}-windows-x64.exe")
    shutil.copy2(exe, target)
    return target


def main():
    os.makedirs(DIST, exist_ok=True)
    if sys.platform == "darwin":
        result = build_macos()
    elif sys.platform == "win32":
        result = build_windows()
    else:
        sys.exit("Run this on macOS or Windows; Linux uses the Arch and Debian packages.")
    print("built", result)


if __name__ == "__main__":
    main()
