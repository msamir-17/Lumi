import enum
import os
import re
import subprocess
import time
from typing import Optional
import threading
import requests

from audio.wake_word_listener import WakeWordListener
from audio.vad_capture import capture_speech_vad
from audio.stt_engine import SpeechToTextEngine
from core.llm_engine import get_validated_intent
from core.lumi_schema import LumiIntent, IntentType
from core.memory import SessionMemory
from perception.chrome_observer import ChromeObserver
from perception.window_observer import WindowObserver
from security.sacl import validate_and_authorize
from actions.os_executor import execute_intent
from actions.tts_engine import TextToSpeechEngine

# Whisper hallucination stoplist
HALLUCINATION_STOPLIST = {
    "thank you", "thank you.", "thanks for watching", 
    "thanks for watching.", "okay", "bye", "you're welcome.", "you're welcome",
    "alexa",
}
HALLUCINATION_SUBSTRINGS = (
    "this is the end of the video",
    "thanks for watching",
    "bye, everyone",
    "bye everyone",
    "we can hear the dialogue",
)

_NEGATIVE_CONFIRM_RE = re.compile(
    r"\b(?:no|not|nope|nah|nahi|nahin|na|mat|mat karo|cancel|stop|abort|dont|don t|do not|never|ruk|ruko|ruk jao|band|but|wait)\b"
)
_AFFIRMATIVE_CONFIRM_RE = re.compile(
    r"\b(?:yes|yeah|yep|yup|sure|confirm|confirmed|do it|yes do it|okay do it|go ahead|proceed|ok|okay|haan|han|hanji|haan karo|kar do|kardo|theek hai|thik hai|bilkul)\b"
)


def is_confirmation_affirmative(reply_text: str) -> bool:
    """
    Conservative confirmation parser:
    - Normalizes punctuation and whitespace.
    - Rejects immediately if any negative/contradictory English or Hinglish phrase is present.
    - Accepts only clear word-boundary affirmative phrases; fails closed on ambiguity.
    """
    normalized = re.sub(r"[^\w\s]", " ", (reply_text or "").lower())
    normalized = re.sub(r"\s+", " ", normalized).strip()
    if not normalized:
        return False
    if _NEGATIVE_CONFIRM_RE.search(normalized):
        return False
    return bool(_AFFIRMATIVE_CONFIRM_RE.search(normalized))

class PipelineState(enum.Enum):
    IDLE = "IDLE"
    WAKE_DETECTED = "WAKE_DETECTED"
    LISTENING = "LISTENING"
    TRANSCRIBING = "TRANSCRIBING"
    THINKING = "THINKING"
    VALIDATING = "VALIDATING"
    CONFIRMING = "CONFIRMING"
    EXECUTING = "EXECUTING"
    SPEAKING = "SPEAKING"

