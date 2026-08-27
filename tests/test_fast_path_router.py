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