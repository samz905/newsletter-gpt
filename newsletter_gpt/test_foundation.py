from email.message import EmailMessage

from . import db, extract, ingest, prefilter
from .extract import Extraction, Story
from .fakes import FakeLLM


def _raw(subject="Hi", body="Hello", html=None, msgid="<a@x>", unsub=False):
    m = EmailMessage()
    m["From"] = "Ann <ann@example.com>"
    m["Subject"] = subject
    m["Date"] = "Mon, 30 Nov 2026 10:00:00 +0530"
    if msgid:
        m["Message-ID"] = msgid
    if unsub:
        m["List-Unsubscribe"] = "<mailto:u@example.com>"
    m.set_content(body)
    if html:
        m.add_alternative(html, subtype="html")
    return m.as_bytes()


def test_parse_message_basic():
    e = ingest.parse_message(_raw(subject="=?utf-8?b?Q2Fmw6k=?=", unsub=True))
    assert e["message_id"] == "<a@x>"
    assert e["subject"] == "Café"
    assert e["date"] == "2026-11-30T04:30:00+00:00"
    assert e["list_unsubscribe"] == 1
    assert e["body"] == "Hello"


def test_parse_message_html_only_and_missing_id():
    m = EmailMessage()
    m["From"] = "a@b.c"
    m["Subject"] = "s"
    m.set_content("<html><style>x{}</style><p>One</p><script>bad()</script><p>Two</p></html>", subtype="html")
    e = ingest.parse_message(m.as_bytes())
    assert e["body"] == "One\nTwo"
    assert e["message_id"].startswith("sha1:")
    assert e["date"]  # falls back to now


def test_store_is_idempotent():
    conn = db.connect(":memory:")
    e = ingest.parse_message(_raw())
    assert ingest.store(conn, [e, e]) == 1
    assert ingest.store(conn, [e]) == 0
    assert conn.execute("select count(*) from emails").fetchone()[0] == 1


def test_prefilter():
    base = {"subject": "Weekly notes", "body": "news... Unsubscribe here", "list_unsubscribe": 0}
    assert prefilter.is_candidate(base)
    assert prefilter.is_candidate({**base, "body": "news", "list_unsubscribe": 1})
    assert not prefilter.is_candidate({**base, "body": "hey, lunch?"})
    assert not prefilter.is_candidate({**base, "subject": "Your order confirmation"})


def test_quote_verified_tolerates_whitespace_and_typography():
    body = "The  Fed\nheld rates — “for now” at 4.5%."
    assert extract.quote_verified('the fed held rates - "for now" at 4.5%', body)
    assert not extract.quote_verified("The Fed cut rates", body)
    assert not extract.quote_verified("", body)
    linked = "Three hikes <https://x.co/a?b=1> are coming. In [a recent **post**](https://y.co) he said so."
    assert extract.quote_verified("Three hikes are coming. In a recent post he said so.", linked)
    assert extract.display_quote("Google [released](https://g.co/x)\nCellGemma\n, a **free** model") == "Google released CellGemma, a free model"


def _extraction(kind="newsletter"):
    return Extraction(kind=kind, genre="Finance" if kind == "newsletter" else None, summary="s",
                      stories=[Story(headline="Fed holds", claim="The Fed held rates.", quote="Fed held rates"),
                               Story(headline="Made up", claim="x", quote="not in the body")])


def test_extract_run_stores_rows_and_stories_once():
    conn = db.connect(":memory:")
    ingest.store(conn, [
        ingest.parse_message(_raw(body="The Fed held rates. unsubscribe", msgid="<n@x>")),
        ingest.parse_message(_raw(body="lunch?", msgid="<p@x>")),
    ])
    llm = FakeLLM(lambda *a: _extraction())
    assert extract.run(conn, llm, "m") == 1  # non-candidate skipped
    assert extract.run(conn, llm, "m") == 0  # idempotent
    assert extract.run(conn, llm, "m", only_candidates=False) == 1
    assert extract.sync_stories(conn, "m") == 4
    assert extract.sync_stories(conn, "m") == 0
    rows = conn.execute("select quote_verified from stories where message_id='<n@x>' order by id").fetchall()
    assert [r[0] for r in rows] == [1, 0]
    assert conn.execute("select count(*) from stories_fts where stories_fts match 'fed'").fetchone()[0] == 2


def test_non_newsletters_produce_no_stories():
    conn = db.connect(":memory:")
    ingest.store(conn, [ingest.parse_message(_raw(body="50% off! unsubscribe"))])
    extract.run(conn, FakeLLM(lambda *a: _extraction("promotion")), "m")
    assert extract.sync_stories(conn, "m") == 0


def test_html_in_plain_part_and_invisible_characters_are_cleaned():
    assert ingest.clean_plain("<!DOCTYPE html><html><body><p>Top funds</p></body></html>") == "Top funds"
    assert ingest.clean_plain("Hey\u200d\u200e\u200f \u200d there") == "Hey there"


def test_rejected_login_gives_a_readable_error(monkeypatch):
    import imaplib

    import pytest

    class Refusing:
        def __init__(self, *a):
            pass

        def login(self, *a):
            raise imaplib.IMAP4.error(b"[AUTHENTICATIONFAILED] Invalid credentials (Failure)")

    monkeypatch.setattr(ingest.imaplib, "IMAP4_SSL", Refusing)
    monkeypatch.setenv("EMAIL_ADDRESS", "a@b.c")
    monkeypatch.setenv("EMAIL_PASSWORD", "x")
    with pytest.raises(SystemExit, match="app password"):
        ingest.fetch_new(db.connect(":memory:"), 1)


def test_load_file_stores_emails_once(tmp_path):
    import json
    f = tmp_path / "emails.json"
    f.write_text(json.dumps([{"message_id": "<1@x>", "sender": "A <a@x>", "subject": "s",
                              "date": "2026-12-01T00:00:00+00:00", "body": "hi​  there"}]))
    conn = db.connect(":memory:")
    assert ingest.load_file(conn, f) == 1
    assert ingest.load_file(conn, f) == 0
    row = conn.execute("select body, list_unsubscribe from emails").fetchone()
    assert tuple(row) == ("hi there", 0)


def test_cli_db_flag_selects_database(tmp_path, monkeypatch):
    from . import cli, config
    monkeypatch.setattr(config, "DB_PATH", config.DB_PATH)
    path = tmp_path / "other.db"
    cli.main(["--db", str(path), "status"])
    assert path.exists() and config.DB_PATH == path


def test_demo_copies_bundled_database_once(tmp_path, monkeypatch):
    from . import cli, config
    bundled = tmp_path / "bundled.db"
    db.connect(bundled).execute("insert into digests (week_start, week_end, body_json) values ('a','b','{}')").connection.commit()
    monkeypatch.setattr(cli, "DEMO_SOURCE", bundled)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "DB_PATH", config.DB_PATH)
    served = []
    monkeypatch.setattr(cli, "cmd_serve", lambda conn, args: served.append(config.DB_PATH))
    cli.main(["demo"])
    copy = tmp_path / "data" / "demo.db"
    assert served == [copy] and db.connect(copy).execute("select count(*) from digests").fetchone()[0] == 1
    db.connect(copy).execute("delete from digests").connection.commit()
    cli.main(["demo"])  # an existing copy is kept, not overwritten
    assert db.connect(copy).execute("select count(*) from digests").fetchone()[0] == 0
