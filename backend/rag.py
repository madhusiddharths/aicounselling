"""DSM-5 retrieval over a local PDF.

Builds (or loads from cache) a sentence-transformer embedding index over the DSM-5,
then retrieves chunks for a query. Cache invalidates automatically when the
PDF, chunking config, or embedding model changes.

Chunking is section-aware: the text is split at DSM-5 section headings ("Diagnostic Criteria",
"Differential Diagnosis", ...), chunked to fit the embedder's 384-token window, and each chunk is
prefixed with its disorder and section. Retrieval fuses embedding and BM25 keyword rankings.
Why: eval/diagnose_rag.py found the old 400-word chunks (~590 tokens) were cut off at 384 tokens,
and that mixed-section chunks and lay-vs-clinical wording pushed criteria passages out of the top 5.
"""

import json
import os
import re
import sys
from dataclasses import dataclass
from typing import Optional

import faiss
import numpy as np
import PyPDF2
import torch
from sentence_transformers import SentenceTransformer
from sklearn.feature_extraction.text import CountVectorizer

if sys.platform == "darwin":
    # macOS wheels of torch, faiss and scikit-learn each bundle their own libomp. With several loaded,
    # torch's multithreaded encode of longer inputs segfaults (OMP pthread_mutex_init failed).
    # One thread avoids it. Linux (the HF Space) shares one OpenMP runtime and keeps all threads.
    torch.set_num_threads(1)

BASE_DIR = os.path.dirname(__file__)
PDF_PATH = os.path.join(BASE_DIR, "DSM5.pdf")

MODEL_NAME = "all-mpnet-base-v2"
CHUNKING = "sections"     # "sections" (current) or "words" (old fixed windows, kept for eval comparison)
CHUNK_SIZE = 220          # words per chunk (~300 tokens, inside the 384-token embedding window)
CHUNK_OVERLAP = 40        # words shared between adjacent chunks
TOP_K = 5
MIN_SCORE = 0.25          # if the best embedding match is below this, the query is off-topic: return nothing
FUSION_POOL = 50          # candidates taken from each ranking before reciprocal-rank fusion
RRF_K = 60

SECTIONS = [
    "Diagnostic Criteria", "Diagnostic Features", "Associated Features Supporting Diagnosis", "Prevalence",
    "Development and Course", "Risk and Prognostic Factors", "Culture-Related Diagnostic Issues",
    "Gender-Related Diagnostic Issues", "Suicide Risk", "Functional Consequences of",
    "Differential Diagnosis", "Comorbidity", "Specifiers", "Recording Procedures", "Diagnostic Markers",
]
_SECTION_RE = re.compile("|".join(re.escape(s) for s in SECTIONS))
_NAME_CONNECTORS = {"and", "or", "of", "to", "with", "due", "the", "in", "on", "a", "for"}

CHUNKS_PATH = os.path.join(BASE_DIR, "dsm5_chunks.json")
EMBEDDINGS_PATH = os.path.join(BASE_DIR, "dsm5_embeddings.npy")
MANIFEST_PATH = os.path.join(BASE_DIR, "dsm5_manifest.json")
LEGACY_EMBEDDINGS = os.path.join(BASE_DIR, "document_embeddings.npy")


@dataclass
class _Index:
    chunks: list
    index: faiss.IndexFlatIP
    model: SentenceTransformer
    bm25: Optional["_BM25"] = None


def _extract_pdf_text(path: str) -> str:
    text = []
    with open(path, "rb") as f:
        reader = PyPDF2.PdfReader(f)
        for page in reader.pages:
            t = page.extract_text()
            if t:
                text.append(t)
    return "\n".join(text)


