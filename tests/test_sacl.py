import pytest
from core.lumi_schema import LumiIntent, IntentType
from security.sacl import validate_and_authorize

def test_valid_app_open():
    intent = LumiIntent(intent=IntentType.OPEN_APP, target="chrome", confidence=1.0)
    is_auth, status = validate_and_authorize(intent)
    assert is_auth is True
    assert status == "authorized"

def test_unwhitelisted_app_blocked():
    intent = LumiIntent(intent=IntentType.OPEN_APP, target="unknown_app_xyz", confidence=1.0)
    is_auth, status = validate_and_authorize(intent)
    assert is_auth is False
    assert "not in whitelist" in status

def test_blocked_intent():
    # Attempting a blocked intent directly
    intent = LumiIntent(intent=IntentType.UNKNOWN, confidence=0.0)
    intent.intent = "delete_file"  # Simulating blocked intent
    is_auth, status = validate_and_authorize(intent)
    assert is_auth is False
    assert "restricted" in status or "blocked" in status

def test_force_confirmation_intent():
    intent = LumiIntent(intent=IntentType.CREATE_FOLDER, target="new_folder", alias_path="Desktop", confidence=0.9)
    is_auth, status = validate_and_authorize(intent)
    assert is_auth is True
    assert status == "requires_confirmation"

def test_invalid_path_alias_blocked():
    intent = LumiIntent(intent=IntentType.OPEN_FILE, target="test.txt", alias_path="SecretFolder", confidence=1.0)
    is_auth, status = validate_and_authorize(intent)
    assert is_auth is False
    assert "valid whitelisted alias_path" in status and "SecretFolder" in status

def test_create_file_valid():
    intent = LumiIntent(intent=IntentType.CREATE_FILE, filename="notes.txt", alias_path="Desktop", confidence=0.95)
    is_auth, status = validate_and_authorize(intent)
    assert is_auth is True
    assert status == "requires_confirmation"

def test_create_file_path_traversal_rejected():
    intent = LumiIntent(intent=IntentType.CREATE_FILE, filename="../../evil.py", alias_path="Desktop", confidence=1.0)
    is_auth, status = validate_and_authorize(intent)
    assert is_auth is False
    assert "failed security checks" in status

def test_create_file_disallowed_extension_rejected():
    intent = LumiIntent(intent=IntentType.CREATE_FILE, filename="script.exe", alias_path="Desktop", confidence=1.0)
    is_auth, status = validate_and_authorize(intent)
    assert is_auth is False
    assert "failed security checks" in status

def test_create_file_leading_dot_rejected():
    intent = LumiIntent(intent=IntentType.CREATE_FILE, filename=".hidden.py", alias_path="Desktop", confidence=1.0)
    is_auth, status = validate_and_authorize(intent)
    assert is_auth is False
    assert "failed security checks" in status

def test_general_answer_authorized():
    intent = LumiIntent(intent=IntentType.GENERAL_ANSWER, answer="Paris is the capital of France.", confidence=0.95)
    is_auth, status = validate_and_authorize(intent)
    assert is_auth is True
    assert status == "authorized"

def test_system_info_authorized_and_executes():
    from actions.os_executor import ACTION_REGISTRY, execute_intent
    intent = LumiIntent(intent=IntentType.SYSTEM_INFO, query="time", confidence=1.0)
    is_auth, status = validate_and_authorize(intent)
    assert is_auth is True
    assert status == "authorized"
    assert "system_info" in ACTION_REGISTRY
    result = execute_intent(intent)
    assert "current time is" in result

def test_write_text_sacl_validation():
    valid = LumiIntent(intent=IntentType.WRITE_TEXT, text="Hello Professor", confidence=1.0)
    is_auth, status = validate_and_authorize(valid)
    assert is_auth is True

    empty = LumiIntent(intent=IntentType.WRITE_TEXT, text="   ", confidence=1.0)
    is_auth_empty, _ = validate_and_authorize(empty)
    assert is_auth_empty is False

def test_youtube_alias_path_redirects_safely():
    intent = LumiIntent(intent="open_file", alias_path="YouTube", confidence=1.0)
    assert intent.intent == IntentType.OPEN_URL
    assert intent.query == "https://www.youtube.com"
    assert intent.alias_path is None
    is_auth, _ = validate_and_authorize(intent)
    assert is_auth is True

def test_core_apps_whitelist():
    for app in ["explorer", "notepad", "calculator", "taskmanager"]:
        intent = LumiIntent(intent=IntentType.OPEN_APP, target=app, confidence=1.0)
        is_auth, status = validate_and_authorize(intent)
        assert is_auth is True
        assert status == "authorized"

def test_media_control_valid():
    intent = LumiIntent(intent=IntentType.MEDIA_CONTROL, media_action="play_pause", confidence=1.0)
    is_auth, status = validate_and_authorize(intent)
    assert is_auth is True
    assert status == "authorized"

