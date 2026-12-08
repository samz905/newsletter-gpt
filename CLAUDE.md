# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A single-user newsletter intelligence tool. It ingests a Gmail inbox, extracts the individual stories from each newsletter with a verbatim supporting quote, clusters stories across newsletters, writes a weekly digest in which every sentence cites stories, and answers questions over the archive. Every stage has an eval. The design rationale is in `docs/superpowers/specs/2026-12-07-newsletter-intelligence-design.md`.

## Commands

```bash
uv sync                                   # install (creates .venv)
uv run pytest                             # unit tests: offline, free, under a second
uv run pytest newsletter_gpt/test_intelligence.py::test_rrf_prefers_items_ranked_by_both

uv run nlgpt run --days 2                 # ingest + extract + embed (the job to schedule)
uv run nlgpt digest                       # build and store the weekly digest
uv run nlgpt ask "question"               # cited answer from the archive
uv run nlgpt serve --port 8765            # local web UI
uv run nlgpt status                       # row counts and spend by purpose
uv run nlgpt label                        # top up the silver-labelled set to LABEL_SET_SIZE
uv run nlgpt eval [name]                  # one eval, or all six; rewrites EVALS.md
uv run nlgpt notion                       # publish the latest digest to Notion
uv run nlgpt check                        # fail if eval_results/ are below config.GATE (free, runs in CI)
uv run nlgpt demo --port 8766             # serve a copy of demo/archive.db; no inbox needed
uv run nlgpt --db PATH <command>          # any command against another archive
```

Rebuild the demo after changing extraction or digest code (about $0.03):

```bash
rm demo/archive.db
uv run nlgpt --db demo/archive.db load demo/emails.json
uv run nlgpt --db demo/archive.db extract && uv run nlgpt --db demo/archive.db embed && uv run nlgpt --db demo/archive.db digest
sqlite3 demo/archive.db "PRAGMA wal_checkpoint(TRUNCATE); VACUUM;"   # commit a self-contained file
rm -f data/demo.db                                                   # the served copy is made on first run
```

There is no linter configured. Tests live next to the code (`newsletter_gpt/test_*.py`, `newsletter_gpt/web/test_app.py`) and never touch the network: they use `fakes.FakeLLM`, whose embeddings are bag-of-words hashes so texts sharing words are similar.

**Everything except `pytest`, `status` and `serve` spends money or hits a live service.** `ingest` talks to Gmail, anything using `llm.LLM` talks to OpenAI, `notion` creates a real page. Evals that use the judge (`gpt-5.4`) are the expensive ones: a full `nlgpt eval` is roughly $2–3. Check `nlgpt status` before and after.

Env vars (`.env`, see `.env.example`): `EMAIL_ADDRESS`, `EMAIL_PASSWORD` (Gmail app password), `OPENAI_API_KEY`, and optionally `NOTION_TOKEN`, `NOTION_DATABASE_ID`.

## Architecture

One package (`newsletter_gpt/`), one SQLite file (`data/archive.db`, gitignored), one CLI (`cli.py`, argument parsing only). Stages are idempotent: each processes only rows that lack its output, so any command can be re-run.

```
ingest → emails → prefilter → extract → extractions → sync_stories → stories (+FTS5)
                                                                        │ embed
                                     digest ← cluster ←─────────────────┤
                                     qa (BM25 + vector → RRF → answer) ←┘
```

