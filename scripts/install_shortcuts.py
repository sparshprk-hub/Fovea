"""Generate assets/fovea.ico and install Desktop & Start Menu shortcuts."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication

from main import _paint_tray_pixmap
from shortcut_manager import (
    SHORTCUT_FILENAME,
    create_windows_shortcut,
    export_ico_from_renderer,
    get_desktop_dir,
    get_start_menu_programs_dir,
    remove_file_if_exists,
    resolve_launch_targets,
    startup_shortcut_path,
)
from timer_engine import TimerState


def ensure_app_ico(project_root: Path) -> Path:
    """Export the multi-size fovea.ico under assets/."""
    ico_path = project_root / "assets" / "fovea.ico"
    old_ico = project_root / "assets" / "focus_timer.ico"
    remove_file_if_exists(old_ico)

    app = QApplication.instance()
    created_app = False
    if app is None:
        app = QApplication([])
        created_app = True
    try:
        export_ico_from_renderer(
            ico_path,
            lambda size: _paint_tray_pixmap(size, TimerState.IDLE, final_two_minutes=False),
        )
    finally:
        if created_app:
            app.quit()
    return ico_path


def main() -> int:
    ico_path = ensure_app_ico(ROOT)
    target_exe, args, working_dir, _ = resolve_launch_targets(ROOT)

    desktop_dir = get_desktop_dir()
    programs_dir = get_start_menu_programs_dir()
    desktop_lnk = desktop_dir / SHORTCUT_FILENAME
    start_menu_lnk = programs_dir / SHORTCUT_FILENAME

    # Clean up legacy Focus Timer.lnk shortcuts if present
    remove_file_if_exists(desktop_dir / "Focus Timer.lnk")
    remove_file_if_exists(programs_dir / "Focus Timer.lnk")
    remove_file_if_exists(startup_shortcut_path().parent / "Focus Timer.lnk")

    create_windows_shortcut(
        shortcut_path=desktop_lnk,
        target_exe=target_exe,
        arguments=args,
        working_dir=working_dir,
        icon_path=ico_path,
        description="Fovea",
    )
    create_windows_shortcut(
        shortcut_path=start_menu_lnk,
        target_exe=target_exe,
        arguments=args,
        working_dir=working_dir,
        icon_path=ico_path,
        description="Fovea",
    )

    print(f"Icon:       {ico_path}")
    print(f"Target:     {target_exe} {args}")
    print(f"Desktop:    {desktop_lnk}")
    print(f"Start Menu: {start_menu_lnk}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
