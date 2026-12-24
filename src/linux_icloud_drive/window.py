"""The small window: sign-in, code and settings."""
import math
import pathlib
import time

from gi.repository import Adw, Gio, GLib, Gtk

from . import APP_ID, APP_NAME, desktop
from .i18n import _

CSS = """
.drive-page { padding: 18px; }
.drive-state { font-weight: 700; }
.drive-problem { color: @error_color; }
"""


def human(size):
    return GLib.format_size_full(size, GLib.FormatSizeFlags.IEC_UNITS).replace("GiB", "GB").replace("MiB", "MB").replace("KiB", "KB")


def problem_text(service):
    return {
        "expired": _("Please sign in again: the previous session has expired."),
        "wrong-password": _("Apple rejected the sign-in. Usually this means a typo in the Apple ID or password: check them with the eye button."),
        "pause": _("Apple rejected the sign-in twice. More tries could lock the account, so it is better to wait %d min.") % math.ceil(service.pause_left() / 60),
        "photos-expired": _("The sign-in of Linux iCloud Photos is no longer valid. Sign in there first, or use the password here."),
        "locked": _("Apple has locked the account. Unlock it at iforgot.apple.com."),
        "unavailable": _("Apple is not answering right now. The password was not rejected. Try again later."),
        "sign-in-failed": _("The sign-in did not finish. Try again later."),
        "wrong-code": _("Wrong code. Check it and type it again."),
        "not-empty": _("The folder already contains files. Move them elsewhere or choose another place."),
        "busy": _("Another drive is connected in this folder. Choose another place."),
        "mount": _("The folder could not be connected."),
        "drive": _("iCloud Drive could not be opened."),
        "unexpected": _("Unexpected error. Try connecting again."),
    }.get(service.problem, "")


