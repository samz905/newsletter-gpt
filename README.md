# Newsletter GPT

Reads the newsletters in your inbox, works out which ones are covering the same story, and writes a
weekly digest in which every sentence links to the passage it came from. You can also ask the archive
questions and get cited answers. Each stage is measured: see [EVALS.md](EVALS.md).

Background on the first version: [Building NewsletterGPT](https://medium.com/@samarthzalte905/building-newslettergpt-no-more-newsletter-overload-25c0a3d48827).

## What it does

```mermaid
graph LR
    A[Gmail over IMAP] --> B[Raw emails<br/>keyed by Message-ID]
    B --> C[Keyword prefilter]
    C --> D[Structured extraction<br/>kind, genre, stories + verbatim quotes]
    D --> E[Quote check<br/>must appear in the email]
    E --> F[Embeddings]
    F --> G[Cross-source clustering]
    G --> H[Digest<br/>each sentence cites stories]
    F --> I[Hybrid retrieval<br/>BM25 + vectors, RRF]
    I --> J[Cited answers]
    H --> K[Web UI / Markdown / Notion]
    J --> K
```

Everything lives in one SQLite file. The web UI puts the digest on the left and the quotes each
sentence rests on in the margin; hovering a sentence highlights its quotes.

## Results

Measured on one real inbox: 1,256 emails over 14 days, 262 newsletters, 1,784 extracted stories.
Full tables and caveats are in [EVALS.md](EVALS.md).

| Question | Result |
|---|---|
| Does it find the newsletters? | F1 90.5% (precision 88.6%, recall 92.5%) on 400 labelled emails; the keyword filter alone scores 36.5% |
| Are extracted quotes real? | 96% of quotes appear verbatim in the source email; the rest are dropped from the digest |
| Are extracted claims faithful? | 48 of 50 fully supported by the source, 0 unsupported |
| Are digest sentences faithful? | 27 of 30 fully supported by their cited stories, 0 unsupported |
| Can the judge be trusted? | It catches 80% of claims with one fact deliberately changed |
| Does retrieval find the right story? | Hit@8 100% hybrid, 100% vector, 98.3% BM25 on 60 synthetic questions |
| What does it cost? | About $2.40 per 1,000 emails extracted and $0.02 per digest |

Four models were compared for extraction. `gpt-5.4-mini` was chosen: detection F1 is within noise of
the cheaper models, but it copies quotes verbatim 94% of the time against 66–89% for the others, and
the digest only uses stories whose quote checks out.

### Read these numbers with care

- **Labels are not human-verified.** They come from a stronger model, with seven corrected by review of
  the disagreements. Reviewing only disagreements can only move labels toward the models under test.
  The `/label` page exists so a person can confirm them; the report states how many are confirmed.
- **67 positive examples** is a small sample. Differences of a few points between models are noise.
- **The judge is lenient on single-fact errors**: it usually says "partially supported" where a human
  would say "wrong", and misses one in five. "0 unsupported" is not "0 errors".
- **Retrieval questions are synthetic** and written from the story they target, which is the easy case.

## What I learned building it

- The first faithfulness score was 10% unsupported. The cause was the eval: the judge was shown less of
  the email than the extractor had seen. Once both saw the same text, it was 0 of 50.
- Exact-match quote checking failed on plain-text emails, which put link URLs in the middle of
  sentences. A faithful quote leaves those out, so matching has to ignore them.
- The strong model used for labelling called TLDR AI a promotion because the issue opens with a
  sponsor block. Silver labels are noisiest exactly at the boundary the eval is trying to measure.
- Maximising pairwise F1 picks a clustering threshold with 69% precision. A wrong merge makes the
  digest blend two events into one paragraph, so the threshold is the lowest one with at least 90%
  precision, at the cost of recall.

## Quick start

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
cp .env.example .env   # then fill it in
```

```bash
uv run nlgpt run --days 14   # ingest, extract, embed
uv run nlgpt digest          # build this week's digest
uv run nlgpt serve           # http://127.0.0.1:8000
```

Ask from the terminal:

```bash
uv run nlgpt ask "What did my newsletters say about interest rates?"
```

Reproduce the evals (this spends money; see below):

```bash
uv run nlgpt label   # sample and silver-label 400 emails
uv run nlgpt eval    # run all six evals and rewrite EVALS.md
```

Other commands: `nlgpt status` (row counts and spend by purpose), `nlgpt notion` (publish the latest
digest to a Notion database with `Title`, `Week`, `Newsletter Count` and `Genres` properties).

To run it unattended, schedule `nlgpt run` daily and `nlgpt digest` weekly with cron.

## Cost control

Every API call is written to a ledger with its tokens, cost and latency. The client refuses to make
a call once the ledger passes `MAX_SPEND_USD` in `newsletter_gpt/config.py`, and refuses any model
that has no price in the table. Building this project, evals included, cost $8.15.

## Privacy

`data/` is gitignored and nothing leaves your machine except the calls to OpenAI (email text) and,
if you use it, Notion (the digest). IMAP access is read-only: messages are never marked as read.

## Limitations

- Gmail only, single user, local only.
- Precision is 88.6%, so roughly one in nine "newsletters" is really a promotion or alert. An editor
  step keeps most of those out of the digest, but they are still in the archive that Q&A searches.
- Clustering recall is about 53% at the chosen threshold: some stories that were covered twice show
  up as single-source items.
- Emails are truncated to 12,000 characters before extraction.

## Development

```bash
uv run pytest
```

Unit tests sit next to the code and use a fake LLM, so they are free and offline. The manual
acceptance run against the live inbox is recorded in [docs/testing/v2-acceptance.md](docs/testing/v2-acceptance.md).

## License

MIT. See [LICENSE](LICENSE).
