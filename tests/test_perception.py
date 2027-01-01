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


def test_chrome_observer_single_tab_and_page_classification(monkeypatch):
    import perception.chrome_observer as chrome_mod

    fake_resp = MagicMock()
    fake_resp.json.return_value = [
        {"type": "page", "title": "Arijit Singh - YouTube", "url": "https://www.youtube.com/results?search_query=arijit"}
    ]
    fake_resp.raise_for_status.return_value = None
    monkeypatch.setattr(chrome_mod.requests, "get", lambda url, timeout: fake_resp)

    base = ScreenContext(hwnd=1, process_name="chrome.exe", app_name="chrome", window_title="YouTube - Google Chrome")
    enriched = chrome_mod.ChromeObserver().observe(base)

    assert enriched.active_url == "https://www.youtube.com/results?search_query=arijit"
    assert enriched.active_tab_title == "Arijit Singh - YouTube"
    assert enriched.page_type == "youtube_results"
    assert len(enriched.chrome_tabs) == 1
    assert "cdp" in enriched.source


def test_chrome_observer_multiple_tabs_with_and_without_uia_match(monkeypatch):
    import perception.chrome_observer as chrome_mod

    tabs = [
        {"type": "page", "title": "New Tab", "url": "chrome://newtab/"},
        {"type": "page", "title": "Believer - YouTube", "url": "https://www.youtube.com/watch?v=7wtfhZwyrcc"},
    ]
    fake_resp = MagicMock()
    fake_resp.json.return_value = tabs
    fake_resp.raise_for_status.return_value = None
    monkeypatch.setattr(chrome_mod.requests, "get", lambda url, timeout: fake_resp)

    # Case A: UIA active_url matches second tab
    base_matched = ScreenContext(app_name="chrome", active_url="youtube.com/watch?v=7wtfhZwyrcc", source="win32+uia")
    res_matched = chrome_mod.ChromeObserver().observe(base_matched)
    assert res_matched.active_tab_title == "Believer - YouTube"
    assert res_matched.page_type == "youtube_watch"
    assert len(res_matched.chrome_tabs) == 2

    # Case B: No UIA active_url -> never assume first tab is active
    base_unmatched = ScreenContext(app_name="chrome", active_url=None, source="win32")
    res_unmatched = chrome_mod.ChromeObserver().observe(base_unmatched)
    assert res_unmatched.active_tab_title is None
    assert res_unmatched.active_url is None
    assert res_unmatched.page_type == "unknown"
    assert len(res_unmatched.chrome_tabs) == 2


def test_chrome_observer_cdp_unavailable_falls_back_to_uia_and_invalid_json(monkeypatch):
    import perception.chrome_observer as chrome_mod

    def raise_conn_err(url, timeout):
        raise RuntimeError("Connection refused")

    monkeypatch.setattr(chrome_mod.requests, "get", raise_conn_err)
    base = ScreenContext(app_name="chrome", active_url="https://www.google.com/search?q=lumi", source="win32+uia")
    fallback = chrome_mod.ChromeObserver().observe(base)
    assert fallback.active_url == "https://www.google.com/search?q=lumi"
    assert fallback.page_type == "google_results"
    assert fallback.chrome_tabs == []

    # Invalid JSON payload (dict instead of list)
    bad_resp = MagicMock()
    bad_resp.json.return_value = {"unexpected": True}
    bad_resp.raise_for_status.return_value = None
    monkeypatch.setattr(chrome_mod.requests, "get", lambda url, timeout: bad_resp)
    res_bad = chrome_mod.ChromeObserver().observe(base)
    assert res_bad.page_type == "google_results"
    assert res_bad.chrome_tabs == []


def test_chrome_page_type_classifications():
    from perception.chrome_observer import classify_page_type

    assert classify_page_type("chrome://newtab/") == "new_tab"
    assert classify_page_type("https://www.google.com/search?q=python") == "google_results"
    assert classify_page_type("https://www.youtube.com/") == "youtube_home"
    assert classify_page_type("https://www.youtube.com/results?search_query=lofi") == "youtube_results"
    assert classify_page_type("https://www.youtube.com/watch?v=abc12345678") == "youtube_watch"
    assert classify_page_type("https://github.com/openai") == "other"
    assert classify_page_type("") == "unknown"


