import time
import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000
CHUNK_SIZE = 512

DEFAULT_SILENCE_THRESHOLD = 0.012
DEFAULT_MIN_SPEECH_CHUNKS = 2      # ~64ms of sustained speech to trigger
DEFAULT_INITIAL_TIMEOUT_S = 3.5


def capture_speech_vad(
    silence_duration_ms: int = 1500,
    max_timeout_s: float = 10.0,
    silence_threshold: float = DEFAULT_SILENCE_THRESHOLD,
    min_speech_chunks: int = DEFAULT_MIN_SPEECH_CHUNKS,
    initial_timeout_s: float = DEFAULT_INITIAL_TIMEOUT_S,
) -> np.ndarray:
    print("[VAD Capture] 🎤 Listening for spoken command...")

    audio_frames = []
    silence_start_time = None
    start_time = time.monotonic()

    has_speech_started = False
    consecutive_speech_chunks = 0

    silence_limit_s = silence_duration_ms / 1000.0
    recording = True

    def audio_callback(indata, frames, time_info, status):
        nonlocal silence_start_time, recording, has_speech_started, consecutive_speech_chunks

        chunk = indata[:, 0]
        audio_frames.append(chunk.copy())

        # RMS volume energy calculation
        rms = float(np.sqrt(np.mean(chunk ** 2)))
        now = time.monotonic()

        if rms >= silence_threshold:
            consecutive_speech_chunks += 1
            if consecutive_speech_chunks >= min_speech_chunks:
                has_speech_started = True
                silence_start_time = None  # Reset silence timer since user is speaking
        else:
            consecutive_speech_chunks = 0
            if has_speech_started:
                if silence_start_time is None:
                    silence_start_time = now
                elif now - silence_start_time >= silence_limit_s:
                    recording = False
                    raise sd.CallbackStop()
            elif now - start_time >= initial_timeout_s:
                # No sustained speech within initial timeout -> stop without returning noise
                recording = False
                raise sd.CallbackStop()

        if now - start_time >= max_timeout_s:
            recording = False
            raise sd.CallbackStop()

    with sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
        blocksize=CHUNK_SIZE,
        callback=audio_callback,
    ):
        while recording:
            elapsed = time.monotonic() - start_time
            if elapsed >= max_timeout_s:
                recording = False
                break
            if not has_speech_started and elapsed >= initial_timeout_s:
                recording = False
                break
            sd.sleep(50)

    print("[VAD Capture] 🛑 Recording finished.")
    if not has_speech_started or len(audio_frames) == 0:
        return np.array([], dtype=np.float32)

    return np.concatenate(audio_frames, axis=0).astype(np.float32, copy=False)
