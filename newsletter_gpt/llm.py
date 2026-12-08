"""OpenAI wrapper: structured output, cost and latency ledger, spend cap."""
import threading
import time
from dataclasses import dataclass

import numpy as np
from dotenv import load_dotenv
from openai import OpenAI

from . import config


@dataclass
class Usage:
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_s: float


class BudgetExceeded(RuntimeError):
    pass


def cost(model: str, input_tokens: int, output_tokens: int) -> float:
    if model not in config.PRICES:
        raise ValueError(f"No price configured for model {model!r}; add it to config.PRICES")
    p_in, p_out = config.PRICES[model]
    return (input_tokens * p_in + output_tokens * p_out) / 1_000_000


class LLM:
    def __init__(self, conn, client=None):
        load_dotenv(config.ROOT / ".env")
        self.conn = conn
        self.client = client or OpenAI(max_retries=5, timeout=120)
        self.lock = threading.Lock()

    def spent(self) -> float:
        with self.lock:
            return self.conn.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM llm_calls").fetchone()[0]

    def _guard(self, model: str):
        cost(model, 0, 0)  # fail fast on unpriced models
        if self.spent() >= config.MAX_SPEND_USD:
            raise BudgetExceeded(f"Spend cap ${config.MAX_SPEND_USD:.2f} reached")

    def _log(self, purpose, model, t0, input_tokens, output_tokens) -> Usage:
        u = Usage(input_tokens, output_tokens, cost(model, input_tokens, output_tokens), time.time() - t0)
        with self.lock:
            self.conn.execute(
                "INSERT INTO llm_calls (purpose, model, input_tokens, output_tokens, cost_usd, latency_s)"
                " VALUES (?,?,?,?,?,?)",
                (purpose, model, u.input_tokens, u.output_tokens, u.cost_usd, u.latency_s),
            )
            self.conn.commit()
        return u

    def parse(self, model, purpose, system, user, schema):
        """One structured-output call. Returns (parsed pydantic object, Usage)."""
        self._guard(model)
        t0 = time.time()
        resp = self.client.chat.completions.parse(
            model=model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format=schema,
        )
        usage = self._log(purpose, model, t0, resp.usage.prompt_tokens, resp.usage.completion_tokens)
        parsed = resp.choices[0].message.parsed
        if parsed is None:
            raise ValueError(f"{model} returned no parsed output: {resp.choices[0].message.refusal}")
        return parsed, usage

    def embed(self, texts: list[str], purpose: str = "embed") -> np.ndarray:
        """Unit-normalised embeddings, one row per text."""
        model = config.EMBED_MODEL
        out = []
        for i in range(0, len(texts), 256):
            self._guard(model)
            t0 = time.time()
            resp = self.client.embeddings.create(model=model, input=texts[i:i + 256])
            self._log(purpose, model, t0, resp.usage.total_tokens, 0)
            out.extend(d.embedding for d in resp.data)
        v = np.array(out, dtype=np.float32)
        return v / np.linalg.norm(v, axis=1, keepdims=True)
