"""Ground-truth labels: silver labels from a strong model, corrected by a human."""
import random
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from pydantic import BaseModel

from . import config, extract, prefilter


def sample_label_set(conn, size=config.LABEL_SET_SIZE, reject_share=config.LABEL_REJECT_SHARE, seed=7) -> list[str]:
    """Stratified sample that tops up the existing label set to `size`.

    Mostly prefilter passes, plus rejects so prefilter recall can be measured.
    """
    rows = conn.execute("SELECT * FROM emails ORDER BY message_id").fetchall()
    have = {r[0] for r in conn.execute("SELECT message_id FROM labels")}
    rng = random.Random(seed)
    picked = []
    for is_pass, target in ((False, round(size * reject_share)), (True, size - round(size * reject_share))):
        stratum = [r["message_id"] for r in rows if prefilter.is_candidate(r) == is_pass]
        done = [m for m in stratum if m in have]
        fresh = [m for m in stratum if m not in have]
        picked += done + rng.sample(fresh, max(0, min(len(fresh), target - len(done))))
    return picked


class Label(BaseModel):
    kind: extract.Kind
    genre: Optional[extract.Genre]


def silver_label(conn, llm, message_ids: list[str], model: str = config.STRONG_MODEL) -> int:
    """Label unlabelled emails with the strong model. Never overwrites an existing label."""
    have = {r[0] for r in conn.execute("SELECT message_id FROM labels")}
    wanted = set(message_ids) - have
    # read before fanning out: worker threads must not touch the connection
    todo = [r for r in conn.execute("SELECT * FROM emails").fetchall() if r["message_id"] in wanted]

    def work(email):
        label, _ = llm.parse(model, "silver_label", extract.SYSTEM, extract.user_prompt(email), Label)
        return email["message_id"], label

    with ThreadPoolExecutor(config.LLM_CONCURRENCY) as pool:
        for mid, label in pool.map(work, todo):
            set_label(conn, mid, label.kind, label.genre, source=f"model:{model}")
    return len(todo)


def set_label(conn, message_id: str, kind: str, genre: str | None, source: str = "human"):
    if kind not in config.KINDS:
        raise ValueError(f"unknown kind {kind!r}")
    genre = genre if kind == "newsletter" and genre in config.GENRES else None
    conn.execute(
        "INSERT INTO labels (message_id, kind, genre, source) VALUES (?,?,?,?)"
        " ON CONFLICT(message_id) DO UPDATE SET kind=excluded.kind, genre=excluded.genre,"
        " source=excluded.source, updated_at=CURRENT_TIMESTAMP",
        (message_id, kind, genre, source),
    )
    conn.commit()


def provenance(conn) -> dict:
    return {r["source"]: r["n"] for r in conn.execute("SELECT source, COUNT(*) n FROM labels GROUP BY 1")}
