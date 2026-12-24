import logging
import sys


def main():
    # Our own messages only: pyicloud's debug output may contain account data.
    logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")
    logging.getLogger("linux_icloud_drive").setLevel(logging.INFO)
    logging.getLogger("pyicloud").setLevel(logging.CRITICAL)
    from .app import App
    return App().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
