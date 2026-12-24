"""Application: window, tray icon and the background life of the folder."""
import logging
import os
import signal

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import APP_ID, APP_NAME, VERSION, desktop  # noqa: E402
from .aurora import AuroraTheme  # noqa: E402
from .config import Settings  # noqa: E402
from .i18n import _  # noqa: E402
from .service import Service, session_dir  # noqa: E402
from .tray import Tray  # noqa: E402
from .window import CSS, Window  # noqa: E402

log = logging.getLogger(__name__)


def make_client():
    if os.environ.get("LINUX_ICLOUD_DRIVE_DEMO"):
        from .demo import DemoClient
        return DemoClient()
    from .client import ICloudClient
    return ICloudClient(session_dir())


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.window = self.tray = self.service = None
        self._notified = False

    def do_startup(self):
        Adw.Application.do_startup(self)
        GLib.set_application_name(APP_NAME)
        Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(desktop.ICON_DIR)
        css = Gtk.CssProvider()
        css.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.settings = Settings()
        self.theme = AuroraTheme()
        self.theme.apply(self.settings["theme"])
        self.service = Service(self.settings, make_client(), lambda: GLib.idle_add(self._changed))
        for name, action in (("quit", self.quit_app), ("about", self._about)):
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", lambda _a, _p, run=action: run())
            self.add_action(a)
        aurora = Gio.SimpleAction.new_stateful("aurora", None, GLib.Variant("b", self.settings["theme"] == "aurora"))
        aurora.connect("change-state", self._set_aurora)
        self.add_action(aurora)
        self.set_accels_for_action("app.quit", ["<Control>q"])
        self.window = Window(self, self.service)
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_a: self.window.update())
        self.tray = Tray(APP_ID, APP_NAME, desktop.TRAY_ICON, self.show_window, self._tray_items())
        for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            GLib.unix_signal_add(GLib.PRIORITY_HIGH, number, lambda: (self.quit_app(), False)[1])
        self.hold()                                       # the folder lives as long as the app
        self.service.start()

    def do_command_line(self, command_line):
        if "--background" not in command_line.get_arguments():
            self.show_window()
        return 0

    def do_shutdown(self):
        self.service.close()
        Adw.Application.do_shutdown(self)

    # ---------------------------------------------------------------- actions
    def show_window(self):
        self.window.present()

    def quit_app(self):
        self.quit()

    def open_folder(self):
        Gio.Subprocess.new(["gio", "open", self.settings["folder"]], Gio.SubprocessFlags.STDERR_SILENCE)

    def _set_aurora(self, action, value):
        action.set_state(value)
        self.settings.set(theme="aurora" if value.get_boolean() else "system")
        self.theme.apply(self.settings["theme"])

    def _about(self):
        Adw.AboutDialog(application_name=APP_NAME, application_icon=APP_ID, version=VERSION, developer_name="JGu",
                        comments=_("Unofficial app, not affiliated with Apple Inc. View only."),
                        website="https://github.com/jgu-linux-apps/linux-icloud-drive").present(self.window)

    # ---------------------------------------------------------------- state
    def _tray_items(self):
        state = self.service.state
        text = {"connected": _("Connected, view only"), "connecting": _("Connecting…"), "offline": _("No connection to iCloud"),
                "disconnected": _("Disconnected"), "error": _("Something went wrong")}.get(state, _("Sign-in needed"))
        items = [(1, text, None, {"enabled": False}), (2, None, None)]
        if state == "connected":
            items += [(3, _("Open folder"), self.open_folder), (4, _("Refresh file list"), self.service.refresh),
                      (5, _("Disconnect"), self.service.disconnect)]
        elif state in ("disconnected", "offline", "error"):
            items += [(6, _("Connect"), self.service.connect)]
        else:
            items += [(7, _("Sign in"), self.show_window, {"enabled": state != "connecting"})]
        return items + [(8, None, None), (9, _("Settings…"), self.show_window), (10, _("Quit"), self.quit_app)]

    def _changed(self):
        if self.tray is None:
            return False
        self.window.update()
        self.tray.set_items(self._tray_items())
        expired = self.service.state == "signed-out" and self.service.problem == "expired"
        if expired and not self._notified and not self.window.is_visible():
            note = Gio.Notification.new(_("iCloud Drive: please sign in again"))
            note.set_body(_("Apple ended the session. The folder will work again after you sign in."))
            self.send_notification("expired", note)
        elif not expired:
            self.withdraw_notification("expired")
        self._notified = expired
        return False
