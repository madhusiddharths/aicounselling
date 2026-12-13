"""Root-cause analysis of DSM-5 retrieval misses (local only, no API calls).

For each labeled question in eval/rag_set.jsonl, with the production index (400/80):
  1. Truncation: does the anchor sit beyond the embedding model's token window inside its chunk?
  2. Vocabulary gap: hit@5 for the user's wording vs a clinical query vs the anchor text itself.
  3. Rank: where the anchor chunk lands in the full ranking.
  4. What outranks it: which DSM-5 section the top-ranked chunks come from.

Usage: python eval/diagnose_rag.py
"""
import json
import os
import re
from collections import Counter

import numpy as np

import common
from common import load_jsonl

import rag

SECTIONS = ["Diagnostic Criteria", "Diagnostic Features", "Associated Features", "Prevalence",
            "Development and Course", "Risk and Prognostic Factors", "Culture-Related Diagnostic Issues",
            "Gender-Related Diagnostic Issues", "Suicide Risk", "Functional Consequences",
            "Differential Diagnosis", "Comorbidity", "Specifiers", "Recording Procedures"]


def norm(s):
    return re.sub(r"\s+", "", s.lower())


def section_of(chunk):
    """Last section heading that appears in the chunk (the section most of its text belongs to)."""
    best, pos = "other", -1
    for s in SECTIONS:
        i = chunk.rfind(s)
        if i > pos:
            best, pos = s, i
    return best


def main():
    idx = rag._INDEX
    tok = idx.model.tokenizer
    window = idx.model.max_seq_length
    chunk_tokens = [len(tok(c, add_special_tokens=True)["input_ids"]) for c in idx.chunks]
    items = [it for it in load_jsonl(os.path.join(common.EVAL_DIR, "rag_set.jsonl")) if it["anchor"]]
    nchunks = [norm(c) for c in idx.chunks]

    emb = idx.index.reconstruct_n(0, idx.index.ntotal)
    rows = []
    for it in items:
        a = norm(it["anchor"])
        targets = [i for i, c in enumerate(nchunks) if a in c]
        # Token offset of the anchor inside each target chunk.
        offsets = []
        for i in targets:
            c = idx.chunks[i]
            # Locate anchor start in raw text by its first 4 words.
            head = " ".join(it["anchor"].split()[:4])
            pos = c.find(head)
            offsets.append(len(tok(c[:pos], add_special_tokens=False)["input_ids"]) if pos >= 0 else None)
        visible = any(o is not None and o + 20 < window for o in offsets)

        def rank_for(query):
            q = idx.model.encode([query], convert_to_numpy=True).astype(np.float32)
            q /= np.linalg.norm(q)
            scores = emb @ q[0]
            order = np.argsort(-scores)
            ranks = {int(i): r + 1 for r, i in enumerate(order)}
            return min(ranks[i] for i in targets), [int(i) for i in order[:5]]

        r_user, top_user = rank_for(it["question"])
        r_clin, _ = rank_for(f"diagnostic criteria for {it['topic']}")
        r_anchor, _ = rank_for(it["anchor"])
        rows.append({
            "id": it["id"], "topic": it["topic"], "n_target_chunks": len(targets),
            "anchor_token_offsets": offsets, "anchor_visible_to_embedder": visible,
            "rank_user_query": r_user, "rank_clinical_query": r_clin, "rank_anchor_query": r_anchor,
            "top5_sections_user_query": [section_of(idx.chunks[i]) for i in top_user],
        })

    def hit5(key, sub=rows):
        return round(sum(r[key] <= 5 for r in sub) / len(sub), 3) if sub else None

    vis = [r for r in rows if r["anchor_visible_to_embedder"]]
    hid = [r for r in rows if not r["anchor_visible_to_embedder"]]
    sections = Counter(s for r in rows if r["rank_user_query"] > 5 for s in r["top5_sections_user_query"])
    out = {
        "embedding_window_tokens": window,
        "chunk_tokens": {"median": int(np.median(chunk_tokens)), "p90": int(np.percentile(chunk_tokens, 90)),
                         "share_over_window": round(float(np.mean(np.array(chunk_tokens) > window)), 3)},
        "truncation": {"anchor_visible": len(vis), "anchor_cut_off": len(hid),
                       "hit@5_visible": hit5("rank_user_query", vis), "hit@5_cut_off": hit5("rank_user_query", hid)},
        "vocabulary_gap_hit@5": {"user_wording": hit5("rank_user_query"),
                                 "clinical_query": hit5("rank_clinical_query"),
                                 "anchor_text_as_query": hit5("rank_anchor_query")},
        "median_rank_user_query": float(np.median([r["rank_user_query"] for r in rows])),
        "sections_outranking_on_misses": sections.most_common(),
        "rows": rows,
    }
    with open(os.path.join(common.RESULTS_DIR, "rag_diagnosis.json"), "w") as f:
        json.dump(out, f, indent=2)
        f.write("\n")
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=2))


if __name__ == "__main__":
    main()
