"""Ask the archive: BM25 + vector retrieval fused by reciprocal rank, then a cited answer."""
import re

import numpy as np
from pydantic import BaseModel, Field

from . import cluster, config, digest


class Answer(BaseModel):
    answerable: bool = Field(description="False when the items do not contain the answer")
    sentences: list[digest.Sentence]


SYSTEM = """Answer the question using only the numbered newsletter items. Every sentence must cite the items
it rests on. If the items do not contain the answer, set answerable to false and return no sentences.
Do not use outside knowledge."""


def bm25(conn, query: str, k: int) -> list[int]:
    terms = re.findall(r"\w+", query.lower())
    if not terms:
        return []
    match = " OR ".join(f'"{t}"' for t in dict.fromkeys(terms))
    rows = conn.execute("SELECT rowid FROM stories_fts WHERE stories_fts MATCH ? ORDER BY bm25(stories_fts) LIMIT ?",
                        (match, k))
    return [r[0] for r in rows]


def vector(rows: list[dict], vectors: np.ndarray, query_vec: np.ndarray, k: int) -> list[int]:
    if not rows:
        return []
    # ponytail: brute-force scan over every story vector; move to sqlite-vec past ~100k stories
    order = np.argsort(-(vectors @ query_vec))[:k]
    return [rows[i]["id"] for i in order]


def rrf(rankings: list[list[int]], k: int = config.RRF_K) -> list[int]:
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, 1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores, key=lambda i: -scores[i])


def retrieve(conn, llm, query: str, k: int = config.RETRIEVE_K, method: str = "hybrid", corpus=None) -> list[dict]:
    """Top-k stories. `corpus` is an optional preloaded (rows, vectors) pair."""
    rows, vectors = corpus or cluster.load(conn)
    by_id = {r["id"]: r for r in rows}
    pool = k * 4
    lexical = bm25(conn, query, pool) if method in ("bm25", "hybrid") else []
    dense = vector(rows, vectors, llm.embed([query], purpose="embed_query")[0], pool) if method in ("vector", "hybrid") else []
    ranked = rrf([lexical, dense]) if method == "hybrid" else (lexical or dense)
    return [by_id[i] for i in ranked if i in by_id][:k]


def answer(conn, llm, question: str) -> dict:
    stories = retrieve(conn, llm, question)
    if not stories:
        return {"question": question, "answerable": False, "sentences": [], "stories": {}}
    items = "\n".join(f"[{i}] ({s['date'][:10]}) {digest.evidence(s)}" for i, s in enumerate(stories, 1))
    ans, _ = llm.parse(config.WRITER_MODEL, "answer", SYSTEM, f"QUESTION: {question}\n\nITEMS:\n{items}", Answer)
    sentences = []
    for s in ans.sentences:
        cites = [stories[c - 1]["id"] for c in dict.fromkeys(s.cites) if 1 <= c <= len(stories)]
        if cites:
            sentences.append({"text": s.text, "cites": cites})
    cited = {c for s in sentences for c in s["cites"]}
    return {"question": question, "answerable": ans.answerable and bool(sentences), "sentences": sentences,
            "stories": {str(s["id"]): s for s in stories if s["id"] in cited}}
