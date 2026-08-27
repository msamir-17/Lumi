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


def fast_path_router(transcript: str) -> Optional[LumiIntent]:
    """
    Master deterministic pre-LLM router.
    Evaluates:
    1. File search patterns ("find X in Downloads")
    2. YouTube video/song patterns ("play X on YouTube")
    3. Google web search patterns ("search google for X")
    4. Media keys ("pause music", "volume up")
    """
    clean = transcript.strip()
    lower = clean.lower()

    # 1. File Search Fast-Path
    file_intent = try_fast_path_file_search(clean)
    if file_intent is not None:
        return file_intent

    # 2. YouTube Fast-Path
    yt_patterns = [
        r"^search\s+(?:for\s+)?(.+?)\s+on\s+youtube$",
        r"^search\s+youtube\s+for\s+(.+)$",
        r"^play\s+(.+?)\s+on\s+youtube$",
        r"^play\s+(.+)$",
        r"^youtube\s+(.+)$",
    ]
    for pattern in yt_patterns:
        match = re.match(pattern, clean, flags=re.IGNORECASE)
        if match:
            query = match.group(1).strip()
            if query and query.lower() not in ("music", "song", "audio"):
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

    # 4. Media Control Fast-Path
    if lower in ("pause", "pause music", "pause song", "stop music", "resume", "unpause", "play music"):
        return LumiIntent(intent=IntentType.MEDIA_CONTROL, media_action="play_pause", confidence=1.0)
    if lower in ("volume up", "increase volume", "louder"):
        return LumiIntent(intent=IntentType.MEDIA_CONTROL, media_action="volume_up", confidence=1.0)
    if lower in ("volume down", "decrease volume", "quieter"):
        return LumiIntent(intent=IntentType.MEDIA_CONTROL, media_action="volume_down", confidence=1.0)
    if lower in ("mute", "silence", "unmute"):
        return LumiIntent(intent=IntentType.MEDIA_CONTROL, media_action="mute", confidence=1.0)
    if lower in ("next song", "skip track", "next track"):
        return LumiIntent(intent=IntentType.MEDIA_CONTROL, media_action="next_track", confidence=1.0)

    return None