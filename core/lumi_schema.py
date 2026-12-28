        # [ Spoken Text: "open chrome" ]
        #             ↓
        #     [ Llama 3.2 3B ]
        #             ↓
        # [ Pydantic Schema Validation ] 
        # - Valid?   → Return LumiIntent object
        # - Invalid? → Retry 1 time with error message
        # - Failed?  → Fallback safely to UNKNOWN intent

# Why do we use named alias_path instead of raw paths?
# We tell Llama it only knows 4 folder names: Desktop, Downloads, ProjectFolder, Documents.
# Llama is never allowed to output C:\Windows\System32 or raw file paths. This makes it impossible for Llama to attack system files!


# Line-by-Line Explanation:
# ---------------------------------------------------------------------
# IntentType is an Enum (a fixed list of allowed choices).
# Llama can ONLY pick one of these exact values. If it invents anything else,
# Pydantic will reject it immediately.
from pydantic import BaseModel, field_validator, model_validator, ValidationInfo
from typing import Optional, Any
from enum import Enum

class IntentType(str, Enum):
    OPEN_APP = 'open_app'
    CLOSE_APP = 'close_app'
    OPEN_FILE = 'open_file'
    SEARCH_FILE = 'search_file'
    CREATE_FOLDER = 'create_folder'
    CREATE_FILE = 'create_file'
    MEDIA_CONTROL = 'media_control'
    OPEN_URL = 'open_url'
    SEARCH_WEB = 'search_web'
    SEARCH_YOUTUBE = 'search_youtube'
    GENERAL_ANSWER = 'general_answer'
    SYSTEM_INFO = 'system_info'
    WRITE_TEXT = 'write_text'
    UNKNOWN = 'unknown'

class LumiIntent(BaseModel):
    intent: IntentType
    target: Optional[str] = None
    alias_path: Optional[str] = None
    filename: Optional[str] = None
    query: Optional[str] = None           # <-- ADDED THIS!
    media_action: Optional[str] = None
    answer: Optional[str] = None
    text: Optional[str] = None
    confidence: float = 1.0
    requires_confirmation: bool = False

    @field_validator('intent', mode='before')
    @classmethod
    def structural_intent_guard(cls, v: Any) -> Any:
        if not isinstance(v, str):
            return v
        
        normalized = v.lower().strip()
        synonym_map = {
            'play_music': IntentType.SEARCH_YOUTUBE,
            'play_song': IntentType.SEARCH_YOUTUBE,
            'youtube_search': IntentType.SEARCH_YOUTUBE,
            'resume_video': IntentType.MEDIA_CONTROL,
            'pause_video': IntentType.MEDIA_CONTROL,
            'resume_song': IntentType.MEDIA_CONTROL,
            'pause_song': IntentType.MEDIA_CONTROL,
            'play_again': IntentType.MEDIA_CONTROL,
            'find_file': IntentType.SEARCH_FILE,
            'search_document': IntentType.SEARCH_FILE,
            'make_file': IntentType.CREATE_FILE,
            'new_file': IntentType.CREATE_FILE,
            'make_folder': IntentType.CREATE_FOLDER,
            'new_folder': IntentType.CREATE_FOLDER,
            'web_search': IntentType.SEARCH_WEB,
            'chat': IntentType.GENERAL_ANSWER,
            'answer': IntentType.GENERAL_ANSWER,
            'question': IntentType.GENERAL_ANSWER,
            'check_battery': IntentType.SYSTEM_INFO,
            'get_time': IntentType.SYSTEM_INFO,
            'type_text': IntentType.WRITE_TEXT,
            'write': IntentType.WRITE_TEXT,
        }
        return synonym_map.get(normalized, normalized)

    @model_validator(mode='before')
    @classmethod
    def auto_redirect_youtube_app(cls, data: Any) -> Any:
        if isinstance(data, dict):
            intent = str(data.get('intent', '')).lower()
            target = str(data.get('target', '') or '').lower()
            alias_path = str(data.get('alias_path', '') or '').lower()
            query = str(data.get('query', '') or '').lower()

            # If YouTube was mistakenly placed in open_app / search_file / open_file alias_path
            if intent in ('open_app', 'search_file', 'open_file') and (
                'youtube' in target or 'youtube' in alias_path or 'youtube' in query
            ):
                data.pop('alias_path', None)
                cleaned_query = (
                    (data.get('query') or data.get('target') or '')
                    .replace('youtube', '')
                    .replace('YouTube', '')
                    .strip()
                )
                if cleaned_query:
                    data['intent'] = 'search_youtube'
                    data['query'] = cleaned_query
                else:
                    data['intent'] = 'open_url'
                    data['query'] = 'https://www.youtube.com'
        return data