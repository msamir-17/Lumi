import re
from typing import Optional
import urllib.parse
import requests

from perception.screen_context import ScreenContext


CDP_ENDPOINT = "http://127.0.0.1:9222/json"
_CHROME_TITLE_SUFFIXES = (" - Google Chrome", " — Google Chrome", " - Chrome")
_SCHEMELESS_URL_RE = re.compile(r"^[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?::\d+)?(?:/[^\s]*)?$")


def _extract_tab_title_from_window(window_title: Optional[str]) -> Optional[str]:
    """Derives the active tab title by stripping a verified Chrome window suffix."""
    if not window_title or not isinstance(window_title, str):
        return None
    cleaned = window_title.strip()
    for suffix in _CHROME_TITLE_SUFFIXES:
        if cleaned.endswith(suffix):
            title = cleaned[: -len(suffix)].strip()
            return title or None
    return None


def _normalize_url_for_classification(url: Optional[str]) -> Optional[str]:
    """
    Normalizes scheme-less Omnibox URLs (e.g. 'youtube.com/results?search_query=lofi')
    for page-type classification only. Rejects arbitrary search text.
    """
    if not url or not isinstance(url, str):
        return None
    raw = url.strip()
    if not raw or any(ch.isspace() for ch in raw):
        return None

    lower = raw.lower()
    if lower.startswith(("http://", "https://", "chrome://", "chrome-search://", "about:")):
        return raw

    if _SCHEMELESS_URL_RE.match(raw):
        return f"https://{raw}"

    return None


def classify_page_type(url: Optional[str]) -> str:
    """Classifies a browser URL (including scheme-less Omnibox URLs) into a safe page_type."""
    normalized = _normalize_url_for_classification(url)
    if not normalized:
        return "unknown"

    lower = normalized.lower()
    if lower.startswith(("chrome://newtab", "chrome-search://", "about:blank")):
        return "new_tab"

    try:
        parsed = urllib.parse.urlparse(normalized)
    except Exception:
        return "unknown"

    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not parsed.netloc or "." not in host:
        return "unknown"

    path = (parsed.path or "").lower()
    query = (parsed.query or "").lower()

    if "google." in host and path.startswith("/search") and "q=" in query:
        return "google_results"

    if "youtube.com" in host or host == "youtu.be":
        if host == "youtu.be" or path.startswith("/watch") or path.startswith("/shorts"):
            return "youtube_watch"
        if path.startswith("/results"):
            return "youtube_results"
        return "youtube_home"

    return "other"


class ChromeObserver:
    """
    Read-only Chrome DevTools Protocol (CDP) context enricher with UIA/Win32 fallback.
    Only queries the local http://127.0.0.1:9222/json endpoint.
    Never assumes the first CDP target is active when multiple tabs exist.
    """

    def __init__(self, timeout_s: float = 0.25):
        self.timeout_s = timeout_s
        self.endpoint = CDP_ENDPOINT

    def _fetch_cdp_targets(self) -> Optional[list[dict]]:
        try:
            resp = requests.get(self.endpoint, timeout=self.timeout_s)
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, list):
                return None
            return [item for item in data if isinstance(item, dict)]
        except Exception:
            return None

    @staticmethod
    def _urls_match(uia_url: Optional[str], cdp_url: Optional[str]) -> bool:
        if not uia_url or not cdp_url:
            return False
        u1 = uia_url.strip().rstrip("/").lower()
        u2 = cdp_url.strip().rstrip("/").lower()
        if u1 == u2:
            return True
        u2_no_scheme = u2.removeprefix("https://").removeprefix("http://")
        return u1 == u2_no_scheme or u1 == u2_no_scheme.removeprefix("www.")

    @staticmethod
    def _extract_uia_tabs(screen_context: ScreenContext) -> list[dict[str, str]]:
        tabs: list[dict[str, str]] = []
        for item in screen_context.visible_controls:
            if item.startswith("Tab: "):
                title = item[5:].strip()
                if title:
                    tabs.append(
                        {
                            "title": title,
                            "url": "",
                            "target_type": "page",
                            "page_type": "unknown",
                        }
                    )
        return tabs

    def observe(self, screen_context: ScreenContext) -> ScreenContext:
        """
        Enriches a Chrome ScreenContext with CDP tab metadata and page_type.
        Falls back cleanly to UIA active_url, UIA tab titles, and Win32 window_title
        when CDP is unavailable.
        """
        uia_url = screen_context.active_url
        derived_title = _extract_tab_title_from_window(screen_context.window_title)
        raw_targets = self._fetch_cdp_targets()

        if raw_targets is None:
            fallback_type = classify_page_type(uia_url)
            uia_tabs = self._extract_uia_tabs(screen_context)
            return screen_context.model_copy(
                update={
                    "active_tab_title": derived_title,
                    "page_type": fallback_type,
                    "chrome_tabs": uia_tabs,
                }
            )

        page_tabs: list[dict[str, str]] = []
        for item in raw_targets:
            target_type = str(item.get("type") or "page")
            if target_type != "page":
                continue
            tab_url = str(item.get("url") or "")
            tab_title = str(item.get("title") or "")
            page_tabs.append(
                {
                    "title": tab_title,
                    "url": tab_url,
                    "target_type": target_type,
                    "page_type": classify_page_type(tab_url),
                }
            )

        matched_tab: Optional[dict[str, str]] = None
        if uia_url:
            for tab in page_tabs:
                if self._urls_match(uia_url, tab["url"]):
                    matched_tab = tab
                    break
        elif len(page_tabs) == 1:
            matched_tab = page_tabs[0]
        elif derived_title:
            title_matches = [
                tab for tab in page_tabs if tab["title"].strip().lower() == derived_title.lower()
            ]
            if len(title_matches) == 1:
                matched_tab = title_matches[0]

        if matched_tab is not None:
            active_url = matched_tab["url"] or uia_url
            active_title = matched_tab["title"] or None
            page_type = matched_tab["page_type"]
        else:
            active_url = uia_url
            active_title = None
            page_type = classify_page_type(uia_url)

        new_source = (
            f"{screen_context.source}+cdp"
            if "cdp" not in screen_context.source
            else screen_context.source
        )
        return screen_context.model_copy(
            update={
                "active_url": active_url,
                "active_tab_title": active_title,
                "page_type": page_type,
                "chrome_tabs": page_tabs,
                "source": new_source,
            }
        )
