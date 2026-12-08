"""Retrieval ablation: BM25 vs vector vs hybrid on questions written from known stories."""
import random
from concurrent.futures import ThreadPoolExecutor

from pydantic import BaseModel

from .. import cluster, config, qa
from .metrics import rate, save

N = 60
WRITE = """Write one question a reader might ask weeks later that this newsletter item answers.
Make it specific enough to identify the story, but phrase it in your own words: do not reuse
the item's distinctive phrases."""


class Question(BaseModel):
    question: str


def score(ranks: list[int | None], k: int) -> dict:
    """ranks: 1-based rank of the source story, or None when it was not retrieved."""
    return {"hit@1": rate(r == 1 for r in ranks), "hit@k": rate(r is not None and r <= k for r in ranks),
            "mrr": sum(1 / r for r in ranks if r) / len(ranks) if ranks else 0.0}


def run(conn, llm) -> dict:
    corpus = cluster.load(conn)
    rows = random.Random(31).sample(corpus[0], min(N, len(corpus[0])))

    def ask(r):
        return llm.parse(config.WRITER_MODEL, "eval_question", WRITE, cluster.story_text(r), Question)[0].question

    with ThreadPoolExecutor(config.LLM_CONCURRENCY) as pool:
        questions = list(pool.map(ask, rows))
    k = config.RETRIEVE_K
    methods = {}
    for method in ("bm25", "vector", "hybrid"):
        ranks = []
        for r, q in zip(rows, questions):
            ids = [h["id"] for h in qa.retrieve(conn, llm, q, k, method, corpus)]
            ranks.append(ids.index(r["id"]) + 1 if r["id"] in ids else None)
        methods[method] = score(ranks, k)
    return save("retrieval", {"n": len(rows), "k": k, "corpus_stories": len(corpus[0]),
                              "question_model": config.WRITER_MODEL, "methods": methods})
