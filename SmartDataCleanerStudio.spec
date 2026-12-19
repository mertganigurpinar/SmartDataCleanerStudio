# -*- mode: python ; coding: utf-8 -*-
import argparse
from importlib.metadata import distributions
from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_submodules

parser = argparse.ArgumentParser()
mode = parser.add_mutually_exclusive_group()
mode.add_argument('--portable', action='store_true')
mode.add_argument('--both', action='store_true')
options = parser.parse_args()


def dependency_notices():
    notices = []
    license_prefixes = ("license", "licence", "copying", "copyright", "notice", "third_party")
    for distribution in distributions():
        folder = Path("licenses") / f"{distribution.metadata['Name']}-{distribution.version}"
        for entry in distribution.files or ():
            if ".." in entry.parts or entry.is_absolute():
                continue
            in_license_folder = any(part.lower() in ("licenses", "license") for part in entry.parts[:-1])
            if not in_license_folder and not entry.name.lower().startswith(license_prefixes):
                continue
            path = distribution.locate_file(entry)
            if path.is_file():
                notices.append((str(path), str(folder / entry.parent)))

    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if not python_license.is_file():
        raise FileNotFoundError(f"CPython license text is missing: {python_license}")
    notices.append((str(python_license), f"licenses/CPython-{sys.version.split()[0]}"))
    return notices


hiddenimports = ['scipy._lib.messagestream', 'openpyxl.cell._writer', 'xlrd']
hiddenimports += collect_submodules('sklearn.impute')


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('assets', 'assets'),
        ('sample_data.csv', '.'),
        ('workspace_examples', 'workspace_examples'),
        ('core/structured_source.py', 'core'),
        ('core/mysql_dump.py', 'core'),
        ('LICENSE', '.'),
        ('THIRD_PARTY_NOTICES.md', '.'),
        ('requirements.txt', 'licenses'),
        ('requirements-build.txt', 'licenses'),
    ] + dependency_notices(),
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'pytest', 'IPython', 'notebook', 'torch', 'tensorflow', 'cv2', 'PyQt5', 'PySide6'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

def make_executable(portable, name):
    return EXE(
        pyz,
        a.scripts,
        a.binaries if portable else [],
        a.datas if portable else [],
        exclude_binaries=not portable,
        name=name,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=True,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=['assets/app_icon.ico'],
    )


if not options.portable:
    coll = COLLECT(
        make_executable(False, 'SmartDataCleanerStudio'),
        a.binaries,
        a.datas,
        strip=False,
        upx=True,
        upx_exclude=[],
        name='SmartDataCleanerStudio',
    )

if options.portable or options.both:
    portable_exe = make_executable(True, 'SmartDataCleanerStudio-Portable')
