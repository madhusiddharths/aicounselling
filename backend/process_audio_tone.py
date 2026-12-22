import math
import wave

import numpy as np

from onnx_models import ToneClassifier

SAMPLE_RATE = 16000
FRAME, HOP = 2048, 512


# These four match librosa's functions of the same purpose. librosa compiles code the first time it is used, which
# added many seconds to the first voice reply after every start.
def _frames(y: np.ndarray, pad_mode: str) -> np.ndarray:
    padded = np.pad(y, FRAME // 2, mode=pad_mode)
    return np.lib.stride_tricks.sliding_window_view(padded, FRAME)[::HOP]


def trim_silence(y: np.ndarray, top_db: float) -> np.ndarray:
    """Cut the start and end where the level is more than top_db below the loudest frame."""
    power = np.mean(_frames(y, "constant") ** 2, axis=1)
    loud = np.flatnonzero(power > max(power.max(), 1e-10) * 10 ** (-top_db / 10))
    if loud.size == 0:
        return y[:0]
    return y[loud[0] * HOP:min(len(y), (loud[-1] + 1) * HOP)]


def zero_crossing_rate(y: np.ndarray) -> float:
    negative = np.signbit(np.where(np.abs(y) <= 1e-10, 0.0, y))
    return float(np.mean(np.diff(_frames(negative, "edge"), axis=1)) * (FRAME - 1) / FRAME)


def spectral_centroid(y: np.ndarray, sr: int) -> float:
    window = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(FRAME) / FRAME)
    magnitude = np.abs(np.fft.rfft(_frames(y, "constant") * window, axis=1))
    total = magnitude.sum(axis=1)
    freqs = np.fft.rfftfreq(FRAME, 1 / sr)
    return float(np.mean(magnitude @ freqs / np.where(total > 0, total, 1)))


def read_wav(path: str) -> np.ndarray:
    """Read a 16 kHz mono 16-bit WAV, which is what audio_input.uploaded_wav makes."""
    with wave.open(path) as f:
        if (f.getframerate(), f.getnchannels(), f.getsampwidth()) != (SAMPLE_RATE, 1, 2):
            raise ValueError("expected 16 kHz mono 16-bit audio")
        return np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16).astype(np.float32) / 32768


class EmotionRecognizer:
    def __init__(self):
        self.classifier = ToneClassifier()

    def is_valid_speech(self, audio_chunk: np.ndarray, sr: int) -> bool:
        """Basic sanity checks to skip silence/noise chunks."""
        if audio_chunk.size == 0:
            return False
        rms = float(np.sqrt(np.mean(audio_chunk**2)))
        if rms < 0.005:
            return False

        if zero_crossing_rate(audio_chunk) > 0.4:
            return False
        return 300 <= spectral_centroid(audio_chunk, sr) <= 8000

    def predict_single_chunk(self, audio_chunk: np.ndarray, sr: int):
        """Return (emotion, confidence) for a single chunk, or (None, 0.0) if invalid."""
        if not self.is_valid_speech(audio_chunk, sr):
            return None, 0.0

        try:
            return self.classifier.predict(audio_chunk)
        except Exception as e:
            print(f"Tone prediction error: {e}")
            return None, 0.0

    def process_audio(self, audio_file: str):
        """Process a 16 kHz WAV, as made by audio_input.uploaded_wav."""
        sr_target = SAMPLE_RATE
        y = read_wav(audio_file)
        peak = np.abs(y).max(initial=0)
        if peak > 0:
            y = trim_silence(y / peak, top_db=20)

        total_duration = len(y) / sr_target
        print(f"Processing audio: {total_duration:.2f} seconds")

        # Chunking
        chunk_dur = 1.0
        overlap_dur = 0.5
        chunk_size = int(chunk_dur * sr_target)
        overlap_size = int(overlap_dur * sr_target)
        step = chunk_size - overlap_size

        results = []
        if len(y) < chunk_size // 3:
            return results

        num_chunks = max(0, math.ceil((len(y) - chunk_size) / step) + 1)
        for i in range(num_chunks):
            start = i * step
            end = min(start + chunk_size, len(y))
            if end - start < chunk_size // 3:
                break
            chunk = y[start:end]
            if len(chunk) < chunk_size:
                chunk = np.pad(chunk, (0, chunk_size - len(chunk)), mode='constant')
            emotion, conf = self.predict_single_chunk(chunk, sr_target)
            if emotion is None:
                continue
            results.append({
                "emotion": emotion,
                "confidence": float(conf),
                "start": start / sr_target,
                "end": min(end / sr_target, total_duration),
            })

        return results

def _summarize_results_to_dict(results: list[dict]) -> dict | None:
    if not results:
        return None

    # Merge consecutive identical emotions into phases
    phases, current = [], None
    for r in results:
        if current is None or current["emotion"] != r["emotion"]:
            if current is not None:
                phases.append(current)
            current = {
                "emotion": r["emotion"],
                "start": r["start"],
                "end": r["end"],
                "confidences": [r["confidence"]],
            }
        else:
            current["end"] = r["end"]
            current["confidences"].append(r["confidence"])
    if current is not None:
        phases.append(current)

    total_duration = results[-1]["end"] - results[0]["start"]
    durations = {}
    for p in phases:
        durations[p["emotion"]] = durations.get(p["emotion"], 0.0) + (p["end"] - p["start"])
    all_conf = [r["confidence"] for r in results]

    return {
        "phases": phases,
        "distribution": durations,
        "total_duration": float(total_duration),
        "avg_confidence": float(np.mean(all_conf)) if all_conf else 0.0,
    }

class SpeechProcessor:
    """Loads the model once and reuses it for every request."""

    def __init__(self):
        self.recognizer = EmotionRecognizer()

    def process_file(self, path: str):
        return _summarize_results_to_dict(self.recognizer.process_audio(path))
