import ctypes
from ctypes import wintypes
import time
import webbrowser
import psutil


user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

SW_RESTORE = 9
KEYEVENTF_KEYUP = 0x0002
VK_CONTROL = 0x11
VK_RETURN = 0x0D
VK_L = 0x4C
VK_V = 0x56
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


def _is_chrome_running() -> bool:
    for proc in psutil.process_iter(["name"]):
        name = proc.info.get("name")
        if name and name.lower() == "chrome.exe":
            return True
    return False


def _find_chrome_window(prefer_youtube: bool = False) -> int | None:
    """
    Finds a visible Chrome top-level window handle.
    If prefer_youtube is True, prioritizes a window whose active tab title contains 'YouTube'.
    """
    matches: list[tuple[int, str]] = []
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value
        if "Google Chrome" in title:
            matches.append((hwnd, title))
        return True

    user32.EnumWindows(enum_proc(callback), 0)
    if not matches:
        return None

    if prefer_youtube:
        for hwnd, title in matches:
            if "youtube" in title.lower():
                return hwnd

    return matches[0][0]


def _set_clipboard_text(text: str) -> bool:
    """Copies Unicode text to the Windows clipboard using Win32 APIs."""
    if not user32.OpenClipboard(None):
        return False
    try:
        user32.EmptyClipboard()
        data = text.encode("utf-16-le") + b"\x00\x00"
        h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not h_mem:
            return False
        ptr = kernel32.GlobalLock(h_mem)
        if not ptr:
            kernel32.GlobalFree(h_mem)
            return False
        ctypes.memmove(ptr, data, len(data))
        kernel32.GlobalUnlock(h_mem)
        user32.SetClipboardData(CF_UNICODETEXT, h_mem)
        return True
    finally:
        user32.CloseClipboard()


def _send_combo(modifier_vk: int, key_vk: int):
    user32.keybd_event(modifier_vk, 0, 0, 0)
    user32.keybd_event(key_vk, 0, 0, 0)
    time.sleep(0.03)
    user32.keybd_event(key_vk, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(modifier_vk, 0, KEYEVENTF_KEYUP, 0)


def _send_key(vk: int):
    user32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.03)
    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)


def open_url_in_existing_chrome_tab(url: str, prefer_youtube: bool = False) -> bool:
    """
    Navigates the active tab of an existing Chrome window to `url` via Ctrl+L,
    clipboard paste, and Enter. Falls back to webbrowser.open(url) if Chrome is not open.
    Returns True if navigated in an existing tab, False if opened via fallback.
    """
    if _is_chrome_running():
        hwnd = _find_chrome_window(prefer_youtube=prefer_youtube)
        if hwnd and _set_clipboard_text(url):
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
            time.sleep(0.15)
            _send_combo(VK_CONTROL, VK_L)
            time.sleep(0.08)
            _send_combo(VK_CONTROL, VK_V)
            time.sleep(0.05)
            _send_key(VK_RETURN)
            return True

    webbrowser.open(url)
    return False
