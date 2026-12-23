"""Windows frame without the system title bar.

The page draws its own title bar.  Only the caption is taken away: the window
keeps the normal resizable style, so shadow, rounded corners, snapping, the
minimize animation and the resize borders remain those of Windows.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Any


WM_CLOSE = 0x0010
WM_WINDOWPOSCHANGING = 0x0046
WM_WINDOWPOSCHANGED = 0x0047
WM_NCCALCSIZE = 0x0083
WM_NCLBUTTONDOWN = 0x00A1
WM_SYSCOMMAND = 0x0112
WM_START_MOVE = 0x8000 + 0x146  # private to this window, see start_move()

SC_MINIMIZE = 0xF020
SC_MAXIMIZE = 0xF030
SC_RESTORE = 0xF120
HTCAPTION = 2
HTTOP = 12

SW_HIDE = 0
WPF_RESTORETOMAXIMIZED = 2
MONITOR_DEFAULTTONEAREST = 2

SM_CYSIZEFRAME = 33
SM_CXPADDEDBORDER = 92
SM_SWAPBUTTON = 23
VK_LBUTTON = 1
VK_RBUTTON = 2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
# FRAMECHANGED | NOACTIVATE | NOZORDER | NOMOVE | NOSIZE
SWP_REFRESH_FRAME = 0x0020 | 0x0010 | 0x0004 | 0x0002 | 0x0001

LRESULT = ctypes.c_ssize_t


class WINDOWPOS(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("hwndInsertAfter", wintypes.HWND),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("cx", ctypes.c_int),
        ("cy", ctypes.c_int),
        ("flags", wintypes.UINT),
    ]


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.UINT),
        ("flags", wintypes.UINT),
        ("showCmd", wintypes.UINT),
        ("ptMinPosition", wintypes.POINT),
        ("ptMaxPosition", wintypes.POINT),
        ("rcNormalPosition", wintypes.RECT),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class WindowFrame:
    """Create it on the thread that owns the window; other methods work anywhere."""

    def __init__(self, handle: int) -> None:
        self.handle = handle
        self.normal = True
        self.restoring = False
        user32 = self.user32 = ctypes.WinDLL("user32")
        comctl32 = ctypes.WinDLL("comctl32")
        message = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.PostMessageW.argtypes = message
        user32.IsZoomed.argtypes = [wintypes.HWND]
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.MonitorFromWindow.restype = wintypes.HMONITOR
        user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
        procedure = ctypes.WINFUNCTYPE(LRESULT, *message, ctypes.c_size_t, ctypes.c_size_t)
        comctl32.SetWindowSubclass.argtypes = [
            wintypes.HWND, procedure, ctypes.c_size_t, ctypes.c_size_t,
        ]
        self.forward = comctl32.DefSubclassProc
        self.forward.argtypes = message
        self.forward.restype = LRESULT
        # Windows keeps calling this, so it must live as long as the window.
        self.procedure = procedure(self._on_message)
        if not comctl32.SetWindowSubclass(handle, self.procedure, 1, 0):
            raise OSError("SetWindowSubclass failed")
        user32.SetWindowPos(handle, None, 0, 0, 0, 0, SWP_REFRESH_FRAME)

    def _on_message(
        self, handle: int, message: int, wparam: int, lparam: int, _id: int, _data: int
    ) -> int:
        if message == WM_NCCALCSIZE and wparam:
            client = wintypes.RECT.from_address(lparam)
            top = client.top
            result = self.forward(handle, message, wparam, lparam)
            client.top = top + (self._hidden_border() if self.maximized else 0)
            return result
        if message == WM_WINDOWPOSCHANGED:
            # WinForms remembers the inner size and, on restoring, adds the
            # caption that is no longer there: the window would grow each time.
            # Windows has already restored the right size, so nothing is lost.
            was_normal, self.normal = self.normal, not (
                self.maximized or self.user32.IsIconic(handle)
            )
            self.restoring = self.normal and not was_normal
            try:
                return self.forward(handle, message, wparam, lparam)
            finally:
                self.restoring = False
        if message == WM_WINDOWPOSCHANGING and self.restoring:
            WINDOWPOS.from_address(lparam).flags |= SWP_NOSIZE | SWP_NOMOVE
        if message == WM_START_MOVE:
            self._begin_move(wparam)
            return 0
        return self.forward(handle, message, wparam, lparam)

    def _hidden_border(self) -> int:
        """Height by which a maximized window reaches beyond the screen."""
        metrics = (SM_CYSIZEFRAME, SM_CXPADDEDBORDER)
        try:
            dpi = self.user32.GetDpiForWindow(wintypes.HWND(self.handle))
            return sum(self.user32.GetSystemMetricsForDpi(metric, dpi) for metric in metrics)
        except AttributeError:  # before Windows 10 1607
            return sum(self.user32.GetSystemMetrics(metric) for metric in metrics)

    def _begin_move(self, area: int) -> None:
        button = VK_RBUTTON if self.user32.GetSystemMetrics(SM_SWAPBUTTON) else VK_LBUTTON
        if not self.user32.GetAsyncKeyState(button) & 0x8000:
            return  # released before the request arrived
        position = wintypes.POINT()
        self.user32.GetCursorPos(ctypes.byref(position))
        self.user32.ReleaseCapture()
        point = (position.y & 0xFFFF) << 16 | (position.x & 0xFFFF)
        self.user32.PostMessageW(self.handle, WM_NCLBUTTONDOWN, area, point)

    @property
    def maximized(self) -> bool:
        return bool(self.user32.IsZoomed(self.handle))

    def _placement(self) -> WINDOWPLACEMENT:
        placement = WINDOWPLACEMENT(length=ctypes.sizeof(WINDOWPLACEMENT))
        self.user32.GetWindowPlacement(wintypes.HWND(self.handle), ctypes.byref(placement))
        return placement

    def remember(self) -> dict[str, Any]:
        """Where the window is, for place() at the next start."""
        placement = self._placement()
        bounds = placement.rcNormalPosition
        minimized_from_maximized = self.user32.IsIconic(self.handle) and (
            placement.flags & WPF_RESTORETOMAXIMIZED
        )
        return {
            "bounds": [bounds.left, bounds.top, bounds.right, bounds.bottom],
            "maximized": bool(self.maximized or minimized_from_maximized),
        }

    def place(self, bounds: list[int]) -> None:
        """Move the window before it is shown.

        Windows itself brings back a window whose screen no longer exists.
        """
        placement = self._placement()
        placement.rcNormalPosition = wintypes.RECT(*bounds)
        placement.showCmd = SW_HIDE
        self.user32.SetWindowPlacement(wintypes.HWND(self.handle), ctypes.byref(placement))
        window, screen = self._window_and_screen()
        if (
            window.right - window.left > screen.right - screen.left
            or window.bottom - window.top > screen.bottom - screen.top
        ):
            self.center()  # last used on a larger screen

    def center(self) -> None:
        """Put the window in the middle of its screen, no larger than fits there."""
        window, screen = self._window_and_screen()
        width = min(window.right - window.left, screen.right - screen.left)
        height = min(window.bottom - window.top, screen.bottom - screen.top)
        left = (screen.left + screen.right - width) // 2
        top = (screen.top + screen.bottom - height) // 2
        self.user32.SetWindowPos(
            self.handle, None, left, top, width, height, SWP_NOZORDER | SWP_NOACTIVATE
        )

    def _window_and_screen(self) -> tuple[wintypes.RECT, wintypes.RECT]:
        """The window, and its screen without the taskbar."""
        window = wintypes.RECT()
        self.user32.GetWindowRect(self.handle, ctypes.byref(window))
        info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
        monitor = self.user32.MonitorFromWindow(self.handle, MONITOR_DEFAULTTONEAREST)
        self.user32.GetMonitorInfoW(monitor, ctypes.byref(info))
        return window, info.rcWork

    def start_move(self, *, resize: bool = False) -> None:
        """Hand a mouse button held on the page over to Windows' own dragging."""
        # The mouse capture can only be released by the window's own thread.
        self.user32.PostMessageW(self.handle, WM_START_MOVE, HTTOP if resize else HTCAPTION, 0)

    def minimize(self) -> None:
        self.user32.PostMessageW(self.handle, WM_SYSCOMMAND, SC_MINIMIZE, 0)

    def toggle_maximize(self) -> None:
        command = SC_RESTORE if self.maximized else SC_MAXIMIZE
        self.user32.PostMessageW(self.handle, WM_SYSCOMMAND, command, 0)

    def close(self) -> None:
        self.user32.PostMessageW(self.handle, WM_CLOSE, 0, 0)


def remove_title_bar(form: Any) -> WindowFrame:
    return WindowFrame(int(form.Handle.ToInt64()))
