import ctypes
import time
import webbrowser
import psutil
import win32clipboard
import win32con
import win32gui


user32 = ctypes.windll.user32

KEYEVENTF_KEYUP = 0x0002
VK_CONTROL = 0x11
VK_RETURN = 0x0D
VK_ESCAPE = 0x1B
VK_A = 0x41
VK_L = 0x4C
VK_V = 0x56
VK_OEM_2 = 0xBF  # '/' key (YouTube search bar shortcut)


def _is_chrome_running() -> bool:
    for proc in psutil.process_iter(["name"]):
        name = proc.info.get("name")
        if name and name.lower() == "chrome.exe":
            return True
    return False


def _find_chrome_window(prefer_youtube: bool = False) -> int | None:
    """
    Finds a visible Chrome top-level window handle using win32gui.
    If prefer_youtube is True, prioritizes a window whose active tab title contains 'YouTube'.
    """
    matches: list[tuple[int, str]] = []

    def callback(hwnd, _extra):
        if not win32gui.IsWindowVisible(hwnd):
            return True
        title = win32gui.GetWindowText(hwnd)
        if title and ("Google Chrome" in title or "Chrome" in title):
            matches.append((hwnd, title))
        return True

    win32gui.EnumWindows(callback, None)
    if not matches:
        return None

    if prefer_youtube:
        for hwnd, title in matches:
            if "youtube" in title.lower():
                return hwnd

    return matches[0][0]


def _focus_window(hwnd: int) -> bool:
    """Reliably brings a Chrome window to the foreground using win32gui."""
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        # Sending a dummy Alt key press unlocks SetForegroundWindow from background processes
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, KEYEVENTF_KEYUP, 0)
        win32gui.SetForegroundWindow(hwnd)
        time.sleep(0.15)
        return True
    except Exception:
        return False


def _set_clipboard_text(text: str) -> bool:
    """Copies Unicode text to the Windows clipboard safely using win32clipboard."""
    for _ in range(3):
        try:
            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
                return True
            finally:
                win32clipboard.CloseClipboard()
        except Exception:
            time.sleep(0.05)
    return False


def _get_clipboard_text() -> str:
    """Reads Unicode text from the Windows clipboard safely using win32clipboard."""
    try:
        win32clipboard.OpenClipboard()
        try:
            if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                data = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
                return str(data) if data else ""
            return ""
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        return ""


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
    time.sleep(0.10)
    _send_combo(VK_CONTROL, ord("C"))
    time.sleep(0.10)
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
