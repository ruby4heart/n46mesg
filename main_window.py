"""The window, a process of its own that ends when it is closed.

Commands of the background process arrive on the standard input, one per line;
when that process ends, the input ends and the window closes as well.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import traceback
from pathlib import Path
from typing import Any

import auto_backup
from app_paths import APP_NAME, DATA_ROOT
from desktop_common import ICON_PATH, SHOW_AGAIN, redirect_output, show_error
from photo_folder import place_for, read_settings, usual_folder


GROUND = "#ffffff"  # shown until the page has painted its own background
COLOUR = re.compile(r"#[0-9a-f]{6}")
# Microsoft's permanent link to the small installer of the current runtime.
WEBVIEW2_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
WEBVIEW2_MISSING = (
    "这台电脑缺少微软的 WebView2 运行库，暂时无法显示窗口。\n\n"
    "点“确定”从微软官网下载安装程序，装好后重新打开窗口即可。"
)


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


class DesktopApi:
    """Functions the page may call through window.pywebview.api."""

    def __init__(self, app: "MainWindow") -> None:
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

    def open_photo_folder(self) -> None:
        chosen = read_settings(DATA_ROOT / "state")["folder"]
        folder = Path(chosen or usual_folder())
        if not chosen:
            folder.mkdir(parents=True, exist_ok=True)
        if os.name == "nt" and folder.is_dir():
            os.startfile(folder)

    def open_backup_folder(self) -> None:
        folder = Path(auto_backup.read_settings(DATA_ROOT / "state")["folder"])
        if os.name == "nt" and folder.is_absolute() and folder.is_dir():
            os.startfile(folder)

    def choose_folder(self) -> str:
        chosen = self._app.window.create_file_dialog(self._app.webview.FileDialog.FOLDER)
        return str(chosen[0]) if chosen else ""

    def show_saved_file(self) -> None:
        if os.name == "nt" and self._app.saved_file:
            # Explorer only understands this exact form, with quotes around the path.
            subprocess.Popen(f'explorer /select,"{self._app.saved_file}"')

    def set_unfinished(self, value: bool) -> None:
        self._app.set_unfinished(bool(value))

    def set_ground(self, colour: str) -> None:
        if COLOUR.fullmatch(str(colour)):
            self._app.ground = colour


def load_window() -> dict[str, Any]:
    """What was written down about the window when it was last closed."""
    try:
        saved = json.loads((DATA_ROOT / "state" / "window.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def load_ground() -> str:
    ground = str(load_window().get("ground"))
    return ground if COLOUR.fullmatch(ground) else GROUND


def load_placement() -> dict[str, Any]:
    """Position of the window when the program was last used, if known."""
    try:
        saved = load_window()
        left, top, right, bottom = (int(edge) for edge in saved["bounds"])
        return {"bounds": [left, top, right, bottom], "maximized": saved["maximized"] is True}
    except (ValueError, KeyError, TypeError):
        return {}


class MainWindow:
    def __init__(self, webview: Any, url: str) -> None:
        self.webview = webview
        self.url = url
        self.quitting = False
        self.failed = False
        self.minimized = False
        self.hidden = False
        self.unfinished = False
        self.closed = False
        self.wanted_again = False
        self.frame: Any = None
        self.saved_file: Path | None = None
        self.placement = load_placement()
        self.ground = load_ground()
        self.window = webview.create_window(
            APP_NAME,
            url,
            js_api=DesktopApi(self),
            width=1240,
            height=820,
            min_size=(960, 560),
            maximized=self.placement.get("maximized", False),
            background_color=self.ground,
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
        self.webview.start(
            self._listen,
            private_mode=False,
            storage_path=str(DATA_ROOT / "state" / "webview"),
            icon=str(ICON_PATH),
        )

    def _listen(self) -> None:
        try:
            commands = open(0, "rb", buffering=0, closefd=False)
        except OSError as exc:
            print(f"窗口收不到后台程序的指令：{exc}")
            return
        for line in commands:
            if line.strip() == b"show":
                if self.closed:
                    self.wanted_again = True
                else:
                    self.show()
            elif line.strip() == b"quit":
                break
        if not self.closed:
            self.quit()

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
        """Find out where to save, and tell the page when it is done.

        pywebview has cancelled it before, because downloads are not switched on
        there: it would ask every time.
        """
        from Microsoft.Web.WebView2.Core import CoreWebView2DownloadState as State

        name = Path(args.ResultFilePath).name
        place = place_for(DATA_ROOT / "state", name) or self._ask_where(name)
        args.Cancel = place is None
        args.Handled = True  # otherwise the download bubble of Edge appears
        if place is None:
            return
        args.ResultFilePath = str(place)
        operation = args.DownloadOperation

        def report(_sender: Any, _args: Any) -> None:
            if operation.State == State.Completed:
                self.saved_file = Path(operation.ResultFilePath)
                page.ExecuteScriptAsync(f"fileSaved({json.dumps(self.saved_file.name)})")
            elif operation.State == State.Interrupted:
                page.ExecuteScriptAsync('toast("文件没有保存成功", "error")')

        operation.StateChanged += report

    def _ask_where(self, name: str) -> Path | None:
        from webview.platforms.edgechromium import WinForms

        dialog = WinForms.SaveFileDialog()
        dialog.FileName = name
        dialog.Filter = "所有文件 (*.*)|*.*"
        dialog.RestoreDirectory = True
        if self.saved_file:  # several things are often saved one after the other
            dialog.InitialDirectory = str(self.saved_file.parent)
        elif folder := read_settings(DATA_ROOT / "state")["folder"]:
            dialog.InitialDirectory = folder
        chosen = dialog.ShowDialog(self.window.native) == WinForms.DialogResult.OK
        return Path(dialog.FileName) if chosen else None

    def _report_frame(self) -> None:
        if self.frame is not None and self.window.events.loaded.is_set():
            self.window.evaluate_js(f"setMaximized({json.dumps(self.frame.maximized)})")

    def _save_placement(self) -> None:
        if self.frame is None:
            return
        try:
            path = DATA_ROOT / "state" / "window.json"
            path.write_text(json.dumps(self.frame.remember() | {"ground": self.ground}), encoding="utf-8")
        except OSError as exc:
            print(f"无法记住窗口位置：{exc}")

    def _on_closing(self) -> bool:
        self._save_placement()
        if self.quitting or not self.unfinished or windows_is_shutting_down():
            self.closed = True
            return True
        # Something is still being fetched, or a picture has not been saved.
        self.hidden = True
        self.window.hide()
        return False

    def set_unfinished(self, value: bool) -> None:
        self.unfinished = value
        if self.hidden and not value:
            self.quit()

    def _set_minimized(self, value: bool) -> None:
        self.minimized = value

    def show(self) -> None:
        self.hidden = False
        self.window.show()
        if self.minimized:
            self.window.restore()
        if self.window.events.loaded.is_set():  # otherwise the page asks by itself
            self.window.evaluate_js("void (window.followNotice && followNotice())")

    def quit(self) -> None:
        self.quitting = True
        self.window.destroy()


def run(url: str) -> int:
    redirect_output(rotate=False)
    try:
        import webview

        app = MainWindow(webview, url)
        app.run()
    except Exception as exc:
        traceback.print_exc()
        show_error(f"无法显示窗口：{exc}")
        return 2
    if app.failed:
        offer_webview2()
        return 2
    return SHOW_AGAIN if app.wanted_again else 0
