"""Is every sentence of the latest digest supported by the stories it cites?"""
from .. import digest, judge
from .metrics import save


def pairs(d: dict) -> list[tuple[str, str]]:
    """Each sentence against the stories it cites, and each headline against all of its cluster's stories."""
    ev = lambda ids: "\n".join(digest.evidence(d["stories"][str(i)]) for i in ids)
    out = []
    for t in d["top"]:
        out.append((t["title"], ev(t["stories"])))
        out += [(s["text"], ev(s["cites"])) for s in t["sentences"]]
    return out


def run(conn, llm) -> dict:
    d = digest.latest(conn)
    if not d:
        raise SystemExit("No digest yet. Run `nlgpt digest` first.")
    p = pairs(d)
    verdicts = judge.support(llm, p, "judge_digest")
    titles = {t["title"] for t in d["top"]}
    flagged = [{"statement": s, "verdict": v.verdict, "reason": v.reason}
               for (s, _), v in zip(p, verdicts) if v.verdict != "supported"]
    return save("digest_faithfulness", {"digest_id": d["id"], "week": [d["week_start"], d["week_end"]],
                                        "dropped_uncited_sentences": d["stats"]["dropped_uncited_sentences"],
                                        "headlines_judged": len(titles),
                                        "headlines_unsupported": sum(f["statement"] in titles and f["verdict"] == "unsupported" for f in flagged),
                                        "flagged": flagged, **judge.summarise(verdicts)})
