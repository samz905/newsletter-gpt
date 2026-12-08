# Newsletter GPT v2: cross-source newsletter intelligence

Date: 2026-12-07. Status: approved direction (option B), built in one pass.

## Goal

Turn a cron-plus-summarize script into a project that shows LLM engineering
judgment: every generated claim traces to a source passage, and every stage
has a measured quality number, a cost and a latency.

## Product

1. **Ingest** an inbox over IMAP and keep the raw email, keyed by Message-ID.
2. **Extract** per email: what kind of mail it is, its genre, a summary, and
   the individual stories it contains, each with a verbatim quote.
3. **Cluster** stories about the same event across newsletters.
4. **Digest**: a weekly page where multi-source stories are synthesized and
   every sentence cites the stories it rests on.
5. **Ask**: cited answers over the archive using hybrid retrieval.
6. **Evals** for each of the above, rendered into `EVALS.md`.

## Architecture

One package, `newsletter_gpt/`, one SQLite file, one CLI (`nlgpt`). Each stage
is idempotent and only processes rows that lack its output. No scheduler in
process; cron calls `nlgpt run`.

| Module | Responsibility |
|---|---|
| `config.py` | Every tunable: models, prices, thresholds, paths, spend cap |
| `db.py` | Schema and connection |
| `ingest.py` | IMAP fetch, MIME to text, insert-or-ignore by Message-ID |
| `prefilter.py` | Cheap keyword/header heuristic; also the eval baseline |
| `llm.py` | OpenAI wrapper: structured output, cost and latency logging, spend cap |
| `extract.py` | Extraction schema, prompt, quote verification, story rows |
| `cluster.py` | Embeddings and greedy centroid clustering |
| `digest.py` | Rank clusters, cited synthesis, render |
| `qa.py` | BM25 + vector retrieval fused by RRF, cited answer |
| `judge.py` | "Is this statement supported by this evidence?" |
| `labels.py` | Silver labels from a strong model, human verification |
| `evals/` | One file per eval plus the report writer |
| `web/` | FastAPI + Jinja: digest, clusters, ask, evals, label |
| `notion.py` | Optional export of a digest |
| `cli.py` | Argument parsing only |

### Data

- `emails(message_id PK, sender, subject, date, list_unsubscribe, body, fetched_at)`
- `extractions(message_id, model, prompt_version, kind, genre, summary, stories_json, input_tokens, output_tokens, cost_usd, latency_s)` with PK on the first three, so several models can be compared on the same email.
- `stories(id, message_id, headline, claim, quote, quote_verified, embedding)` derived from the production model's extraction of newsletters; FTS5 index alongside.
- `labels(message_id PK, kind, genre, source)` where `source` is `human` or `model:<name>`.
- `digests(id, week_start, week_end, body_json)`.
- `llm_calls(purpose, model, input_tokens, output_tokens, cost_usd, latency_s, ts)`: the spend ledger.

### Decisions

- **OpenAI API directly**, structured outputs via Pydantic. Retries use the SDK's built-in backoff.
- **Citation unit is the story**, in both digest and Q&A.
- **Grounding is checked two ways.** Deterministic: the quote must appear verbatim in the email body, and citations must point at stories in the cluster. Model-based: a judge rates statement against evidence. The judge is itself validated by planting unsupported statements.
- **Vectors live in SQLite as blobs** and search is brute-force NumPy. The corpus is thousands of rows, not millions.
- **Spend cap**: the wrapper refuses calls once the ledger passes `MAX_SPEND_USD`, and refuses models with no price in the table.

## Evals

| Eval | Metric | Ground truth |
|---|---|---|
| Detection | precision, recall, F1 for `kind == newsletter`, per model and for the prefilter | labels |
| Genre | accuracy on newsletters | labels |
| Quote fidelity | share of quotes found verbatim in source | deterministic |
| Extraction faithfulness | share of claims the judge finds supported by the email | judge |
| Clustering | precision of within-cluster pairs; miss rate on near-threshold pairs | judge |
| Digest faithfulness | unsupported-sentence rate | judge |
| Judge validity | detection rate on planted unsupported statements | constructed |
| Retrieval | hit@k and MRR for BM25, vector, hybrid | synthetic questions tied to a source story |

Labels start as silver labels from a strong model and are marked as such in
every report. The `/label` page lets a human confirm or correct them; reports
state how many are human-verified.

## Privacy

`data/` is gitignored. Nothing is published. A scrubbed demo export contains
only emails a human has confirmed as newsletters.

## Testing

Unit tests sit next to the code and use a fake LLM. Real-run verification:
the full pipeline against the live inbox and the web UI driven in a browser.

## Out of scope

Public deployment (needs a human-verified set and a decision to publish),
multi-user support, non-Gmail providers.
