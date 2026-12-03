"""Build dist/MediaRenamer-Setup.exe.

Steps: PyInstaller onedir build of the GUI -> zip it -> PyInstaller onefile
build of the installer stub with the zip and version embedded.

Usage: python tools/build_installer.py
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from mediarenamer import __version__  # noqa: E402


def run(*cmd: str) -> None:
    print("+", " ".join(cmd))
    subprocess.run(cmd, cwd=ROOT, check=True)


# Qt pieces a pure QtWidgets app never loads. Pruned from the onedir build so
# the installer and OTA downloads stay small; a plain rebuild regenerates and
# re-prunes them identically.
PRUNE = [
    "PySide6/opengl32sw.dll",            # software-OpenGL fallback, app never uses GL
    "PySide6/Qt6OpenGL.dll",
    "PySide6/Qt6Qml*.dll", "PySide6/Qt6Quick.dll",       # QML/Quick stack
    "PySide6/Qt6Pdf.dll", "PySide6/plugins/imageformats/qpdf.dll",
    "PySide6/Qt6VirtualKeyboard.dll",
    "PySide6/plugins/platforminputcontexts/qtvirtualkeyboardplugin.dll",
    "PySide6/Qt6Network.dll", "PySide6/QtNetwork.pyd",   # updates use urllib, not QtNetwork
    "PySide6/plugins/networkinformation", "PySide6/plugins/tls",
    "PySide6/plugins/platforms/qdirect2d.dll",
    "PySide6/plugins/imageformats/qgif.dll", "PySide6/plugins/imageformats/qicns.dll",
    "PySide6/plugins/imageformats/qtga.dll", "PySide6/plugins/imageformats/qtiff.dll",
    "PySide6/plugins/imageformats/qwbmp.dll", "PySide6/plugins/imageformats/qwebp.dll",
]


def prune(app_dir: Path) -> None:
    internal = app_dir / "_internal"
    freed = 0
    for pattern in PRUNE:
        for p in internal.glob(pattern):
            if p.is_dir():
                freed += sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
                shutil.rmtree(p)
            else:
                freed += p.stat().st_size
                p.unlink()
    print(f"+ pruned unused Qt pieces: {freed / 1e6:.1f} MB")


def main() -> int:
    icon = ROOT / "assets" / "icon.ico"
    gui_icon = ROOT / "src" / "mediarenamer" / "gui" / "icon.ico"
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--windowed",
        "--name", "MediaRenamer", "--collect-submodules", "mediarenamer",
        "--icon", str(icon),
        "--add-data", f"{gui_icon};mediarenamer/gui",
        "-p", "src", "--specpath", "build_spec", "tools/entry_gui.py")

    app_dir = ROOT / "dist" / "MediaRenamer"
    prune(app_dir)
    app_zip = ROOT / "build" / "app.zip"
    app_zip.parent.mkdir(exist_ok=True)
    print("+ zipping", app_dir)
    with zipfile.ZipFile(app_zip, "w", zipfile.ZIP_DEFLATED) as z:
        for p in app_dir.rglob("*"):
            z.write(p, Path("MediaRenamer") / p.relative_to(app_dir))

    ver_file = ROOT / "build" / "VERSION"
    ver_file.write_text(__version__)

    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile",
        "--name", "MediaRenamer-Setup", "--uac-admin", "--icon", str(icon),
        "--add-data", f"{app_zip};.", "--add-data", f"{ver_file};.",
        "--specpath", "build_spec", "tools/installer_stub.py")

    setup = ROOT / "dist" / "MediaRenamer-Setup.exe"
    print(f"done: {setup} ({setup.stat().st_size / 1e6:.1f} MB), version {__version__}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
