from unittest.mock import MagicMock
from actions.tts_engine import TextToSpeechEngine


def test_tts_falls_back_to_pyttsx3_when_piper_missing(tmp_path):
    tts = TextToSpeechEngine(piper_model_path=str(tmp_path / "missing.onnx"))
    assert tts.backend == "pyttsx3"


def test_tts_speak_and_stop_with_mock_engine():
    tts = TextToSpeechEngine()
    mock_engine = MagicMock()
    tts.engine = mock_engine
    tts._piper_voice = None

    tts.speak("Hello LUMI", block=True)
    mock_engine.say.assert_called_once_with("Hello LUMI")
    mock_engine.runAndWait.assert_called_once()

    tts.stop()
    mock_engine.stop.assert_called_once()
