import ctypes as c
from ctypes import wintypes as w
import sys

from detection import identify


def allowed(path, config):
    return bool(identify(path, config))


if sys.platform == "win32":
    u, k = c.windll.user32, c.windll.kernel32
    H = w.HANDLE

    def bind(fn, result, *args):
        fn.restype, fn.argtypes = result, args

    bind(u.GetForegroundWindow, H)
    bind(u.GetWindowThreadProcessId, w.DWORD, H, c.POINTER(w.DWORD))
    bind(k.OpenProcess, H, w.DWORD, w.BOOL, w.DWORD)
    bind(k.QueryFullProcessImageNameW, w.BOOL, H, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD))
    bind(k.CloseHandle, w.BOOL, H)
    bind(k.GetProcessTimes, w.BOOL, H, *([c.POINTER(w.FILETIME)] * 4))
    bind(k.GetExitCodeProcess, w.BOOL, H, c.POINTER(w.DWORD))
    bind(u.IsIconic, w.BOOL, H)
    bind(u.IsWindowVisible, w.BOOL, H)


def _started(handle):
    times = [w.FILETIME() for _ in range(4)]
    if k.GetProcessTimes(handle, *(c.byref(t) for t in times)):
        return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime


def process_alive(pid, started):
    handle = k.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    try:
        code = w.DWORD()
        return bool(k.GetExitCodeProcess(handle, c.byref(code)) and code.value == 259
                    and _started(handle) == started)
    finally:
        k.CloseHandle(handle)


def foreground():
    if sys.platform != "win32":
        return None
    hwnd = u.GetForegroundWindow()
    if not hwnd or u.IsIconic(hwnd) or not u.IsWindowVisible(hwnd):
        return None
    pid = w.DWORD()
    u.GetWindowThreadProcessId(hwnd, c.byref(pid))
    handle = k.OpenProcess(0x1000, False, pid.value)
    if not handle:
        return None
    try:
        buf, size = c.create_unicode_buffer(32768), w.DWORD(32768)
        if k.QueryFullProcessImageNameW(handle, 0, buf, c.byref(size)):
            started = _started(handle)
            if started and hwnd == u.GetForegroundWindow():
                return hwnd, pid.value, buf.value, started
    finally:
        k.CloseHandle(handle)


def input_stamp():
    data = (w.DWORD * 2)(8, 0)
    return data[1] if u.GetLastInputInfo(c.byref(data)) else None

