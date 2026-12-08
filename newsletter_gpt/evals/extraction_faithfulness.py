"""Are extracted claims supported by the email they came from?"""
import random

from .. import config, judge
from .metrics import save

N = 50
EVIDENCE_CHARS = config.MAX_BODY_CHARS  # the judge must see everything the extractor saw


def sample_stories(conn, n: int, seed: int) -> list:
    rows = conn.execute("SELECT s.id, s.claim, e.body FROM stories s JOIN emails e USING (message_id) ORDER BY s.id").fetchall()
    return random.Random(seed).sample(rows, min(n, len(rows)))


def run(conn, llm) -> dict:
    rows = sample_stories(conn, N, seed=11)
    verdicts = judge.support(llm, [(r["claim"], r["body"][:EVIDENCE_CHARS]) for r in rows], "judge_extraction")
    return save("extraction_faithfulness", {"extract_model": config.EXTRACT_MODEL, **judge.summarise(verdicts)})
