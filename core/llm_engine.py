# This file handles calling Ollama, validating the JSON with Pydantic, and retrying if Llama makes a formatting error


import json
import requests
from typing import Tuple ,Optional
from pydantic import ValidationError
import re
from core.lumi_schema import LumiIntent, IntentType
from config.lumi_config import ALLOWED_MEDIA_ACTIONS
from core.system_prompt import LUMI_SYSTEM_PROMPT
from core.fast_path_router import fast_path_router

OLLAMA_URL = "http://localhost:11434/api/chat"
# MODEL_NAME = "llama3.2:3b"
MODEL_NAME = "llama3.2:1b"


def get_validated_intent(user_text: str, max_retries: int = 2, memory=None) -> LumiIntent:
    """
    Sends user text to Llama, validates output with LumiIntent schema.
    If validation fails, re-prompts once with the error message.
    """
    # Check deterministic pronoun/context resolution first
    if memory is not None:
        ctx_intent = memory.resolve_contextual_command(user_text)
        if ctx_intent:
            print(f"[Memory Context] Resolved follow-up intent: {ctx_intent.intent.value}")
            return ctx_intent

    # Check deterministic fast-path pre-router
    fast_intent = fast_path_router(user_text)
    if fast_intent:
        print(f"[Fast-Path Router] Matched deterministic intent: {fast_intent.intent.value}")
        return fast_intent

    user_content = user_text
    if memory is not None:
        hint = memory.get_context_hint()
        if hint:
            user_content = f"{user_text}\n[Context: {hint}]"

    messages = [
        {"role": "system", "content": LUMI_SYSTEM_PROMPT},
        {"role": "user", "content": user_content}
    ]

    for attempt in range(max_retries):
        payload = {
            "model": MODEL_NAME,
            "messages": messages,
            "format": "json",
            "stream": False,
            "options": {
                "num_ctx": 1024,
                "num_thread": 4,
                "temperature": 0.1
            }
        }

        try:
            response = requests.post(OLLAMA_URL, json=payload, timeout=30)
            response.raise_for_status()
            
            raw_text = response.json().get("message", {}).get("content", "").strip()
            
            # Step 1: Parse JSON string
            json_data = json.loads(raw_text)
            
            # Step 2: Validate against Pydantic schema
            validated_intent = LumiIntent(**json_data)
            return validated_intent

        except (json.JSONDecodeError, ValidationError) as err:
            # If validation fails, append the error and retry once with feedback
            print(f"[LLM Engine] Validation attempt {attempt + 1} failed: {err}")
            messages.append({"role": "assistant", "content": raw_text if 'raw_text' in locals() else ""})
            messages.append({
                "role": "user", 
                "content": f"Your output failed validation: {err}. Respond again with ONLY valid JSON matching the schema."
            })
        except Exception as req_err:
            print(f"[LLM Engine] Request error: {req_err}")
            break

    # Safe Fallback if all retries fail
    print("[LLM Engine] Failed to get valid intent after retries. Returning safe UNKNOWN fallback.")
    return LumiIntent(intent=IntentType.UNKNOWN, confidence=0.0)