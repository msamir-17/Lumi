import re
from typing import Optional
from core.lumi_schema import LumiIntent, IntentType
from config.lumi_config import WHITELISTED_PATH_ALIASES, ALLOWED_MEDIA_ACTIONS

# Matches: "find X in/on Y", "search X in/on Y", "locate X in Y"
FILE_SEARCH_PATTERN = re.compile(
    r"\b(?:find|search|locate)\s+(?:file\s+)?(.+?)\s+(?:in|on)\s+(\w+)(?:\s+folder|\s+directory)?\b",
    re.IGNORECASE
)

def try_fast_path_file_search(transcript: str) -> Optional[LumiIntent]:
    """
    Deterministic pre-LLM routing for file search phrasing.
    Matches 'find <file> in <folder>' and resolves to whitelisted folder aliases.
    """
    match = FILE_SEARCH_PATTERN.search(transcript)
    if not match:
        return None

    raw_filename = match.group(1).strip()
    raw_folder_str = match.group(2).strip().lower()

    # Map spoken folder names to canonical alias keys
    alias_map = {
        "desktop": "Desktop",
        "downloads": "Downloads",
        "download": "Downloads",
        "documents": "Documents",
        "document": "Documents",
        "project": "ProjectFolder",
        "projects": "ProjectFolder",
    }

    canonical_alias = alias_map.get(raw_folder_str)
    if not canonical_alias or canonical_alias not in WHITELISTED_PATH_ALIASES:
        return None  # Unrecognized folder -> fall through to LLM

    # Clean any trailing filler words from filename
    clean_filename = re.sub(r"\s+\b(?:file|document|folder)\b$", "", raw_filename, flags=re.IGNORECASE).strip()
    if not clean_filename:
        clean_filename = raw_filename

    return LumiIntent(
        intent=IntentType.SEARCH_FILE,
        filename=clean_filename,
        alias_path=canonical_alias,
        confidence=1.0,
        requires_confirmation=False,
    )


APP_SYNONYMS = {
    "vs code": "vscode",
    "vscode": "vscode",
    "visual studio code": "vscode",
    "code": "vscode",
    "chrome": "chrome",
    "google chrome": "chrome",
    "explorer": "explorer",
    "file explorer": "explorer",
    "file manager": "explorer",
    "notepad": "notepad",
    "calculator": "calculator",
    "calc": "calculator",
    "task manager": "taskmanager",
    "taskmanager": "taskmanager",
}


