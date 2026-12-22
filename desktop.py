#!/usr/bin/env python3
"""Desktop entry point: native window, tray icon and the local service."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import threading
import traceback
from typing import Any
from urllib.request import ProxyHandler, Request, build_opener

import server
from app_paths import APP_NAME, DATA_ROOT, RESOURCE_ROOT


ICON_PATH = RESOURCE_ROOT / "assets" / "icon" / "sakamichimsg.ico"
LOG_LIMIT = 5 * 1024 * 1024
WEBVIEW2_MISSING = (
    "这台电脑缺少 Microsoft Edge WebView2 运行库，无法显示窗口。\n"
    "请从微软官网安装 “WebView2 Runtime (Evergreen)” 后重新启动。"
)


def redirect_output() -> None:
    """Send print() to a log file, since the packaged program has no console."""
    if sys.stdout is not None:
        return
    log_path = DATA_ROOT / "state" / "sakamichimsg.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if log_path.is_file() and log_path.stat().st_size > LOG_LIMIT:
        log_path.replace(log_path.with_suffix(".old.log"))
    stream = log_path.open("a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = stream


def show_error(message: str) -> None:
    print(message)
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(None, message, APP_NAME, 0x10)


def windows_is_shutting_down() -> bool:
    sm_shuttingdown = 0x2000
    return os.name == "nt" and bool(
        ctypes.windll.user32.GetSystemMetrics(sm_shuttingdown)
    )


def show_running_instance(url: str) -> bool:
    """Raise the window of an instance that already owns the port."""
    request = Request(
        url + "api/app/show",
        data=b"{}",
        headers={"Content-Type": "application/json"},
    )
    try:
        with build_opener(ProxyHandler({})).open(request, timeout=3) as response:
            return json.loads(response.read()).get("shown") is True
    except (OSError, ValueError, AttributeError):
        return False


class DesktopApi:
    """Functions the management page may call through window.pywebview.api."""

    def __init__(self, app: "DesktopApp") -> None:
        self._app = app

    def open_blog_studio(self) -> None:
        self._app.open_blog_studio()


class DesktopApp:
    def __init__(self, webview: Any, url: str, *, start_hidden: bool) -> None:
        self.webview = webview
        self.url = url
        self.quitting = False
        self.failed = False
        self.minimized = False
        self.close_hint_shown = False
        self.tray: Any = None
        self.studio: Any = None
        self.window = webview.create_window(
            APP_NAME,
            url,
            js_api=DesktopApi(self),
            width=1480,
            height=940,
            min_size=(760, 560),
            hidden=start_hidden,
            text_select=True,
        )
        self.window.events.initialized += self._on_initialized
        self.window.events.closing += self._on_closing
        self.window.events.minimized += lambda: self._set_minimized(True)
        self.window.events.restored += lambda: self._set_minimized(False)
        self.window.events.maximized += lambda: self._set_minimized(False)

    def run(self) -> None:
        self.webview.settings["ALLOW_DOWNLOADS"] = True
        self.webview.start(
            self._start_tray,
            private_mode=False,
            storage_path=str(DATA_ROOT / "state" / "webview"),
            icon=str(ICON_PATH),
        )
        if self.tray is not None:
            self.tray.stop()

    def _on_initialized(self, renderer: str) -> bool:
        # Without WebView2, pywebview would fall back to Internet Explorer.
        self.failed = renderer == "mshtml"
        return not self.failed

    def _start_tray(self) -> None:
        try:
            import pystray
            from PIL import Image

            self.tray = pystray.Icon(
                APP_NAME,
                Image.open(ICON_PATH),
                APP_NAME,
                pystray.Menu(
                    pystray.MenuItem("打开主窗口", self.show, default=True),
                    pystray.MenuItem("立即检查新消息", self.check_now),
                    pystray.Menu.SEPARATOR,
                    pystray.MenuItem("退出", self.quit),
                ),
            )
            # pystray's own threads inherit this flag; otherwise a tray problem
            # could keep an invisible process running after the user quits.
            threading.Thread(target=self.tray.run, daemon=True).start()
        except Exception as exc:
            # Without a tray icon, closing the window has to quit instead.
            self.tray = None
            print(f"托盘图标不可用：{exc}")
            self.show()

    def _on_closing(self) -> bool:
        if self.quitting or self.tray is None or windows_is_shutting_down():
            return True
        self.window.hide()
        if self.tray.HAS_NOTIFICATION and not self.close_hint_shown:
            self.close_hint_shown = True
            self.tray.notify("程序仍在后台抓取。右键托盘图标可以退出。", APP_NAME)
        return False

    def _set_minimized(self, value: bool) -> None:
        self.minimized = value

    def show(self) -> None:
        self.window.show()
        if self.minimized:
            self.window.restore()

    def check_now(self) -> None:
        watcher = server.get_background_watcher()
        watcher.start()
        watcher.trigger()

    def open_blog_studio(self) -> None:
        if self.studio is not None:
            self.studio.show()
            return
        self.studio = self.webview.create_window(
            f"{APP_NAME} · Blog 排版",
            self.url + "blog-studio/",
            width=1400,
            height=920,
            text_select=True,
        )
        self.studio.events.closed += self._on_studio_closed

    def _on_studio_closed(self) -> None:
        self.studio = None

    def quit(self) -> None:
        self.quitting = True
        for window in list(self.webview.windows):
            window.destroy()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="启动 sakamichimsg 桌面程序")
    parser.add_argument("--port", type=int, default=server.DEFAULT_PORT)
    parser.add_argument("--minimized", action="store_true", help="启动后只显示托盘图标")
    # Startup shortcuts made by versions before 1.0 still pass these two.
    parser.add_argument("--host", help=argparse.SUPPRESS)
    parser.add_argument("--watch", action="store_true", help=argparse.SUPPRESS)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    service = server.LocalService(port=args.port)
    if show_running_instance(service.url):
        return 0
    redirect_output()
    try:
        import webview

        service.start(watch=True)
    except (ImportError, server.ServiceStartError) as exc:
        show_error(str(exc))
        return 2
    try:
        app = DesktopApp(webview, service.url, start_hidden=args.minimized or args.watch)
        server.SHOW_WINDOW = app.show
        app.run()
    except Exception as exc:
        traceback.print_exc()
        show_error(f"无法显示主窗口：{exc}")
        return 2
    finally:
        server.SHOW_WINDOW = None
        service.stop()
    if app.failed:
        show_error(WEBVIEW2_MISSING)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
