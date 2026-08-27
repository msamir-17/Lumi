import re
import urllib.parse
import urllib.request
from typing import Optional

# YouTube Video IDs are strictly 11 alphanumeric characters (plus '_' and '-')
YOUTUBE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")

def get_top_video_id(query: str, timeout_s: float = 3.0) -> Optional[str]:
    """
    Fetches YouTube search results and extracts the first valid video ID.
    Returns None on any network error, timeout, or malformed candidate string.
    """
    safe_query = urllib.parse.quote_plus(query.strip())
    search_url = f"https://www.youtube.com/results?search_query={safe_query}"

    try:
        # Standard browser User-Agent header
        req = urllib.request.Request(search_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
    except Exception:
        return None  # On any network failure, fallback gracefully

    # Search for videoId in embedded page data
    match = re.search(r'"videoId":"([A-Za-z0-9_-]{11})"', html)
    if not match:
        return None

    candidate = match.group(1)

    # Strict validation gate before trusting the extracted ID
    if not YOUTUBE_ID_PATTERN.match(candidate):
        return None

    return candidate


def build_youtube_url(query: str) -> tuple[str, bool]:
    """
    Returns (url, is_direct_video).
    If a valid video ID was found: returns watch URL and True.
    If not found: falls back to search-results URL and False.
    """
    video_id = get_top_video_id(query)
    if video_id:
        return f"https://www.youtube.com/watch?v={video_id}", True

    safe_query = urllib.parse.quote_plus(query.strip() if query else "trending")
    return f"https://www.youtube.com/results?search_query={safe_query}", False