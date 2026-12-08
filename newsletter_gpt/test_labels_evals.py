from . import db, extract, ingest, labels
from .evals import detection
from .evals.metrics import prf
from .extract import Extraction
from .fakes import FakeLLM


def _email(i, body):
    return {"message_id": f"<{i}@x>", "sender": "s", "subject": f"s{i}", "date": "2026-12-01T00:00:00+00:00",
            "list_unsubscribe": 0, "body": body}


def test_prf():
    r = prf([True, True, False, False], [True, False, True, False])
    assert (r["tp"], r["fp"], r["fn"]) == (1, 1, 1)
    assert r["precision"] == r["recall"] == r["f1"] == 0.5
    assert prf([], [])["f1"] == 0.0


def _conn():
    conn = db.connect(":memory:")
    ingest.store(conn, [_email(i, "news unsubscribe") for i in range(6)] + [_email(i, "hi") for i in range(6, 10)])
    return conn


def test_sample_is_stratified_and_deterministic():
    conn = _conn()
    a = labels.sample_label_set(conn, size=4, reject_share=0.5)
    assert a == labels.sample_label_set(conn, size=4, reject_share=0.5)
    assert sum(int(m[1]) >= 6 for m in a) == 2


def test_silver_then_human_label_and_detection_eval(tmp_path, monkeypatch):
    from . import config
    monkeypatch.setattr(config, "EVAL_RESULTS_DIR", tmp_path)
    conn = _conn()
    ids = [f"<{i}@x>" for i in range(10)]

    def strong(model, purpose, user, schema):  # truth: emails 0-5 are newsletters
        nl = "unsubscribe" in user
        return labels.Label(kind="newsletter" if nl else "personal", genre="Finance" if nl else None)

    assert labels.silver_label(conn, FakeLLM(strong), ids, model="gold") == 10
    assert labels.silver_label(conn, FakeLLM(strong), ids, model="gold") == 0
    labels.set_label(conn, "<0@x>", "promotion", "Finance")
    assert labels.provenance(conn) == {"human": 1, "model:gold": 9}
    assert conn.execute("select genre from labels where message_id='<0@x>'").fetchone()[0] is None

    always = FakeLLM(lambda *a: Extraction(kind="newsletter", genre="Finance", summary="", stories=[]))
    res = detection.run(conn, always, models=["cand"])
    m = res["models"][0]
    assert (m["tp"], m["fp"], m["fn"], m["n"]) == (5, 5, 0, 10)
    assert m["genre_accuracy"] == 1.0
    assert res["prefilter"]["recall"] == 1.0 and res["prefilter"]["fp"] == 1
    assert (tmp_path / "detection.json").exists()


def test_clustering_score_is_weighted():
    from .evals.clustering import score
    judged = [(0.9, 1.0, True), (0.7, 10.0, False), (0.5, 2.0, True)]
    s = score(judged, 0.6)
    assert round(s["precision"], 3) == round(1 / 11, 3) and round(s["recall"], 3) == round(1 / 3, 3)
    assert score(judged, 0.8) == {"precision": 1.0, "recall": 1 / 3, "f1": 0.5}
    from .evals.clustering import choose
    assert choose({"0.60": {"precision": 0.7}, "0.70": {"precision": 0.94}, "0.75": {"precision": 1.0}}) == 0.70
    assert choose({"0.60": {"precision": 0.7}, "0.70": {"precision": 0.8}}) == 0.70


def test_retrieval_score():
    from .evals.retrieval import score
    assert score([1, 2, None, 9], k=8) == {"hit@1": 0.25, "hit@k": 0.5, "mrr": (1 + 0.5 + 1 / 9) / 4}


def test_report_renders_available_sections(tmp_path, monkeypatch):
    import json
    from . import config
    from .evals import report
    monkeypatch.setattr(config, "EVAL_RESULTS_DIR", tmp_path)
    monkeypatch.setattr(config, "EVAL_REPORT", tmp_path / "EVALS.md")
    (tmp_path / "retrieval.json").write_text(json.dumps({"n": 2, "k": 8, "question_model": "m", "methods": {
        "hybrid": {"hit@1": 0.5, "hit@k": 1.0, "mrr": 0.75}}}))
    text = report.write()
    assert "| hybrid | 50.0% | 100.0% | 0.750 |" in text and "Story clustering" not in text


def test_digest_faithfulness_judges_headlines_and_sentences():
    from .evals.digest_faithfulness import pairs
    st = {"1": {"source": "A", "claim": "c1", "quote": "q1"}, "2": {"source": "B", "claim": "c2", "quote": "q2"}}
    d = {"stories": st, "top": [{"title": "T", "stories": [1, 2], "sentences": [{"text": "S", "cites": [2]}]}]}
    p = pairs(d)
    assert [s for s, _ in p] == ["T", "S"]
    assert "c1" in p[0][1] and "c2" in p[0][1] and "c1" not in p[1][1]
