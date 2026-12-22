"""The two local models, run with ONNX Runtime.

export_models.py turns the published PyTorch models into small files in backend/models. Running those needs neither
PyTorch nor transformers, which is what made a sleeping backend slow to start.
"""
import json
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

MODEL_DIR = os.path.join(os.path.dirname(__file__), "models")
EMBEDDER_PATH = os.path.join(MODEL_DIR, "embedder.onnx")
TOKENIZER_PATH = os.path.join(MODEL_DIR, "tokenizer.json")
TONE_PATH = os.path.join(MODEL_DIR, "tone.onnx")
MAX_TOKENS = 384
THREADS = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1


def _open(path: str) -> ort.InferenceSession:
    if not os.path.exists(path):
        raise RuntimeError(f"{path} is missing. Run `python export_models.py` in backend/ to create it.")
    options = ort.SessionOptions()
    options.intra_op_num_threads = THREADS
    # Idle threads would otherwise spin and take CPU time from the rest of the app.
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return ort.InferenceSession(path, options, providers=["CPUExecutionProvider"])


# Reading the files is most of the start-up time, so both are read at once while the rest of the app is imported.
_loader = ThreadPoolExecutor(max_workers=2)
_embedder = _loader.submit(_open, EMBEDDER_PATH)
_tone = _loader.submit(_open, TONE_PATH)
_loader.shutdown(wait=False)


class Embedder:
    """all-mpnet-base-v2: text to unit-length vectors."""

    def __init__(self):
        self.session = _embedder.result()
        self.tokenizer = Tokenizer.from_file(TOKENIZER_PATH)
        self.tokenizer.enable_truncation(MAX_TOKENS)
        self.tokenizer.enable_padding(pad_id=self.tokenizer.token_to_id("<pad>"), pad_token="<pad>")

    def encode(self, texts: list[str], batch_size: int = 32) -> np.ndarray:
        # Similar lengths go together, so short texts aren't padded to the longest one.
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        out = np.empty((len(texts), 768), dtype=np.float32)
        for start in range(0, len(order), batch_size):
            ids = order[start:start + batch_size]
            tokens = self.tokenizer.encode_batch([texts[i].strip() for i in ids])
            out[ids] = self.session.run(None, {
                "input_ids": np.array([t.ids for t in tokens], dtype=np.int64),
                "attention_mask": np.array([t.attention_mask for t in tokens], dtype=np.int64),
            })[0]
        return out


class ToneClassifier:
    """Wav2Vec2 speech emotion model: 16 kHz audio to (label, probability)."""

    def __init__(self):
        self.session = _tone.result()
        self.labels = json.loads(self.session.get_modelmeta().custom_metadata_map["labels"])

    def predict(self, audio: np.ndarray) -> tuple[str, float]:
        x = (audio - audio.mean()) / np.sqrt(audio.var() + 1e-7)
        logits = self.session.run(None, {"audio": x.astype(np.float32)[None]})[0][0]
        probs = np.exp(logits - logits.max())
        probs /= probs.sum()
        best = int(probs.argmax())
        return self.labels[best], float(probs[best])
