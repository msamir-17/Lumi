from core.fast_path_router import try_fast_path_file_search, fast_path_router
from core.lumi_schema import IntentType

def test_fast_path_file_search_valid():
    intent = try_fast_path_file_search("find resume.pdf in downloads")
    assert intent is not None
    assert intent.intent == IntentType.SEARCH_FILE
    assert intent.filename == "resume.pdf"
    assert intent.alias_path == "Downloads"

def test_fast_path_file_search_desktop():
    intent = try_fast_path_file_search("search app.py on desktop")
    assert intent is not None
    assert intent.intent == IntentType.SEARCH_FILE
    assert intent.filename == "app.py"
    assert intent.alias_path == "Desktop"

def test_fast_path_unrecognized_folder():
    # Folder not in whitelist -> should return None and let LLM handle it
    intent = try_fast_path_file_search("find keys in kitchen")
    assert intent is None

def test_fast_path_youtube():
    intent = fast_path_router("play Believer on YouTube")
    assert intent is not None
    assert intent.intent == IntentType.SEARCH_YOUTUBE
    assert intent.query == "Believer"

def test_fast_path_media():
    intent = fast_path_router("pause music")
    assert intent is not None
    assert intent.intent == IntentType.MEDIA_CONTROL
    assert intent.media_action == "play_pause"

def test_fast_path_open_vscode_polite():
    intent = fast_path_router("Can you open the VS Code?")
    assert intent is not None
    assert intent.intent == IntentType.OPEN_APP
    assert intent.target == "vscode"

def test_fast_path_close_vscode_polite():
    intent = fast_path_router("Can you close the VS Code?")
    assert intent is not None
    assert intent.intent == IntentType.CLOSE_APP
    assert intent.target == "vscode"

def test_fast_path_open_explorer():
    intent = fast_path_router("open file explorer")
    assert intent is not None
    assert intent.intent == IntentType.OPEN_APP
    assert intent.target == "explorer"

def test_fast_path_youtube_yt_shorthand():
    intent = fast_path_router("search yt arijit singh")
    assert intent is not None
    assert intent.intent == IntentType.SEARCH_YOUTUBE
    assert intent.query == "arijit singh"

    intent2 = fast_path_router("search lofi beats on yt")
    assert intent2 is not None
    assert intent2.intent == IntentType.SEARCH_YOUTUBE
    assert intent2.query == "lofi beats"

def test_fast_path_open_youtube():
    intent = fast_path_router("Open YouTube")
    assert intent is not None
    assert intent.intent == IntentType.OPEN_URL
    assert intent.query == "https://www.youtube.com"