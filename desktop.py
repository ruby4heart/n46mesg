#!/usr/bin/env python3
"""Desktop entry point: native window, tray icon and the local service."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import threading
import traceback
from pathlib import Path
from typing import Any
from urllib.request import ProxyHandler, Request, build_opener

import server
from app_paths import APP_NAME, DATA_ROOT, RESOURCE_ROOT


SHELL_COLOR = "#4b1a5c"  # shown until the page has painted its own background
ICON_PATH = RESOURCE_ROOT / "assets" / "icon" / "sakamichimsg.ico"
LOG_LIMIT = 5 * 1024 * 1024
# Microsoft's permanent link to the small installer of the current runtime.
WEBVIEW2_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
WEBVIEW2_MISSING = (
    "这台电脑缺少微软的 WebView2 运行库，暂时无法显示窗口。\n\n"
    "点“确定”从微软官网下载安装程序，装好后重新打开本程序即可。"
)


def redirect_output() -> None:
    """Send print() to a log file, since the packaged program has no console.

    A program that starts it may still pass on an output of its own, which
    often cannot represent Chinese text.
    """
    if sys.stdout is not None and not getattr(sys, "frozen", False):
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


def offer_webview2() -> None:
    print("缺少 WebView2 运行库")
    ok_cancel_warning, ok = 0x31, 1
    if ctypes.windll.user32.MessageBoxW(None, WEBVIEW2_MISSING, APP_NAME, ok_cancel_warning) == ok:
        os.startfile(WEBVIEW2_URL)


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


def notification_text(messages: list[dict[str, Any]]) -> str:
    """One line for the newest of the messages that just arrived."""
    newest = messages[-1]
    translation = str(newest.get("translation_zh") or "").strip()
    text = translation or str(newest.get("text") or "").strip()
    # The site fills in the subscriber's nickname at this mark.
    text = text.replace("%%%", "你" if translation else "あなた")
    text = " ".join(text.split()) or "发来了照片、视频或语音"
    if len(text) > 120:
        text = text[:119] + "…"
    return f"{len(messages)} 条新消息：{text}" if len(messages) > 1 else text


class DesktopApi:
    """Functions the page may call through window.pywebview.api."""

    def __init__(self, app: "DesktopApp") -> None:
        self._app = app

    def frame(self) -> dict[str, bool] | None:
        """State of the frame, or None when the system draws the title bar."""
        frame = self._app.frame
        return {"maximized": frame.maximized} if frame else None

    def start_move(self, resize: bool = False) -> None:
        self._app.frame.start_move(resize=bool(resize))

    def minimize(self) -> None:
        self._app.frame.minimize()

    def toggle_maximize(self) -> None:
        self._app.frame.toggle_maximize()

    def close(self) -> None:
        self._app.frame.close()

    def open_data_folder(self) -> None:
        if os.name == "nt":
            os.startfile(DATA_ROOT)

    def show_saved_file(self) -> None:
        if os.name == "nt" and self._app.saved_file:
            # Explorer only understands this exact form, with quotes around the path.
            subprocess.Popen(f'explorer /select,"{self._app.saved_file}"')


def load_placement() -> dict[str, Any]:
    """Position of the window when the program was last used, if known."""
    try:
        saved = json.loads((DATA_ROOT / "state" / "window.json").read_text(encoding="utf-8"))
        left, top, right, bottom = (int(edge) for edge in saved["bounds"])
        return {"bounds": [left, top, right, bottom], "maximized": saved["maximized"] is True}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


class DesktopApp:
    def __init__(self, webview: Any, url: str, *, start_hidden: bool) -> None:
        self.webview = webview
        self.url = url
        self.quitting = False
        self.failed = False
        self.minimized = False
        self.close_hint_shown = False
        self.tray: Any = None
        self.frame: Any = None
        self.saved_file: Path | None = None
        self.placement = load_placement()
        self.window = webview.create_window(
            APP_NAME,
            url,
            js_api=DesktopApi(self),
            width=1240,
            height=820,
            min_size=(960, 560),
            hidden=start_hidden,
            maximized=self.placement.get("maximized", False),
            background_color=SHELL_COLOR,
            text_select=True,
        )
        self.window.events.initialized += self._on_initialized
        self.window.events.before_show += self._on_before_show
        self.window.events.closing += self._on_closing
        self.window.events.minimized += lambda: self._set_minimized(True)
        self.window.events.restored += lambda: self._set_minimized(False)
        self.window.events.maximized += lambda: self._set_minimized(False)
        self.window.events.restored += self._report_frame
        self.window.events.maximized += self._report_frame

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

    def _on_before_show(self) -> None:
        if os.name != "nt":
            return
        try:
            from window_frame import remove_title_bar

            self.frame = remove_title_bar(self.window.native)
            if self.placement:
                self.frame.place(self.placement["bounds"])
            else:
                self.frame.center()
        except Exception as exc:
            # The system's title bar stays and the page shows no buttons of its own.
            print(f"无法使用自绘标题栏：{exc}")
        self.window.native.webview.CoreWebView2InitializationCompleted += self._on_engine_ready

    def _on_engine_ready(self, webview: Any, args: Any) -> None:
        """Switch off what belongs to a browser and not to a program."""
        if not args.IsSuccess:
            return
        try:
            settings = webview.CoreWebView2.Settings
            settings.IsZoomControlEnabled = False
            settings.IsPinchZoomEnabled = False
            settings.IsGeneralAutofillEnabled = False
            settings.IsPasswordAutosaveEnabled = False
            webview.CoreWebView2.PermissionRequested += self._on_permission
            webview.CoreWebView2.DownloadStarting += self._on_download
        except Exception as exc:
            print(f"无法调整 WebView2：{exc}")

    def _on_permission(self, _sender: Any, args: Any) -> None:
        """Answer without asking: pasting and saving several files need no question."""
        from Microsoft.Web.WebView2.Core import CoreWebView2PermissionState as State

        args.State = State.Allow if args.Uri.startswith(self.url) else State.Deny

    def _on_download(self, page: Any, args: Any) -> None:
        """pywebview has already asked where to save; tell the page when it is done."""
        from Microsoft.Web.WebView2.Core import CoreWebView2DownloadState as State

        if args.Cancel:
            return
        args.Handled = True  # otherwise the download bubble of Edge appears
        operation = args.DownloadOperation

        def report(_sender: Any, _args: Any) -> None:
            if operation.State == State.Completed:
                self.saved_file = Path(operation.ResultFilePath)
                page.ExecuteScriptAsync(f"fileSaved({json.dumps(self.saved_file.name)})")
            elif operation.State == State.Interrupted:
                page.ExecuteScriptAsync('toast("文件没有保存成功", "error")')

        operation.StateChanged += report

    def _report_frame(self) -> None:
        if self.frame is not None and self.window.events.loaded.is_set():
            self.window.evaluate_js(f"setMaximized({json.dumps(self.frame.maximized)})")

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

    def _save_placement(self) -> None:
        if self.frame is None:
            return
        try:
            path = DATA_ROOT / "state" / "window.json"
            path.write_text(json.dumps(self.frame.remember()), encoding="utf-8")
        except OSError as exc:
            print(f"无法记住窗口位置：{exc}")

    def _on_closing(self) -> bool:
        self._save_placement()
        if self.quitting or self.tray is None or windows_is_shutting_down():
            return True
        self.window.hide()
        if self.tray.HAS_NOTIFICATION and not self.close_hint_shown:
            self.close_hint_shown = True
            self.tray.notify("程序还在托盘里接收新消息。右键托盘图标可以退出。", APP_NAME)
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

    def announce(
        self, _service_id: str, group: dict[str, Any], messages: list[dict[str, Any]]
    ) -> None:
        """Called by the watcher, whose work a failed notification must not stop."""
        try:
            if self.tray and self.tray.HAS_NOTIFICATION and server.LIBRARY.reader.notifications:
                self.tray.notify(notification_text(messages), str(group.get("name") or APP_NAME)[:60])
        except Exception as exc:
            print(f"无法显示新消息通知：{exc}")

    def quit(self) -> None:
        self.quitting = True
        self.window.destroy()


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
        server.get_background_watcher().new_messages = app.announce
        app.run()
    except Exception as exc:
        traceback.print_exc()
        show_error(f"无法显示主窗口：{exc}")
        return 2
    finally:
        server.SHOW_WINDOW = None
        server.get_background_watcher().new_messages = None
        service.stop()
    if app.failed:
        offer_webview2()
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
