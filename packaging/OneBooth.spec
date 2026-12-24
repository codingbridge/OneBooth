# PyInstaller spec for OneBooth. Build with packaging\build.ps1.
#
# One-folder build: dist\OneBooth\OneBooth.exe plus an _internal folder.
# The Drive download re-launches OneBooth.exe with --download-ppt, which
# starts much faster from a one-folder build than from a one-file build.

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent

hiddenimports = (
    collect_submodules("uvicorn")  # uvicorn picks its loop/protocol modules at runtime
    + [
        "app.services.ppt_download",
        "pythoncom",
        "pywintypes",
        "win32com.client",
        "pygetwindow",
        "pyautogui",
    ]
)

a = Analysis(
    [str(ROOT / "run.py")],
    pathex=[str(ROOT)],
    datas=[
        (str(ROOT / "app" / "templates"), "app/templates"),
        (str(ROOT / "app" / "static"), "app/static"),
        (str(ROOT / "hymn"), "hymn"),
    ],
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "IPython", "matplotlib", "numpy.tests"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="OneBooth",
    console=True,  # the console window shows the PIN, the LAN address and the log
    upx=False,
    version=str(ROOT / "packaging" / "version_info.txt"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name="OneBooth",
    upx=False,
)
