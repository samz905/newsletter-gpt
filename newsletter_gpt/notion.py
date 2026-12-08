"""Optional export: publish a digest as a page in a Notion database."""
import os

from dotenv import load_dotenv

from . import config

CHUNK = 100  # Notion accepts at most 100 blocks per request
MAX_TEXT = 2000  # and 2000 characters per rich-text item


def _text(content: str, **annotations) -> dict:
    item = {"type": "text", "text": {"content": content[:MAX_TEXT]}}
    if annotations:
        item["annotations"] = annotations
    return item


def _block(kind: str, *rich) -> dict:
    return {"object": "block", "type": kind, kind: {"rich_text": list(rich)}}


def _evidence(story: dict) -> dict:
    return _block("quote", _text(f"“{story['quote']}” "),
                  _text(f"{story['source']}, {story['date'][:10]}", italic=True))


def to_blocks(d: dict) -> list[dict]:
    stories = d["stories"]
    s = d["stats"]
    blocks = [_block("paragraph", _text(
        f"{s['stories']} stories from {s['newsletters']} newsletters by {s['sources']} senders."))]
    if d["top"]:
        blocks.append(_block("heading_2", _text("Covered by more than one newsletter")))
    for t in d["top"]:
        blocks.append(_block("heading_3", _text(t["title"])))
        blocks.append(_block("paragraph", _text(" ".join(x["text"] for x in t["sentences"]))))
        cited = dict.fromkeys(c for x in t["sentences"] for c in x["cites"])
        blocks += [_evidence(stories[str(c)]) for c in cited]
    for genre, ids in d["briefs"].items():
        blocks.append(_block("heading_2", _text(genre)))
        for i in ids:
            st = stories[str(i)]
            blocks.append(_block("bulleted_list_item", _text(st["headline"] + ". ", bold=True), _text(st["claim"]),
                                 _text(f" ({st['source']})", italic=True)))
    return blocks


def properties(d: dict, schema: dict) -> dict:
    """Fill whichever of the expected properties the database actually has."""
    title = next(name for name, p in schema.items() if p["type"] == "title")
    props = {title: {"title": [_text(f"Weekly digest: {d['week_start']} to {d['week_end']}")]}}
    wanted = {
        "Week": ("date", {"date": {"start": d["week_start"], "end": d["week_end"]}}),
        "Newsletter Count": ("number", {"number": d["stats"]["newsletters"]}),
        "Genres": ("multi_select", {"multi_select": [{"name": g.replace(",", "")} for g in d["briefs"]]}),
    }
    for name, (kind, value) in wanted.items():
        if schema.get(name, {}).get("type") == kind:
            props[name] = value
    return props


def publish(d: dict) -> str:
    """Create the page and return its URL."""
    from notion_client import Client
    load_dotenv(config.ROOT / ".env")
    client = Client(auth=os.environ["NOTION_TOKEN"])
    database = client.databases.retrieve(os.environ["NOTION_DATABASE_ID"])
    source = client.data_sources.retrieve(database["data_sources"][0]["id"])
    blocks = to_blocks(d)
    page = client.pages.create(parent={"type": "data_source_id", "data_source_id": source["id"]},
                               properties=properties(d, source["properties"]), children=blocks[:CHUNK])
    for i in range(CHUNK, len(blocks), CHUNK):
        client.blocks.children.append(page["id"], children=blocks[i:i + CHUNK])
    return page["url"]
