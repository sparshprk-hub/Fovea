"""Cross-platform shortcut / LaunchAgent management and multi-size .ico export."""

from __future__ import annotations

import logging
import os
import plistlib
import struct
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QPixmap

from config import get_asset_path, is_frozen

logger = logging.getLogger("focus_timer.shortcuts")

ICO_SIZES: tuple[int, ...] = (16, 24, 32, 48, 64, 256)
SHORTCUT_FILENAME = "Fovea.lnk"
MACOS_LAUNCH_LABEL = "com.fovea.app"


def encode_png_ico(sized_pngs: list[tuple[int, bytes]]) -> bytes:
    """Pack multiple (size, PNG bytes) frames into a Windows .ico binary."""
    count = len(sized_pngs)
    header = struct.pack("<HHH", 0, 1, count)
    offset = 6 + 16 * count
    directory = bytearray()
    payload = bytearray()

    for size, png_bytes in sized_pngs:
        dim = 0 if size >= 256 else int(size)
        directory.extend(
            struct.pack(
                "<BBBBHHII",
                dim,
                dim,
                0,
                0,
                1,
                32,
                len(png_bytes),
                offset,
            )
        )
        payload.extend(png_bytes)
        offset += len(png_bytes)

    return bytes(header) + bytes(directory) + bytes(payload)


def pixmap_to_png_bytes(pixmap: QPixmap) -> bytes:
    """Serialize a QPixmap into PNG bytes in memory."""
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    ok = pixmap.save(buf, "PNG")
    buf.close()
    if not ok:
        raise RuntimeError("Failed to encode QPixmap to PNG")
    return bytes(buf.data())


def export_ico_from_renderer(output_path: Path, render_pixmap_fn) -> Path:
    """Render all ICO_SIZES using `render_pixmap_fn(size)` and write a multi-size .ico."""
    sized_pngs: list[tuple[int, bytes]] = []
    for size in ICO_SIZES:
        pm = render_pixmap_fn(size)
        if pm.isNull():
            raise RuntimeError(f"Rendered null QPixmap for size {size}")
        sized_pngs.append((size, pixmap_to_png_bytes(pm)))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(encode_png_ico(sized_pngs))
    logger.info("Exported multi-size icon to %s", output_path)
    return output_path


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def get_desktop_dir() -> Path:
    """Resolve the user's Windows Desktop directory (supports OneDrive redirection)."""
    if sys.platform == "win32":
        try:
            res = subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    "[Environment]::GetFolderPath('Desktop')",
                ],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            out = res.stdout.strip()
            if res.returncode == 0 and out:
                return Path(out)
        except Exception:
            pass
    return Path.home() / "Desktop"


def get_start_menu_programs_dir() -> Path:
    """Return the current user's Start Menu Programs directory."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    return Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def startup_shortcut_path() -> Path:
    """Return the Windows Startup folder shortcut path for Focus Timer."""
    return get_start_menu_programs_dir() / "Startup" / SHORTCUT_FILENAME


def macos_launch_agent_path(home: Path | None = None) -> Path:
    """Return the macOS LaunchAgents plist path for Focus Timer."""
    base = Path.home() if home is None else Path(home)
    return base / "Library" / "LaunchAgents" / f"{MACOS_LAUNCH_LABEL}.plist"


def is_startup_enabled() -> bool:
    """Return True if login auto-start is configured for the current platform."""
    try:
        if sys.platform == "darwin":
            return macos_launch_agent_path().exists()
        if sys.platform == "win32":
            return startup_shortcut_path().exists()
        return False
    except OSError as exc:
        logger.debug("Could not check startup state (%s); assuming disabled.", exc)
        return False


def resolve_launch_targets(project_root: Path) -> tuple[Path, str, Path, Path]:
    """Return (target_exe, arguments, working_dir, icon_path) for Windows shortcuts."""
    if is_frozen():
        exe = Path(sys.executable).resolve()
        bundled_ico = get_asset_path("assets/fovea.ico", project_root)
        icon_path = bundled_ico if bundled_ico.exists() else exe
        return exe, "", exe.parent, icon_path

    venv_pythonw = project_root / ".venv" / "Scripts" / "pythonw.exe"
    target = venv_pythonw if venv_pythonw.exists() else Path(sys.executable)
    main_py = (project_root / "main.py").resolve()
    icon_ico = get_asset_path("assets/fovea.ico", project_root)
    return target.resolve(), f'"{main_py}"', project_root.resolve(), icon_ico


def create_windows_shortcut(
    shortcut_path: Path,
    target_exe: Path,
    arguments: str,
    working_dir: Path,
    icon_path: Path,
    description: str = "Fovea",
) -> None:
    """Create or update a Windows .lnk shortcut using PowerShell WScript.Shell COM."""
    shortcut_path.parent.mkdir(parents=True, exist_ok=True)
    ps_script = "\n".join(
        [
            "$ErrorActionPreference = 'Stop'",
            "$ws = New-Object -ComObject WScript.Shell",
            f"$sc = $ws.CreateShortcut({_ps_quote(str(shortcut_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            f"$sc.Arguments = {_ps_quote(arguments)}",
            f"$sc.WorkingDirectory = {_ps_quote(str(working_dir))}",
            f"$sc.IconLocation = {_ps_quote(str(icon_path))}",
            f"$sc.Description = {_ps_quote(description)}",
            "$sc.Save()",
        ]
    )
    res = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"Failed to create shortcut {shortcut_path}: {res.stderr.strip() or res.stdout.strip()}"
        )
    logger.info("Created shortcut: %s", shortcut_path)


def remove_file_if_exists(path: Path) -> bool:
    """Remove a shortcut/plist file if present."""
    if path.exists():
        path.unlink()
        logger.info("Removed startup entry: %s", path)
        return True
    return False


def build_macos_launch_agent_plist(
    project_root: Path,
    *,
    frozen: bool | None = None,
    executable: Path | None = None,
) -> bytes:
    """Build XML plist bytes for macOS LaunchAgents."""
    use_frozen = is_frozen() if frozen is None else frozen
    exe = Path(sys.executable if executable is None else executable).resolve()
    if use_frozen:
        program_args = [str(exe)]
    else:
        program_args = [str(exe), str((project_root / "main.py").resolve())]

    payload = {
        "Label": MACOS_LAUNCH_LABEL,
        "ProgramArguments": program_args,
        "RunAtLoad": True,
        "KeepAlive": False,
    }
    return plistlib.dumps(payload, fmt=plistlib.FMT_XML)


def set_startup_enabled(enabled: bool, project_root: Path) -> bool:
    """Create or remove the login auto-start entry for the current platform."""
    if sys.platform == "darwin":
        plist_path = macos_launch_agent_path()
        if enabled:
            plist_path.parent.mkdir(parents=True, exist_ok=True)
            plist_path.write_bytes(build_macos_launch_agent_plist(project_root))
            logger.info("Created macOS LaunchAgent: %s", plist_path)
            return True
        remove_file_if_exists(plist_path)
        return False

    if sys.platform == "win32":
        lnk = startup_shortcut_path()
        if enabled:
            target_exe, arguments, working_dir, icon_ico = resolve_launch_targets(project_root)
            create_windows_shortcut(
                shortcut_path=lnk,
                target_exe=target_exe,
                arguments=arguments,
                working_dir=working_dir,
                icon_path=icon_ico,
            )
            return True
        remove_file_if_exists(lnk)
        return False

    return False
