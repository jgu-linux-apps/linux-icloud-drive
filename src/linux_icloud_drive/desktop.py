"""Desktop integration: icons and autostart."""
import os
import pathlib

from . import APP_ID, APP_NAME, BIN_NAME

_SYSTEM = pathlib.Path("/usr/share") / BIN_NAME / "icons"
ICON_DIR = str(_SYSTEM if _SYSTEM.is_dir() else pathlib.Path(__file__).resolve().parent.parent / "data" / "icons")
TRAY_ICON = "linux-icloud-drive-panel-symbolic"


def autostart_file():
    return pathlib.Path(os.environ.get("XDG_CONFIG_HOME") or pathlib.Path.home() / ".config") / "autostart" / f"{APP_ID}.desktop"


def set_autostart(on):
    path = autostart_file()
    if not on:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"[Desktop Entry]\nType=Application\nName={APP_NAME}\nExec={BIN_NAME} --background\n"
                    f"Icon={APP_ID}\nX-GNOME-Autostart-enabled=true\n", encoding="utf-8")
