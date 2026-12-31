from types import SimpleNamespace
from unittest.mock import MagicMock
import psutil

from perception.screen_context import MAX_LIST_ITEMS, MAX_TEXT_LEN, ScreenContext
import perception.uia_observer as uia_mod
import perception.window_observer as win_mod


def _mock_win32_environment(monkeypatch, windows, fg_hwnd):
    """Mocks win32gui, win32process, and psutil.Process for deterministic tests."""
    by_hwnd = {w["hwnd"]: w for w in windows}

    monkeypatch.setattr(win_mod.win32gui, "GetForegroundWindow", lambda: fg_hwnd)
    monkeypatch.setattr(
        win_mod.win32gui,
        "GetWindowText",
        lambda h: by_hwnd[h]["title"] if h in by_hwnd else "",
    )
    monkeypatch.setattr(
        win_mod.win32gui,
        "IsWindowVisible",
        lambda h: by_hwnd[h].get("visible", True) if h in by_hwnd else False,
    )

    def fake_enum(callback, extra):
        for w in windows:
            if callback(w["hwnd"], extra) is False:
                break

    monkeypatch.setattr(win_mod.win32gui, "EnumWindows", fake_enum)
    monkeypatch.setattr(
        win_mod.win32process,
        "GetWindowThreadProcessId",
        lambda h: (1, by_hwnd[h]["pid"]) if h in by_hwnd else (0, 0),
    )

    def fake_process(pid):
        for w in windows:
            if w["pid"] == pid:
                if w.get("raise_proc"):
                    raise psutil.NoSuchProcess(pid)
                return SimpleNamespace(name=lambda n=w["proc"]: n)
        raise psutil.NoSuchProcess(pid)

    monkeypatch.setattr(win_mod.psutil, "Process", fake_process)


def test_foreground_detection_for_supported_and_unknown_apps(monkeypatch):
    cases = [
        (101, "YouTube - Google Chrome", "chrome.exe", "chrome"),
        (102, "Resume.docx - Word", "WINWORD.EXE", "word"),
        (103, "llm_engine.py - LUMI - Visual Studio Code", "Code.exe", "vscode"),
        (104, "Downloads - File Explorer", "explorer.exe", "explorer"),
        (105, "Untitled - Notepad", "notepad.exe", "unknown"),
    ]
    for hwnd, title, proc, expected_app in cases:
        _mock_win32_environment(
            monkeypatch,
            [{"hwnd": hwnd, "title": title, "pid": hwnd, "proc": proc}],
            fg_hwnd=hwnd,
        )
        observer = win_mod.WindowObserver(uia_observer=MagicMock(inspect_window=MagicMock(return_value={})))
        ctx = observer.observe()
        assert ctx.hwnd == hwnd
        assert ctx.process_name == proc
        assert ctx.app_name == expected_app
        assert ctx.window_title == title
        assert ctx.window_count_for_app == 1
        assert ctx.source == "win32"


def test_multiple_windows_of_same_application(monkeypatch):
    windows = [
        {"hwnd": 1, "title": "Tab 1 - Google Chrome", "pid": 100, "proc": "chrome.exe"},
        {"hwnd": 2, "title": "Tab 2 - Google Chrome", "pid": 101, "proc": "chrome.exe"},
        {"hwnd": 3, "title": "Notes - Notepad", "pid": 102, "proc": "notepad.exe"},
    ]
    _mock_win32_environment(monkeypatch, windows, fg_hwnd=1)
    observer = win_mod.WindowObserver(uia_observer=MagicMock(inspect_window=MagicMock(return_value={})))
    ctx = observer.observe(include_uia=False)
    assert ctx.app_name == "chrome"
    assert ctx.window_count_for_app == 2


def test_missing_process_and_window_title_handled_safely(monkeypatch):
    windows = [
        {"hwnd": 55, "title": "", "pid": 999, "proc": None, "raise_proc": True},
    ]
    _mock_win32_environment(monkeypatch, windows, fg_hwnd=55)
    observer = win_mod.WindowObserver(uia_observer=MagicMock(inspect_window=MagicMock(return_value={})))
    ctx = observer.observe()
    assert ctx.hwnd == 55
    assert ctx.process_name is None
    assert ctx.app_name == "unknown"
    assert ctx.window_title == ""


def test_uia_inspection_success_and_password_exclusion(monkeypatch):
    class FakeControl:
        def __init__(self, ctype, name, is_password=False, value=None, children=None):
            self.ControlTypeName = ctype
            self.Name = name
            self.IsPassword = is_password
            self._value = value
            self._children = children or []

        def GetValuePattern(self):
            return SimpleNamespace(Value=self._value) if self._value is not None else None

        def GetChildren(self):
            return self._children

    addr_bar = FakeControl("EditControl", "Address and search bar", value="https://www.youtube.com")
    pwd_box = FakeControl("EditControl", "Password", is_password=True, value="super-secret-123")
    play_btn = FakeControl("ButtonControl", "Search")
    root = FakeControl("PaneControl", "Google Chrome", children=[addr_bar, pwd_box, play_btn])

    fake_auto = SimpleNamespace(
        ControlFromHandle=lambda h: root,
        GetFocusedControl=lambda: addr_bar,
    )
    monkeypatch.setattr(uia_mod, "auto", fake_auto)

    _mock_win32_environment(
        monkeypatch,
        [{"hwnd": 10, "title": "YouTube - Google Chrome", "pid": 10, "proc": "chrome.exe"}],
        fg_hwnd=10,
    )

    observer = win_mod.WindowObserver(uia_observer=uia_mod.UIAObserver())
    ctx = observer.observe(include_uia=True)

    assert ctx.source == "win32+uia"
    assert ctx.active_url == "https://www.youtube.com"
    assert ctx.focused_control == "EditControl: Address and search bar"
    assert "Search" in ctx.visible_controls
    assert "super-secret-123" not in str(ctx.model_dump())
    assert "Password" not in ctx.visible_controls


def test_uia_failure_falls_back_to_win32(monkeypatch):
    broken_uia = MagicMock()
    broken_uia.inspect_window.side_effect = RuntimeError("UIA COM timeout")

    _mock_win32_environment(
        monkeypatch,
        [{"hwnd": 20, "title": "Doc1.docx - Word", "pid": 20, "proc": "WINWORD.EXE"}],
        fg_hwnd=20,
    )

    observer = win_mod.WindowObserver(uia_observer=broken_uia)
    ctx = observer.observe(include_uia=True)

    assert ctx.app_name == "word"
    assert ctx.window_title == "Doc1.docx - Word"
    assert ctx.source == "win32"


def test_screen_context_bounds_text_and_collections():
    long_text = "x" * 1000
    many_items = [f"item_{i}_" + ("y" * 200) for i in range(40)]

    ctx = ScreenContext(
        window_title=long_text,
        focused_control=long_text,
        active_dialog=long_text,
        selected_items=many_items,
        visible_controls=many_items,
    )

    assert len(ctx.window_title) == MAX_TEXT_LEN
    assert len(ctx.focused_control) == MAX_TEXT_LEN
    assert len(ctx.active_dialog) == MAX_TEXT_LEN
    assert len(ctx.selected_items) == MAX_LIST_ITEMS
    assert len(ctx.visible_controls) == MAX_LIST_ITEMS
    assert all(len(item) <= 120 for item in ctx.selected_items)
