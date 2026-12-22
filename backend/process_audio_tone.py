import math
import warnings

import librosa
import numpy as np
import torch
from torch import nn
from transformers import Wav2Vec2FeatureExtractor, Wav2Vec2Model, Wav2Vec2PreTrainedModel

warnings.filterwarnings("ignore")

MODEL_NAME = "r-f/wav2vec-english-speech-emotion-recognition"


class EmotionHead(nn.Module):
    """The layers the model's author trained on top of Wav2Vec2. The names match the checkpoint."""

    def __init__(self, config):
        super().__init__()
        self.dense = nn.Linear(config.hidden_size, config.hidden_size)
        self.out_proj = nn.Linear(config.hidden_size, config.num_labels)

    def forward(self, features):
        return self.out_proj(torch.tanh(self.dense(features)))


class SpeechEmotionModel(Wav2Vec2PreTrainedModel):
    """Transformers' own classifier names its layers differently, so it skips the trained ones and uses random weights."""

    def __init__(self, config):
        super().__init__(config)
        self.wav2vec2 = Wav2Vec2Model(config)
        self.classifier = EmotionHead(config)
        self.post_init()

    def forward(self, input_values):
        hidden = self.wav2vec2(input_values).last_hidden_state
        return self.classifier(hidden.mean(dim=1))


def load_emotion_model(model_name: str = MODEL_NAME) -> SpeechEmotionModel:
    model, info = SpeechEmotionModel.from_pretrained(model_name, output_loading_info=True)
    problems = {k: v for k, v in info.items() if v}
    if problems:
        raise RuntimeError(f"The tone model did not load completely: {problems}")
    return model.eval()


class EmotionRecognizer:
    def __init__(self, model_name: str = MODEL_NAME):
        self.feature_extractor = Wav2Vec2FeatureExtractor.from_pretrained(model_name)
        self.model = load_emotion_model(model_name)

    def is_valid_speech(self, audio_chunk: np.ndarray, sr: int) -> bool:
        """Basic sanity checks to skip silence/noise chunks."""
        if audio_chunk.size == 0:
            return False
        rms = float(np.sqrt(np.mean(audio_chunk**2)))
        if rms < 0.005:
            return False

        try:
            zcr = float(np.mean(librosa.feature.zero_crossing_rate(audio_chunk)[0]))
            if zcr > 0.4:
                return False
        except Exception:
            pass

        try:
            spectral_centroid = librosa.feature.spectral_centroid(y=audio_chunk, sr=sr)[0]
            spec_centroid_mean = float(np.mean(spectral_centroid))
            if spec_centroid_mean < 300 or spec_centroid_mean > 8000:
                return False
        except Exception:
            pass

        return True

    def predict_single_chunk(self, audio_chunk: np.ndarray, sr: int):
        """Return (emotion, confidence) for a single chunk, or (None, 0.0) if invalid."""
        if not self.is_valid_speech(audio_chunk, sr):
            return None, 0.0

        try:
            inputs = self.feature_extractor(audio_chunk, sampling_rate=sr, return_tensors="pt", padding=True)
            with torch.no_grad():
                logits = self.model(inputs.input_values)
            probs = torch.softmax(logits.squeeze(0), dim=-1)
            top_prob, predicted_id = torch.max(probs, dim=-1)
            emotion = self.model.config.id2label[predicted_id.item()]
            return emotion, float(top_prob.item())
        except Exception as e:
            print(f"Tone prediction error: {e}")
            return None, 0.0

    def process_audio(self, audio_file: str):
        """Process a single audio file path (any format librosa can decode)."""
        sr_target = 16000
        y, sr = librosa.load(audio_file, sr=sr_target, mono=True)
        y = librosa.util.normalize(y)
        y, _ = librosa.effects.trim(y, top_db=20)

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
