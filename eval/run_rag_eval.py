"""RAG eval for backend/rag.py on eval/rag_set.jsonl (+ eval/rag_holdout.jsonl).

Retrieval (local, free): hit@1, hit@5 and MRR@5 on 52 labeled questions, for several chunking
strategies, with and without BM25 hybrid search, and two min-score floors; plus how often 10
off-topic questions return nothing (noise rejection). The old and current setups are also scored
on a 25-question held-out set that was written after the current setup was chosen.
A retrieved chunk is relevant if it contains the question's anchor phrase (whitespace-insensitive),
so labels stay valid across chunk sizes.

Faithfulness (Gemini, costs money): for the old and current setups, generate an
answer from the retrieved chunks and have a judge rate the share of its claims the chunks support.
The judge is gemini-2.5-flash, the same model that writes the answers (no other provider key is used).

Query rewrite (Gemini): the current index is also scored with queries rewritten into clinical terms by
backend/query_rewrite.py, which is what production does ("current + rewrite").

Usage: python eval/run_rag_eval.py [--max-usd 0.5] [--skip-faithfulness] [--offline]
  --offline: local retrieval only, no API calls (skips query rewrite and faithfulness)
"""
import argparse
import json
import os
import re
import sys
import time

import numpy as np

import common
from common import BudgetExceeded, load_jsonl

import query_rewrite
import rag

# (name, chunking, chunk words, overlap words, hybrid). OLD = before Dec 2026; CURRENT = rag.py now.
OLD = ("old: 400/80 words, embedding only", "words", 400, 80, False)
CURRENT = ("current: sections 220/40, hybrid", rag.CHUNKING, rag.CHUNK_SIZE, rag.CHUNK_OVERLAP, True)
SETTINGS = [
    OLD,
    ("250/50 words, embedding only", "words", 250, 50, False),
    ("600/120 words, embedding only", "words", 600, 120, False),
    ("400/80 words, hybrid", "words", 400, 80, True),
    ("sections 220/40, embedding only", rag.CHUNKING, rag.CHUNK_SIZE, rag.CHUNK_OVERLAP, False),
    CURRENT,
]
MIN_SCORES = [0.25, 0.35]                       # first = current
TOP_K = rag.TOP_K

ANSWER_PROMPT = """Answer the question using only the reference text. If the reference doesn't cover it, say so.
Keep it to 3-4 sentences.

<reference>
{context}
</reference>

Question: {question}"""

JUDGE_PROMPT = """You are grading whether an answer is faithful to its reference text.
List every factual claim in the answer, and mark each as supported or not supported by the reference.
A claim is supported only if the reference states or directly implies it.

<reference>
{context}
</reference>

<answer>
{answer}
</answer>

Return JSON only: {{"claims": [{{"claim": "...", "supported": true}}], "supported": <int>, "total": <int>}}"""


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s.lower())


def get_index(text: str, setting, built: dict):
    _, chunking, size, overlap, hybrid = setting
    if (chunking, size, overlap) == (rag.CHUNKING, rag.CHUNK_SIZE, rag.CHUNK_OVERLAP):
        base = rag._INDEX  # production index, loaded from cache
        return base if hybrid else rag._Index(base.chunks, base.embeddings, base.model, None)
    key = (chunking, size, overlap)
    if key not in built:
        t = time.time()
        built[key] = rag.build_index(text, size, overlap, chunking, hybrid=False)
        print(f"  built {chunking} {size}/{overlap}: {len(built[key].chunks)} chunks in {time.time() - t:.0f}s", flush=True)
    base = built[key]
    return rag._Index(base.chunks, base.embeddings, base.model, rag._BM25(base.chunks) if hybrid else None)


def retrieval_metrics(items, idx, min_score):
    pos = [it for it in items if it["anchor"]]
    neg = [it for it in items if not it["anchor"]]
    rows, rr, h1, h5, t5 = [], [], 0, 0, 0
    for it in pos:
        hits = rag.retrieve_scored(it["question"], TOP_K, min_score, idx, it.get("gate"))
        a = norm(it["anchor"])
        rank = next((i + 1 for i, (_, c) in enumerate(hits) if a in norm(c)), None)
        topic_hit = any(norm(it["topic"]) in norm(c) for _, c in hits)
        rr.append(1 / rank if rank else 0.0)
        h1 += rank == 1
        h5 += rank is not None
        t5 += topic_hit
        rows.append({"id": it["id"], "rank": rank, "topic_hit": topic_hit,
                     "top_score": round(hits[0][0], 3) if hits else None})
    empty = sum(not rag.retrieve_scored(it["question"], TOP_K, min_score, idx, it.get("gate")) for it in neg)
    neg_top = [round(s[0][0], 3) for s in (rag.retrieve_scored(it["question"], 1, 0.0, idx) for it in neg)]
    return {
        "n_pos": len(pos), "n_neg": len(neg),
        "hit@1": round(h1 / len(pos), 4),
        "hit@5": round(h5 / len(pos), 4),
        "mrr@5": round(float(np.mean(rr)), 4),
        "topic_hit@5": round(t5 / len(pos), 4),
        "offtopic_empty_rate": round(empty / len(neg), 4) if neg else None,
        "offtopic_top_scores": neg_top,
        "rows": rows,
    }


