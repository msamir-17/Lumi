import threading
from types import SimpleNamespace
from unittest.mock import MagicMock
import numpy as np
import sounddevice as sd

from audio.stt_engine import SpeechToTextEngine
import audio.vad_capture as vad_mod
import pipeline.lumi_pipeline as pipeline_mod


def _make_fake_input_stream(chunks, time_step=0.1, fake_clock=None, state=None):
    class FakeInputStream:
        def __init__(self, samplerate, channels, dtype, blocksize, callback):
            self.callback = callback

        def __enter__(self):
            for chunk in chunks:
                if fake_clock is not None:
                    fake_clock[0] += time_step
                indata = chunk.reshape(-1, 1).astype(np.float32)
                try:
                    self.callback(indata, len(chunk), None, None)
                except sd.CallbackStop:
                    break
            return self

        def __exit__(self, exc_type, exc, tb):
            if state is not None:
                state["closed"] = True
            return False

    return FakeInputStream


def test_vad_no_speech_timeout_returns_empty_float32(monkeypatch):
    fake_clock = [0.0]
    monkeypatch.setattr(vad_mod.time, "monotonic", lambda: fake_clock[0])
    monkeypatch.setattr(vad_mod.sd, "sleep", lambda ms: fake_clock.__setitem__(0, fake_clock[0] + ms / 1000.0))

    quiet_chunks = [np.full(512, 0.001, dtype=np.float32) for _ in range(40)]
    monkeypatch.setattr(
        vad_mod.sd,
        "InputStream",
        _make_fake_input_stream(quiet_chunks, time_step=0.2, fake_clock=fake_clock),
    )

    audio = vad_mod.capture_speech_vad(silence_duration_ms=800, max_timeout_s=10.0, initial_timeout_s=3.5)
    assert isinstance(audio, np.ndarray)
    assert audio.dtype == np.float32
    assert audio.size == 0


def test_vad_no_frames_exits_at_timeout_and_closes_stream(monkeypatch):
    fake_clock = [0.0]
    stream_state = {"closed": False}
    monkeypatch.setattr(vad_mod.time, "monotonic", lambda: fake_clock[0])
    monkeypatch.setattr(vad_mod.sd, "sleep", lambda ms: fake_clock.__setitem__(0, fake_clock[0] + ms / 1000.0))
    monkeypatch.setattr(
        vad_mod.sd,
        "InputStream",
        _make_fake_input_stream([], state=stream_state),
    )

    audio = vad_mod.capture_speech_vad(max_timeout_s=1.0, initial_timeout_s=3.5)
    assert isinstance(audio, np.ndarray)
    assert audio.dtype == np.float32
    assert audio.size == 0
    assert fake_clock[0] >= 1.0
    assert stream_state["closed"] is True


def test_vad_valid_speech_returns_non_empty_float32(monkeypatch):
    fake_clock = [0.0]
    stream_state = {"closed": False}
    monkeypatch.setattr(vad_mod.time, "monotonic", lambda: fake_clock[0])
    monkeypatch.setattr(vad_mod.sd, "sleep", lambda ms: fake_clock.__setitem__(0, fake_clock[0] + ms / 1000.0))

    speech_chunk = np.full(512, 0.05, dtype=np.float32)
    silence_chunk = np.full(512, 0.001, dtype=np.float32)
    chunks = [speech_chunk, speech_chunk, speech_chunk] + [silence_chunk] * 10

    monkeypatch.setattr(
        vad_mod.sd,
        "InputStream",
        _make_fake_input_stream(chunks, time_step=0.2, fake_clock=fake_clock, state=stream_state),
    )

    audio = vad_mod.capture_speech_vad(silence_duration_ms=800, max_timeout_s=10.0)
    assert audio.dtype == np.float32
    assert audio.ndim == 1
    assert audio.size > 0
    assert stream_state["closed"] is True


def test_pipeline_empty_audio_never_calls_stt_and_recovers(monkeypatch):
    pipe = pipeline_mod.LumiPipeline.__new__(pipeline_mod.LumiPipeline)
    pipe.state = pipeline_mod.PipelineState.IDLE
    pipe.on_state_change = None
    pipe.listening_enabled = threading.Event()
    pipe.listening_enabled.set()
    pipe.stt = MagicMock()
    pipe.tts = MagicMock()

    monkeypatch.setattr(pipeline_mod, "capture_speech_vad", lambda **kwargs: np.array([], dtype=np.float32))

    transcript = pipe._capture_and_transcribe_with_retry(max_attempts=2)
    assert transcript == ""
    pipe.stt.transcribe.assert_not_called()
    assert pipe.tts.speak.call_count == 2


def test_stt_uses_auto_language_detection_and_neutral_prompt(monkeypatch):
    fake_model = MagicMock()
    fake_segments = [SimpleNamespace(text="open chrome", no_speech_prob=0.1)]
    fake_info = SimpleNamespace(language="en", language_probability=0.94)
    fake_model.transcribe.return_value = (iter(fake_segments), fake_info)

    monkeypatch.setattr("audio.stt_engine.WhisperModel", lambda *args, **kwargs: fake_model)

    stt = SpeechToTextEngine(model_size="small", compute_type="int8")
    result = stt.transcribe(np.ones(1600, dtype=np.float32))

    assert result == "open chrome"
    assert stt.last_detected_language == "en"
    assert stt.last_language_probability == 0.94

    _, call_kwargs = fake_model.transcribe.call_args
    assert call_kwargs["language"] is None
    assert call_kwargs["initial_prompt"] is None