def _chunk_text(text: str, chunk_size: int, overlap: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    step = max(1, chunk_size - overlap)
    chunks = []
    for i in range(0, len(words), step):
        piece = words[i : i + chunk_size]
        if len(piece) < max(40, overlap):
            break
        chunks.append(" ".join(piece))
    return chunks


def _disorder_name(before: str) -> str:
    """Title-case run of words just before a "Diagnostic Criteria" heading, e.g. "Panic Disorder"."""
    out = []
    for w in reversed(before.split()[-10:]):
        core = w.strip("()–—,")
        if core and not core.isdigit() and (core[0].isupper() or core.lower() in _NAME_CONNECTORS or w.startswith("(")):
            out.append(w)
        else:
            break
    return " ".join(reversed(out))


def _section_chunks(text: str, chunk_size: int, overlap: int) -> list[str]:
    """Split at section headings, chunk within each section, prefix "<disorder> — <section>: "."""
    segments, disorder, section, last = [], "DSM-5", "Introduction", 0
    for m in _SECTION_RE.finditer(text):
        segments.append((disorder, section, text[last:m.start()]))
        section = m.group(0)
        if section == "Diagnostic Criteria":
            disorder = _disorder_name(text[max(0, m.start() - 200):m.start()]) or disorder
        last = m.end()
    segments.append((disorder, section, text[last:]))

    step = max(1, chunk_size - overlap)
    chunks = []
    for disorder, section, body in segments:
        words = body.split()
        if len(words) < 15:
            continue
        for i in range(0, len(words), step):
            piece = words[i : i + chunk_size]
            if i and len(piece) < 30:
                break
            chunks.append(f"{disorder} — {section}: " + " ".join(piece))
            if i + chunk_size >= len(words):
                break
    return chunks


class _BM25:
    """Okapi BM25 keyword scores over the chunks (catches exact clinical terms the embedder misses)."""

    def __init__(self, docs: list[str], k1: float = 1.5, b: float = 0.75):
        self.cv = CountVectorizer(stop_words="english", token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z]+\b")
        X = self.cv.fit_transform(docs).tocsr().astype(np.float32)
        n = X.shape[0]
        doc_len = np.asarray(X.sum(axis=1)).ravel()
        df = np.bincount(X.indices, minlength=X.shape[1])
        self.idf = np.log(1 + (n - df + 0.5) / (df + 0.5)).astype(np.float32)
        rows = np.repeat(np.arange(n), np.diff(X.indptr))
        X.data = X.data * (k1 + 1) / (X.data + k1 * (1 - b + b * doc_len[rows] / doc_len.mean()))
        self.X = X.tocsc()

    def scores(self, query: str) -> np.ndarray:
        terms = self.cv.transform([query]).indices
        if len(terms) == 0:
            return np.zeros(self.X.shape[0], dtype=np.float32)
        return np.asarray(self.X[:, terms] @ self.idf[terms]).ravel()


def _settings() -> dict:
    return {
        "model": MODEL_NAME,
        "chunking": CHUNKING,
        "chunk_size": CHUNK_SIZE,
        "overlap": CHUNK_OVERLAP,
    }


def _manifest(pdf_path: str) -> dict:
    return {**_settings(), "pdf_size": os.path.getsize(pdf_path)}


def _cache_valid(pdf_path: str) -> bool:
    if not (os.path.exists(EMBEDDINGS_PATH) and os.path.exists(CHUNKS_PATH) and os.path.exists(MANIFEST_PATH)):
        return False
    try:
        with open(MANIFEST_PATH) as f:
            saved = json.load(f)
    except Exception:
        return False
    if not os.path.exists(pdf_path):
        # Deployed images ship only the prebuilt index, so there is no PDF size to compare.
        return {k: v for k, v in saved.items() if k != "pdf_size"} == _settings()
    return saved == _manifest(pdf_path)


def _embed_chunks(text: str, model: SentenceTransformer, chunk_size: int, overlap: int,
                  chunking: str = CHUNKING) -> tuple[list[str], np.ndarray]:
    chunker = _section_chunks if chunking == "sections" else _chunk_text
    chunks = chunker(text, chunk_size, overlap)
    embeddings = model.encode(chunks, convert_to_numpy=True, show_progress_bar=False, batch_size=32)
    embeddings = embeddings.astype(np.float32)
    faiss.normalize_L2(embeddings)
    return chunks, embeddings


def _build(pdf_path: str, model: SentenceTransformer) -> tuple[list[str], np.ndarray]:
    print("[rag] Building DSM-5 index (one-time, ~1-3 min)...")
    chunks, embeddings = _embed_chunks(_extract_pdf_text(pdf_path), model, CHUNK_SIZE, CHUNK_OVERLAP)

    np.save(EMBEDDINGS_PATH, embeddings)
    with open(CHUNKS_PATH, "w") as f:
        json.dump(chunks, f)
    with open(MANIFEST_PATH, "w") as f:
        json.dump(_manifest(pdf_path), f)
    print(f"[rag] Built {len(chunks)} chunks, embedding dim {embeddings.shape[1]}")
    return chunks, embeddings


def build_index(text: str, chunk_size: int, overlap: int, chunking: str = CHUNKING, hybrid: bool = True) -> _Index:
    """Build an in-memory index with other settings (used by eval/run_rag_eval.py)."""
    chunks, embeddings = _embed_chunks(text, _INDEX.model, chunk_size, overlap, chunking)
    return _make_index(chunks, embeddings, _INDEX.model, hybrid)


def _make_index(chunks: list[str], embeddings: np.ndarray, model: SentenceTransformer, hybrid: bool = True) -> _Index:
    index = faiss.IndexFlatIP(embeddings.shape[1])
    index.add(embeddings)
    return _Index(chunks=chunks, index=index, model=model, bm25=_BM25(chunks) if hybrid else None)


def _load(model: SentenceTransformer) -> tuple[list[str], np.ndarray]:
    with open(CHUNKS_PATH) as f:
        chunks = json.load(f)
    embeddings = np.load(EMBEDDINGS_PATH).astype(np.float32)
    if embeddings.shape[0] != len(chunks):
        raise RuntimeError(
            f"[rag] cache mismatch: {embeddings.shape[0]} embeddings vs {len(chunks)} chunks"
        )
    faiss.normalize_L2(embeddings)
    print(f"[rag] Loaded cached index: {len(chunks)} chunks, dim {embeddings.shape[1]}")
    return chunks, embeddings


def _init() -> _Index:
    model = SentenceTransformer(MODEL_NAME)
    if _cache_valid(PDF_PATH):
        chunks, embeddings = _load(model)
    elif not os.path.exists(PDF_PATH):
        raise RuntimeError(f"[rag] no usable index: put your copy of the DSM-5 at {PDF_PATH} and run `python -c 'import rag'` to build it")
    else:
        # Best-effort cleanup of legacy artifact from old chunking config
        if os.path.exists(LEGACY_EMBEDDINGS):
            try:
                os.remove(LEGACY_EMBEDDINGS)
            except OSError:
                pass
        chunks, embeddings = _build(PDF_PATH, model)
    return _make_index(chunks, embeddings, model)


_INDEX: _Index = _init()


def retrieve_scored(query: str, top_k: int = TOP_K, min_score: float = MIN_SCORE, idx: _Index | None = None,
                    gate_query: str | None = None) -> list[tuple[float, str]]:
    """Return up to top_k (embedding score, chunk) pairs, best first.

    Dense-only index: chunks with score >= min_score, in similarity order.
    Hybrid index: empty if the best embedding score is below min_score (off-topic query); otherwise
    the top_k of a reciprocal-rank fusion of the embedding and BM25 rankings.
    gate_query: text used for the off-topic check instead of query (the user's own words, when query is
    a clinical rewrite that would make any message look on-topic).
    """
    idx = idx or _INDEX
    if not query or not query.strip():
        return []

    q_emb = idx.model.encode([query], convert_to_numpy=True).astype(np.float32)
    faiss.normalize_L2(q_emb)
    pool = FUSION_POOL if idx.bm25 else top_k
    scores, ids = idx.index.search(q_emb, pool)
    dense = {int(i): float(s) for s, i in zip(scores[0], ids[0]) if 0 <= i < len(idx.chunks)}

    if idx.bm25 is None:
        return [(s, idx.chunks[i]) for i, s in dense.items() if s >= min_score][:top_k]

    gate = max(dense.values()) if dense else 0.0
    if gate_query is not None:
        g_emb = idx.model.encode([gate_query], convert_to_numpy=True).astype(np.float32)
        faiss.normalize_L2(g_emb)
        gate = float(idx.index.search(g_emb, 1)[0][0][0])
    if gate < min_score:
        return []
    fused: dict[int, float] = {}
    for rank, i in enumerate(dense):
        fused[i] = fused.get(i, 0.0) + 1 / (RRF_K + rank)
    for rank, i in enumerate(np.argsort(-idx.bm25.scores(query))[:FUSION_POOL]):
        fused[int(i)] = fused.get(int(i), 0.0) + 1 / (RRF_K + rank)
    best = sorted(fused, key=fused.get, reverse=True)[:top_k]
    q = q_emb[0]
    return [(dense.get(i, float(idx.index.reconstruct(i) @ q)), idx.chunks[i]) for i in best]


def retrieve_chunks(query: str, top_k: int = TOP_K, min_score: float = MIN_SCORE,
                    gate_query: str | None = None) -> list[str]:
    """Return the top chunks for query (see retrieve_scored)."""
    hits = retrieve_scored(query, top_k, min_score, gate_query=gate_query)

    # Never log the query: it is what the user said.
    print(f"[rag] hits={len(hits)}")

    return [chunk for _, chunk in hits]