class LumiPipeline:
    def __init__(
        self,
        on_state_change=None,
        window_observer: Optional[WindowObserver] = None,
        chrome_observer: Optional[ChromeObserver] = None,
    ):
        self.state = PipelineState.IDLE
        self.on_state_change = on_state_change
        self.listening_enabled = threading.Event()
        self.listening_enabled.set()  # Listening enabled by default on start
        self._ensure_ollama_running()
        self.memory = SessionMemory()
        self.window_observer = window_observer if window_observer is not None else WindowObserver()
        self.chrome_observer = chrome_observer if chrome_observer is not None else ChromeObserver()
        self.wake_listener = WakeWordListener(model_name="alexa", threshold=0.5)
        self.stt = SpeechToTextEngine(model_size="small", compute_type="int8")
        self.tts = TextToSpeechEngine()

    def _ensure_ollama_running(self):
        """Checks if Ollama is reachable; if not, attempts to start it in the background."""
        try:
            requests.get("http://localhost:11434/api/tags", timeout=1.5)
            return
        except Exception:
            pass

        ollama_exe = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe")
        if os.path.exists(ollama_exe):
            print("[LLM Engine] Ollama was not running. Starting Ollama server in background...")
            try:
                subprocess.Popen(
                    [ollama_exe, "serve"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                for _ in range(10):
                    time.sleep(0.5)
                    try:
                        requests.get("http://localhost:11434/api/tags", timeout=1.0)
                        print("[LLM Engine] Ollama server started successfully!")
                        return
                    except Exception:
                        continue
            except Exception as e:
                print(f"[LLM Engine] Failed to auto-start Ollama: {e}")

        print("[LLM Engine] ⚠️ WARNING: Ollama is NOT running at localhost:11434. Start Ollama before speaking complex commands.")

    def _set_state(self, new_state: PipelineState):
        self.state = new_state
        if self.on_state_change:
            self.on_state_change(new_state.value)

    def _capture_and_transcribe_with_retry(self, max_attempts: int = 2) -> str:
        """
        Captures speech and transcribes it. If silence or an empty/hallucinated
        transcript is detected, prompts the user and re-listens once without
        requiring the wake word again.
        """
        for attempt in range(1, max_attempts + 1):
            if not self.listening_enabled.is_set():
                return ""

            self._set_state(PipelineState.LISTENING)
            audio_data = capture_speech_vad(silence_duration_ms=800, max_timeout_s=8.0)

            if not self.listening_enabled.is_set():
                return ""

            if audio_data.size == 0:
                if attempt < max_attempts:
                    self.tts.speak("I didn't hear anything. Please say it again.")
                    time.sleep(0.3)
                    continue
                self.tts.speak("I didn't hear anything.")
                time.sleep(0.4)
                return ""

            self._set_state(PipelineState.TRANSCRIBING)
            transcript = self.stt.transcribe(audio_data)
            cleaned_text = re.sub(r"[^a-z0-9\s]", "", transcript.strip().lower()).strip()

            if (
                not cleaned_text
                or len(cleaned_text) < 3
                or cleaned_text in HALLUCINATION_STOPLIST
                or any(phrase in transcript.lower() for phrase in HALLUCINATION_SUBSTRINGS)
            ):
                print(f"[Pipeline] Ignored empty or hallucinated transcript: '{transcript}'")
                if attempt < max_attempts:
                    self.tts.speak("I didn't catch that. Please say it again.")
                    time.sleep(0.3)
                    continue
                time.sleep(0.3)
                return ""

            return transcript
        return ""

    def run_voice_loop(self):
        self.tts.speak("LUMI voice pipeline online and ready.")
        time.sleep(0.5)

        while True:
            try:
                if not self.listening_enabled.is_set():
                    if self.on_state_change:
                        self.on_state_change("PAUSED")
                    time.sleep(0.3)
                    continue


                # State 1: IDLE
                self._set_state(PipelineState.IDLE)
                detected = self.wake_listener.listen_for_wake_word(
                    listening_enabled=self.listening_enabled
                )

                if not detected:
                    continue

                # State 2: WAKE_DETECTED
                self._set_state(PipelineState.WAKE_DETECTED)
                self.tts.speak("Yes?")
                time.sleep(0.4)

                # States 3–4: LISTENING & TRANSCRIBING (with automatic re-ask on unclear speech)
                transcript = self._capture_and_transcribe_with_retry(max_attempts=2)
                if not transcript:
                    continue

                # On-demand read-only screen observation (only after valid transcript)
                screen_context = None
                try:
                    screen_context = self.window_observer.observe()
                    if screen_context and screen_context.app_name == "chrome":
                        screen_context = self.chrome_observer.observe(screen_context)
                    self.memory.update_screen_context(screen_context)
                except Exception as obs_err:
                    print(f"[Perception Warning]: {obs_err}")

                # State 5: THINKING
                self._set_state(PipelineState.THINKING)
                print(f"[Pipeline State] THINKING — Processing transcript: '{transcript}'")
                intent = get_validated_intent(
                    transcript,
                    memory=self.memory,
                    screen_context=screen_context,
                )

                # Defense Layer: LLM Confidence Gate
                if intent.confidence < 0.6:
                    print(f"[Pipeline] Dropped low-confidence LLM intent ({intent.confidence:.2f})")
                    intent = LumiIntent(intent=IntentType.UNKNOWN, confidence=intent.confidence)

                # State 6: VALIDATING
                self._set_state(PipelineState.VALIDATING)
                is_authorized, status_code = validate_and_authorize(intent)

                if not is_authorized:
                    self.tts.speak(f"Sorry, I cannot do that. {status_code}")
                    time.sleep(0.4)
                    continue

                # State 7: CONFIRMING
                if status_code == "requires_confirmation":
                    self._set_state(PipelineState.CONFIRMING)
                    target_name = intent.filename or intent.target or intent.alias_path
                    confirm_question = f"You want me to {intent.intent.value} {target_name}. Should I proceed?"
                    self.tts.speak(confirm_question)
                    time.sleep(0.3)

                    reply_audio = capture_speech_vad(silence_duration_ms=800, max_timeout_s=5.0)
                    reply_text = self.stt.transcribe(reply_audio)

                    confirmed = is_confirmation_affirmative(reply_text)

                    if not confirmed:
                        self.tts.speak("Okay, cancelled.")
                        time.sleep(0.4)
                        continue

                # State 8: EXECUTING
                self._set_state(PipelineState.EXECUTING)
                print(f"[Pipeline State] EXECUTING — Action: {intent.intent.value}")
                result_spoken = execute_intent(intent)
                self.memory.record_turn(transcript, intent, result_spoken)

                # State 9: SPEAKING
                self._set_state(PipelineState.SPEAKING)
                self.tts.speak(result_spoken)
                time.sleep(0.5)

            except KeyboardInterrupt:
                print("\nShutting down LUMI Pipeline.")
                break
            except Exception as e:
                print(f"[Pipeline Error]: {e}")
                time.sleep(1)

# This is the core state machine tying all 5 phases together serially.