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
VK_ESCAPE = 0x1B
VK_A = 0x41
VK_C = 0x43
VK_L = 0x4C
VK_V = 0x56
VK_OEM_2 = 0xBF  # '/' key (YouTube search bar shortcut)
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
        if "Google Chrome" in title or "Chrome" in title:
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


def _focus_window(hwnd: int) -> bool:
    """Reliably brings a window to the foreground even when called from a background process."""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)

    fg_hwnd = user32.GetForegroundWindow()
    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0

    attached = False
    if fg_tid and fg_tid != cur_tid:
        attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))

    try:
        user32.BringWindowToTop(hwnd)
        ok = bool(user32.SetForegroundWindow(hwnd))
    finally:
        if attached:
            user32.AttachThreadInput(cur_tid, fg_tid, False)

    time.sleep(0.15)
    return ok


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


def _get_clipboard_text() -> str:
    """Reads Unicode text from the Windows clipboard."""
    if not user32.OpenClipboard(None):
        return ""
    try:
        h_data = user32.GetClipboardData(CF_UNICODETEXT)
        if not h_data:
            return ""
        ptr = kernel32.GlobalLock(h_data)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(h_data)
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


def get_current_chrome_tab_url(prefer_youtube: bool = False) -> tuple[int | None, str]:
    """
    Focuses an existing Chrome window, reads the active tab's URL via Ctrl+L -> Ctrl+C,
    and returns (hwnd, url). Address bar remains focused after this call.
    """
    if not _is_chrome_running():
        return None, ""

    hwnd = _find_chrome_window(prefer_youtube=prefer_youtube)
    if not hwnd:
        return None, ""

    _focus_window(hwnd)
    _send_combo(VK_CONTROL, VK_L)
    time.sleep(0.08)
    _send_combo(VK_CONTROL, VK_C)
    time.sleep(0.08)
    return hwnd, _get_clipboard_text().strip()


def open_url_in_existing_chrome_tab(url: str, prefer_youtube: bool = False) -> bool:
    """
    Navigates the active tab of an existing Chrome window to `url` via Ctrl+L,
    clipboard paste, and Enter. Falls back to webbrowser.open(url) if Chrome is not open.
    """
    if _is_chrome_running():
        hwnd = _find_chrome_window(prefer_youtube=prefer_youtube)
        if hwnd and _set_clipboard_text(url):
            _focus_window(hwnd)
            _send_combo(VK_CONTROL, VK_L)
            time.sleep(0.08)
            _send_combo(VK_CONTROL, VK_V)
            time.sleep(0.05)
            _send_key(VK_RETURN)
            return True

    webbrowser.open(url)
    return False


def search_youtube_smart(query: str, fallback_url: str) -> str:
    """
    Checks the active Chrome tab URL:
    - If already on youtube.com: focuses YouTube's search bar ('/'), types the query, and submits.
    - If on another Chrome tab: navigates that same tab to fallback_url.
    - If Chrome is not open: opens fallback_url via webbrowser.
    Returns a short status describing what happened.
    """
    hwnd, current_url = get_current_chrome_tab_url(prefer_youtube=True)
    if not hwnd:
        webbrowser.open(fallback_url)
        return "new_window"

    if "youtube.com" in current_url.lower():
        if _set_clipboard_text(query):
            _send_key(VK_ESCAPE)  # Exit address bar back to YouTube page
            time.sleep(0.08)
            _send_key(VK_OEM_2)   # '/' focuses YouTube search bar
            time.sleep(0.12)
            _send_combo(VK_CONTROL, VK_A)
            time.sleep(0.04)
            _send_combo(VK_CONTROL, VK_V)
            time.sleep(0.05)
            _send_key(VK_RETURN)
            return "youtube_search_bar"

    # Not on YouTube yet -> navigate the existing Chrome tab (address bar already focused)
    if _set_clipboard_text(fallback_url):
        _send_combo(VK_CONTROL, VK_V)
        time.sleep(0.05)
        _send_key(VK_RETURN)
        return "existing_tab"

    webbrowser.open(fallback_url)
    return "fallback"


def search_chrome_omnibox(query: str, fallback_url: str) -> bool:
    """
    Types `query` directly into Chrome's search/address bar in the current tab and presses Enter.
    Falls back to webbrowser.open(fallback_url) if Chrome is not open.
    """
    if _is_chrome_running():
        hwnd = _find_chrome_window(prefer_youtube=False)
        if hwnd and _set_clipboard_text(query):
            _focus_window(hwnd)
            _send_combo(VK_CONTROL, VK_L)
            time.sleep(0.08)
            _send_combo(VK_CONTROL, VK_V)
            time.sleep(0.05)
            _send_key(VK_RETURN)
            return True

    webbrowser.open(fallback_url)
    return False
