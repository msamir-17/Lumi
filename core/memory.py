from collections import deque
import os
import re
import sqlite3
from typing import Optional

from core.lumi_schema import IntentType, LumiIntent


DEFAULT_DB_PATH = os.path.join(
    os.path.abspath(os.path.join(os.path.dirname(__file__), "..")),
    "logs",
    "lumi_memory.db",
)


class SessionMemory:
    """
    Lightweight short-term session context + SQLite persistent history.
    Enables follow-up commands ('close it', 'open that folder') and user preferences
    with minimal RAM overhead.
    """

    def __init__(self, db_path: str = DEFAULT_DB_PATH, max_turns: int = 5):
        self.db_path = db_path
        self.recent_turns: deque[tuple[str, str, str]] = deque(maxlen=max_turns)
        self.last_app: Optional[str] = None
        self.last_folder: Optional[str] = None
        self.last_query: Optional[str] = None
        self.last_intent: Optional[str] = None
        self.last_screen_context: Optional[dict] = None
        self._init_db()

    def _init_db(self):
        try:
            os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS interactions (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                        user_text TEXT NOT NULL,
                        intent TEXT NOT NULL,
                        target TEXT,
                        response TEXT
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS preferences (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    )
                    """
                )
                conn.commit()
        except Exception as e:
            print(f"[Memory] SQLite initialization warning: {e}")

    def resolve_contextual_command(self, user_text: str) -> Optional[LumiIntent]:
        """
        Deterministically resolves pronoun follow-ups ('close it', 'open that folder')
        using the current session's structured state.
        """
        cleaned = re.sub(r"[?!.,]+$", "", user_text.strip().lower()).strip()

        if cleaned in ("close", "close it", "close that", "close this", "quit it", "exit it", "close the app") and self.last_app:
            return LumiIntent(intent=IntentType.CLOSE_APP, target=self.last_app, confidence=1.0)

        if cleaned in ("open it", "open that", "open that folder", "show it"):
            if self.last_intent in ("create_folder", "search_file", "open_file") and self.last_folder:
                return LumiIntent(intent=IntentType.OPEN_FILE, alias_path=self.last_folder, confidence=1.0)
            if self.last_app and self.last_intent == "close_app":
                return LumiIntent(intent=IntentType.OPEN_APP, target=self.last_app, confidence=1.0)

        return None

    def get_context_hint(self) -> str:
        """Returns a compact 1-line context hint for the LLM without bloating num_ctx."""
        parts = []
        if self.last_intent:
            parts.append(f"last_intent={self.last_intent}")
        if self.last_app:
            parts.append(f"last_app={self.last_app}")
        if self.last_folder:
            parts.append(f"last_folder={self.last_folder}")
        if self.last_query:
            parts.append(f"last_query={self.last_query}")
        return ", ".join(parts)

    def record_turn(self, user_text: str, intent: LumiIntent, response: str):
        """Updates in-memory state and persists the turn to SQLite."""
        intent_val = intent.intent.value if hasattr(intent.intent, "value") else str(intent.intent)
        self.last_intent = intent_val
        self.recent_turns.append((user_text, intent_val, response))

        if intent_val in ("open_app", "close_app") and intent.target:
            self.last_app = intent.target.strip().lower()
        if intent.alias_path:
            self.last_folder = intent.alias_path
        if intent.query:
            self.last_query = intent.query

        target_summary = intent.target or intent.alias_path or intent.query or intent.filename
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    "INSERT INTO interactions (user_text, intent, target, response) VALUES (?, ?, ?, ?)",
                    (user_text, intent_val, target_summary, response),
                )
                conn.commit()
        except Exception as e:
            print(f"[Memory] Failed to persist interaction: {e}")

    def set_preference(self, key: str, value: str):
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    "INSERT INTO preferences (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, value),
                )
                conn.commit()
        except Exception as e:
            print(f"[Memory] Failed to save preference: {e}")

    def get_preference(self, key: str, default: Optional[str] = None) -> Optional[str]:
        try:
            with sqlite3.connect(self.db_path) as conn:
                row = conn.execute("SELECT value FROM preferences WHERE key = ?", (key,)).fetchone()
                return row[0] if row else default
        except Exception:
            return default

    def update_screen_context(self, screen_context) -> None:
        """Stores only sanitized, non-sensitive active-window metadata for the session."""
        if screen_context is None:
            self.last_screen_context = None
            return
        if hasattr(screen_context, "model_dump"):
            raw = screen_context.model_dump()
        elif isinstance(screen_context, dict):
            raw = screen_context
        else:
            return

        self.last_screen_context = {
            "app_name": str(raw.get("app_name") or "unknown")[:64],
            "window_title": str(raw.get("window_title") or "")[:256],
            "active_url": str(raw["active_url"])[:512] if raw.get("active_url") else None,
            "active_tab_title": str(raw["active_tab_title"])[:256] if raw.get("active_tab_title") else None,
            "page_type": str(raw.get("page_type") or "unknown")[:32],
            "active_dialog": str(raw["active_dialog"])[:256] if raw.get("active_dialog") else None,
            "captured_at": raw.get("captured_at"),
            "source": str(raw.get("source") or "win32")[:32],
        }

    def get_screen_context(self) -> Optional[dict]:
        return self.last_screen_context

    def clear_history(self):
        self.recent_turns.clear()
        self.last_app = None
        self.last_folder = None
        self.last_query = None
        self.last_intent = None
        self.last_screen_context = None
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("DELETE FROM interactions")
                conn.commit()
        except Exception as e:
            print(f"[Memory] Failed to clear history: {e}")