def test_media_control_invalid_rejected():
    intent = LumiIntent(intent=IntentType.MEDIA_CONTROL, media_action="eject_cd", confidence=1.0)
    is_auth, status = validate_and_authorize(intent)
    assert is_auth is False
    assert "not in whitelist" in status

def test_search_file_valid():
    intent = LumiIntent(intent=IntentType.SEARCH_FILE, filename="test.txt", alias_path="Desktop", confidence=1.0)
    is_auth, status = validate_and_authorize(intent)
    assert is_auth is True
    assert status == "authorized"


def test_create_folder_valid_names():
    for folder_name in ["Reports", "My Project"]:
        intent = LumiIntent(intent=IntentType.CREATE_FOLDER, target=folder_name, alias_path="Desktop", confidence=1.0)
        is_auth, status = validate_and_authorize(intent)
        assert is_auth is True
        assert status == "requires_confirmation"


@pytest.mark.parametrize(
    "bad_target",
    [
        "",
        "   ",
        ".",
        "..",
        "../Reports",
        "..\\Reports",
        "../../Example",
        "..\\..\\Example",
        "C:\\Temp\\Evil",
        "D:\\Outside",
        "C:relative",
        "\\\\server\\share\\folder",
        "CON",
        "nul",
    ],
)
def test_create_folder_traversal_and_unsafe_targets_blocked(bad_target):
    intent = LumiIntent(intent=IntentType.CREATE_FOLDER, target=bad_target, alias_path="Desktop", confidence=1.0)
    is_auth, _ = validate_and_authorize(intent)
    assert is_auth is False


def test_create_folder_missing_or_unknown_alias_blocked():
    missing_alias = LumiIntent(intent=IntentType.CREATE_FOLDER, target="Reports", alias_path=None, confidence=1.0)
    assert validate_and_authorize(missing_alias)[0] is False

    unknown_alias = LumiIntent(intent=IntentType.CREATE_FOLDER, target="Reports", alias_path="SecretRoot", confidence=1.0)
    assert validate_and_authorize(unknown_alias)[0] is False

    missing_target = LumiIntent(intent=IntentType.CREATE_FOLDER, target=None, alias_path="Desktop", confidence=1.0)
    assert validate_and_authorize(missing_target)[0] is False


def test_open_file_required_alias_validation():
    valid = LumiIntent(intent=IntentType.OPEN_FILE, alias_path="Downloads", confidence=1.0)
    is_auth, status = validate_and_authorize(valid)
    assert is_auth is True
    assert status == "authorized"

    missing = LumiIntent(intent=IntentType.OPEN_FILE, alias_path=None, confidence=1.0)
    assert validate_and_authorize(missing)[0] is False

    unknown = LumiIntent(intent=IntentType.OPEN_FILE, alias_path="SecretRoot", confidence=1.0)
    assert validate_and_authorize(unknown)[0] is False


def test_create_folder_executor_independent_revalidation(tmp_path, monkeypatch):
    from actions.os_executor import execute_intent
    import security.sacl as sacl_mod

    allowed_root = tmp_path / "Desktop"
    allowed_root.mkdir()
    monkeypatch.setitem(sacl_mod.WHITELISTED_PATH_ALIASES, "Desktop", str(allowed_root))

    # Even if execute_intent is called directly without SACL, traversal must be blocked
    evil_intent = LumiIntent(intent=IntentType.CREATE_FOLDER, target="../../EvilDir", alias_path="Desktop", confidence=1.0)
    result = execute_intent(evil_intent)
    assert "Blocked" in result
    assert not (tmp_path.parent / "EvilDir").exists()

    # Valid folder creates strictly inside allowed_root
    good_intent = LumiIntent(intent=IntentType.CREATE_FOLDER, target="My Project", alias_path="Desktop", confidence=1.0)
    ok_result = execute_intent(good_intent)
    assert "Created folder My Project" in ok_result
    assert (allowed_root / "My Project").is_dir()


def test_create_folder_symlink_escape_rejected(tmp_path, monkeypatch):
    import os
    import security.sacl as sacl_mod

    allowed_root = tmp_path / "Desktop"
    outside_dir = tmp_path / "Outside"
    allowed_root.mkdir()
    outside_dir.mkdir()
    escape_link = allowed_root / "EscapeLink"
    try:
        os.symlink(str(outside_dir), str(escape_link), target_is_directory=True)
    except OSError:
        pytest.skip("Symlink creation requires elevated privileges on this Windows host")

    monkeypatch.setitem(sacl_mod.WHITELISTED_PATH_ALIASES, "Desktop", str(allowed_root))
    assert sacl_mod.resolve_and_verify_folder("Desktop", "EscapeLink") is None