def test_pipeline_observes_screen_context_and_handles_failure(monkeypatch):
    import threading
    from core.lumi_schema import IntentType, LumiIntent
    import pipeline.lumi_pipeline as pipeline_mod

    def _run_one_turn(window_obs, chrome_obs):
        pipe = pipeline_mod.LumiPipeline.__new__(pipeline_mod.LumiPipeline)
        pipe.state = pipeline_mod.PipelineState.IDLE
        pipe.on_state_change = None
        pipe.listening_enabled = threading.Event()
        pipe.listening_enabled.set()
        pipe.memory = MagicMock()
        pipe.window_observer = window_obs
        pipe.chrome_observer = chrome_obs
        pipe.wake_listener = MagicMock()
        pipe.wake_listener.listen_for_wake_word.side_effect = [True, KeyboardInterrupt()]
        pipe.stt = MagicMock()
        pipe.tts = MagicMock()

        monkeypatch.setattr(pipe, "_capture_and_transcribe_with_retry", lambda max_attempts=2: "open youtube")
        captured_calls = []

        def fake_get_intent(text, memory=None, screen_context=None):
            captured_calls.append((text, screen_context))
            return LumiIntent(intent=IntentType.GENERAL_ANSWER, answer="ok", confidence=1.0)

        monkeypatch.setattr(pipeline_mod, "get_validated_intent", fake_get_intent)
        monkeypatch.setattr(pipeline_mod, "validate_and_authorize", lambda i: (True, "authorized"))
        monkeypatch.setattr(pipeline_mod, "execute_intent", lambda i: "done")

        pipe.run_voice_loop()
        return captured_calls, pipe.memory

    # 1. Valid Chrome observation + enrichment passed to intent resolution
    win_obs = MagicMock()
    base_ctx = ScreenContext(app_name="chrome", window_title="Google Chrome")
    enriched_ctx = ScreenContext(app_name="chrome", page_type="youtube_home", source="win32+cdp")
    win_obs.observe.return_value = base_ctx
    chr_obs = MagicMock()
    chr_obs.observe.return_value = enriched_ctx

    calls, mem = _run_one_turn(win_obs, chr_obs)
    assert len(calls) == 1
    assert calls[0][1] == enriched_ctx
    mem.update_screen_context.assert_called_once_with(enriched_ctx)

    # 2. Observer failure does not break voice processing
    failing_win = MagicMock()
    failing_win.observe.side_effect = RuntimeError("Win32 error")
    calls2, _ = _run_one_turn(failing_win, MagicMock())
    assert len(calls2) == 1
    assert calls2[0][1] is None


def test_get_validated_intent_backward_compatible_without_screen_context():
    from core.llm_engine import get_validated_intent

    intent = get_validated_intent("open chrome")
    assert intent.intent.value == "open_app"
    assert intent.target == "chrome"


def test_chrome_deep_uia_tree_depth7_and_tab_items(monkeypatch):
    class FakeControl:
        def __init__(self, ctype, name, value=None, children=None):
            self.ControlTypeName = ctype
            self.Name = name
            self.IsPassword = False
            self._value = value
            self._children = children or []

        def GetValuePattern(self):
            return SimpleNamespace(Value=self._value) if self._value is not None else None

        def GetChildren(self):
            return self._children

    omnibox = FakeControl("EditControl", "Address and search bar", value="youtube.com/results?search_query=lofi")
    tab1 = FakeControl("TabItemControl", "lofi - YouTube")
    tab2 = FakeControl("TabItemControl", "Google")
    toolbar = FakeControl("ToolBarControl", "Toolbar", children=[omnibox, tab1, tab2])

    # Nest toolbar 7 levels deep inside PaneControls
    node = toolbar
    for depth_idx in range(6, 0, -1):
        node = FakeControl("PaneControl", f"Container_{depth_idx}", children=[node])

    fake_auto = SimpleNamespace(
        ControlFromHandle=lambda h: node,
        GetFocusedControl=lambda: omnibox,
    )
    monkeypatch.setattr(uia_mod, "auto", fake_auto)

    observer = uia_mod.UIAObserver()
    data = observer.inspect_window(hwnd=1234, app_name="chrome")
    assert data["active_url"] == "youtube.com/results?search_query=lofi"
    assert "Tab: lofi - YouTube" in data["visible_controls"]
    assert "Tab: Google" in data["visible_controls"]

    # Non-chrome apps retain shallow max_depth=4 bound
    word_data = observer.inspect_window(hwnd=1234, app_name="word")
    assert word_data["active_url"] is None


