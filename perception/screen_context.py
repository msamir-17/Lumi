from datetime import datetime, timezone
import re
from typing import Optional
from pydantic import BaseModel, Field, field_validator

MAX_TEXT_LEN = 256
MAX_URL_LEN = 512
MAX_LIST_ITEMS = 15
MAX_ITEM_LEN = 120


def _sanitize_text(value: Optional[str], max_len: int) -> Optional[str]:
    if value is None:
        return None
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value)).strip()
    if len(cleaned) > max_len:
        return cleaned[:max_len]
    return cleaned


class ScreenContext(BaseModel):
    """
    Bounded, serializable, read-only snapshot of the active Windows foreground
    application and visible UI context. Untrusted input — never an authorization source.
    """

    hwnd: Optional[int] = None
    process_name: Optional[str] = None
    app_name: str = "unknown"
    window_title: str = ""
    window_count_for_app: int = 0
    focused_control: Optional[str] = None
    active_dialog: Optional[str] = None
    active_url: Optional[str] = None
    active_tab_title: Optional[str] = None
    page_type: str = "unknown"
    chrome_tabs: list[dict[str, str]] = Field(default_factory=list)
    selected_items: list[str] = Field(default_factory=list)
    visible_controls: list[str] = Field(default_factory=list)
    captured_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    source: str = "win32"

    @field_validator("process_name", "focused_control", "active_dialog", "active_tab_title", mode="before")
    @classmethod
    def _bound_optional_text(cls, v: Optional[str]) -> Optional[str]:
        cleaned = _sanitize_text(v, MAX_TEXT_LEN)
        return cleaned if cleaned else None

    @field_validator("window_title", mode="before")
    @classmethod
    def _bound_window_title(cls, v: Optional[str]) -> str:
        return _sanitize_text(v or "", MAX_TEXT_LEN) or ""

    @field_validator("active_url", mode="before")
    @classmethod
    def _bound_url(cls, v: Optional[str]) -> Optional[str]:
        cleaned = _sanitize_text(v, MAX_URL_LEN)
        return cleaned if cleaned else None

    @field_validator("chrome_tabs", mode="before")
    @classmethod
    def _bound_chrome_tabs(cls, v: Optional[list[dict[str, str]]]) -> list[dict[str, str]]:
        if not v or not isinstance(v, list):
            return []
        bounded: list[dict[str, str]] = []
        for tab in v:
            if not isinstance(tab, dict):
                continue
            bounded.append({
                "title": _sanitize_text(tab.get("title", ""), MAX_TEXT_LEN) or "",
                "url": _sanitize_text(tab.get("url", ""), MAX_URL_LEN) or "",
                "target_type": _sanitize_text(tab.get("target_type", "page"), 32) or "page",
                "page_type": _sanitize_text(tab.get("page_type", "unknown"), 32) or "unknown",
            })
            if len(bounded) >= MAX_LIST_ITEMS:
                break
        return bounded

    @field_validator("selected_items", "visible_controls", mode="before")
    @classmethod
    def _bound_string_list(cls, v: Optional[list[str]]) -> list[str]:
        if not v:
            return []
        result: list[str] = []
        for item in v:
            cleaned = _sanitize_text(item, MAX_ITEM_LEN)
            if cleaned and cleaned not in result:
                result.append(cleaned)
            if len(result) >= MAX_LIST_ITEMS:
                break
        return result
