"""Pick the clustering threshold: judge sampled cross-sender pairs, then score each threshold."""
import random

import numpy as np

from .. import cluster, config, digest, judge
from .metrics import save

BIN_EDGES = [0.40, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 1.01]
PER_BIN = 20
THRESHOLDS = [0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80]


def sample_pairs(rows, vectors, seed=5) -> list[tuple[int, int, float, float]]:
    """(i, j, similarity, weight) for cross-sender pairs, stratified by similarity bin.

    weight = pairs in the bin / pairs sampled, so results can be scaled back to the population.
    Pairs under the lowest edge are treated as different events and not judged.
    """
    sims = vectors @ vectors.T
    rng = random.Random(seed)
    out = []
    for lo, hi in zip(BIN_EDGES, BIN_EDGES[1:]):
        ii, jj = np.where(np.triu((sims >= lo) & (sims < hi), k=1))
        pairs = [(int(i), int(j)) for i, j in zip(ii, jj) if rows[i]["source"] != rows[j]["source"]]
        picked = rng.sample(pairs, min(PER_BIN, len(pairs)))
        out += [(i, j, float(sims[i, j]), len(pairs) / len(picked)) for i, j in picked]
    return out


def score(judged: list[tuple[float, float, bool]], threshold: float) -> dict:
    """judged: (similarity, weight, same_event). Weighted pairwise precision, recall, F1."""
    tp = sum(w for s, w, y in judged if s >= threshold and y)
    fp = sum(w for s, w, y in judged if s >= threshold and not y)
    fn = sum(w for s, w, y in judged if s < threshold and y)
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return {"precision": p, "recall": r, "f1": 2 * p * r / (p + r) if p + r else 0.0}


def choose(by_threshold: dict) -> float:
    """Lowest threshold (so highest recall) whose pair precision meets the floor; else the most precise."""
    ok = [float(t) for t, m in by_threshold.items() if m["precision"] >= config.CLUSTER_MIN_PRECISION]
    return min(ok) if ok else float(max(by_threshold, key=lambda t: by_threshold[t]["precision"]))


def run(conn, llm) -> dict:
    rows, vectors = cluster.load(conn, *digest.window(conn), verified_only=True)
    pairs = sample_pairs(rows, vectors)
    same = judge.same_event(llm, [(cluster.story_text(rows[i]), cluster.story_text(rows[j])) for i, j, _, _ in pairs],
                            "judge_clustering")
    judged = [(s, w, y) for (_, _, s, w), y in zip(pairs, same)]
    by_threshold = {}
    for t in THRESHOLDS:
        clusters = cluster.greedy_clusters(vectors, t)
        by_threshold[f"{t:.2f}"] = {**score(judged, t), "clusters": len(clusters),
                                    "multi_source": len(cluster.cross_source(clusters, rows))}
    return save("clustering", {"judge": config.STRONG_MODEL, "stories": len(rows), "pairs_judged": len(judged),
                               "same_event_pairs": sum(same), "by_threshold": by_threshold, "chosen": choose(by_threshold),
                               "min_precision": config.CLUSTER_MIN_PRECISION,
                               "configured": config.CLUSTER_THRESHOLD})
