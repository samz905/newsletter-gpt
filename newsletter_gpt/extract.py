"""Per-email structured extraction: kind, genre, summary, stories with verbatim quotes."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Literal, Optional

from pydantic import BaseModel, Field

from . import config, prefilter

Kind = Literal["newsletter", "promotion", "transactional", "notification", "personal"]
Genre = Literal[tuple(config.GENRES)]


class Story(BaseModel):
    headline: str = Field(description="Short headline for this item, under 12 words")
    claim: str = Field(description="One or two self-contained sentences stating what the email says")
    quote: str = Field(description="A passage copied character-for-character from the email that supports the claim, under 300 characters")


class Extraction(BaseModel):
    kind: Kind
    genre: Optional[Genre] = Field(description="Set only when kind is newsletter")
    summary: str = Field(description="Two to four sentence summary of the email")
    stories: list[Story] = Field(description="Distinct news items or ideas in the email; empty unless kind is newsletter")


SYSTEM = """You analyse one email from a personal inbox.

Classify its kind:
- newsletter: editorial content sent to subscribers (news, analysis, essays, curated links). The point is to inform.
- promotion: marketing whose point is to sell (offers, product launches, sales, event or webinar pushes), even if it comes from a publication.
- transactional: receipts, orders, bookings, account or security messages, statements.
- notification: automated activity alerts from apps and services (social, job alerts, calendar, code, forums).
- personal: written by a person to the recipient individually.

If and only if it is a newsletter, set a genre and extract up to 8 stories: the distinct news items or ideas.
Each story needs a claim that stands on its own (name the people, companies and numbers involved) and a quote
copied exactly from the email text. Do not paraphrase the quote and do not invent content.
For every other kind, genre is null and stories is empty."""

_TYPO = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "—": "-", "–": "-", "…": "..."})


_LINKS = re.compile(r"<https?://[^>\s]*>|\(https?://[^)\s]*\)|https?://\S+")


def _norm(text: str) -> str:
    """Canonical form for quote matching: plain-text emails interleave prose with link targets
    and Markdown markers, which a faithful quote leaves out."""
    text = re.sub(r"[\[\]*_]", "", _LINKS.sub(" ", text.translate(_TYPO)))
    return re.sub(r"\s+", " ", text).strip().lower()


def display_quote(quote: str) -> str:
    """The quote as shown to readers: link targets and Markdown markers removed, whitespace collapsed."""
    text = re.sub(r"\s+", " ", re.sub(r"[\[\]*_]", "", _LINKS.sub(" ", quote))).strip()
    return re.sub(r" ([,.;:!?])", r"\1", text)


def quote_verified(quote: str, body: str) -> bool:
    q = _norm(quote).rstrip(".")
    return bool(q) and q in _norm(body)


def user_prompt(email) -> str:
    body = email["body"][:config.MAX_BODY_CHARS]
    return f"From: {email['sender']}\nSubject: {email['subject']}\n\n{body}"


def extract_email(llm, email, model: str):
    return llm.parse(model, "extract", SYSTEM, user_prompt(email), Extraction)


def _pending(conn, model, message_ids, only_candidates):
    rows = conn.execute(
        "SELECT e.* FROM emails e WHERE NOT EXISTS (SELECT 1 FROM extractions x WHERE"
        " x.message_id = e.message_id AND x.model = ? AND x.prompt_version = ?)",
        (model, config.PROMPT_VERSION),
    ).fetchall()
    if message_ids is not None:
        rows = [r for r in rows if r["message_id"] in set(message_ids)]
    if only_candidates:
        rows = [r for r in rows if prefilter.is_candidate(r)]
    return rows


def _save(conn, lock, email, model, ex: Extraction, usage):
    with lock:
        conn.execute(
            "INSERT OR IGNORE INTO extractions VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (email["message_id"], model, config.PROMPT_VERSION, ex.kind, ex.genre, ex.summary,
             json.dumps([s.model_dump() for s in ex.stories]),
             usage.input_tokens, usage.output_tokens, usage.cost_usd, usage.latency_s),
        )
        conn.commit()


def run(conn, llm, model: str = config.EXTRACT_MODEL, message_ids=None, only_candidates=True) -> int:
    """Extract every pending email with `model`. Returns the number extracted."""
    import threading
    lock = getattr(llm, "lock", threading.Lock())
    done = 0

    def work(email):
        try:
            ex, usage = extract_email(llm, email, model)
        except Exception as e:  # one bad email must not sink the batch
            if type(e).__name__ == "BudgetExceeded":
                raise
            print(f"extract failed for {email['message_id']}: {type(e).__name__}: {e}")
            return 0
        _save(conn, lock, email, model, ex, usage)
        return 1

    with ThreadPoolExecutor(config.LLM_CONCURRENCY) as pool:
        for n in pool.map(work, _pending(conn, model, message_ids, only_candidates)):
            done += n
    return done


def sync_stories(conn, model: str = config.EXTRACT_MODEL) -> int:
    """Create story rows from newsletter extractions that have none yet."""
    rows = conn.execute(
        "SELECT x.message_id, x.stories_json, e.body FROM extractions x JOIN emails e USING (message_id)"
        " WHERE x.model = ? AND x.prompt_version = ? AND x.kind = 'newsletter'"
        " AND NOT EXISTS (SELECT 1 FROM stories s WHERE s.message_id = x.message_id)",
        (model, config.PROMPT_VERSION),
    ).fetchall()
    n = 0
    for r in rows:
        for s in json.loads(r["stories_json"]):
            conn.execute(
                "INSERT INTO stories (message_id, headline, claim, quote, quote_verified) VALUES (?,?,?,?,?)",
                (r["message_id"], s["headline"], s["claim"], display_quote(s["quote"]),
                 int(quote_verified(s["quote"], r["body"]))),
            )
            n += 1
    conn.commit()
    return n