class Window(Adw.ApplicationWindow):
    def __init__(self, app, service):
        super().__init__(application=app, title=APP_NAME, default_width=430, resizable=False)
        self.service, self.app = service, app
        self.set_icon_name(APP_ID)
        header = Adw.HeaderBar()
        menu = Gio.Menu()
        menu.append(_("Aurora look"), "app.aurora")
        menu.append(_("About"), "app.about")
        menu.append(_("Quit (disconnects the folder)"), "app.quit")
        header.pack_start(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text=_("Main menu")))
        self.stack = Gtk.Stack(vhomogeneous=False)
        for name, page in (("sign-in", self._sign_in_page()), ("code", self._code_page()), ("main", self._main_page())):
            self.stack.add_named(page, name)
        view = Adw.ToolbarView(content=Adw.Clamp(child=self.stack, maximum_size=430, tightening_threshold=430))
        view.add_top_bar(header)
        self.set_content(view)
        self.icons = []
        self.connect("close-request", lambda *_a: (self.set_visible(False), True)[1])
        self.connect("notify::visible", lambda *_a: self.update())
        self.update()

    # ---------------------------------------------------------------- pages
    @staticmethod
    def _page():
        return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, css_classes=["drive-page"])

    @staticmethod
    def _label(text="", *classes):
        return Gtk.Label(label=text, wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=42, css_classes=list(classes))

    @staticmethod
    def _group(*rows):
        box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        for row in rows:
            box.append(row)
        return box

    def _sign_in_page(self):
        page = self._page()
        self.sign_in_icon = Gtk.Image(pixel_size=84)
        self.apple_id = Adw.EntryRow(title=_("Apple ID"), input_purpose=Gtk.InputPurpose.EMAIL)
        self.password = Adw.PasswordEntryRow(title=_("Password"))
        self.remember = Adw.SwitchRow(title=_("Remember the password in the system keyring"), active=True)
        self.sign_in_problem = self._label("", "drive-problem")
        self.sign_in_button = Gtk.Button(label=_("Sign in"), css_classes=["suggested-action", "pill"])
        self.sign_in_button.connect("clicked", self._sign_in)
        self.password.connect("entry-activated", self._sign_in)
        self.photos_button = Gtk.Button(label=_("Use the sign-in from Linux iCloud Photos"), css_classes=["pill"],
                                        tooltip_text=_("No password or code needed. The Photos app stays signed in."))
        self.photos_button.connect("clicked", lambda *_a: self.service.use_photos())
        for entry in (self.apple_id, self.password):
            entry.connect("changed", lambda *_a: self._sign_in_ready())
        for w in (self.sign_in_icon, self._label(_("Sign in with your Apple Account"), "title-3"), self.sign_in_problem,
                  self._group(self.apple_id, self.password, self.remember), self.sign_in_button, self.photos_button,
                  self._label(_("The password goes only to Apple. The app never sends it by itself, only when you click Sign in."), "dim-label", "caption")):
            page.append(w)
        return page

    def _code_page(self):
        page = self._page()
        self.code = Adw.EntryRow(title=_("6-digit code"), input_purpose=Gtk.InputPurpose.DIGITS)
        self.code_problem = self._label("", "drive-problem")
        self.code_button = Gtk.Button(label=_("Continue"), css_classes=["suggested-action", "pill"])
        self.code_button.connect("clicked", self._send_code)
        self.code.connect("entry-activated", self._send_code)
        self.code.connect("changed", lambda *_a: self.code_button.set_sensitive(self._code_ok()))
        cancel = Gtk.Button(label=_("Cancel"), css_classes=["pill"])
        cancel.connect("clicked", lambda *_a: self.service.cancel_code())
        for w in (self._label(_("Enter the code from your iPhone"), "title-3"),
                  self._label(_("Allow the sign-in on your iPhone first, then type the code it shows."), "dim-label"),
                  self.code_problem, self._group(self.code), self.code_button, cancel):
            page.append(w)
        return page

    def _main_page(self):
        page = self._page()
        self.state_icon = Gtk.Image(pixel_size=52)
        self.state_title = Gtk.Label(xalign=0, css_classes=["drive-state"])
        self.state_text = Gtk.Label(xalign=0, wrap=True, css_classes=["dim-label", "caption"])
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
        texts.append(self.state_title)
        texts.append(self.state_text)
        self.spinner = Adw.Spinner(visible=False)
        card = Gtk.Box(spacing=14, margin_top=12, margin_bottom=12, margin_start=14, margin_end=14)
        for w in (self.state_icon, texts, self.spinner):
            card.append(w)
        self.main_button = Gtk.Button(css_classes=["suggested-action", "pill"])
        self.main_button.connect("clicked", self._main_action)

        self.folder = Adw.ActionRow(title=_("Folder"), subtitle_lines=1)
        self.folder.add_suffix(self._row_button(_("Change…"), self._choose_folder))
        self.autostart = Adw.SwitchRow(title=_("Connect after logging in to the computer"))
        self.autostart.set_active(self.service.settings["autostart"])
        self.autostart.connect("notify::active", self._autostart)
        self.cache = Adw.ActionRow(title=_("Downloaded files"))
        self.cache.add_suffix(self._row_button(_("Clear"), lambda *_a: (self.service.cache.clear(), self.update())))
        self.limit = Adw.SpinRow.new_with_range(1, 100, 1)
        self.limit.set_title(_("Limit (GB)"))
        self.limit.set_value(self.service.settings["cache_gb"])
        self.limit.connect("notify::value", lambda row, _p: (self.service.set_cache_gb(row.get_value()), self.update()))
        self.account = Adw.ActionRow(title=_("Apple account"))
        self.account.add_suffix(self._row_button(_("Sign out"), self._sign_out))
        for w in (self._group(Gtk.ListBoxRow(child=card, activatable=False)), self.main_button,
                  self._group(self.folder, self.autostart, self.cache, self.limit), self._group(self.account)):
            page.append(w)
        return page

    @staticmethod
    def _row_button(text, action):
        button = Gtk.Button(label=text, valign=Gtk.Align.CENTER)
        button.connect("clicked", action)
        return button

    # ---------------------------------------------------------------- actions
    def _sign_in_ready(self):
        ready = "@" in self.apple_id.get_text() and bool(self.password.get_text()) \
            and self.service.state != "connecting"
        self.sign_in_button.set_sensitive(ready)
        return ready

    def _sign_in(self, *_a):
        if not self._sign_in_ready():
            return
        entered = (self.apple_id.get_text(), self.password.get_text(), self.remember.get_active())
        if not self.service.pause_left():
            self.service.sign_in(*entered)
            return
        dialog = Adw.AlertDialog(heading=_("Try anyway?"), body=_(
            "Apple has just rejected two sign-ins. After several in a row it may lock the account until you unlock it at iforgot.apple.com."))
        dialog.add_response("cancel", _("Wait"))
        dialog.add_response("try", _("Try anyway"))
        dialog.set_response_appearance("try", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", lambda _d, answer: answer == "try" and self.service.sign_in(*entered, ignore_pause=True))
        dialog.present(self)

    def _code_ok(self):
        code = self.code.get_text().strip()
        return len(code) == 6 and code.isascii() and code.isdigit() and self.service.state == "code"

    def _send_code(self, *_a):
        if self._code_ok():
            self.service.send_code(self.code.get_text())
            self.code.set_text("")

    def _main_action(self, *_a):
        if self.service.state == "connected":
            self.app.open_folder()
        else:
            self.service.connect()

    def _autostart(self, row, _p):
        self.service.settings.set(autostart=row.get_active())
        desktop.set_autostart(row.get_active())

    def _choose_folder(self, *_a):
        dialog = Gtk.FileDialog(title=_("Choose where to put the “iCloud Drive” folder"))
        dialog.set_initial_folder(Gio.File.new_for_path(str(pathlib.Path(self.service.settings["folder"]).parent)))

        def chosen(dialog, result):
            try:
                path = dialog.select_folder_finish(result).get_path()
            except GLib.Error:
                return
            if path:
                self.service.set_folder(pathlib.Path(path) / "iCloud Drive")
        dialog.select_folder(self, None, chosen)

    def _sign_out(self, *_a):
        dialog = Adw.AlertDialog(heading=_("Sign out?"), body=_(
            "The folder will be disconnected, and the saved password and downloaded copies will be removed from this computer. "
            "Your files in iCloud stay as they are."))
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("out", _("Sign out"))
        dialog.set_response_appearance("out", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", lambda _d, answer: answer == "out" and (self.password.set_text(""), self.service.sign_out()))
        dialog.present(self)

    # ---------------------------------------------------------------- state
    def update(self):
        service, settings = self.service, self.service.settings
        icon = APP_ID + ("-dark" if Adw.StyleManager.get_default().get_dark() else "")
        self.sign_in_icon.set_from_icon_name(icon)
        self.state_icon.set_from_icon_name(icon)
        busy = service.state == "connecting"
        text = problem_text(service)
        current = self.stack.get_visible_child_name()
        page = {"signed-out": "sign-in", "code": "code"}.get(service.state, "main")
        if busy and not (service.mount or service.had_session()):
            page = current                              # stay on the form while Apple answers
        if page == "sign-in" and not self.apple_id.get_text() and settings["apple_id"]:
            self.apple_id.set_text(settings["apple_id"])
            self.password.set_text(service.keyring.get(settings["apple_id"]))
        if service.state == "connected":
            self.password.set_text("")
        self.stack.set_visible_child_name(page)
        for widget in (self.apple_id, self.password, self.remember, self.code):
            widget.set_sensitive(not busy)
        for label in (self.sign_in_problem, self.code_problem):
            label.set_text(text)
            label.set_visible(bool(text))
        self.photos_button.set_visible(service.photos_available())
        self.photos_button.set_sensitive(not busy)
        self._sign_in_ready()
        self.code_button.set_sensitive(self._code_ok())

        title, detail = {
            "connected": (_("Connected"), _("View only: nothing in iCloud will change")),
            "connecting": (_("Connecting…"), ""),
            "offline": (_("No connection to iCloud"), _("Trying again every minute")),
            "disconnected": (_("Disconnected"), text or _("The folder is empty until you connect")),
        }.get(service.state, (_("Something went wrong"), text))
        self.state_title.set_text(title)
        self.state_text.set_text(detail)
        self.state_text.set_visible(bool(detail))
        self.spinner.set_visible(busy)
        self.main_button.set_label(_("Open the iCloud Drive folder") if service.state == "connected" else _("Connect"))
        self.main_button.set_sensitive(not busy)
        home = str(pathlib.Path.home())
        folder = settings["folder"]
        self.folder.set_subtitle(GLib.markup_escape_text("~" + folder[len(home):] if folder.startswith(home + "/") else folder))
        self.cache.set_subtitle(_("%s of %d GB used") % (human(service.cache.used()), settings["cache_gb"]))
        if settings["via_photos"]:
            self.account.set_subtitle(_("Signed in through Linux iCloud Photos"))
        elif settings["signed_in_at"]:
            day = time.strftime("%d.%m.%Y", time.localtime(settings["signed_in_at"]))
            self.account.set_subtitle(_("Signed in on %s. Apple usually asks again after about 30 days.") % day)
