"""Screenshots of the window with fictional data. Run through run_ui.sh only.
Usage: shots.py OUT_DIR light|dark signin|wrong|code|main|offline"""
import os
import pathlib
import sys
import tempfile

os.environ["GSETTINGS_BACKEND"] = "memory"
os.environ["LINUX_ICLOUD_DRIVE_DEMO"] = "1"
work = tempfile.mkdtemp(prefix="drive-shots-")
os.environ["XDG_CONFIG_HOME"], os.environ["XDG_CACHE_HOME"] = work + "/config", work + "/cache"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
OUT, SCHEME, PAGE = sys.argv[1:4]

import gi  # noqa: E402
gi.require_version("Graphene", "1.0")
from linux_icloud_drive import app as appmod, config, desktop, service  # noqa: E402
from gi.repository import Adw, GLib, Graphene, Gtk  # noqa: E402

config.DEFAULTS["folder"] = work + "/iCloud Drive"
desktop.set_autostart = lambda on: None


class NoKeyring:
    def get(self, a):
        return ""

    def set(self, a, p):
        return True

    def delete(self, a):
        pass


service.Keyring = NoKeyring
service.Service.photos_available = lambda self: True
Adw.init()
Adw.StyleManager.get_default().set_color_scheme(
    Adw.ColorScheme.FORCE_DARK if SCHEME == "dark" else Adw.ColorScheme.FORCE_LIGHT)
app = appmod.App()


WANT = {"signin": "signed-out", "wrong": "signed-out", "code": "code", "main": "connected", "offline": "connected"}
paintable = None
ticks = {"n": 0, "quiet": 0, "step": 0}


def snap():
    w = app.window
    width, height = w.get_width(), w.get_height()
    s = Gtk.Snapshot()
    paintable.snapshot(s, width, height)
    node = s.to_node()
    if node is None:
        w.queue_draw()
        return False
    path = f"{OUT}/{PAGE}-{SCHEME}.png"
    w.get_renderer().render_texture(node, Graphene.Rect().init(0, 0, width, height)).save_to_png(path)
    print("SHOT", path, width, height, app.service.state, [i[1] for i in app.tray.items], flush=True)
    return True


def tick():
    """Every 200 ms: press the next button when the app is ready for it, then take the picture."""
    global paintable
    ticks["n"] += 1
    w, s = app.window, app.service
    if ticks["n"] > 60:
        print("TIMEOUT", PAGE, SCHEME, s.state, s.problem, flush=True)
        app.quit()
        return False
    if paintable is None:
        paintable = Gtk.WidgetPaintable.new(w)
    if ticks["step"] == 0 and s.state == "signed-out" and w.get_mapped():
        ticks["step"] = 1
        if PAGE != "signin":
            w.apple_id.set_text("demo@example.com")
            w.password.set_text("zle" if PAGE == "wrong" else "demo")
            w.sign_in_button.emit("clicked")
        return True
    if ticks["step"] == 1 and PAGE in ("main", "offline") and s.state == "code" and w.stack.get_visible_child_name() == "code":
        ticks["step"] = 2
        w.code.set_text("123456")
        w.code_button.emit("clicked")
        return True
    if ticks["step"] and s.state == WANT[PAGE] and (PAGE != "wrong" or s.problem):
        ticks["quiet"] += 1
        if ticks["quiet"] == 2 and PAGE == "offline":
            s._set("offline")
            WANT[PAGE] = "offline"
        if PAGE in ("main", "offline"):
            w.folder.set_subtitle("~/iCloud Drive")
        if ticks["quiet"] > 5 and snap():
            app.quit()
            return False
    return True


GLib.timeout_add(200, tick)
sys.exit(app.run(["linux-icloud-drive"]))
