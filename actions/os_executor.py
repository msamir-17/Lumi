from datetime import datetime
import os
import subprocess
import time
import urllib.parse
import webbrowser
from typing import Callable, Dict
import psutil

from config.lumi_config import WHITELISTED_APPS
from core.lumi_schema import LumiIntent
from security.sacl import (
    resolve_and_verify_path,
    resolve_and_verify_folder,
    bounded_file_search,
)
from security.audit_log import append_audit_entry
from actions.media_control import send_media_key
from actions.youtube_helper import build_youtube_url
from actions.browser_control import (
    VK_CONTROL,
    VK_V,
    _send_combo,
    _set_clipboard_text,
    open_url_in_existing_chrome_tab,
    search_chrome_omnibox,
    search_youtube_smart,
)


def _build_google_search_url(query: str) -> str:
    safe_query = urllib.parse.quote_plus(query.strip() if query else "news")
    return f"https://www.google.com/search?q={safe_query}"


def _execute_open_folder(resolved_path: str) -> str:
    """Opens folder in Windows File Explorer using list arguments (never shell strings)."""
    if os.path.exists(resolved_path):
        subprocess.Popen(["explorer.exe", resolved_path])
        return f"Opened {os.path.basename(resolved_path)} in File Explorer."
    return "Target folder does not exist on disk."


def _execute_create_file(resolved_path: str) -> str:
    filename = os.path.basename(resolved_path)
    code_exe = WHITELISTED_APPS.get("code") or WHITELISTED_APPS.get("vscode")

    if os.path.exists(resolved_path):
        if code_exe and os.path.exists(code_exe):
            subprocess.Popen([code_exe, resolved_path])
        return f"File {filename} already exists. Opened it in VS Code."

    with open(resolved_path, "w", encoding="utf-8") as f:
        f.write("")

    if code_exe and os.path.exists(code_exe):
        subprocess.Popen([code_exe, resolved_path])

    return f"Created {filename} and opened it in VS Code."


def _execute_search_file(alias_path: str, filename: str) -> str:
    """Searches for a file within alias_path; falls back to web search if not found."""
    result = bounded_file_search(alias_path, filename)
    if result is not None:
        subprocess.Popen(["explorer.exe", f"/select,{result}"])
        return f"Found {filename} in {alias_path}, showing it in File Explorer."

    fallback_url = _build_google_search_url(filename)
    webbrowser.open(fallback_url)
    msg = f"Could not find '{filename}' on your {alias_path} — searching the web instead."
    append_audit_entry({"search_file_fallback": filename, "alias": alias_path}, True, "not_found_fallback", msg)
    return msg


def _handle_open_app(intent: LumiIntent, raw_dict: dict) -> str:
    app_key = (intent.target or "").strip().lower()
    if app_key not in WHITELISTED_APPS:
        return f"Application {intent.target} is not in whitelist."

    app_path = WHITELISTED_APPS[app_key]
    if not os.path.exists(app_path):
        msg = f"Application {intent.target} not found on disk."
        append_audit_entry(raw_dict, False, "not_found", msg)
        return msg

    if app_key == "chrome":
        subprocess.Popen([app_path, "--profile-directory=Default"])
    else:
        subprocess.Popen([app_path])

    msg = f"Opened {intent.target}."
    append_audit_entry(raw_dict, True, "executed", msg)
    return msg


def _handle_close_app(intent: LumiIntent, raw_dict: dict) -> str:
    app_key = (intent.target or "").strip().lower()
    if app_key not in WHITELISTED_APPS:
        return f"Application {intent.target} is not in whitelist."

    exe_name = os.path.basename(WHITELISTED_APPS[app_key]).lower()
    terminated = False
    for proc in psutil.process_iter(["name"]):
        if proc.info["name"] and proc.info["name"].lower() == exe_name:
            proc.terminate()
            terminated = True

    if terminated:
        msg = f"Closed {intent.target}."
        append_audit_entry(raw_dict, True, "executed", msg)
        return msg
    return f"{intent.target} was not running."


def _handle_media_control(intent: LumiIntent, raw_dict: dict) -> str:
    action = intent.media_action or "play_pause"
    if send_media_key(action):
        msg = f"Media command {action.replace('_', ' ')} executed."
        append_audit_entry(raw_dict, True, "executed", msg)
        return msg
    return "Failed to send media key."


def _handle_search_file(intent: LumiIntent, raw_dict: dict) -> str:
    alias = intent.alias_path or "Desktop"
    fname = intent.filename or intent.target or ""
    msg = _execute_search_file(alias, fname)
    append_audit_entry(raw_dict, True, "executed", msg)
    return msg


def _handle_open_file(intent: LumiIntent, raw_dict: dict) -> str:
    if not intent.alias_path:
        msg = "Blocked: open_file requires a valid folder alias."
        append_audit_entry(raw_dict, False, "blocked", msg)
        return msg
    target_dir = resolve_and_verify_path(intent.alias_path)
    if target_dir:
        msg = _execute_open_folder(target_dir)
        append_audit_entry(raw_dict, True, "executed", msg)
        return msg
    msg = f"Could not open {intent.alias_path}."
    append_audit_entry(raw_dict, False, "blocked", msg)
    return msg


def _handle_create_file(intent: LumiIntent, raw_dict: dict) -> str:
    alias = intent.alias_path or "Desktop"
    fname = intent.filename or "notes.txt"
    resolved_file = resolve_and_verify_path(alias, fname)
    if resolved_file:
        msg = _execute_create_file(resolved_file)
        append_audit_entry(raw_dict, True, "executed", msg)
        return msg
    return "Failed to verify file path authorization."


