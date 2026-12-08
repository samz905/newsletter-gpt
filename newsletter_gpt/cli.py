"""Command line entry point. Argument parsing only; logic lives in the modules."""
import argparse
import shutil
from pathlib import Path

from . import config, db

DEMO_SOURCE = config.ROOT / "demo" / "archive.db"


def _llm(conn):
    from .llm import LLM
    return LLM(conn)


def cmd_ingest(conn, args):
    from . import ingest
    print(f"ingested {ingest.run(conn, args.days)} new emails")


def cmd_load(conn, args):
    from . import ingest
    print(f"loaded {ingest.load_file(conn, args.file)} new emails from {args.file}")


def cmd_demo(conn, args):
    """Serve a private copy of the bundled demo archive, so exploring it never edits the original."""
    copy = config.DATA_DIR / "demo.db"
    if not copy.exists():
        copy.parent.mkdir(parents=True, exist_ok=True)
        src = db.connect(DEMO_SOURCE)
        src.execute(f"VACUUM INTO '{copy}'")
        src.close()
    config.DB_PATH = copy
    cmd_serve(None, args)


def cmd_extract(conn, args):
    from . import extract
    n = extract.run(conn, _llm(conn), args.model)
    print(f"extracted {n} emails with {args.model}; {extract.sync_stories(conn)} new stories")


def cmd_embed(conn, args):
    from . import cluster
    print(f"embedded {cluster.embed_stories(conn, _llm(conn))} stories")


def cmd_digest(conn, args):
    from . import digest
    d = digest.build(conn, _llm(conn), args.days)
    path = config.DATA_DIR / f"digest_{d['week_end']}.md"
    path.write_text(digest.to_markdown(d))
    print(f"digest {d['id']}: {len(d['top'])} cross-source stories, {sum(map(len, d['briefs'].values()))} briefs -> {path}")


def cmd_ask(conn, args):
    from . import qa
    a = qa.answer(conn, _llm(conn), args.question)
    if not a["answerable"]:
        print("The archive does not contain an answer to that.")
        return
    refs = {}
    for s in a["sentences"]:
        print(s["text"], "".join(f"[{refs.setdefault(c, len(refs) + 1)}]" for c in s["cites"]))
    for sid, n in refs.items():
        st = a["stories"][str(sid)]
        print(f"  [{n}] {st['source']}, {st['date'][:10]}: \"{st['quote']}\"")


def cmd_run(conn, args):
    """The scheduled pipeline: ingest, extract, embed. Digest is a separate weekly command."""
    cmd_ingest(conn, args)
    cmd_extract(conn, args)
    cmd_embed(conn, args)


def cmd_serve(conn, args):
    import uvicorn
    uvicorn.run("newsletter_gpt.web.app:app", host="127.0.0.1", port=args.port)


def cmd_notion(conn, args):
    from . import digest, notion
    d = digest.latest(conn)
    if not d:
        raise SystemExit("No digest yet. Run `nlgpt digest` first.")
    print(f"published to Notion: {notion.publish(d)}")


def cmd_label(conn, args):
    from . import labels
    ids = labels.sample_label_set(conn, args.size)
    n = labels.silver_label(conn, _llm(conn), ids)
    print(f"silver-labelled {n} emails; provenance: {labels.provenance(conn)}")


def cmd_eval(conn, args):
    from . import evals
    evals.run(conn, _llm(conn), args.name)


def cmd_check(conn, args):
    from .evals import gate
    problems = gate.failures(gate.load())
    for p in problems:
        print(f"FAIL {p}")
    if problems:
        raise SystemExit(1)
    print("All eval results meet the floors in config.GATE")


def cmd_status(conn, args):
    q = lambda sql: conn.execute(sql).fetchone()[0]
    print(f"emails       {q('SELECT COUNT(*) FROM emails')}")
    print(f"extractions  {q('SELECT COUNT(*) FROM extractions')}")
    print(f"stories      {q('SELECT COUNT(*) FROM stories')}")
    print(f"labels       {q('SELECT COUNT(*) FROM labels')}")
    print(f"digests      {q('SELECT COUNT(*) FROM digests')}")
    print(f"spend        ${q('SELECT COALESCE(SUM(cost_usd),0) FROM llm_calls'):.4f} of ${config.MAX_SPEND_USD:.2f} cap")
    for r in conn.execute("SELECT purpose, model, COUNT(*) n, SUM(cost_usd) c FROM llm_calls GROUP BY 1,2 ORDER BY c DESC"):
        print(f"  {r['purpose']:<22} {r['model']:<24} {r['n']:>5} calls  ${r['c']:.4f}")


def build_parser():
    p = argparse.ArgumentParser(prog="nlgpt", description=__doc__)
    p.add_argument("--db", type=Path, help="database file (default data/archive.db)")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("load", help="store emails from a JSON file instead of IMAP")
    s.add_argument("file", type=Path)
    s.set_defaults(fn=cmd_load)
    s = sub.add_parser("demo", help="serve the bundled demo archive (fictional newsletters, no credentials needed)")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(fn=cmd_demo)
    s = sub.add_parser("ingest", help="fetch new mail over IMAP")
    s.add_argument("--days", type=int, default=config.INGEST_DAYS)
    s.set_defaults(fn=cmd_ingest)
    s = sub.add_parser("extract", help="run the extractor on new candidate emails")
    s.add_argument("--model", default=config.EXTRACT_MODEL)
    s.set_defaults(fn=cmd_extract)
    sub.add_parser("embed", help="embed stories that have no vector yet").set_defaults(fn=cmd_embed)
    s = sub.add_parser("digest", help="build the weekly digest")
    s.add_argument("--days", type=int, default=config.DIGEST_DAYS)
    s.set_defaults(fn=cmd_digest)
    s = sub.add_parser("ask", help="ask the archive a question")
    s.add_argument("question")
    s.set_defaults(fn=cmd_ask)
    s = sub.add_parser("run", help="ingest, extract and embed: the job to schedule")
    s.add_argument("--days", type=int, default=2)
    s.add_argument("--model", default=config.EXTRACT_MODEL)
    s.set_defaults(fn=cmd_run)
    s = sub.add_parser("serve", help="start the local web UI")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(fn=cmd_serve)
    sub.add_parser("notion", help="publish the latest digest to Notion").set_defaults(fn=cmd_notion)
    s = sub.add_parser("label", help="sample a label set and silver-label it with the strong model")
    s.add_argument("--size", type=int, default=config.LABEL_SET_SIZE)
    s.set_defaults(fn=cmd_label)
    s = sub.add_parser("eval", help="run evals and rewrite EVALS.md")
    s.add_argument("name", nargs="?", default="all")
    s.set_defaults(fn=cmd_eval)
    sub.add_parser("check", help="fail if saved eval results are below config.GATE").set_defaults(fn=cmd_check)
    sub.add_parser("status", help="row counts and spend").set_defaults(fn=cmd_status)
    return p, sub


def main(argv=None):
    parser, _ = build_parser()
    args = parser.parse_args(argv)
    if args.db:
        config.DB_PATH = args.db
    conn = None if args.fn is cmd_demo else db.connect()
    args.fn(conn, args)


if __name__ == "__main__":
    main()
