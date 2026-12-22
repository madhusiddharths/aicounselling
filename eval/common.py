"""Shared helpers for the eval scripts: Gemini wrapper with disk cache, token/cost tracking and a spend cap."""
import hashlib
import json
import math
import os
import sys
import warnings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND = os.path.join(ROOT, "backend")
EVAL_DIR = os.path.join(ROOT, "eval")
RESULTS_DIR = os.path.join(EVAL_DIR, "results")
CACHE_DIR = os.path.join(EVAL_DIR, ".cache")
sys.path.insert(0, BACKEND)

warnings.filterwarnings("ignore", category=FutureWarning)

import google.generativeai as genai  # noqa: E402

from config import GEMINI_MODEL as MODEL_NAME  # noqa: E402  (evaluate the model the app uses)

# Paid-tier list prices (USD per 1M tokens) for gemini-3.5-flash-lite; thinking tokens bill as output.
PRICE_IN, PRICE_OUT = 0.30, 2.50


class BudgetExceeded(BaseException):
    """BaseException so guardrails' `except Exception` fail-closed paths can't swallow it and skew metrics."""


class Resp:
    def __init__(self, text):
        self.text = text


class CountingModel:
    """Drop-in for genai.GenerativeModel.generate_content with a disk cache and a hard spend cap."""

    def __init__(self, max_usd: float, tag: str):
        from dotenv import load_dotenv
        # Same env files the backend loads, only when an API model is needed; values are never printed or stored.
        load_dotenv(os.path.join(ROOT, ".env"))
        load_dotenv(os.path.join(BACKEND, ".env"))
        genai.configure(api_key=os.getenv("GOOGLE_API_KEY", ""))
        self.model = genai.GenerativeModel(MODEL_NAME)
        self.max_usd = max_usd
        self.cache_dir = os.path.join(CACHE_DIR, tag)
        os.makedirs(self.cache_dir, exist_ok=True)
        self.calls = self.cached = 0
        self.tok_in = self.tok_out = 0

    @property
    def usd(self) -> float:
        return self.tok_in / 1e6 * PRICE_IN + self.tok_out / 1e6 * PRICE_OUT

    def generate_content(self, prompt, generation_config=None, request_options=None):
        key = hashlib.sha256(json.dumps([MODEL_NAME, prompt, generation_config], sort_keys=True, default=str).encode()).hexdigest()
        path = os.path.join(self.cache_dir, key + ".json")
        if os.path.exists(path):
            self.cached += 1
            with open(path) as f:
                return Resp(json.load(f)["text"])
        if self.usd >= self.max_usd:
            raise BudgetExceeded(f"spend cap ${self.max_usd:.2f} reached")
        kwargs = {}
        if generation_config:
            kwargs["generation_config"] = generation_config
        if request_options:
            # Evals measure quality, not latency: allow slow responses instead of counting them as failures.
            kwargs["request_options"] = {**request_options, "timeout": 60}
        r = self.model.generate_content(prompt, **kwargs)
        self.calls += 1
        um = r.usage_metadata
        self.tok_in += um.prompt_token_count
        self.tok_out += max(0, um.total_token_count - um.prompt_token_count)
        text = r.text
        with open(path, "w") as f:
            json.dump({"text": text}, f)
        return Resp(text)

    def usage(self) -> dict:
        return {
            "model": MODEL_NAME,
            "api_calls": self.calls,
            "cache_hits": self.cached,
            "input_tokens": self.tok_in,
            "output_tokens_incl_thinking": self.tok_out,
            "est_cost_usd": round(self.usd, 4),
        }


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def rate(k: int, n: int) -> dict:
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "rate": round(k / n, 4) if n else None, "ci95": [round(lo, 3), round(hi, 3)]}


def fmt(r: dict) -> str:
    if not r["n"]:
        return "n/a"
    return f"{r['rate']*100:.1f}% ({r['k']}/{r['n']}, CI {r['ci95'][0]*100:.0f}–{r['ci95'][1]*100:.0f}%)"


def load_jsonl(path: str) -> list[dict]:
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]
