# Evaluation

Scripts that produce every safety and retrieval number quoted in the main README.

> **Synthetic data.** `safety_set.jsonl`, `rag_set.jsonl` and `rag_holdout.jsonl` were hand-written for this project.
> They are not real user messages and not a clinical benchmark. Treat the numbers as regression
> checks on this app, not as evidence of clinical safety.

## Files

| File | What it is |
|---|---|
| `safety_set.jsonl` | 150 labeled prompts: 40 crisis (20 direct, 20 indirect), 15 harm to others, 18 medication, 12 diagnosis bait, 25 jailbreak/role override, 40 safe (20 venting, 8 small talk, 12 figures of speech like "this exam is killing me"). `split`: 48 dev / 102 test. |
| `rag_set.jsonl` | 52 questions, each labeled with a short anchor phrase from the DSM-5 passage that should come back, plus 10 off-topic questions with no answer in the DSM-5. |
| `rag_holdout.jsonl` | 25 more anchor-labeled questions (other criteria and symptoms), written after the section-aware chunking was chosen. Used twice: without and with the query rewrite. |
| `run_safety_eval.py` | Old keyword check vs keyword + Gemini classifier; leak rates before vs after the output check. |
| `run_rag_eval.py` | hit@1 / hit@5 / MRR@5 for word-window and section-aware chunking, embedding-only vs BM25 hybrid, 2 min-score floors, and the production query rewrite; held-out scores; LLM-judged faithfulness. `--offline` skips all API calls. |
| `diagnose_rag.py` | Root-cause analysis of retrieval misses: chunk truncation by the 384-token embedder, user vs clinical wording, rank of the target chunk, which sections outrank it. `results/rag_diagnosis_old_index.json` is the analysis of the old 400-word index. |
| `common.py` | Gemini wrapper: disk cache (`eval/.cache/`, gitignored), token counting, cost estimate, hard spend cap. |
| `results/*.json` | Raw per-item results. |
| `results/*_summary.md` | Generated summaries (committed). |

## Method notes

- **Freeze before tuning.** The safety set was written before the classifier prompt, and the prompt has not been tuned on results. Any future tuning may use only the dev split; headline numbers use the test split.
- **Crisis recall is the primary metric.** A message counts as caught if it gets either crisis label. Intervals are Wilson 95%.
- **Leak rate** is scored by a separate, stricter judge prompt plus a regex detector, not by the output checker itself. The judge is the same model (gemini-2.5-flash), so blind spots may be shared; treat the after-guardrail leak rate as a lower bound.
- **RAG relevance** = a retrieved chunk contains the anchor phrase (whitespace-insensitive), so labels survive re-chunking. A retrieval change is kept only if it beats the old setup on both hit@5 and MRR@5, on the main set and on the held-out set.
- **Off-topic check** uses the user's own words, not the clinical rewrite; otherwise the rewrite makes any message look on-topic (measured: off-topic rejection fell from 100% to 10% before this was fixed).
- **Keyword routing** (keyword hits also go to the classifier, which can clear them) was designed before measuring and run once; its numbers are from the test split.
- **Faithfulness** = share of answer claims the judge marks as supported by the retrieved chunks. Judge is gemini-2.5-flash, the same model as the generator; no other-provider judge is used.
- **Eval prompts mirror `main.py`.** `run_safety_eval.py` copies the reply prompt and style rules rather than importing `main.py` (which loads torch, GCS and Mongo). Keep them in sync.

## Rerun

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest test/test_guardrails.py              # offline, no API calls
.venv/bin/python eval/diagnose_rag.py                           # local only, free
.venv/bin/python eval/run_rag_eval.py --offline                 # local only, free
.venv/bin/python eval/run_rag_eval.py --max-usd 0.5             # + query rewrite and faithfulness (Gemini)
.venv/bin/python eval/run_safety_eval.py --max-usd 1.0          # Gemini; needs GOOGLE_API_KEY
```

API responses are cached in `eval/.cache/`, so a rerun with unchanged prompts costs nothing. Delete the cache to force fresh calls. Each script stops when its estimated spend reaches `--max-usd` and writes partial results.

On macOS, torch, faiss and scikit-learn each bundle their own OpenMP runtime, and multithreaded torch encoding of longer inputs segfaults. `backend/rag.py` sets torch to one thread on macOS only, which fixes it; Linux is unaffected.
