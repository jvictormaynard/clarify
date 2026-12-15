"""Native input for the isolated packaged Electron smoke test."""

import ctypes
from ctypes import wintypes
import sys


_foreground_target = None


def native_pill_input(request):
    global _foreground_target
    if sys.platform == "darwin":
        return _mac_pill_input(request)
    if sys.platform != "win32":
        raise RuntimeError("Native desktop input requires Windows or macOS")
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    user.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    user.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    ]
    user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user.SendMessageW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user.SendMessageW.restype = ctypes.c_ssize_t
    user.WindowFromPoint.argtypes = [wintypes.POINT]
    user.WindowFromPoint.restype = wintypes.HWND
    user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user.GetAncestor.restype = wintypes.HWND
    user.GetForegroundWindow.restype = wintypes.HWND
    previous = user.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    try:
        action = request["action"]
        if action == "focusTarget":
            user.CreateWindowExW.argtypes = [
                wintypes.DWORD,
                wintypes.LPCWSTR,
                wintypes.LPCWSTR,
                wintypes.DWORD,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                wintypes.HWND,
                wintypes.HMENU,
                wintypes.HINSTANCE,
                wintypes.LPVOID,
            ]
            user.CreateWindowExW.restype = wintypes.HWND
            user.SetForegroundWindow.argtypes = [wintypes.HWND]
            user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
            user.IsWindowVisible.argtypes = [wintypes.HWND]
            user.IsWindowEnabled.argtypes = [wintypes.HWND]
            user.IsIconic.argtypes = [wintypes.HWND]
            if not _foreground_target:
                _foreground_target = user.CreateWindowExW(
                    0x8,
                    "EDIT",
                    "Clarify isolated foreground target",
                    0x00CF0000,  # WS_OVERLAPPEDWINDOW, initially hidden
                    20,
                    420,
                    300,
                    120,
                    None,
                    None,
                    None,
                    None,
                )
                if not _foreground_target:
                    raise RuntimeError("Cannot create isolated foreground target")
                # The fixture runs with windowsHide. Windows can override the
                # first ShowWindow with the launcher's hidden startup state.
                user.ShowWindow(_foreground_target, 1)  # SW_SHOWNORMAL
                if not user.IsWindowVisible(_foreground_target) or user.IsIconic(
                    _foreground_target
                ):
                    user.ShowWindow(_foreground_target, 9)  # SW_RESTORE
            if not user.IsWindowVisible(_foreground_target):
                raise RuntimeError("Isolated focus target is hidden")
            if user.IsIconic(_foreground_target):
                raise RuntimeError("Isolated focus target is minimized")
            if not user.IsWindowEnabled(_foreground_target):
                raise RuntimeError("Isolated focus target is disabled")
            user.SetForegroundWindow(_foreground_target)
            if user.GetForegroundWindow() != _foreground_target:
                # Click only this fixture's own target if Windows denies focus.
                rect = wintypes.RECT()
                user.GetWindowRect(_foreground_target, ctypes.byref(rect))
                cursor = wintypes.POINT(
                    (rect.left + rect.right) // 2,
                    (rect.top + rect.bottom) // 2,
                )
                user.SetCursorPos(cursor.x, cursor.y)
                if user.WindowFromPoint(cursor) != _foreground_target:
                    raise RuntimeError("Isolated focus target is occluded")
                user.mouse_event(2, 0, 0, 0, 0)
                user.mouse_event(4, 0, 0, 0, 0)
            if user.GetForegroundWindow() != _foreground_target:
                raise RuntimeError("Isolated target did not receive foreground")
        elif action == "releaseTarget":
            if _foreground_target:
                owner = wintypes.DWORD()
                user.GetWindowThreadProcessId(_foreground_target, ctypes.byref(owner))
                if owner.value != ctypes.windll.kernel32.GetCurrentProcessId():
                    raise RuntimeError("Refuse to close a foreign target")
                user.DestroyWindow.argtypes = [wintypes.HWND]
                user.DestroyWindow(_foreground_target)
                _foreground_target = None
        elif action == "move":
            user.SetCursorPos(int(request["x"]), int(request["y"]))
        elif action in ("down", "up"):
            user.mouse_event(2 if action == "down" else 4, 0, 0, 0, 0)
        elif action == "key":
            foreground_pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(
                user.GetForegroundWindow(), ctypes.byref(foreground_pid)
            )
            if foreground_pid.value != request["pid"]:
                raise RuntimeError("The test window does not have keyboard focus")
            key = {"ArrowDown": 0x28, "ArrowUp": 0x26, "Enter": 0x0D, "Escape": 0x1B}[
                request["key"]
            ]
            user.keybd_event(key, 0, 0, 0)
            user.keybd_event(key, 0, 2, 0)
        elif action != "bounds":
            raise ValueError("Unsupported native test input")
        matches = []

        class GuiThreadInfo(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("active", wintypes.HWND),
                ("focus", wintypes.HWND),
                ("capture", wintypes.HWND),
                ("menu", wintypes.HWND),
                ("moving", wintypes.HWND),
                ("caret", wintypes.HWND),
                ("caretRect", wintypes.RECT),
            ]

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            pid = wintypes.DWORD()
            thread = user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == request["pid"] and user.IsWindowVisible(hwnd):
                rect = wintypes.RECT()
                user.GetWindowRect(hwnd, ctypes.byref(rect))
                if rect.right - rect.left > 400 and 100 < rect.bottom - rect.top < 700:
                    info = GuiThreadInfo()
                    info.cbSize = ctypes.sizeof(info)
                    user.GetGUIThreadInfo(thread, ctypes.byref(info))
                    cursor = wintypes.POINT()
                    user.GetCursorPos(ctypes.byref(cursor))
                    hit = user.SendMessageW(
                        hwnd, 0x84, 0, (cursor.x & 0xFFFF) | ((cursor.y & 0xFFFF) << 16)
                    )
                    matches.append(
                        dict(
                            x=rect.left,
                            y=rect.top,
                            width=rect.right - rect.left,
                            height=rect.bottom - rect.top,
                            capture=bool(info.capture),
                            # GWL_EXSTYLE, WS_EX_NOACTIVATE
                            passive=bool(user.GetWindowLongW(hwnd, -20) & 0x08000000),
                            foreground=user.GetAncestor(user.GetForegroundWindow(), 2)
                            == hwnd,
                            foregroundHwnd=int(user.GetForegroundWindow() or 0),
                            outside=not (
                                rect.left <= cursor.x < rect.right
                                and rect.top <= cursor.y < rect.bottom
                            ),
                            hit=hit,
                            receives=user.GetAncestor(user.WindowFromPoint(cursor), 2)
                            == hwnd,
                        )
                    )
            return True

        user.EnumWindows(visit, 0)
        return matches[0] if matches else None
    finally:
        user.SetThreadDpiAwarenessContext(previous)


def _mac_pill_input(request):
    import Quartz as cg

    action = request["action"]
    if action == "move":
        if not cg.CGPreflightPostEventAccess():
            raise RuntimeError("Native pointer input requires Accessibility permission")
        point = (request["x"], request["y"])
        event = cg.CGEventCreateMouseEvent(
            None, cg.kCGEventMouseMoved, point, cg.kCGMouseButtonLeft
        )
        cg.CGEventPost(cg.kCGHIDEventTap, event)
        return None
    if action != "bounds":
        raise ValueError("Unsupported native macOS test input")
    windows = cg.CGWindowListCopyWindowInfo(
        cg.kCGWindowListOptionOnScreenOnly, cg.kCGNullWindowID
    )
    for window in windows:
        bounds = window[cg.kCGWindowBounds]
        if window[cg.kCGWindowOwnerPID] == request["pid"] and (
            bounds["Width"],
            bounds["Height"],
        ) == (660, 272):
            return {
                "x": bounds["X"],
                "y": bounds["Y"],
                "width": bounds["Width"],
                "height": bounds["Height"],
            }
    return None
