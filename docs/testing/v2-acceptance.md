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
| 22 | Wrong password fails with a readable message | real-cli | wrong app password → "Gmail refused the login (…AUTHENTICATIONFAILED…). Check EMAIL_ADDRESS, and that EMAIL_PASSWORD is an app password…"; no traceback | verified (fixed in round 2) |
| 23 | Notion export creates a complete page | real API + read-back | page created; properties Title/Week/Newsletter Count/Genres set; 114 blocks sent, 114 read back (crosses the 100-block batch limit) | verified |
| 24 | All evals run on real data | real-cli | six JSON files in `eval_results/`, rendered in `EVALS.md` | verified |
| 25 | Unit suite | unit | 26 passed (round 1); 37 passed (round 2) | verified |

### Round 2: demo, quality gate, headline judging

| # | Claim | Method | Artifact | Status |
|---|---|---|---|---|
| 26 | Quality gate passes on committed results | real-cli | `nlgpt check` → exit 0 | verified |
| 27 | Quality gate fails when a floor is missed | real-cli | detection F1 floor raised to 0.95 → `FAIL` line, exit 1; floor restored | verified |
| 28 | Demo builds from fictional mail with the real pipeline | real-cli + db | `--db demo/archive.db load/extract/embed/digest`: 13 emails, 11 extracted, 31 stories, 1 digest; demo spend $0.03 | verified |
| 29 | Demo serves a copy and never writes the bundled file | real-cli + db | `nlgpt demo` created `data/demo.db`; an asked question was logged there, `demo/archive.db` unchanged | verified |
| 30 | Demo digest renders with grounded citations | real-ui | 4 headline stories, 10 briefs, 0 dangling citations; hover lights 1 sentence and its 2 quotes | verified |
| 31 | Demo ask returns a cited answer | real-ui | mortgage question → answer citing Ledger Lines with quote in the margin | verified |
| 32 | Label page empty state | real-ui (curl of served page) | demo `/label` → "No emails are labelled yet…" (was "0 of 0") | verified (fixed in round 2) |
| 33 | Headlines are judged for faithfulness | real-cli + unit | digest eval: 38 judged (8 headlines), 0 unsupported; caught "Raises Rates Again" before the headline rule | verified |
| 34 | Brief filter drops stories related to headline clusters | unit + real-ui (demo) | `test_related_to_top`; demo briefs no longer repeat headline angles | verified on demo only |
| 35 | Asking without an OpenAI key explains the fix | unit | `test_ask_without_key_explains` | verified (logic only) |

### Round 3: reviewed labels

| # | Claim | Method | Artifact | Status |
|---|---|---|---|---|
| 36 | Label page shows a varied set, disagreements first | real-ui + unit | 50 cards: 10 Technology, 4 Business, 9 each of notification, personal, promotion, transactional; `test_label_page_mixes_kinds` | verified |
| 37 | Human labels saved through the UI are counted | real-ui + db | owner confirmed 83 (50 newsletters, 33 others); db `source = human` = 83; EVALS.md provenance line | verified |
| 38 | Every remaining label reviewed blind | db | 317 labelled without seeing the silver label; 39 disagreements settled one by one (1 overridden); db `adjudicated:claude` = 317, `model:*` = 0; human labels untouched | verified |
| 39 | Detection re-scored at no cost | real code path + db | ledger $8.2592 before and after; production F1 90.5% → 89.9%; `nlgpt check` passes | verified |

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

- **GitHub Actions CI.** `.github/workflows/ci.yml` has not run; it needs a push. `uv sync --locked`, `pytest` and `nlgpt check` pass locally.
- **Brief filter on the real inbox.** The real digest was not rebuilt after the change (it would spend money and overwrite the week the user reviewed).
- **Missing-key message in a real browser**: unit-tested only; testing it means starting the server without the key.

- **Scheduled runs.** `nlgpt run` was executed by hand; no cron entry was installed, so unattended scheduling is unproven.
- **Two-person agreement on labels.** 83 labels are the owner's and 317 are Claude's; no label was checked by both, so inter-annotator agreement is unmeasured.
- **Non-Gmail IMAP servers** and inboxes without `List-Unsubscribe` headers: out of scope.
- **Touch interaction** on a physical phone: only the 375px layout was checked, with a mouse.
- **Public deployment**: out of scope until a human-confirmed, scrubbed data set exists.
