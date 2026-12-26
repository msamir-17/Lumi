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