def _handle_create_folder(intent: LumiIntent, raw_dict: dict) -> str:
    if not intent.alias_path or not intent.target:
        msg = "Blocked: create_folder requires both a folder name and an allowed location."
        append_audit_entry(raw_dict, False, "blocked", msg)
        return msg

    # Independent revalidation right before creation reduces TOCTOU windows,
    # though OS-level NTFS junction/symlink races cannot be completely eliminated.
    target_dir = resolve_and_verify_folder(intent.alias_path, intent.target)
    if not target_dir:
        msg = "Blocked: Folder name or location failed security verification."
        append_audit_entry(raw_dict, False, "blocked", msg)
        return msg

    if os.path.lexists(target_dir):
        msg = f"Folder {intent.target.strip()} already exists in {intent.alias_path}."
        append_audit_entry(raw_dict, True, "executed", msg)
        return msg

    os.makedirs(target_dir, exist_ok=False)
    msg = f"Created folder {intent.target.strip()} in {intent.alias_path}."
    append_audit_entry(raw_dict, True, "executed", msg)
    return msg


def _handle_search_youtube(intent: LumiIntent, raw_dict: dict) -> str:
    search_text = (intent.query or intent.target or "trending music").strip()
    url, is_direct_video = build_youtube_url(search_text)
    mode = search_youtube_smart(search_text, url)

    if mode == "youtube_search_bar":
        msg = f"Searched for {search_text} in YouTube search bar."
    elif is_direct_video:
        msg = f"Playing {search_text} on YouTube."
    else:
        msg = f"Opened YouTube search results for {search_text} — pick a video to play."

    append_audit_entry(raw_dict, True, "executed", msg)
    return msg


def _handle_search_web(intent: LumiIntent, raw_dict: dict) -> str:
    query_str = (intent.query or intent.target or "news").strip()
    if query_str.startswith("http://") or query_str.startswith("https://"):
        open_url_in_existing_chrome_tab(query_str)
        msg = f"Opened {query_str}."
    else:
        url = _build_google_search_url(query_str)
        search_chrome_omnibox(query_str, url)
        msg = f"Searching web for {query_str}."
    append_audit_entry(raw_dict, True, "executed", msg)
    return msg


def _handle_general_answer(intent: LumiIntent, raw_dict: dict) -> str:
    msg = (intent.answer or "I am not sure about that.").strip()
    append_audit_entry(raw_dict, True, "executed", msg)
    return msg


def _handle_system_info(intent: LumiIntent, raw_dict: dict) -> str:
    q = (intent.query or intent.target or "status").strip().lower()
    now = datetime.now()

    if "time" in q:
        msg = f"The current time is {now.strftime('%I:%M %p')}."
    elif "date" in q or "day" in q:
        msg = f"Today is {now.strftime('%A, %B %d, %Y')}."
    elif "battery" in q:
        battery = psutil.sensors_battery()
        if battery is None:
            msg = "Battery information is not available on this device."
        else:
            plug = "plugged in" if battery.power_plugged else "on battery"
            msg = f"Battery is at {battery.percent:.0f}% and {plug}."
    elif "ram" in q or "memory" in q:
        mem = psutil.virtual_memory()
        free_gb = mem.available / (1024 ** 3)
        msg = f"RAM usage is {mem.percent:.0f}%, with {free_gb:.1f} GB available."
    elif "cpu" in q:
        cpu = psutil.cpu_percent(interval=0.2)
        msg = f"CPU usage is currently {cpu:.0f}%."
    else:
        mem = psutil.virtual_memory()
        battery = psutil.sensors_battery()
        bat_part = f" Battery is {battery.percent:.0f}%." if battery else ""
        msg = f"It is {now.strftime('%I:%M %p')}. RAM usage is {mem.percent:.0f}%.{bat_part}"

    append_audit_entry(raw_dict, True, "executed", msg)
    return msg


def _handle_write_text(intent: LumiIntent, raw_dict: dict) -> str:
    content = (intent.text or intent.answer or "").strip()
    if not content:
        return "No text provided to write."

    if _set_clipboard_text(content):
        time.sleep(0.05)
        _send_combo(VK_CONTROL, VK_V)
        msg = "Typed the text into the active window."
        append_audit_entry(raw_dict, True, "executed", msg)
        return msg
    return "Could not access the clipboard to write text."


ActionHandler = Callable[[LumiIntent, dict], str]

ACTION_REGISTRY: Dict[str, ActionHandler] = {
    "open_app": _handle_open_app,
    "close_app": _handle_close_app,
    "media_control": _handle_media_control,
    "search_file": _handle_search_file,
    "open_file": _handle_open_file,
    "create_file": _handle_create_file,
    "create_folder": _handle_create_folder,
    "search_youtube": _handle_search_youtube,
    "search_web": _handle_search_web,
    "open_url": _handle_search_web,
    "general_answer": _handle_general_answer,
    "system_info": _handle_system_info,
    "write_text": _handle_write_text,
}


def execute_intent(intent: LumiIntent) -> str:
    """Dispatches a SACL-authorized LumiIntent to its registered handler."""
    intent_val = intent.intent.value if hasattr(intent.intent, "value") else str(intent.intent)
    raw_dict = intent.model_dump()

    try:
        handler = ACTION_REGISTRY.get(intent_val)
        if handler is None:
            return "Command was not recognized or permitted."
        return handler(intent, raw_dict)
    except Exception as e:
        error_msg = f"Execution error: {str(e)}"
        append_audit_entry(raw_dict, False, "execution_error", error_msg)
        return f"Error executing command: {str(e)}"
