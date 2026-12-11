"""Entry point for `python -m sudoclean` and `sudoclean` CLI/GUI."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .discovery import discover_all_apps
from .models import format_size


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sudoclean",
        description="Lightweight Linux application uninstaller & leftover sweeper (RPM, DEB, Pacman/AUR, Snap, Flatpak, AppImage, Web Apps).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--list",
        action="store_true",
        help="Print discovered installed apps to stdout instead of opening the GUI.",
    )
    parser.add_argument(
        "--include-cli",
        action="store_true",
        help="Include user-installed CLI packages and low-level dependencies with --list.",
    )
    parser.add_argument(
        "--include-unsafe",
        action="store_true",
        help="Include protected core / unsafe-to-uninstall packages with --list.",
    )
    args = parser.parse_args(argv)

    if args.list:
        apps = discover_all_apps(include_unsafe=args.include_unsafe)
        for app in apps:
            if app.is_cli_or_advanced and not args.include_cli:
                continue
            status = "UNSAFE" if app.is_unsafe else "SAFE"
            print(f"{app.name}\t{app.origin_label}\t{status}\t{app.version}\t{format_size(app.size_bytes)}\t{app.package_id}")
        return 0

    from .ui import run_gui

    return run_gui()


if __name__ == "__main__":
    sys.exit(main())
