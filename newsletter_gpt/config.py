"""Every tunable lives here."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "archive.db"
EVAL_RESULTS_DIR = ROOT / "eval_results"
EVAL_REPORT = ROOT / "EVALS.md"

IMAP_HOST = "imap.gmail.com"
IMAP_PORT = 993
INGEST_DAYS = 14
MAX_BODY_CHARS = 12_000  # body sent to the LLM; longer emails are truncated

# Models
EXTRACT_MODEL = "gpt-5.4-mini"  # production extractor: best F1 in the detection eval (see EVALS.md)
CANDIDATE_MODELS = ["gpt-5.4-nano", "gpt-5.4-mini", "gpt-4.1-mini", "gpt-4o-mini"]
STRONG_MODEL = "gpt-5.4"  # silver labels and judge
WRITER_MODEL = "gpt-5.4-mini"  # digest synthesis and answers
EMBED_MODEL = "text-embedding-3-small"
PROMPT_VERSION = "v1"

# USD per 1M tokens (input, output). Models missing here are refused.
PRICES = {
    "gpt-5.4": (2.50, 15.00),
    "gpt-5.4-mini": (0.75, 4.50),
    "gpt-5.4-nano": (0.20, 1.25),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4o-mini": (0.15, 0.60),
    "text-embedding-3-small": (0.02, 0.0),
}
MAX_SPEND_USD = 12.00  # hard stop, checked against the llm_calls ledger
LLM_CONCURRENCY = 8

KINDS = ["newsletter", "promotion", "transactional", "notification", "personal"]
GENRES = [
    "Technology", "Business", "Philosophy", "Culture", "Science", "Health",
    "Productivity", "Writing & Creativity", "Personal Growth", "Finance",
    "Politics", "Education", "Lifestyle", "Humor & Entertainment", "Spirituality",
]

UNSUBSCRIBE_KEYWORDS = [
    "unsubscribe", "opt out", "opt-out", "manage preferences",
    "email preferences", "subscription preferences",
]
TRANSACTIONAL_KEYWORDS = [
    "verification code", "reset your password", "password reset", "security alert",
    "order confirmation", "payment confirmation", "receipt #", "invoice #",
    "delivery notification", "login attempt",
]

# Clustering and digest
CLUSTER_THRESHOLD = 0.70  # cosine; chosen by the clustering eval (see EVALS.md)
CLUSTER_MIN_PRECISION = 0.90  # a wrong merge makes the digest conflate two events, so favour precision
DIGEST_DAYS = 7
DIGEST_TOP_CLUSTERS = 8
DIGEST_BRIEFS_PER_GENRE = 4
BRIEF_RELATED_THRESHOLD = 0.55  # briefs this close to a headline story are left out as repeats
DIGEST_BRIEF_CANDIDATES = 30  # per genre, shown to the editor model

# Retrieval
RETRIEVE_K = 8
RRF_K = 60

# Evals
LABEL_SET_SIZE = 400
LABEL_PAGE_SIZE = 50  # unconfirmed labels shown per review page
LABEL_REJECT_SHARE = 0.25  # share of the label set drawn from prefilter rejects

# Quality gate (`nlgpt check`): the committed eval results must meet these floors.
GATE = {
    "detection_f1": 0.85,
    "quote_verbatim_rate": 0.90,
    "max_extraction_unsupported": 0.05,
    "max_digest_unsupported": 0.05,
    "judge_catch_rate": 0.70,
    "retrieval_hit_at_k": 0.95,
}
