# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A personal, single-user newsletter digester: a FastAPI server whose APScheduler jobs fetch Gmail over IMAP daily, summarize and genre-tag newsletters with an LLM via OpenRouter, store summaries in SQLite, and once a week synthesize a digest and publish it to Notion. Monitoring is `print` statements by design; there is no logging framework.

## Commands

```bash
pip install -r requirements.txt

python app.py                          # server on :8000, starts the scheduler (no reload)
python test_workflow.py                # full integration run (see warning below)
python test_workflow.py --manual       # interactive menu to run one job at a time

curl -X POST localhost:8000/jobs/daily   # trigger daily job on a running server
curl -X POST localhost:8000/jobs/weekly  # trigger weekly job
curl localhost:8000/status               # scheduler state and next run times
```

There is no lint config, no build step, and no pytest suite. `test_workflow.py` is a script, not a pytest module: its `test_*` functions return booleans and hit the real Gmail, OpenRouter, Notion and (for `test_fastapi_server`) a server already running on :8000. To run a single check, call the function directly:

```bash
python -c "import test_workflow as t; t.test_notion_integration()"
```

Most modules also have a `main()` smoke test and must be run as modules from the repo root, since imports are root-relative (`from config import ...`, `from processors... import ...`):

```bash
python -m processors.batch_processor     # 2 sample newsletters through the LLM
python -m processors.weekly_data_extractor
python openai_client.py                  # one-shot check of the OpenRouter key and model
```

**Runs are slow on purpose.** Free-tier rate limiting is implemented with `time.sleep`: 1 hour between LLM batches and 10 minutes between retries in the daily job, 15 minutes between genres in the weekly job (all in `config.py`). When exercising the pipeline, lower `BATCH_INTERVAL` / `RETRY_INTERVAL` and set `WEEKLY_DIGEST_TEST_MODE = True` — note that test mode only shortens the weekly intervals, not the daily ones.

Required env vars (`.env`, see `.env.example`): `EMAIL_ADDRESS`, `EMAIL_PASSWORD` (Gmail app password), `OPENROUTER_API_KEY`, `NOTION_TOKEN`, `NOTION_DATABASE_ID`.

## Architecture

Two independent pipelines that meet only at the SQLite `newsletters` table (`data/newsletters.db`). `processors/scheduler.py` owns both and is the only thing `app.py` talks to; the HTTP trigger endpoints call the same job methods synchronously, so a POST blocks until the job (sleeps included) finishes.

**Daily (ingest → summarize → store)**, orchestrated by `DailyNewsletterProcessor`:

1. `EmailDailyProcessor` → `email_processing/` (`ImapConnector` → `EmailSearcher` → `EmailParser`, composed by `EmailFetcher`) pulls inbox mail, then `EmailFilters` keeps only mail containing an unsubscribe keyword and no transactional keyword. This filter is deliberately loose; the LLM prompt is told to skip non-newsletters.
2. `ContentProcessor` runs clean → `BatchProcessor` → enrich → store. `BatchProcessor` sends `BATCH_SIZE` newsletters in one prompt and expects JSON back keyed by 1-based `newsletter_id`, which is how results are mapped back to the source emails. Genres outside `APPROVED_GENRES` are silently coerced to `Technology`.
3. `SQLiteManager` inserts one row per newsletter: `date, sender, subject, summary, genre, word_count`. Only the summary is persisted, never the original body.

**Weekly (query → synthesize → publish)**, orchestrated by `WeeklyDigestGenerator`:

1. `WeeklyDataExtractor` reads the last 7 days and groups rows by genre into `Document` objects.
2. One LLM call per genre produces a genre summary, then one more call weaves them into the final markdown digest, saved to `data/digests/weekly_digest_<timestamp>.md`.
3. `NotionPublisher` converts digest data into Notion blocks and creates a page in the configured database.

All LLM traffic goes through `openai_client.chat_completion`, an OpenAI SDK client pointed at OpenRouter; the model is `DEFAULT_MODEL` in `config.py`.

## Things that will trip you up

- **Notion gets placeholder content.** `NewsletterScheduler._create_digest_data_for_notion` ignores the generated digest and returns today's date twice, `total_newsletters: 0`, and empty `genre_summaries`. The real digest only exists as the markdown file. `generate_weekly_digest` returns just a path, so fixing this means returning or re-reading the genre summaries.
- **The cleaner's output is unused.** `ContentCleaner` writes a truncated `cleaned_body` (3000 chars), but `BatchProcessor._create_batch_prompt` reads `body`, so full raw bodies go to the LLM.
- **No deduplication.** The table has no unique constraint and IMAP `SINCE` is date-granular, so "last 24 hours" actually spans up to two calendar days. Re-running the daily job, or two consecutive scheduled runs, inserts duplicate rows that then flow into the weekly digest.
- **Schedule times are hardcoded** in `scheduler.py` `CronTrigger`s. `DAILY_PROCESSING_TIME`, `WEEKLY_DIGEST_TIME`, `LOG_DIR` and `DIGEST_DIR` in `config.py` are not read anywhere.
- **Notion property names differ from the README.** The code writes `Name`, `Week` (date range), `Newsletter Count`, and `Genres` (multi-select); the README tells users to create `Title`, `Week Start`, `Week End`, `Total Newsletters`.
- **Two `Document` classes.** `sqlite_manager.py` uses `langchain.schema.Document`; `weekly_data_extractor.py` defines its own and that is the one the weekly pipeline uses. The langchain documents built in `ContentProcessor._create_documents` are discarded.
- **Dead code:** `processors/digest_formatter.py` and `EmailFetcher.fetch_emails_from_last_7_days` have no callers.
- `data/newsletters.db` is committed to git and holds real summaries; running the daily job dirties the working tree.
- `requirements.txt` is a full environment freeze and includes heavy packages nothing imports (`torch`, `transformers`, `accelerate`). Actual imports: fastapi, uvicorn, apscheduler, openai, python-dotenv, notion-client, langchain, requests.

## Conventions (from `.cursor/rules`)

- Any reusable value that might need changing later goes in `config.py` and is imported from there, not inlined.
- Prefer small, single-responsibility modules over large files; new processors should be split into focused pieces the way `email_processing/` is.
