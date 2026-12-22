"""Convert the two published PyTorch models into the small ONNX files the backend runs. Needs requirements-build.txt.

    cd backend && python export_models.py

The Docker build runs this in a separate stage, so none of these libraries end up in the image.
"""
import json
import os
import shutil
import tempfile

import numpy as np
import onnx
import onnxruntime as ort
import torch
from huggingface_hub import hf_hub_download
from onnx import TensorProto, helper, numpy_helper
from onnxruntime.quantization import QuantType, quantize_dynamic
from torch import nn
from transformers import AutoModel, Wav2Vec2Config, Wav2Vec2Model

MODEL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models")
EMBEDDER = "sentence-transformers/all-mpnet-base-v2"
EMBEDDER_REVISION = "e8c3b32edf5434bc2275fc9bab85f82640a19130"
TONE = "r-f/wav2vec-english-speech-emotion-recognition"
TONE_REVISION = "2c59b3f6092ca069fbf79629eeadd13b9f243ce8"


class EmbedderModel(nn.Module):
    """The pooling and scaling that sentence-transformers applies to this model."""

    def __init__(self):
        super().__init__()
        self.encoder = AutoModel.from_pretrained(EMBEDDER, revision=EMBEDDER_REVISION, add_pooling_layer=False)

    def forward(self, input_ids, attention_mask):
        hidden = self.encoder(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state
        mask = attention_mask.unsqueeze(-1).to(hidden.dtype)
        return nn.functional.normalize((hidden * mask).sum(1) / mask.sum(1).clamp(min=1e-9), dim=1)


class ToneHead(nn.Module):
    """The layers the author trained on top of Wav2Vec2. The names match the checkpoint."""

    def __init__(self, config):
        super().__init__()
        self.dense = nn.Linear(config.hidden_size, config.hidden_size)
        self.out_proj = nn.Linear(config.hidden_size, config.num_labels)

    def forward(self, features):
        return self.out_proj(torch.tanh(self.dense(features)))


class ToneModel(nn.Module):
    """transformers' own classifier names its layers differently, so it skips the trained ones and uses random weights."""

    def __init__(self, config):
        super().__init__()
        self.wav2vec2 = Wav2Vec2Model(config)
        self.classifier = ToneHead(config)

    def forward(self, audio):
        return self.classifier(self.wav2vec2(audio).last_hidden_state.mean(dim=1))


def load_tone() -> ToneModel:
    config = Wav2Vec2Config.from_pretrained(TONE, revision=TONE_REVISION)
    model = ToneModel(config)
    path = hf_hub_download(TONE, "pytorch_model.bin", revision=TONE_REVISION)
    weights = torch.load(path, map_location="cpu", weights_only=True)
    model.load_state_dict(weights)  # raises if any weight is missing or unused
    return model


def half_size(source: str, target: str) -> None:
    """Store the weights as 16-bit numbers. They are widened again on loading, so results barely change."""
    model = onnx.load(source)
    graph = model.graph
    weights, casts = [], []
    for tensor in graph.initializer:
        if tensor.data_type == TensorProto.FLOAT and np.prod(tensor.dims) > 1024:
            stored = tensor.name + "_f16"
            weights.append(numpy_helper.from_array(numpy_helper.to_array(tensor).astype(np.float16), stored))
            casts.append(helper.make_node("Cast", [stored], [tensor.name], to=TensorProto.FLOAT))
        else:
            weights.append(tensor)
    smaller = helper.make_graph(casts + list(graph.node), graph.name, graph.input, graph.output, weights)
    onnx.save(helper.make_model(smaller, opset_imports=model.opset_import, ir_version=model.ir_version), target)


def export(model: nn.Module, args: tuple, path: str, inputs: list[str], dynamic: dict) -> None:
    torch.onnx.export(model, args, path, input_names=inputs, output_names=["out"], dynamic_axes=dynamic,
                      opset_version=17, dynamo=False)


def check(model: nn.Module, args: tuple, path: str, inputs: list[str], tolerance: float) -> None:
    """Stop if the exported file doesn't give the same answers as the original, on a different input length."""
    with torch.no_grad():
        want = model(*args).numpy()
    session = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
    got = session.run(None, {name: arg.numpy() for name, arg in zip(inputs, args)})[0]
    difference = float(np.abs(want - got).max())
    print(f"{os.path.basename(path)}: {os.path.getsize(path) / 1e6:.0f} MB, largest difference {difference:.4f}")
    if difference > tolerance:
        raise RuntimeError(f"{path} doesn't match the original model")


def main() -> None:
    torch.manual_seed(0)
    os.makedirs(MODEL_DIR, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        full = os.path.join(tmp, "embedder.onnx")
        target = os.path.join(MODEL_DIR, "embedder.onnx")
        model = EmbedderModel().eval()
        names = ["input_ids", "attention_mask"]

        def tokens(batch: int, length: int):
            ids = torch.randint(5, 20000, (batch, length))
            return ids, torch.ones_like(ids)

        export(model, tokens(2, 12), full, names, {n: {0: "batch", 1: "length"} for n in names} | {"out": {0: "batch"}})
        half_size(full, target)
        check(model, tokens(3, 200), target, names, tolerance=0.001)
        shutil.copy(hf_hub_download(EMBEDDER, "tokenizer.json", revision=EMBEDDER_REVISION),
                    os.path.join(MODEL_DIR, "tokenizer.json"))

    with tempfile.TemporaryDirectory() as tmp:
        full = os.path.join(tmp, "tone.onnx")
        target = os.path.join(MODEL_DIR, "tone.onnx")
        model = load_tone().eval()
        export(model, (torch.randn(1, 16000),), full, ["audio"], {"audio": {0: "batch", 1: "samples"}, "out": {0: "batch"}})
        check(model, (torch.randn(1, 24000),), full, ["audio"], tolerance=0.01)
        # 8-bit weights: a quarter of the size and about four times faster. On 160 CREMA-D clips it gave the same
        # label as the original for 98% of the one-second chunks.
        quantize_dynamic(full, target, op_types_to_quantize=["MatMul", "Gemm"], per_channel=True, reduce_range=True,
                         weight_type=QuantType.QInt8)
        small = onnx.load(target)
        labels = [model.wav2vec2.config.id2label[i] for i in range(model.wav2vec2.config.num_labels)]
        small.metadata_props.add(key="labels", value=json.dumps(labels))
        onnx.save(small, target)
        print(f"tone.onnx: {os.path.getsize(target) / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
