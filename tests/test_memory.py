import sqlite3
from core.lumi_schema import IntentType, LumiIntent
from core.memory import SessionMemory


def test_session_memory_close_it_followup(tmp_path):
    mem = SessionMemory(db_path=str(tmp_path / "mem.db"))
    mem.record_turn(
        "open chrome",
        LumiIntent(intent=IntentType.OPEN_APP, target="chrome", confidence=1.0),
        "Opened chrome.",
    )
    resolved = mem.resolve_contextual_command("close it")
    assert resolved is not None
    assert resolved.intent == IntentType.CLOSE_APP
    assert resolved.target == "chrome"


def test_session_memory_open_that_folder_followup(tmp_path):
    mem = SessionMemory(db_path=str(tmp_path / "mem.db"))
    mem.record_turn(
        "create folder notes on desktop",
        LumiIntent(intent=IntentType.CREATE_FOLDER, target="notes", alias_path="Desktop", confidence=1.0),
        "Created folder notes in Desktop.",
    )
    resolved = mem.resolve_contextual_command("open that folder")
    assert resolved is not None
    assert resolved.intent == IntentType.OPEN_FILE
    assert resolved.alias_path == "Desktop"


def test_session_memory_sqlite_persistence_and_preferences(tmp_path):
    db_file = str(tmp_path / "mem.db")
    mem = SessionMemory(db_path=db_file)
    mem.record_turn(
        "open notepad",
        LumiIntent(intent=IntentType.OPEN_APP, target="notepad", confidence=1.0),
        "Opened notepad.",
    )
    mem.set_preference("preferred_editor", "vscode")

    # Reload from SQLite
    mem2 = SessionMemory(db_path=db_file)
    assert mem2.get_preference("preferred_editor") == "vscode"

    with sqlite3.connect(db_file) as conn:
        count = conn.execute("SELECT COUNT(*) FROM interactions").fetchone()[0]
    assert count == 1

    mem2.clear_history()
    with sqlite3.connect(db_file) as conn:
        count_after = conn.execute("SELECT COUNT(*) FROM interactions").fetchone()[0]
    assert count_after == 0


def test_session_memory_stores_sanitized_screen_context_only(tmp_path):
    from perception.screen_context import ScreenContext

    mem = SessionMemory(db_path=str(tmp_path / "mem.db"))
    ctx = ScreenContext(
        app_name="chrome",
        window_title="X" * 500,
        active_url="https://example.com/" + ("a" * 600),
        active_tab_title="Tab Title",
        page_type="other",
        visible_controls=["Password", "SecretValue"],
        selected_items=["file1.txt"],
    )
    mem.update_screen_context(ctx)
    stored = mem.get_screen_context()

    assert stored is not None
    assert stored["app_name"] == "chrome"
    assert len(stored["window_title"]) <= 256
    assert len(stored["active_url"]) <= 512
    assert "visible_controls" not in stored
    assert "selected_items" not in stored

    mem.clear_history()
    assert mem.get_screen_context() is None
