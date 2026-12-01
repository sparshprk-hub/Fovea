"""Build standalone Fovea.exe bundle and Fovea-Windows.zip via PyInstaller."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def ensure_pyinstaller() -> None:
    """Install PyInstaller into the active environment if missing."""
    if importlib.util.find_spec("PyInstaller") is not None:
        return
    print("PyInstaller not found; installing into active environment...")
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "pyinstaller"],
        cwd=str(ROOT),
        check=True,
    )


def ensure_icon() -> Path:
    """Ensure assets/fovea.ico exists before bundling."""
    ico_path = ROOT / "assets" / "fovea.ico"
    if ico_path.exists():
        return ico_path
    from scripts.install_shortcuts import ensure_app_ico

    return ensure_app_ico(ROOT)


def zip_directory(source_dir: Path, zip_path: Path) -> Path:
    """Zip source_dir so the archive contains a top-level folder matching source_dir.name."""
    if zip_path.exists():
        zip_path.unlink()
    parent = source_dir.parent
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(source_dir.rglob("*")):
            if file_path.is_file():
                arcname = file_path.relative_to(parent)
                zf.write(file_path, arcname=str(arcname))
    return zip_path


def _cleanup_legacy_artifacts(dist_dir: Path) -> None:
    legacy_dir = dist_dir / "FocusTimer"
    if legacy_dir.exists():
        shutil.rmtree(legacy_dir, ignore_errors=True)
    for legacy_file in (dist_dir / "FocusTimer-Windows.zip", ROOT / "FocusTimer.spec"):
        if legacy_file.exists():
            legacy_file.unlink()


def main() -> int:
    ensure_pyinstaller()
    ico_path = ensure_icon()

    dist_dir = ROOT / "dist"
    _cleanup_legacy_artifacts(dist_dir)
    bundle_dir = dist_dir / "Fovea"
    zip_path = dist_dir / "Fovea-Windows.zip"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--noconsole",
        "--onedir",
        "--name",
        "Fovea",
        "--icon",
        str(ico_path),
        "--add-data",
        f"{ico_path}{os.pathsep}assets",
        "--hidden-import",
        "PySide6.QtNetwork",
        "--hidden-import",
        "PySide6.QtMultimedia",
    ]

    if sys.platform == "win32":
        for mod in ("win32gui", "win32api", "win32con", "win32process", "win32timezone"):
            cmd.extend(["--hidden-import", mod])

    cmd.append(str(ROOT / "main.py"))

    print("Running:", " ".join(cmd))
    subprocess.run(cmd, cwd=str(ROOT), check=True)

    exe_path = bundle_dir / ("Fovea.exe" if sys.platform == "win32" else "Fovea")
    if not exe_path.exists():
        raise FileNotFoundError(f"Expected built executable not found: {exe_path}")

    zip_directory(bundle_dir, zip_path)
    if not zip_path.exists():
        raise FileNotFoundError(f"Expected zip archive not found: {zip_path}")

    print(f"Built executable: {exe_path}")
    print(f"Built archive:    {zip_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
