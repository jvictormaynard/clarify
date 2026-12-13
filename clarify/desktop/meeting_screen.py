"""One display, captured in memory on the assistant worker. Never hide or focus UI."""

from __future__ import annotations

import os
import sys
import threading
import time

MAX_EDGE = 1920
QUALITY = 85


def capture_screen(desktop_pid, cancel):
    if desktop_pid <= 0:
        raise OSError("No desktop process")
    owners = {os.getpid(), desktop_pid}
    cancel.raise_if_cancelled()
    if sys.platform == "darwin":
        import objc

        with objc.autorelease_pool():
            return _mac_screen(owners, cancel)
    if sys.platform == "win32" and sys.getwindowsversion().build >= 19041:
        return _windows_screen(owners, cancel)
    raise NotImplementedError("Display exclusion unavailable")


def _mac_result(start, cancel):
    """Wait only on this worker. A late native completion cannot start a capture."""
    done = threading.Event()
    result = []

    def complete(value, error):
        if error is None and value is not None:
            result.append(value)
        done.set()

    cancel.raise_if_cancelled()
    start(complete)
    deadline = time.monotonic() + 2
    while not done.wait(0.025):
        cancel.raise_if_cancelled()
        if time.monotonic() >= deadline:
            raise TimeoutError
    cancel.raise_if_cancelled()
    if not result:
        raise OSError("ScreenCaptureKit failed")
    return result[0]


def _other_apps(apps, owners):
    # Allow only known, unrelated apps. A new Clarify window or a relaunched
    # shell cannot appear between enumeration and the compositor's snapshot.
    return [
        app
        for app in apps
        if app.processID() not in owners
        and not (app.bundleIdentifier() or "").startswith("com.clarify.desktop")
    ]


def _mac_screen(owners, cancel):
    import Quartz as cg
    import ScreenCaptureKit as sc
    from Foundation import NSMutableData

    if not hasattr(sc, "SCScreenshotManager"):
        raise NotImplementedError("Screenshots require macOS 14")
    if not cg.CGPreflightScreenCaptureAccess():
        cg.CGRequestScreenCaptureAccess()
        # Never capture a later screen after the user handles a system dialog.
        raise PermissionError
    point = cg.CGEventGetLocation(cg.CGEventCreate(None))
    # Include fully covered windows. Restricting this list to visible windows
    # can drop the exact slide or question underneath the meeting window.
    content = _mac_result(
        lambda done: (
            sc.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
                True, False, done
            )
        ),
        cancel,
    )
    display = next(
        d for d in content.displays() if cg.CGRectContainsPoint(d.frame(), point)
    )
    apps = _other_apps(content.applications(), owners)
    if not apps:
        raise OSError("No shareable apps")
    # NSWindowSharingNone alone does not exclude Electron or Qt windows here.
    capture_filter = sc.SCContentFilter.alloc().initWithDisplay_includingApplications_exceptingWindows_(
        display, apps, []
    )
    width, height = display.width(), display.height()
    scale = min(MAX_EDGE / max(width, height), capture_filter.pointPixelScale())
    config = sc.SCStreamConfiguration.alloc().init()
    config.setWidth_(round(width * scale) & ~1)
    config.setHeight_(round(height * scale) & ~1)
    config.setShowsCursor_(False)
    # Preserve the display coordinates when the included windows fill only
    # part of it. Otherwise the system can crop to their bounding box.
    config.setSourceRect_(cg.CGRectMake(0, 0, width, height))
    config.setDestinationRect_(cg.CGRectMake(0, 0, config.width(), config.height()))
    image = _mac_result(
        lambda done: (
            sc.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_(
                capture_filter, config, done
            )
        ),
        cancel,
    )
    data = NSMutableData.data()
    destination = cg.CGImageDestinationCreateWithData(data, "public.jpeg", 1, None)
    cg.CGImageDestinationAddImage(
        destination,
        image,
        {cg.kCGImageDestinationLossyCompressionQuality: QUALITY / 100},
    )
    if not cg.CGImageDestinationFinalize(destination):
        raise OSError("JPEG encoding failed")
    return bytes(data)


def _windows_screen(owners, cancel):
    import ctypes as c
    from ctypes import wintypes as w
    from io import BytesIO

    from PIL import Image, ImageGrab

    class MonitorInfo(c.Structure):
        _fields_ = [
            ("size", w.DWORD),
            ("monitor", w.RECT),
            ("work", w.RECT),
            ("flags", w.DWORD),
        ]

    user = c.WinDLL("user32", use_last_error=True)
    user.MonitorFromPoint.argtypes = [w.POINT, w.DWORD]
    user.MonitorFromPoint.restype = w.HMONITOR
    user.GetMonitorInfoW.argtypes = [w.HMONITOR, c.POINTER(MonitorInfo)]
    user.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
    user.GetWindowDisplayAffinity.argtypes = [w.HWND, c.POINTER(w.DWORD)]
    user.IsWindowVisible.argtypes = [w.HWND]
    user.IsIconic.argtypes = [w.HWND]
    point = w.POINT()
    info = MonitorInfo(c.sizeof(MonitorInfo))
    if not user.GetCursorPos(c.byref(point)) or not user.GetMonitorInfoW(
        user.MonitorFromPoint(point, 0), c.byref(info)
    ):
        raise OSError("Display unavailable")
    rect = info.monitor

    @c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def protected(hwnd, _):
        if not user.IsWindowVisible(hwnd) or user.IsIconic(hwnd):
            return True
        pid, affinity = w.DWORD(), w.DWORD()
        if not user.GetWindowThreadProcessId(hwnd, c.byref(pid)):
            return False
        # Both shells set WDA_EXCLUDEFROMCAPTURE before showing a window.
        return pid.value not in owners or (
            user.GetWindowDisplayAffinity(hwnd, c.byref(affinity))
            and affinity.value == 0x11
        )

    if not user.EnumWindows(protected, 0):
        raise OSError("Window exclusion unavailable")
    cancel.raise_if_cancelled()
    with ImageGrab.grab(
        bbox=(rect.left, rect.top, rect.right, rect.bottom),
        all_screens=True,
        include_layered_windows=True,
    ) as image:
        cancel.raise_if_cancelled()
        image.thumbnail((MAX_EDGE, MAX_EDGE), resample=Image.Resampling.BILINEAR)
        data = BytesIO()
        image.save(data, format="JPEG", quality=QUALITY)
        return data.getvalue()
