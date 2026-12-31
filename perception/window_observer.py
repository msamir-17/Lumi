from typing import Optional
import psutil
import win32gui
import win32process

from perception.screen_context import ScreenContext
from perception.uia_observer import UIAObserver


PROCESS_APP_MAP = {
    "chrome.exe": "chrome",
    "winword.exe": "word",
    "code.exe": "vscode",
    "explorer.exe": "explorer",
}

LUMI_OVERLAY_PREFIXES = (
    "● LUMI:",
    "🎤 LUMI:",
    "🧠 LUMI:",
    "🛡 LUMI:",
    "❓ LUMI:",
    "⚡ LUMI:",
    "🔊 LUMI:",
    "⏸ LUMI:",
)


class WindowObserver:
    """
    Read-only foreground window and application observer.
    Combines Win32 + psutil metadata with optional bounded UIA inspection.
    """

    def __init__(self, uia_observer: Optional[UIAObserver] = None):
        self.uia_observer = uia_observer if uia_observer is not None else UIAObserver()

    @staticmethod
    def _is_lumi_overlay(title: str) -> bool:
        return any(title.startswith(prefix) for prefix in LUMI_OVERLAY_PREFIXES)

    @staticmethod
    def _get_process_name(hwnd: int) -> Optional[str]:
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if not pid or pid <= 0:
                return None
            return psutil.Process(pid).name()
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, ValueError, Exception):
            return None

    def _find_non_overlay_foreground(self) -> tuple[Optional[int], str]:
        hwnd = win32gui.GetForegroundWindow()
        if hwnd:
            title = win32gui.GetWindowText(hwnd) or ""
            if not self._is_lumi_overlay(title):
                return hwnd, title

        # Fallback: first visible non-overlay top-level window with a title
        found: list[tuple[int, str]] = []

        def callback(cand_hwnd, _extra):
            if not win32gui.IsWindowVisible(cand_hwnd):
                return True
            cand_title = win32gui.GetWindowText(cand_hwnd) or ""
            if cand_title and not self._is_lumi_overlay(cand_title):
                found.append((cand_hwnd, cand_title))
                return False
            return True

        try:
            win32gui.EnumWindows(callback, None)
        except Exception:
            return None, ""

        return found[0] if found else (None, "")

    def _count_windows_for_process(self, target_process: Optional[str]) -> int:
        if not target_process:
            return 0
        target_lower = target_process.lower()
        count = 0

        def callback(hwnd, _extra):
            nonlocal count
            if not win32gui.IsWindowVisible(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd) or ""
            if not title or self._is_lumi_overlay(title):
                return True
            proc_name = self._get_process_name(hwnd)
            if proc_name and proc_name.lower() == target_lower:
                count += 1
            return True

        try:
            win32gui.EnumWindows(callback, None)
        except Exception:
            return 0
        return count

    def observe(self, include_uia: bool = True) -> ScreenContext:
        """
        Captures a read-only ScreenContext snapshot of the active foreground window.
        Win32 detection remains independent of UIA so UIA errors never block basic detection.
        """
        hwnd, window_title = self._find_non_overlay_foreground()
        if not hwnd:
            return ScreenContext(app_name="unknown", source="win32")

        process_name = self._get_process_name(hwnd)
        app_name = PROCESS_APP_MAP.get((process_name or "").lower(), "unknown")
        window_count = self._count_windows_for_process(process_name)

        uia_data: dict = {}
        source = "win32"
        if include_uia and self.uia_observer is not None:
            try:
                uia_data = self.uia_observer.inspect_window(hwnd, app_name) or {}
                if any(uia_data.get(k) for k in ("focused_control", "active_dialog", "active_url", "selected_items", "visible_controls")):
                    source = "win32+uia"
            except Exception:
                uia_data = {}

        return ScreenContext(
            hwnd=hwnd,
            process_name=process_name,
            app_name=app_name,
            window_title=window_title,
            window_count_for_app=window_count,
            focused_control=uia_data.get("focused_control"),
            active_dialog=uia_data.get("active_dialog"),
            active_url=uia_data.get("active_url"),
            selected_items=uia_data.get("selected_items", []),
            visible_controls=uia_data.get("visible_controls", []),
            source=source,
        )
