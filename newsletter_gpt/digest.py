"""Weekly digest: cross-source stories synthesised with per-sentence citations, plus per-genre briefs."""
import json
import re
from datetime import datetime, timedelta

import numpy as np
from pydantic import BaseModel, Field

from . import cluster, config


class Sentence(BaseModel):
    text: str
    cites: list[int] = Field(description="Numbers of the items this sentence rests on")


class Synthesis(BaseModel):
    title: str = Field(description="Headline under 12 words, stating only facts found in the items")
    sentences: list[Sentence] = Field(description="Two to four sentences")


class Picks(BaseModel):
    ids: list[int] = Field(description="Numbers of the chosen items, best first")


EDITOR = """You are the editor of a weekly digest. From the numbered items pick the {n} a curious general
reader would most want to know: news, findings and ideas. Skip job listings, adverts, event plugs,
product promotions and anything addressed to one person. Pick fewer if fewer qualify."""

SYSTEM = """You write one entry of a weekly digest from several newsletter items covering the same story.
Write two to four sentences: what happened first, then what the different sources add or disagree on.
Every sentence must cite the numbered items it rests on, in the cites field only: do not write
item numbers or brackets in the text. State only what the items say: no outside
knowledge, no speculation, no numbers or names that are not in the items. The same applies to the
headline: no word such as "again", "first" or "record" unless an item says so."""


def window(conn, days: int = config.DIGEST_DAYS) -> tuple[str, str]:
    end = conn.execute("SELECT MAX(date) FROM emails").fetchone()[0]
    start = (datetime.fromisoformat(end) - timedelta(days=days)).isoformat()
    return start, end


def evidence(story: dict) -> str:
    return f"{story['source']}: {story['claim']} Quote: \"{story['quote']}\""


def synthesise(llm, stories: list[dict]) -> dict:
    """Returns {title, sentences: [{text, cites: [story_id]}], dropped}. Uncited sentences are dropped."""
    items = "\n".join(f"[{i}] {evidence(s)}" for i, s in enumerate(stories, 1))
    syn, _ = llm.parse(config.WRITER_MODEL, "digest_synthesis", SYSTEM, items, Synthesis)
    kept, dropped = [], 0
    for s in syn.sentences:
        cites = [stories[c - 1]["id"] for c in dict.fromkeys(s.cites) if 1 <= c <= len(stories)]
        if cites:
            kept.append({"text": clean_text(s.text), "cites": cites})
        else:
            dropped += 1
    return {"title": syn.title, "sentences": kept, "dropped": dropped}


def clean_text(text: str) -> str:
    """Drop citation markers the writer left in the prose; citations live in the cites field."""
    return re.sub(r"\s{2,}", " ", re.sub(r"\s*\[[\d,\s]+\]", "", text)).strip()


def _candidates(rows: list[dict], used: set[int]) -> dict[str, list[dict]]:
    """Single-source stories by genre: newest first, one per sender."""
    out: dict[str, list[dict]] = {}
    seen: set[tuple[str, str]] = set()
    for r in sorted(rows, key=lambda r: r["date"], reverse=True):
        genre = r["genre"] or "Other"
        if r["id"] in used or (genre, r["source"]) in seen or len(out.get(genre, [])) >= config.DIGEST_BRIEF_CANDIDATES:
            continue
        seen.add((genre, r["source"]))
        out.setdefault(genre, []).append(r)
    return out


def _briefs(llm, rows: list[dict], used: set[int]) -> dict[str, list[int]]:
    """An editor model picks which single-source stories to show. It selects; it never writes."""
    out = {}
    n = config.DIGEST_BRIEFS_PER_GENRE
    for genre, cands in _candidates(rows, used).items():
        items = "\n".join(f"[{i}] {s['headline']}. {s['claim']}" for i, s in enumerate(cands, 1))
        picks, _ = llm.parse(config.WRITER_MODEL, "digest_editor", EDITOR.format(n=n), items, Picks)
        ids = [cands[i - 1]["id"] for i in dict.fromkeys(picks.ids) if 1 <= i <= len(cands)][:n]
        if ids:
            out[genre] = ids
    return dict(sorted(out.items(), key=lambda kv: -len(kv[1])))


