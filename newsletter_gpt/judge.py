"""LLM judges: is a statement supported by evidence; do two stories report the same event."""
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from pydantic import BaseModel, Field

from . import config


class Verdict(BaseModel):
    reason: str = Field(description="One sentence naming the detail that decides it")
    verdict: Literal["supported", "partially_supported", "unsupported"]


class SameEvent(BaseModel):
    reason: str = Field(description="One sentence")
    same_event: bool


SUPPORT_SYSTEM = """You check whether a STATEMENT is supported by the EVIDENCE. Use only the evidence, not outside knowledge.
- supported: every factual detail in the statement (names, numbers, direction, causality) is stated in or directly entailed by the evidence.
- partially_supported: the gist is there but at least one detail is missing from the evidence or differs slightly.
- unsupported: a detail contradicts the evidence, or the statement's main point is absent from it."""

SAME_SYSTEM = """Two items come from different newsletters. Decide whether they report the same specific event,
announcement, release or finding. Sharing a topic, company or theme is not enough: a reader should
recognise them as coverage of one news item."""


def _map(fn, items):
    with ThreadPoolExecutor(config.LLM_CONCURRENCY) as pool:
        return list(pool.map(fn, items))


def support(llm, pairs: list[tuple[str, str]], purpose: str, model: str = config.STRONG_MODEL) -> list[Verdict]:
    """pairs: (statement, evidence)."""
    def one(pair):
        return llm.parse(model, purpose, SUPPORT_SYSTEM, f"EVIDENCE:\n{pair[1]}\n\nSTATEMENT:\n{pair[0]}", Verdict)[0]
    return _map(one, pairs)


def same_event(llm, pairs: list[tuple[str, str]], purpose: str, model: str = config.STRONG_MODEL) -> list[bool]:
    def one(pair):
        return llm.parse(model, purpose, SAME_SYSTEM, f"ITEM A:\n{pair[0]}\n\nITEM B:\n{pair[1]}", SameEvent)[0].same_event
    return _map(one, pairs)


def summarise(verdicts: list[Verdict]) -> dict:
    counts = {k: sum(v.verdict == k for v in verdicts) for k in ("supported", "partially_supported", "unsupported")}
    n = len(verdicts)
    return {"n": n, "judge": config.STRONG_MODEL, "verdicts": counts,
            "unsupported_rate": counts["unsupported"] / n if n else 0.0}
