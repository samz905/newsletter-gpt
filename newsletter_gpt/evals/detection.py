"""Detection and genre eval: each candidate model, and the prefilter, against the labels."""
import json

from .. import config, extract, labels, prefilter
from .metrics import median, prf, rate, save


def _model_row(conn, model: str, gold: dict) -> dict | None:
    rows = conn.execute(
        "SELECT x.*, e.body FROM extractions x JOIN emails e USING (message_id)"
        " WHERE x.model = ? AND x.prompt_version = ?", (model, config.PROMPT_VERSION),
    ).fetchall()
    rows = [r for r in rows if r["message_id"] in gold]
    if not rows:
        return None
    is_nl = [r["kind"] == "newsletter" for r in rows]
    gold_nl = [gold[r["message_id"]]["kind"] == "newsletter" for r in rows]
    both = [r for r, p, g in zip(rows, is_nl, gold_nl) if p and g]
    stories = [(s, r["body"]) for r in rows for s in json.loads(r["stories_json"])]
    return {
        "model": model, "n": len(rows), **prf(is_nl, gold_nl),
        "kind_accuracy": rate(r["kind"] == gold[r["message_id"]]["kind"] for r in rows),
        "genre_accuracy": rate(r["genre"] == gold[r["message_id"]]["genre"] for r in both),
        "quote_verbatim_rate": rate(extract.quote_verified(s["quote"], b) for s, b in stories),
        "stories": len(stories),
        "cost_per_1k_emails": 1000 * sum(r["cost_usd"] for r in rows) / len(rows),
        "median_latency_s": median(r["latency_s"] for r in rows),
    }


def _prefilter_row(conn, gold: dict) -> dict:
    marks = ",".join("?" * len(gold))
    rows = conn.execute(f"SELECT * FROM emails WHERE message_id IN ({marks})", list(gold)).fetchall()
    pred = [prefilter.is_candidate(r) for r in rows]
    return {"model": "prefilter (keywords)", "n": len(rows),
            **prf(pred, [gold[r["message_id"]]["kind"] == "newsletter" for r in rows])}


def run(conn, llm=None, models=config.CANDIDATE_MODELS) -> dict:
    """Score models on the labelled set. With an llm, runs any missing extractions first."""
    gold = {r["message_id"]: r for r in conn.execute("SELECT * FROM labels")}
    if not gold:
        raise SystemExit("No labels yet. Run `nlgpt label --silver` first.")
    if llm is not None:
        for m in models:
            extract.run(conn, llm, m, message_ids=list(gold), only_candidates=False)
    rows = [r for m in models if (r := _model_row(conn, m, gold))]
    return save("detection", {
        "labels": len(gold),
        "label_newsletters": sum(g["kind"] == "newsletter" for g in gold.values()),
        "label_provenance": labels.provenance(conn),
        "prefilter": _prefilter_row(conn, gold),
        "models": rows,
    })
