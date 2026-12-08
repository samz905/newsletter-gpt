import pytest
from fastapi.testclient import TestClient

from .. import config, db, labels
from ..test_intelligence import _corpus
from . import app as web


@pytest.fixture
def client(tmp_path, monkeypatch):
    conn, llm = _corpus()
    monkeypatch.setattr(web, "get_conn", lambda: conn)
    monkeypatch.setattr(web, "get_llm", lambda c: llm)
    monkeypatch.setattr(config, "EVAL_REPORT", tmp_path / "EVALS.md")
    return TestClient(web.app), conn, llm


def test_empty_states(client):
    c, conn, _ = client
    assert "No digest yet" in c.get("/").text
    assert "No eval results yet" in c.get("/evals").text
    page = c.get("/label").text
    assert "No emails are labelled yet" in page and "0 of 0" not in page
    assert "<article" not in c.get("/ask").text


def test_digest_page_shows_story_and_evidence(client):
    from .. import digest
    c, conn, llm = client
    digest.build(conn, llm, threshold=0.6)
    page = c.get("/").text
    assert "GPT launch" in page and "Alpha Daily, Beta Brief" in page
    assert "<q>OpenAI released a new GPT model</q>" in page and "Sourdough tips" in page


def test_ask_answers_and_escapes(client):
    c, _, llm = client
    page = c.get("/ask", params={"q": "What did the Fed do?"}).text
    assert "The Fed held rates." in page and "<q>Fed held interest rates</q>" in page
    assert "<script>" not in c.get("/ask", params={"q": "<script>x</script>"}).text
    llm.responder = lambda *a: (_ for _ in ()).throw(RuntimeError("boom"))
    assert "could not be answered" in c.get("/ask", params={"q": "x"}).text


def test_label_review_saves_human_label(client):
    c, conn, _ = client
    labels.set_label(conn, "<a@x>", "newsletter", "Technology", source="model:gold")
    assert "0 of 1 labels" in c.get("/label").text
    r = c.post("/label", data={"message_id": "<a@x>", "kind": "promotion", "genre": "Technology"}, follow_redirects=False)
    assert r.status_code == 303
    row = conn.execute("select kind, genre, source from labels").fetchone()
    assert tuple(row) == ("promotion", None, "human")
    assert "Every label is confirmed" in c.get("/label").text
    assert c.post("/label", data={"message_id": "<a@x>", "kind": "bogus"}).status_code == 400


def test_evals_page_renders_markdown_table(client):
    c, _, _ = client
    config.EVAL_REPORT.write_text("# Evaluation results\n\n## T\n\n| A | B |\n|---|---|\n| x | **1** |\n")
    page = c.get("/evals").text
    assert "<th>A</th>" in page and "<td><strong>1</strong></td>" in page


def test_week_heading():
    assert web.week({"week_start": "2026-12-01", "week_end": "2026-12-08"}) == "1 to 8 December 2026"
    assert web.week({"week_start": "2026-11-28", "week_end": "2026-12-05"}) == "28 November to 5 December 2026"
    assert web.week({"week_start": "2026-12-28", "week_end": "2027-01-04"}) == "28 December 2026 to 4 January 2027"


def test_ask_without_openai_key_says_how_to_fix(client, monkeypatch):
    from openai import OpenAIError
    c, _, _ = client

    def no_key(conn):
        raise OpenAIError("The api_key client option must be set either by passing api_key to the client "
                          "or by setting the OPENAI_API_KEY environment variable")
    monkeypatch.setattr(web, "get_llm", no_key)
    page = c.get("/ask", params={"q": "anything"}).text
    assert "Add OPENAI_API_KEY to .env" in page and "OpenAIError" not in page


def test_label_page_mixes_kinds(client, monkeypatch):
    from .. import ingest
    c, conn, _ = client
    kinds = ["newsletter"] * 4 + ["promotion", "personal"]
    ingest.store(conn, [{"message_id": f"<m{i}@x>", "sender": "s@x", "subject": f"Subject {k} {i}",
                         "date": f"2026-01-0{i + 1}", "list_unsubscribe": 0, "body": "b"}
                        for i, k in enumerate(kinds)])
    for i, k in enumerate(kinds):
        labels.set_label(conn, f"<m{i}@x>", k, None, source="model:gold")
    monkeypatch.setattr(config, "LABEL_PAGE_SIZE", 3)
    page = c.get("/label").text
    assert "Subject promotion 4" in page and "Subject personal 5" in page
    assert page.count('class="labelcard"') == 3
