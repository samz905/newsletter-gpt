"""Is every sentence of the latest digest supported by the stories it cites?"""
from .. import digest, judge
from .metrics import save


def pairs(d: dict) -> list[tuple[str, str]]:
    return [(s["text"], "\n".join(digest.evidence(d["stories"][str(c)]) for c in s["cites"]))
            for t in d["top"] for s in t["sentences"]]


def run(conn, llm) -> dict:
    d = digest.latest(conn)
    if not d:
        raise SystemExit("No digest yet. Run `nlgpt digest` first.")
    verdicts = judge.support(llm, pairs(d), "judge_digest")
    return save("digest_faithfulness", {"digest_id": d["id"], "week": [d["week_start"], d["week_end"]],
                                        "dropped_uncited_sentences": d["stats"]["dropped_uncited_sentences"],
                                        **judge.summarise(verdicts)})
