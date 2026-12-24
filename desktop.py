#!/usr/bin/env python3
"""Entry point of the program.

It runs as two processes.  The background process fetches messages and shows
the tray icon for as long as the user is signed in to Windows.  The window is a
process of its own that only exists while it is open, because the web view
behind it needs many times the memory of everything else.
"""

from __future__ import annotations

import argparse
import os
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="启动 sakamichimsg 桌面程序")
    parser.add_argument("--port", type=int, help="本地服务的端口")
    parser.add_argument("--minimized", action="store_true", help="启动后只显示托盘图标")
    # The background process starts its window this way.
    parser.add_argument("--window", metavar="URL", help=argparse.SUPPRESS)
    # Startup shortcuts made by versions before 1.0 still pass these two.
    parser.add_argument("--host", help=argparse.SUPPRESS)
    parser.add_argument("--watch", action="store_true", help=argparse.SUPPRESS)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):  # an output that cannot represent Chinese must not stop the start
            stream.reconfigure(errors="backslashreplace")
    # Each process loads only its own half of the program.
    if args.window:
        import main_window

        code = main_window.run(args.window)
        sys.stdout.flush()
        # The thread that waits for commands never ends by itself, and it would
        # keep the closed window and its memory in the process.
        os._exit(code)
    import data_ready

    if not data_ready.go_on(args.port, start_hidden=args.minimized or args.watch):
        return 0
    import desktop_common
    import mending
    from app_paths import DEFAULT_PORT

    # Loading the background process repairs damaged files.  It has to be able to say so,
    # and it must keep its hands off the files of a copy that is already running.
    desktop_common.redirect_output()
    mending.alone = not desktop_common.port_taken(args.port or DEFAULT_PORT)
    import background

    return background.run(args.port, start_hidden=args.minimized or args.watch)


if __name__ == "__main__":
    raise SystemExit(main())
