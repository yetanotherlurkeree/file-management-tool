import argparse
from pathlib import Path

from . import __version__
from .tui import MediaRenamerApp


def main() -> None:
    parser = argparse.ArgumentParser(description="Bulk rename photos and videos using camera metadata")
    parser.add_argument(
        "root",
        nargs="?",
        type=Path,
        default=Path.cwd(),
        help="Parent folder shown when the TUI opens",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    arguments = parser.parse_args()
    MediaRenamerApp(arguments.root).run()


if __name__ == "__main__":
    main()
