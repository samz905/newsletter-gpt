"""Story embeddings and cross-source clustering."""
import re

import numpy as np

from . import config


def story_text(s) -> str:
    return f"{s['headline']}. {s['claim']}"


def sender_name(sender: str) -> str:
    """Display name of a From header. parseaddr mangles unquoted names containing '@'."""
    m = re.match(r"\s*(.*?)\s*<([^>]*)>\s*$", sender)
    name, addr = (m[1].strip('"\' '), m[2]) if m else ("", sender.strip())
    return name or addr


def embed_stories(conn, llm) -> int:
    rows = conn.execute("SELECT * FROM stories WHERE embedding IS NULL ORDER BY id").fetchall()
    if not rows:
        return 0
    vectors = llm.embed([story_text(r) for r in rows], purpose="embed_stories")
    conn.executemany("UPDATE stories SET embedding = ? WHERE id = ?",
                     [(v.tobytes(), r["id"]) for v, r in zip(vectors, rows)])
    conn.commit()
    return len(rows)


def load(conn, start: str | None = None, end: str | None = None, verified_only: bool = False):
    """Embedded stories (optionally in a date window) and their vectors, oldest first."""
    sql = ("SELECT s.id, s.message_id, s.headline, s.claim, s.quote, s.quote_verified, s.embedding,"
           " e.sender, e.subject, e.date, x.genre FROM stories s JOIN emails e USING (message_id)"
           " JOIN extractions x ON x.message_id = s.message_id AND x.model = ? AND x.prompt_version = ?"
           " WHERE s.embedding IS NOT NULL")
    params = [config.EXTRACT_MODEL, config.PROMPT_VERSION]
    if start:
        sql, params = sql + " AND e.date >= ?", params + [start]
    if end:
        sql, params = sql + " AND e.date <= ?", params + [end]
    if verified_only:
        sql += " AND s.quote_verified = 1"
    rows = [dict(r) for r in conn.execute(sql + " ORDER BY e.date, s.id", params)]
    vectors = np.array([np.frombuffer(r.pop("embedding"), dtype=np.float32) for r in rows], dtype=np.float32)
    for r in rows:
        r["source"] = sender_name(r["sender"])
    return rows, vectors.reshape(len(rows), -1)


def greedy_clusters(vectors: np.ndarray, threshold: float = config.CLUSTER_THRESHOLD) -> list[list[int]]:
    """Assign each item to the most similar cluster centroid at or above threshold, else start one.

    ponytail: order-dependent single pass, O(n * clusters). Fine for a week of stories;
    switch to agglomerative clustering if merges start depending on arrival order.
    """
    clusters: list[list[int]] = []
    sums: list[np.ndarray] = []
    for i, v in enumerate(vectors):
        if sums:
            centroids = np.array(sums)
            sims = centroids @ v / np.linalg.norm(centroids, axis=1)
            best = int(sims.argmax())
            if sims[best] >= threshold:
                clusters[best].append(i)
                sums[best] = sums[best] + v
                continue
        clusters.append([i])
        sums.append(v.copy())
    return _merge_close(clusters, sums, threshold)


def _merge_close(clusters, sums, threshold) -> list[list[int]]:
    """The single pass can open two clusters for one event; fold together any whose centroids match."""
    merged = True
    while merged and len(clusters) > 1:
        merged = False
        unit = np.array(sums) / np.linalg.norm(np.array(sums), axis=1, keepdims=True)
        sims = np.triu(unit @ unit.T, k=1)
        a, b = np.unravel_index(sims.argmax(), sims.shape)
        if sims[a, b] >= threshold:
            clusters[a] = sorted(clusters[a] + clusters.pop(b))
            sums[a] = sums[a] + sums.pop(b)
            merged = True
    return clusters


def cross_source(clusters: list[list[int]], rows: list[dict]) -> list[list[int]]:
    """Clusters covered by at least two senders, most senders first."""
    def n_sources(c):
        return len({rows[i]["source"] for i in c})
    multi = [c for c in clusters if n_sources(c) >= 2]
    return sorted(multi, key=lambda c: (-n_sources(c), -len(c)))