def test_chrome_uia_timeout_and_unavailable(monkeypatch):
    monkeypatch.setattr(uia_mod, "auto", None)
    assert uia_mod.UIAObserver().inspect_window(hwnd=1, app_name="chrome") == {}

    clock = [0.0]

    def advancing_clock():
        clock[0] += 0.5
        return clock[0]

    monkeypatch.setattr(uia_mod.time, "monotonic", advancing_clock)
    fake_root = SimpleNamespace(ControlTypeName="PaneControl", Name="Chrome", IsPassword=False, GetChildren=lambda: [])
    monkeypatch.setattr(uia_mod, "auto", SimpleNamespace(ControlFromHandle=lambda h: fake_root, GetFocusedControl=lambda: None))

    data = uia_mod.UIAObserver(chrome_timeout_s=0.1).inspect_window(hwnd=1, app_name="chrome")
    assert data["active_url"] is None
    assert data["visible_controls"] == []


def test_schemeless_url_classification_and_search_text_rejection():
    from perception.chrome_observer import classify_page_type

    assert classify_page_type("youtube.com/results?search_query=lofi") == "youtube_results"
    assert classify_page_type("google.com/search?q=python") == "google_results"
    assert classify_page_type("www.youtube.com/watch?v=example") == "youtube_watch"
    # Arbitrary search text must NOT be turned into a URL
    assert classify_page_type("arijit singh songs") == "unknown"
    assert classify_page_type("python") == "unknown"


def test_chrome_observer_cdp_unavailable_window_title_and_uia_tabs(monkeypatch):
    import perception.chrome_observer as chrome_mod

    monkeypatch.setattr(chrome_mod.requests, "get", MagicMock(side_effect=RuntimeError("timeout")))

    base = ScreenContext(
        app_name="chrome",
        window_title="Believer - YouTube - Google Chrome",
        active_url=None,
        visible_controls=["Tab: Believer - YouTube", "Tab: Gmail"],
        source="win32+uia",
    )
    enriched = chrome_mod.ChromeObserver().observe(base)

    assert enriched.active_tab_title == "Believer - YouTube"
    assert enriched.active_url is None  # Never fabricated
    assert enriched.page_type == "unknown"
    assert enriched.chrome_tabs == [
        {"title": "Believer - YouTube", "url": "", "target_type": "page", "page_type": "unknown"},
        {"title": "Gmail", "url": "", "target_type": "page", "page_type": "unknown"},
    ]


def test_chrome_observer_ambiguous_cdp_tabs_remain_unknown(monkeypatch):
    import perception.chrome_observer as chrome_mod

    dup_tabs = [
        {"type": "page", "title": "YouTube", "url": "https://www.youtube.com/"},
        {"type": "page", "title": "YouTube", "url": "https://www.youtube.com/results?search_query=lofi"},
    ]
    fake_resp = MagicMock()
    fake_resp.json.return_value = dup_tabs
    fake_resp.raise_for_status.return_value = None
    monkeypatch.setattr(chrome_mod.requests, "get", lambda url, timeout: fake_resp)

    base = ScreenContext(
        app_name="chrome",
        window_title="YouTube - Google Chrome",
        active_url=None,
        source="win32",
    )
    res = chrome_mod.ChromeObserver().observe(base)
    assert res.active_tab_title is None
    assert res.active_url is None
    assert res.page_type == "unknown"
    assert len(res.chrome_tabs) == 2
