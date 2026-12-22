"""Offline tests for the audio measurements in process_audio_tone. The model isn't loaded."""
import os
import sys
import wave

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
sys.modules.pop("process_audio_tone", None)  # test_api.py replaces it with a fake

import process_audio_tone as tone  # noqa: E402

sys.modules.pop("process_audio_tone")

RATE = tone.SAMPLE_RATE


def sine(hz: float, seconds: float = 1.0) -> np.ndarray:
    return np.sin(2 * np.pi * hz * np.arange(int(RATE * seconds)) / RATE).astype(np.float32)


def test_trim_removes_silence_at_both_ends():
    silence = np.zeros(RATE, dtype=np.float32)
    trimmed = tone.trim_silence(np.concatenate([silence, sine(300), silence]), top_db=20)
    assert len(trimmed) == pytest.approx(RATE, abs=2 * tone.FRAME)


def test_zero_crossing_rate_of_a_sine():
    assert tone.zero_crossing_rate(sine(1000)) == pytest.approx(2 * 1000 / RATE, rel=0.05)


def test_spectral_centroid_of_a_sine():
    assert tone.spectral_centroid(sine(1000), RATE) == pytest.approx(1000, rel=0.1)


def test_only_the_expected_wav_format_is_read(tmp_path):
    for rate, ok in ((RATE, True), (44100, False)):
        path = str(tmp_path / f"{rate}.wav")
        with wave.open(path, "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(rate)
            f.writeframes(np.array([0, 16384, -32768], dtype=np.int16).tobytes())
        if ok:
            assert tone.read_wav(path).tolist() == [0, 0.5, -1]
        else:
            with pytest.raises(ValueError):
                tone.read_wav(path)
