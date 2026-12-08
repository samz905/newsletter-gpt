# v2 acceptance: test plan and evidence ledger

Date: 2026-12-07/08. Tier: **Standard**. One actor (the inbox owner, on their own machine); three
external systems (Gmail IMAP, OpenAI API, Notion API). Database under test: the real `data/archive.db`.

## Plan

| Area | Loop to prove (trigger → persistence → surface) |
|---|---|
| Ingest | `nlgpt ingest` → `emails` rows → counts in `nlgpt status`; mailbox untouched |
| Extract | `nlgpt extract` → `extractions` + `stories` → digest and answers |
| Digest | `nlgpt digest` → `digests` row + markdown → `/` page with margin quotes |
| Ask | question → retrieval → cited answer in CLI and `/ask` |
| Labels | Save on `/label` → `labels.source = human` → count on page |
| Evals | `nlgpt eval` → `eval_results/*.json` → `EVALS.md` → `/evals` |
| Spend | every call → `llm_calls` → `nlgpt status`; cap blocks further calls |
| Notion | `nlgpt notion` → page in the database → read back through the API |

Edges: first-run/empty, re-run (idempotency), unanswerable, hostile input, invalid input,
missing and wrong credentials, budget exhausted, narrow viewport.

## Ledger

| # | Claim | Method | Artifact | Status |
|---|---|---|---|---|
| 1 | Ingest stores real mail | real-cli + db | 1,256 emails from 14 days; `count(*) = count(distinct message_id)` | verified |
| 2 | Re-running ingest adds no duplicates | real-cli + db | second run "ingested 1 new" (a new arrival), third "0 new"; 1257 = 1257 distinct | verified |
| 3 | Ingest does not change mailbox flags | real IMAP query | UNSEEN 52208 before and after `nlgpt run` | verified |
| 4 | Extract is idempotent | real-cli + db | re-run "extracted 0"; no (message, model, prompt) key appears twice | verified |
| 5 | Every story is embedded | db | `stories where embedding is null` = 0 | verified |
| 6 | Digest builds from real data | real-cli | digest 5: 8 cross-source stories, 13 briefs, markdown written | verified |
| 7 | Digest page shows stories with margin quotes | real-ui | screenshot; DOM: 8 stories, 13 briefs, 30 sentences, 90 quotes, 0 dangling citation ids | verified |
| 8 | Hovering a sentence lights its quotes and scrolls them into the list | real-ui | screenshot; DOM: 1 sentence lit, 8 quotes lit, first lit quote visible, page not scrolled | verified |
| 9 | Empty states guide the user | real-ui | screenshots/text before any digest or eval existed: "No digest yet", "No eval results yet" | verified |
| 10 | Ask answers with citations (web) | real-ui | typed a question, pressed Return; screenshot of answer with three quoted sources | verified |
| 11 | Ask answers with citations (CLI) | real-cli | CellGemma question → two cited sentences, five sources printed | verified |
| 12 | Unanswerable question is refused, not invented | real-ui + real-cli | tungsten question → "Nothing in the archive answers that" in both | verified |
| 13 | Hostile input is escaped | real-ui | `<script>alert(1)</script>` → 0 injected scripts, value echoed as text | verified |
| 14 | Blank question does nothing | real-ui | `q=+++` → no answer, no notice | verified |
| 15 | Saving a label marks it human-confirmed | real-ui + db | clicked Save; page "1 of 400"; row gone from list; db `source = human` | verified |
| 16 | Invalid label kind is rejected | unit | `test_label_review_saves_human_label` (400) | verified (logic only) |
| 17 | Evals page renders all six sections | real-ui | screenshot; DOM: 6 tables, 6 headings | verified |
| 18 | Mobile layout has no horizontal overflow | real-ui | 375px: digest (single column, screenshot), label, evals all `overflowX: false` | verified |
| 19 | Spend cap blocks chat and embedding calls | real code path | cap set to $1 with $8.15 spent → `BudgetExceeded` for both; 0 calls logged | verified |
| 20 | Unpriced model is refused | real code path | `gpt-9-unknown` → ValueError before any request | verified |
| 21 | Missing credentials give a clear message | real-cli | "Set EMAIL_ADDRESS and EMAIL_PASSWORD…" | verified |
| 22 | Wrong password fails loudly | real-cli | `AUTHENTICATIONFAILED` from Gmail (raw traceback, not a friendly message) | verified |
| 23 | Notion export creates a complete page | real API + read-back | page created; properties Title/Week/Newsletter Count/Genres set; 114 blocks sent, 114 read back (crosses the 100-block batch limit) | verified |
| 24 | All evals run on real data | real-cli | six JSON files in `eval_results/`, rendered in `EVALS.md` | verified |
| 25 | Unit suite | unit | 26 passed | verified |

## Bugs found by testing, fixed and re-run

- Worker threads shared one SQLite connection during silver labelling (crash). Rows read before fan-out.
- Quote check failed faithful quotes because plain-text emails interleave link URLs. Normalisation fixed.
- Some senders put an HTML document in the text/plain part. Cleaned at ingest; 63 stored bodies re-cleaned.
- The faithfulness judge saw 8,000 characters while the extractor saw 12,000, so claims from late in
  an email were marked unsupported (10% false alarm). Judge now sees the same text; rate is 0 of 50.
- One event split into two clusters. Added a centroid merge pass.
- Citation numbers leaked into digest prose. Stripped; prompt tightened.
- Job listings appeared in briefs. Added an editor step that selects but never writes.
- `From` names containing `@` were mangled. Parser replaced.
- Stale CSS after edits. Static files are now cache-busted.

## Cleanup

- The label saved through the UI in row 15 was reverted to `model:gpt-5.4`; provenance is back to 393 model, 7 adjudicated, 0 human.
- Left in place on purpose: the Notion page from row 23 (it is the real digest) and digests 1–4 in the `digests` table (superseded builds; the UI shows the latest).

## Not tested

- **Scheduled runs.** `nlgpt run` was executed by hand; no cron entry was installed, so unattended scheduling is unproven.
- **Human-verified labels.** No human has confirmed a label, so detection scores measure agreement with a stronger model plus seven corrections made during review, not accuracy against human truth.
- **Non-Gmail IMAP servers** and inboxes without `List-Unsubscribe` headers: out of scope.
- **Touch interaction** on a physical phone: only the 375px layout was checked, with a mouse.
- **Public deployment**: out of scope until a human-confirmed, scrubbed data set exists.
