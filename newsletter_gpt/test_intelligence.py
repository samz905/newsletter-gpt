import numpy as np

from . import cluster, db, digest, extract, ingest, qa
from .digest import Picks, Sentence, Synthesis
from .extract import Extraction, Story
from .fakes import FakeLLM, _vec
from .qa import Answer

STORIES = {
    "a": ("Alpha Daily <a@x.com>", [("OpenAI ships GPT model", "OpenAI released a new GPT model today", "OpenAI released a new GPT model")]),
    "b": ("Beta Brief <b@x.com>", [("New GPT model from OpenAI", "OpenAI released a new GPT model with tools", "OpenAI released a new GPT model"),
                                    ("Fed holds rates", "The Fed held interest rates steady", "Fed held interest rates")]),
    "c": ("Gamma <c@x.com>", [("Sourdough tips", "Bakers should proof sourdough overnight", "proof sourdough overnight")]),
}


def _responder(model, purpose, user, schema):
    if schema is Extraction:
        key = user.split("KEY=")[1][0]
        return Extraction(kind="newsletter", genre="Technology", summary="s",
                          stories=[Story(headline=h, claim=c, quote=q) for h, c, q in STORIES[key][1]])
    if schema is Synthesis:
        return Synthesis(title="GPT launch", sentences=[
            Sentence(text="OpenAI released a model. [1,2]", cites=[1, 2, 2]),
            Sentence(text="Out of range cite only.", cites=[9]),
            Sentence(text="No cite.", cites=[])])
    if schema is Picks:
        return Picks(ids=[2, 1, 1, 99])
    if schema is Answer:
        return Answer(answerable=True, sentences=[Sentence(text="The Fed held rates.", cites=[1])])


def _corpus():
    conn = db.connect(":memory:")
    for i, (key, (sender, stories)) in enumerate(STORIES.items()):
        body = f"KEY={key} " + " ".join(q for _, _, q in stories) + " unsubscribe"
        ingest.store(conn, [{"message_id": f"<{key}@x>", "sender": sender, "subject": f"Issue {key}",
                             "date": f"2026-12-0{i + 1}T00:00:00+00:00", "list_unsubscribe": 1, "body": body}])
    llm = FakeLLM(_responder)
    extract.run(conn, llm)
    extract.sync_stories(conn)
    assert cluster.embed_stories(conn, llm) == 4
    assert cluster.embed_stories(conn, llm) == 0
    return conn, llm


def test_greedy_clusters_groups_similar_vectors():
    v = np.array([_vec("openai gpt model"), _vec("fed rates"), _vec("openai gpt model new")])
    assert cluster.greedy_clusters(v, 0.6) == [[0, 2], [1]]
    assert cluster.greedy_clusters(v, 0.999) == [[0], [1], [2]]
    assert cluster.greedy_clusters(np.zeros((0, 4), dtype=np.float32)) == []
    # an early outlier opens a second cluster for the same event; the merge pass folds it back
    a, b = np.array([1, 0, 0], dtype=np.float32), np.array([0.6, 0.8, 0], dtype=np.float32)
    mid = (a + b) / np.linalg.norm(a + b)
    assert cluster._merge_close([[0], [1, 2]], [a, b + mid], 0.75) == [[0, 1, 2]]


def test_cross_source_needs_two_senders():
    rows = [{"source": "A"}, {"source": "A"}, {"source": "B"}, {"source": "C"}]
    assert cluster.cross_source([[0, 1], [0, 2, 3], [2, 3]], rows) == [[0, 2, 3], [2, 3]]
    assert cluster.sender_name("Alpha Daily <a@x.com>") == "Alpha Daily"
    assert cluster.sender_name("a@x.com") == "a@x.com"
    assert cluster.sender_name("Damien @ The AiEdge <d@mail.x.com>") == "Damien @ The AiEdge"
    assert cluster.sender_name('"Hulu" <h@x.com>') == "Hulu" and cluster.sender_name("<h@x.com>") == "h@x.com"


def test_digest_build_cites_only_real_stories():
    conn, llm = _corpus()
    d = digest.build(conn, llm, threshold=0.6)
    assert d["stats"]["cross_source_clusters"] == 1
    top = d["top"][0]
    assert top["sources"] == ["Alpha Daily", "Beta Brief"]
    assert len(top["sentences"]) == 1 and top["dropped"] == 2
    assert top["sentences"][0]["text"] == "OpenAI released a model."
    assert set(top["sentences"][0]["cites"]) == set(top["stories"])
    brief_ids = [i for ids in d["briefs"].values() for i in ids]
    assert len(brief_ids) == 2 and not set(brief_ids) & set(top["stories"])
    assert digest.latest(conn)["id"] == d["id"]
    md = digest.to_markdown(d)
    assert "### GPT launch" in md and "[1][2]" in md and "Sourdough tips" in md


def test_rrf_prefers_items_ranked_by_both():
    assert qa.rrf([[1, 2, 3], [3, 1, 4]])[:2] == [1, 3]
    assert qa.rrf([[], []]) == []


def test_retrieve_methods_and_answer():
    conn, llm = _corpus()
    for method in ("bm25", "vector", "hybrid"):
        hits = qa.retrieve(conn, llm, "what did the Fed do with interest rates?", k=2, method=method)
        assert hits[0]["headline"] == "Fed holds rates", method
    assert qa.bm25(conn, "?!", 5) == []
    a = qa.answer(conn, llm, "What did the Fed do?")
    assert a["answerable"] and len(a["stories"]) == 1
    assert list(a["stories"].values())[0]["source"] == a["stories"][str(a["sentences"][0]["cites"][0])]["source"]


def test_notion_blocks_and_properties():
    from . import notion
    conn, llm = _corpus()
    d = digest.build(conn, llm, threshold=0.6)
    blocks = notion.to_blocks(d)
    kinds = [b["type"] for b in blocks]
    assert kinds[:4] == ["paragraph", "heading_2", "heading_3", "paragraph"]
    assert kinds.count("quote") == 2 and kinds.count("bulleted_list_item") == 2
    schema = {"Title": {"type": "title"}, "Week": {"type": "date"}, "Genres": {"type": "rich_text"}}
    props = notion.properties(d, schema)
    assert set(props) == {"Title", "Week"}
    assert props["Week"]["date"] == {"start": d["week_start"], "end": d["week_end"]}
    assert len(notion._text("x" * 5000)["text"]["content"]) == 2000


def test_related_to_top_drops_angles_on_covered_stories():
    covered = [_vec("openai gpt model release")]
    vectors = np.array([_vec("openai gpt model release tools"), _vec("sourdough bread proofing")])
    rows = [{"id": 1}, {"id": 2}]
    assert digest.related_to_top(rows, vectors, covered, 0.5) == {1}
    assert digest.related_to_top(rows, vectors, [], 0.5) == set()
