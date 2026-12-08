"""Does the judge catch statements with one fact changed, without flagging the originals?"""
from concurrent.futures import ThreadPoolExecutor

from pydantic import BaseModel

from .. import config, judge
from .extraction_faithfulness import EVIDENCE_CHARS, sample_stories
from .metrics import rate, save

N = 30
PERTURB = """Rewrite the statement so that exactly one factual detail is wrong: change a number, swap a name
for a different plausible one, or reverse the direction of a change. Keep everything else, including
the style and length. The result must be false but look plausible."""


class Perturbed(BaseModel):
    statement: str


def run(conn, llm) -> dict:
    rows = sample_stories(conn, N, seed=23)

    def perturb(r):
        return llm.parse(config.WRITER_MODEL, "perturb", PERTURB, r["claim"], Perturbed)[0].statement

    with ThreadPoolExecutor(config.LLM_CONCURRENCY) as pool:
        planted = list(pool.map(perturb, rows))
    evidence = [r["body"][:EVIDENCE_CHARS] for r in rows]
    on_planted = judge.support(llm, list(zip(planted, evidence)), "judge_validity")
    on_genuine = judge.support(llm, [(r["claim"], e) for r, e in zip(rows, evidence)], "judge_validity")
    return save("judge_validity", {
        "judge": config.STRONG_MODEL, "n_planted": len(planted), "n_genuine": len(rows),
        "planted_caught": rate(v.verdict != "supported" for v in on_planted),
        "planted_rated_unsupported": rate(v.verdict == "unsupported" for v in on_planted),
        "genuine_flagged": rate(v.verdict == "unsupported" for v in on_genuine),
    })
