# Linux iCloud Drive

**Version 0.1.2 (2026-12-29)**

Created by: JGu. Created with the help of Claude (Anthropic).

An unofficial, view-only iCloud Drive folder for Ubuntu GNOME. Your files appear in `~/iCloud Drive` in Files;
a file is downloaded when you open or copy it.

Part of the **JGu Linux Apps** series; it completes the Linux iCloud apps:
[Photos](https://github.com/jgu-linux-apps/linux-icloud-photos),
[Mail](https://github.com/jgu-linux-apps/linux-icloud-mail),
[Calendar](https://github.com/jgu-linux-apps/linux-icloud-calendar),
[Notes](https://github.com/jgu-linux-apps/linux-icloud-notes) and
[Hub](https://github.com/jgu-linux-apps/linux-icloud-hub).

![Linux iCloud Drive, light and dark](mockups/screenshots/linux-icloud-drive.png)

Not affiliated with, endorsed by or sponsored by Apple Inc. "iCloud" is a trademark of Apple Inc. The app relies on the
unofficial `pyicloud` library, so Apple may break it at any time. Use at your own risk.

## Features

- iCloud Drive as a normal folder in Files and in open/save dialogs
- View only, enforced twice: the folder refuses every change, and outside of sign-in the app sends Apple only requests
  from a short list that reads data
- Browsing downloads nothing; downloaded files are kept up to a size limit (5 GB by default)
- Works with the last seen file list and downloaded files when the connection drops
- Small settings window and a tray menu, light and dark, Polish and English
- Never mounts over a folder that contains files

## Install

Download `linux-icloud-drive_<version>_all.deb` from the
[latest release](https://github.com/jgu-linux-apps/linux-icloud-drive/releases/latest), then:

```sh
sudo apt install ./linux-icloud-drive_<version>_all.deb
```

- Developed and tested on Ubuntu 26.10 with GNOME. The package needs libadwaita 1.6 or newer; other systems are not tested.
- The installation needs the internet: the `pyicloud` library is installed from PyPI into `/opt/linux-icloud-drive/venv`.
- Updating: quit the app from its tray menu, install the new package, start the app again.
- Removing: `sudo apt remove linux-icloud-drive`. Nothing in iCloud is touched.

## Sign-in

- Apple ID, password and the code from your iPhone. App-specific passwords are not accepted by Apple here.
- If Linux iCloud Photos is signed in on this computer, one click reuses its session: no password, no code.
- The password is sent only when you click *Sign in*, once per click. After two rejected sign-ins the app warns you and asks
  before it tries again, so that Apple does not lock the account by accident.
- The password can be kept in the system keyring. The session is stored in `~/.config/linux-icloud-drive/session`
  and is readable only by you.
- With Advanced Data Protection, "Access iCloud Data on the Web" must be on (not tested yet).

## Limits of this version

- No uploading, renaming or deleting; no "keep offline"
- Shared folders are not tested
- Changes made on other devices show up after about a minute, or after *Refresh file list* in the tray menu
- A large file starts playing before it is complete, but jumping ahead waits for the download
- A preview (space bar in Files) downloads the file; closing it early drops the unfinished download
- Apple sometimes rejects a correct password. If it works on icloud.com, wait a while before trying again

## Build and test

```sh
src/build_deb.sh              # dist/linux-icloud-drive_<version>_all.deb
src/tests/run_core.sh         # folder and cache, fictional data
src/tests/run_core.sh tests.test_service
src/tests/run_ui.sh OUT_DIR light main
```

The tests expect the package to be installed: they use its Python environment.

## Version history

- **0.1.2 (2026-12-29)**: first public release; new README, no changes in the app
- **0.1.1 (2026-12-24)**: sign-in through Linux iCloud Photos, clearer messages when Apple rejects a sign-in
- **0.1.0 (2026-12-24)**: first test version

## License

Freeware, no modifications: see [LICENSE](LICENSE).
