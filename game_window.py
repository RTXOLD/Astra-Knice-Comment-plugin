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
    bind(u.IsIconic, w.BOOL, H)
    bind(u.IsWindowVisible, w.BOOL, H)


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
            return hwnd, pid.value, buf.value
    finally:
        k.CloseHandle(handle)


def input_stamp():
    data = (w.DWORD * 2)(8, 0)
    return data[1] if u.GetLastInputInfo(c.byref(data)) else None

