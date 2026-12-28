import ctypes
import glob
import os
import queue
import threading
import numpy as np
import pyttsx3
import sounddevice as sd


DEFAULT_PIPER_DIR = os.path.join(
    os.path.abspath(os.path.join(os.path.dirname(__file__), "..")),
    "models",
    "piper",
)


class TextToSpeechEngine:
    """
    Hybrid offline TTS engine:
    - Primary: Piper neural TTS (when piper-tts and a local .onnx voice model are present)
    - Fallback: Windows native SAPI5 via pyttsx3
    Includes a dedicated background speech queue and stop() support.
    """

    def __init__(self, piper_model_path: str | None = None, rate: int = 175):
        self.rate = rate
        self._queue: queue.Queue[tuple[str, threading.Event | None]] = queue.Queue()
        self._stop_requested = threading.Event()
        self._worker_ready = threading.Event()
        self._piper_voice = None
        self.engine = None
        self.backend = "pyttsx3"

        self._init_piper(piper_model_path)

        self._worker = threading.Thread(target=self._speech_worker, daemon=True)
        self._worker.start()
        self._worker_ready.wait(timeout=2.0)

    def _find_piper_model(self, explicit_path: str | None) -> str | None:
        if explicit_path and os.path.exists(explicit_path):
            return explicit_path
        matches = glob.glob(os.path.join(DEFAULT_PIPER_DIR, "*.onnx"))
        return matches[0] if matches else None

    def _init_piper(self, explicit_path: str | None):
        model_path = self._find_piper_model(explicit_path)
        if not model_path:
            return
        try:
            from piper import PiperVoice  # type: ignore

            self._piper_voice = PiperVoice.load(model_path)
            self.backend = "piper"
            print(f"[TTS Engine] Loaded Piper neural voice: {os.path.basename(model_path)}")
        except Exception as e:
            print(f"[TTS Engine] Piper unavailable ({e}); falling back to pyttsx3.")
            self._piper_voice = None

    def _init_pyttsx3(self):
        try:
            self.engine = pyttsx3.init()
            self.engine.setProperty("rate", self.rate)
        except Exception as e:
            print(f"[TTS Engine] pyttsx3 initialization warning: {e}")
            self.engine = None

    def _speak_sync(self, text: str):
        if self._stop_requested.is_set():
            return

        if self._piper_voice is not None:
            try:
                sample_rate = getattr(self._piper_voice.config, "sample_rate", 22050)
                chunks = [
                    np.frombuffer(audio_bytes, dtype=np.int16)
                    for audio_bytes in self._piper_voice.synthesize_stream_raw(text)
                ]
                if chunks and not self._stop_requested.is_set():
                    audio = np.concatenate(chunks)
                    sd.play(audio, samplerate=sample_rate)
                    sd.wait()
                return
            except Exception as e:
                print(f"[TTS Engine] Piper playback error ({e}); using pyttsx3 fallback.")

        if self.engine and not self._stop_requested.is_set():
            try:
                self.engine.say(text)
                self.engine.runAndWait()
            except Exception as e:
                print(f"[TTS Engine Error]: {e}")

    def _speech_worker(self):
        try:
            ctypes.windll.ole32.CoInitialize(None)
        except Exception:
            pass
        if self.engine is None and self._piper_voice is None:
            self._init_pyttsx3()
        self._worker_ready.set()
        while True:
            text, done_event = self._queue.get()
            try:
                self._speak_sync(text)
            finally:
                if done_event is not None:
                    done_event.set()
                self._queue.task_done()

    def speak(self, text: str, block: bool = True):
        """Queues text to be spoken aloud. Blocks until finished when block=True."""
        if not text or not text.strip():
            return
        self._stop_requested.clear()
        print(f"\n[LUMI Voice]: \"{text}\"")
        done_event = threading.Event() if block else None
        self._queue.put((text, done_event))
        if done_event is not None:
            done_event.wait()

    def stop(self):
        """Clears queued speech and stops active playback."""
        self._stop_requested.set()
        while not self._queue.empty():
            try:
                _, done_event = self._queue.get_nowait()
                if done_event is not None:
                    done_event.set()
                self._queue.task_done()
            except queue.Empty:
                break
        try:
            sd.stop()
        except Exception:
            pass
        if self.engine:
            try:
                self.engine.stop()
            except Exception:
                pass