def related_to_top(rows: list[dict], vectors: np.ndarray, centroids: list, threshold: float) -> set[int]:
    """Ids of stories close to a headline story's centroid: other angles on news already covered."""
    if not centroids or not len(rows):
        return set()
    c = np.array(centroids)
    sims = vectors @ (c / np.linalg.norm(c, axis=1, keepdims=True)).T
    return {r["id"] for r, s in zip(rows, sims.max(axis=1)) if s >= threshold}


def build(conn, llm, days: int = config.DIGEST_DAYS, threshold: float | None = None) -> dict:
    """Cluster the window's verified stories, write the digest and store it."""
    start, end = window(conn, days)
    rows, vectors = cluster.load(conn, start, end, verified_only=True)
    if not rows:
        raise SystemExit("No stories in the digest window. Run `nlgpt extract` and `nlgpt embed` first.")
    clusters = cluster.greedy_clusters(vectors, threshold or config.CLUSTER_THRESHOLD)
    top, centroids = [], []
    for c in cluster.cross_source(clusters, rows)[:config.DIGEST_TOP_CLUSTERS]:
        centroids.append(vectors[c].sum(axis=0))
        members = [rows[i] for i in c]
        top.append({**synthesise(llm, members), "stories": [m["id"] for m in members],
                    "sources": sorted({m["source"] for m in members})})
    used = {sid for t in top for sid in t["stories"]}
    briefs = _briefs(llm, rows, used | related_to_top(rows, vectors, centroids, config.BRIEF_RELATED_THRESHOLD))
    shown = used | {sid for ids in briefs.values() for sid in ids}
    keep = ("id", "message_id", "headline", "claim", "quote", "source", "subject", "date", "genre")
    body = {
        "week_start": start[:10], "week_end": end[:10],
        "stats": {"stories": len(rows), "newsletters": len({r["message_id"] for r in rows}),
                  "sources": len({r["source"] for r in rows}), "clusters": len(clusters),
                  "cross_source_clusters": len(cluster.cross_source(clusters, rows)),
                  "dropped_uncited_sentences": sum(t["dropped"] for t in top)},
        "top": top, "briefs": briefs,
        "stories": {str(r["id"]): {k: r[k] for k in keep} for r in rows if r["id"] in shown},
    }
    cur = conn.execute("INSERT INTO digests (week_start, week_end, body_json) VALUES (?,?,?)",
                       (body["week_start"], body["week_end"], json.dumps(body)))
    conn.commit()
    return {"id": cur.lastrowid, **body}


def latest(conn) -> dict | None:
    row = conn.execute("SELECT id, body_json FROM digests ORDER BY id DESC LIMIT 1").fetchone()
    return {"id": row["id"], **json.loads(row["body_json"])} if row else None


def to_markdown(d: dict) -> str:
    stories = d["stories"]
    refs: dict[int, int] = {}

    def ref(sid: int) -> str:
        return f"[{refs.setdefault(sid, len(refs) + 1)}]"

    out = [f"# Weekly digest: {d['week_start']} to {d['week_end']}", "",
           f"{d['stats']['stories']} stories from {d['stats']['newsletters']} newsletters "
           f"across {d['stats']['sources']} sources.", "", "## Covered by several sources", ""]
    for t in d["top"]:
        out += [f"### {t['title']}", f"*{', '.join(t['sources'])}*", "",
                " ".join(f"{s['text']} {''.join(ref(c) for c in s['cites'])}" for s in t["sentences"]), ""]
    for genre, ids in d["briefs"].items():
        out += [f"## {genre}", ""]
        out += [f"- **{stories[str(i)]['headline']}** {stories[str(i)]['claim']} {ref(i)}" for i in ids]
        out.append("")
    out += ["## Sources", ""]
    for sid, n in refs.items():
        s = stories[str(sid)]
        out.append(f"{n}. {s['source']}, \"{s['subject']}\" ({s['date'][:10]}): \"{s['quote']}\"")
    return "\n".join(out) + "\n"