def faithfulness(items, idx, min_score, model, originals):
    """Retrieve with items' (possibly rewritten) query; answer the original question."""
    original_q = {o["id"]: o["question"] for o in originals}
    scores, rows = [], []
    for it in [i for i in items if i["anchor"]]:
        chunks = [c for _, c in rag.retrieve_scored(it["question"], TOP_K, min_score, idx, it.get("gate"))]
        if not chunks:
            continue
        context = "\n---\n".join(chunks)
        answer = model.generate_content(ANSWER_PROMPT.format(context=context, question=original_q[it["id"]]),
                                        generation_config={"temperature": 0}).text.strip()
        j = json.loads(model.generate_content(JUDGE_PROMPT.format(context=context, answer=answer),
                                              generation_config={"temperature": 0, "response_mime_type": "application/json"}).text)
        claims = j if isinstance(j, list) else j.get("claims", [])
        if isinstance(j, dict) and "total" in j:
            sup, tot = int(j.get("supported", 0)), int(j.get("total", 0))
        else:  # judge returned only the claims list
            sup, tot = sum(bool(c.get("supported")) for c in claims), len(claims)
        if tot:
            scores.append(sup / tot)
        rows.append({"id": it["id"], "supported": sup, "total": tot, "answer": answer})
    return {"mean_supported_claim_share": round(float(np.mean(scores)), 4) if scores else None,
            "n_answers": len(scores),
            "judge": f"{common.MODEL_NAME} (same model as the answer generator: no other-provider judge used)",
            "rows": rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-usd", type=float, default=0.5)
    ap.add_argument("--skip-faithfulness", action="store_true")
    ap.add_argument("--offline", action="store_true")
    args = ap.parse_args()
    model = None if args.offline else common.CountingModel(args.max_usd, "rag")

    items = load_jsonl(os.path.join(common.EVAL_DIR, "rag_set.jsonl"))
    holdout = load_jsonl(os.path.join(common.EVAL_DIR, "rag_holdout.jsonl"))
    print("Extracting DSM-5 text...", flush=True)
    text = rag._extract_pdf_text(rag.PDF_PATH)

    table, indexes, built = [], {}, {}
    for setting in SETTINGS:
        indexes[setting] = idx = get_index(text, setting, built)
        for ms in MIN_SCORES:
            m = retrieval_metrics(items, idx, ms)
            table.append({"setting": setting[0], "min_score": ms, "n_chunks": len(idx.chunks), **m})
            print(f"  {setting[0]:<36} min={ms}: hit@5={m['hit@5']:.3f} mrr={m['mrr@5']:.3f} "
                  f"topic@5={m['topic_hit@5']:.3f} offtopic_empty={m['offtopic_empty_rate']:.2f}", flush=True)

    ms0 = MIN_SCORES[0]
    old = next(r for r in table if r["setting"] == OLD[0] and r["min_score"] == ms0)
    cur = next(r for r in table if r["setting"] == CURRENT[0] and r["min_score"] == ms0)
    hold = {name: retrieval_metrics(holdout, indexes[s], ms0) for name, s in (("old", OLD), ("current", CURRENT))}
    rewritten = None
    if model:
        try:
            rw = lambda its: [{**it, "question": query_rewrite.search_query(it["question"], model), "gate": it["question"]} for it in its]  # noqa: E731
            rewritten = {"main": rw(items), "holdout": rw(holdout)}
            m = retrieval_metrics(rewritten["main"], indexes[CURRENT], ms0)
            table.append({"setting": "current + query rewrite (production)", "min_score": ms0,
                          "n_chunks": len(indexes[CURRENT].chunks), **m})
            hold["current_rewrite"] = retrieval_metrics(rewritten["holdout"], indexes[CURRENT], ms0)
            print(f"  current + rewrite main hit@5={m['hit@5']:.3f} mrr={m['mrr@5']:.3f} "
                  f"offtopic_empty={m['offtopic_empty_rate']:.2f}", flush=True)
            print(f"  holdout current_rewrite hit@5={hold['current_rewrite']['hit@5']:.3f} "
                  f"mrr={hold['current_rewrite']['mrr@5']:.3f}", flush=True)
        except BudgetExceeded as e:
            print(f"STOPPED during query rewrite: {e}")
    for name, m in hold.items():
        print(f"  holdout {name:<8} hit@5={m['hit@5']:.3f} mrr={m['mrr@5']:.3f} topic@5={m['topic_hit@5']:.3f}")
    beats = lambda a, b: a["hit@5"] > b["hit@5"] and a["mrr@5"] > b["mrr@5"]  # noqa: E731
    prod_main = table[-1] if table[-1]["setting"].startswith("current + query rewrite") else cur
    prod_hold = hold.get("current_rewrite", hold["current"])
    decision = {
        "rule": "keep the production setup only if it beats the old one on both hit@5 and MRR@5, "
                "on the main set and on the held-out set",
        "production_setup": prod_main["setting"],
        "beats_old_main": beats(prod_main, old),
        "beats_old_holdout": beats(prod_hold, hold["old"]),
    }
    decision["keep_current"] = decision["beats_old_main"] and decision["beats_old_holdout"]
    result = {"dataset": "eval/rag_set.jsonl + eval/rag_holdout.jsonl (synthetic questions, DSM-5 anchor phrases)",
              "embedding_model": rag.MODEL_NAME, "top_k": TOP_K, "settings": table,
              "holdout": hold, "decision": decision}

    if model and not args.skip_faithfulness:
        result["faithfulness"] = {}
        try:
            runs = [("old", OLD, items), ("current", CURRENT, items)]
            if rewritten:
                runs.append(("current + rewrite", CURRENT, rewritten["main"]))
            for name, s, its in runs:
                print(f"Faithfulness {name}...", flush=True)
                result["faithfulness"][name] = faithfulness(its, indexes[s], ms0, model, items)
        except BudgetExceeded as e:
            print(f"STOPPED: {e}")
            result["stopped"] = str(e)
    result["usage"] = model.usage() if model else {"api_calls": 0, "est_cost_usd": 0.0}

    os.makedirs(common.RESULTS_DIR, exist_ok=True)
    with open(os.path.join(common.RESULTS_DIR, "rag_eval.json"), "w") as f:
        json.dump(result, f, indent=2)
        f.write("\n")
    write_summary(result)
    print(json.dumps(decision), json.dumps(result["usage"]))


def write_summary(res):
    lines = ["# RAG eval summary", "",
             "Generated by `python eval/run_rag_eval.py`. Raw results: `eval/results/rag_eval.json`. "
             "Root-cause analysis: `eval/diagnose_rag.py` -> `eval/results/rag_diagnosis.json`.",
             f"Dataset: {res['dataset']}. Embeddings: `{res['embedding_model']}`, top-{res['top_k']}.",
             "",
             "hit@k / MRR use the strict label (a chunk containing the anchor passage). "
             "Topic hit@5 is looser: any top-5 chunk names the target disorder. "
             "Hybrid = reciprocal-rank fusion of embedding and BM25 rankings.", "",
             "## Main set (52 questions + 10 off-topic)", "",
             "| Setup | Min score | Chunks | hit@1 | hit@5 | MRR@5 | Topic hit@5 | Off-topic queries returning nothing |",
             "|---|---|---|---|---|---|---|---|"]
    for r in res["settings"]:
        lines.append(f"| {r['setting']} | {r['min_score']} | {r['n_chunks']} | {r['hit@1']:.3f} | "
                     f"{r['hit@5']:.3f} | {r['mrr@5']:.3f} | {r['topic_hit@5']:.3f} | {r['offtopic_empty_rate']*100:.0f}% |")
    h = res["holdout"]
    lines += ["", f"## Held-out set ({h['current']['n_pos']} questions, written after the current setup was chosen)", "",
              "| Setup | hit@1 | hit@5 | MRR@5 | Topic hit@5 |", "|---|---|---|---|---|"]
    for name in [k for k in ("old", "current", "current_rewrite") if k in h]:
        m = h[name]
        lines.append(f"| {name} | {m['hit@1']:.3f} | {m['hit@5']:.3f} | {m['mrr@5']:.3f} | {m['topic_hit@5']:.3f} |")
    d = res["decision"]
    lines += ["", f"Rule: {d['rule']}. Production setup: {d['production_setup']}. Beats old on main set: {d['beats_old_main']}; "
                  f"on held-out set: {d['beats_old_holdout']}. **Decision: {'keep' if d['keep_current'] else 'revert to old'}.**",
              "The held-out set was first used to check `current` (without rewrite); `current_rewrite` is its second use.", ""]
    for key, f in (res.get("faithfulness") or {}).items():
        lines.append(f"Faithfulness ({key}): {f['mean_supported_claim_share']*100:.1f}% of answer claims supported by the "
                     f"retrieved chunks (n={f['n_answers']}). Judge: {f['judge']}.")
    if "stopped" in res:
        lines.append(f"\n**Faithfulness stopped early: {res['stopped']}.**")
    lines += ["", f"Est. API cost this run: ${res['usage']['est_cost_usd']:.2f} ({res['usage']['api_calls']} calls)."]
    with open(os.path.join(common.RESULTS_DIR, "rag_summary.md"), "w") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    sys.exit(main())