def _strip_polite_wrappers(text: str) -> str:
    """Normalizes polite speech wrappers and trailing punctuation for deterministic matching."""
    cleaned = re.sub(r"[?!.,]+$", "", text.strip()).strip()
    cleaned = re.sub(
        r"^(?:hey\s+lumi|lumi|please|can\s+you|could\s+you|would\s+you|kindly)\s+",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip()
    cleaned = re.sub(r"\s+please$", "", cleaned, flags=re.IGNORECASE).strip()
    return cleaned


def try_fast_path_app_control(transcript: str) -> Optional[LumiIntent]:
    """
    Deterministic pre-LLM routing for open_app / close_app on whitelisted apps.
    Handles polite phrasing like 'Can you open the VS Code?' without LLM misrouting.
    """
    cleaned = _strip_polite_wrappers(transcript)
    match = re.match(r"^(open|launch|start|close|quit|exit)\s+(?:the\s+)?(.+?)(?:\s+app)?$", cleaned, flags=re.IGNORECASE)
    if not match:
        return None

    verb = match.group(1).lower()
    raw_target = re.sub(r"\s+", " ", match.group(2).strip().lower())
    canonical_app = APP_SYNONYMS.get(raw_target)
    if not canonical_app:
        return None

    intent_type = IntentType.CLOSE_APP if verb in ("close", "quit", "exit") else IntentType.OPEN_APP
    return LumiIntent(intent=intent_type, target=canonical_app, confidence=1.0, requires_confirmation=False)


def fast_path_router(transcript: str) -> Optional[LumiIntent]:
    """
    Master deterministic pre-LLM router.
    Evaluates:
    1. App open/close patterns ("Can you open the VS Code?")
    2. File search patterns ("find X in Downloads")
    3. YouTube video/song patterns ("play X on YouTube")
    4. Google web search patterns ("search google for X")
    5. Media keys ("pause music", "volume up")
    """
    clean = _strip_polite_wrappers(transcript)
    lower = clean.lower()

    # 1. App Control Fast-Path
    app_intent = try_fast_path_app_control(transcript)
    if app_intent is not None:
        return app_intent

    # 1b. Direct Website Open Fast-Path ("open youtube", "open yt", "open google")
    if lower in ("open youtube", "open yt", "launch youtube", "open chrome and search for youtube"):
        return LumiIntent(intent=IntentType.OPEN_URL, query="https://www.youtube.com", confidence=1.0)
    if lower in ("open google", "launch google"):
        return LumiIntent(intent=IntentType.OPEN_URL, query="https://www.google.com", confidence=1.0)

    # 2. File Search Fast-Path
    file_intent = try_fast_path_file_search(clean)
    if file_intent is not None:
        return file_intent

    # 2. YouTube Fast-Path
    yt_patterns = [
        r"^search\s+(?:for\s+)?(.+?)\s+on\s+(?:youtube|yt)$",
        r"^search\s+(?:youtube|yt)\s+(?:for\s+)?(.+)$",
        r"^play\s+(.+?)\s+on\s+(?:youtube|yt)$",
        r"^play\s+(.+)$",
        r"^(?:youtube|yt)\s+(.+)$",
    ]
    for pattern in yt_patterns:
        match = re.match(pattern, clean, flags=re.IGNORECASE)
        if match:
            query = match.group(1).strip()
            generic_media = {"music", "song", "a song", "the song", "some song", "some music", "audio", "track"}
            if query.lower() in generic_media:
                return LumiIntent(intent=IntentType.MEDIA_CONTROL, media_action="play_pause", confidence=1.0)
            if query:
                return LumiIntent(intent=IntentType.SEARCH_YOUTUBE, query=query, confidence=1.0)

    # 3. Web Search Fast-Path
    web_patterns = [
        r"^search\s+google\s+for\s+(.+)$",
        r"^search\s+(?:for\s+)?(.+?)\s+on\s+(?:google|the\s+web|web)$",
        r"^google\s+(.+)$",
    ]
    for pattern in web_patterns:
        match = re.match(pattern, lower)
        if match:
            return LumiIntent(intent=IntentType.SEARCH_WEB, query=match.group(1).strip(), confidence=1.0)


# 4. Media Control Fast-Path (Catch-all for pause/resume/volume phrases)
    if any(k in lower for k in ("pause", "resume", "unpause", "stop the song", "stop song", "play again", "continue the song", "continue song")):
        # If it doesn't mention a specific new artist/song to search
        if not any(k in lower for k in ("on youtube", "search")):
            return LumiIntent(intent=IntentType.MEDIA_CONTROL, media_action="play_pause", confidence=1.0)
        elif "resume" in lower or "pause" in lower or "unpause" in lower:
            return LumiIntent(intent=IntentType.MEDIA_CONTROL, media_action="play_pause", confidence=1.0)

    if "volume up" in lower or "louder" in lower or "increase volume" in lower:
        return LumiIntent(intent=IntentType.MEDIA_CONTROL, media_action="volume_up", confidence=1.0)
    if "volume down" in lower or "quieter" in lower or "decrease volume" in lower:
        return LumiIntent(intent=IntentType.MEDIA_CONTROL, media_action="volume_down", confidence=1.0)
    if "mute" in lower or "silence" in lower:
        return LumiIntent(intent=IntentType.MEDIA_CONTROL, media_action="mute", confidence=1.0)
    if "next song" in lower or "skip track" in lower or "next track" in lower:
        return LumiIntent(intent=IntentType.MEDIA_CONTROL, media_action="next_track", confidence=1.0)

    return None