- **`emails`** is the source of truth, keyed by Message-ID. `ingest.py` is read-only against the mailbox (`readonly=True`, `BODY.PEEK`), so it never marks mail as read.
- **`extractions`** has a primary key of `(message_id, model, prompt_version)`. That is what lets the detection eval run several models over the same emails; production reads only rows for `config.EXTRACT_MODEL` and `config.PROMPT_VERSION`.
- **`stories`** is derived from production newsletter extractions by `extract.sync_stories`. The story is the citation unit everywhere: digest sentences and Q&A answers both cite story ids.
- **`llm.LLM`** is the only place that calls OpenAI. It writes every call to `llm_calls`, refuses models missing from `config.PRICES`, and raises `BudgetExceeded` once the ledger reaches `config.MAX_SPEND_USD`. Functions take an `llm` argument so tests can pass `FakeLLM`.
- **Grounding** has two layers. Deterministic: `extract.quote_verified` requires the quote to appear in the email body (after normalising whitespace, typography, link URLs and Markdown markers), the digest uses only verified stories, and citations pointing outside the cluster are discarded along with any sentence left uncited. Model-based: `judge.support` rates a statement against evidence.
- **The digest's editor step** (`digest._briefs`) asks a model to choose which single-source stories to show. It returns ids only and never writes text.
- **`evals/`**: each module exposes `run(conn, llm)` and saves `eval_results/<name>.json`; `evals/report.py` renders all of them into `EVALS.md`, which the `/evals` page displays, and `evals/gate.py` checks them against `config.GATE`. Add an eval by adding the module, its name in `evals/__init__.py:NAMES`, a renderer in `report.SECTIONS`, and a floor in `gate.failures`.
- **`web/`**: FastAPI + Jinja, server-rendered, one small script (`static/cite.js`) for sentence-to-quote highlighting. `app.get_conn` and `app.get_llm` are module-level so tests can patch them.

## Things that will trip you up

- **Changing the extraction prompt or schema means bumping `PROMPT_VERSION`**, which makes every email "pending" again. Re-extracting the archive costs about $2.40 per 1,000 emails, and the model comparison must be re-run too.
- **SQLite and threads.** `extract.run` and `labels.silver_label` fan out over a thread pool. Read rows before fanning out and write under `llm.lock`; reading from the shared connection inside a worker fails intermittently.
- **Judge evidence must match extractor input.** The extractor sees `body[:MAX_BODY_CHARS]`. An eval that shows the judge less than that reports false "unsupported" verdicts for claims from late in an email.
- **`config.CLUSTER_THRESHOLD` is set by hand** from the clustering eval's `chosen` value; the eval does not write it back. The same goes for `EXTRACT_MODEL` and the detection eval.
- **Label provenance matters.** `labels.source` is `human`, `model:<name>` or `adjudicated:claude`. `silver_label` never overwrites an existing label. Report the provenance split whenever you quote detection numbers. All 400 are reviewed: 83 `human`, 317 `adjudicated:claude` (labelled blind, then reconciled with the old silver labels).
- **Stored quotes are display-cleaned** (`extract.display_quote`) at `sync_stories` time, while `quote_verified` is computed from the raw model output. Do not re-verify from the stored quote.
- **The digest window ends at the newest email**, not today, so `nlgpt digest` on a stale archive rebuilds an old week.
- **The Notion API version in use puts properties on the data source**, not the database. `notion.publish` resolves `databases.retrieve → data_sources[0]` and fills only the properties that exist with the expected type.
- **The spend ledger is per database.** `MAX_SPEND_USD` caps each archive separately; `nlgpt --db demo/archive.db status` shows the demo's spend.
- **CI cannot run the evals** (they need the private inbox). `nlgpt check` only validates the committed `eval_results/`. After a prompt or model change, run `nlgpt eval` locally and commit the new results with the change.
- **`demo/` is fictional and public.** `demo/emails.json` must only ever contain invented publications, people and companies; never copy real mail into it.
- **`data/` holds private email.** Never commit it, and do not paste email bodies into docs or tests. `eval_results/` and `EVALS.md` contain numbers only and are committed.

## Conventions

- Any tunable value goes in `newsletter_gpt/config.py` and is imported from there, not inlined.
- Small single-responsibility modules; files stay well under 500 lines and functions under 50.
- Deliberate shortcuts are marked with a `ponytail:` comment naming the ceiling and the upgrade path.
- Commit messages use `type(scope): subject` and never mention Claude.
