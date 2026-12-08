"""Local web UI: digest, ask, evals, label review. Binds to localhost only (see cli serve)."""
import html
import re
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import cluster, config, db, digest, extract, labels, qa
from ..evals import report

HERE = Path(__file__).parent
app = FastAPI(title="Newsletter GPT")
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")
# cache-bust static files whenever they change
templates.env.globals["v"] = int(max(f.stat().st_mtime for f in (HERE / "static").iterdir()))
templates.env.filters["source"] = cluster.sender_name
templates.env.filters["nolinks"] = lambda t: extract._LINKS.sub("", t)


def week(d: dict) -> str:
    """'1 to 8 December 2026', spelling out whatever differs between the two dates."""
    from datetime import date
    a, b = date.fromisoformat(d["week_start"]), date.fromisoformat(d["week_end"])
    start = f"{a.day}" + (f" {a:%B}" if (a.month, a.year) != (b.month, b.year) else "") + (f" {a.year}" if a.year != b.year else "")
    return f"{start} to {b.day} {b:%B} {b.year}"


templates.env.filters["week"] = week


def get_conn():
    return db.connect()


def get_llm(conn):
    from ..llm import LLM
    return LLM(conn)


def md_to_html(md: str) -> str:
    """Just enough Markdown for EVALS.md: headings, paragraphs, tables, bold, code."""
    def inline(t):
        t = html.escape(t)
        t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
        return re.sub(r"`(.+?)`", r"<code>\1</code>", t)

    out, rows = [], []

    def flush():
        if rows:
            head, *body = [r for r in rows if not re.fullmatch(r"[|\- ]+", r)]
            cells = lambda r, tag: "".join(f"<{tag}>{inline(c.strip())}</{tag}>" for c in r.strip("|").split("|"))
            out.append("<table><thead><tr>" + cells(head, "th") + "</tr></thead><tbody>"
                       + "".join(f"<tr>{cells(r, 'td')}</tr>" for r in body) + "</tbody></table>")
            rows.clear()

    for line in md.splitlines():
        if line.startswith("|"):
            rows.append(line)
            continue
        flush()
        if m := re.match(r"(#+) (.*)", line):
            out.append(f"<h{len(m[1])}>{inline(m[2])}</h{len(m[1])}>")
        elif line.strip():
            out.append(f"<p>{inline(line)}</p>")
    flush()
    return "\n".join(out)


@app.get("/")
def digest_page(request: Request):
    return templates.TemplateResponse(request, "digest.html", {"d": digest.latest(get_conn()), "page": "digest"})


@app.get("/ask")
def ask_page(request: Request, q: str = ""):
    q = q.strip()
    answer = error = None
    if q:
        conn = get_conn()
        try:
            answer = qa.answer(conn, get_llm(conn), q)
        except Exception as e:
            if "OPENAI_API_KEY" in str(e) or "api_key" in str(e):
                error = "Asking needs an OpenAI key. Add OPENAI_API_KEY to .env and restart the server."
                return templates.TemplateResponse(request, "ask.html", {"q": q, "a": None, "error": error, "page": "ask"})
            error = f"The question could not be answered: {type(e).__name__}: {e}"
    return templates.TemplateResponse(request, "ask.html", {"q": q, "a": answer, "error": error, "page": "ask"})


@app.get("/evals")
def evals_page(request: Request):
    body = md_to_html(config.EVAL_REPORT.read_text()) if config.EVAL_REPORT.exists() else ""
    return templates.TemplateResponse(request, "evals.html", {"body": body, "page": "evals"})


@app.get("/label")
def label_page(request: Request):
    conn = get_conn()
    # Round-robin over (kind, genre) so a page is varied; within each group, emails where the
    # production model disagrees with the label come first, since those are the ones worth checking.
    rows = conn.execute(
        "SELECT * FROM (SELECT l.*, e.sender, e.subject, e.date, substr(e.body, 1, 3000) AS snippet,"
        " ROW_NUMBER() OVER (PARTITION BY l.kind, l.genre"
        "   ORDER BY coalesce(x.kind != l.kind, 0) DESC, e.date DESC) AS turn"
        " FROM labels l JOIN emails e USING (message_id)"
        " LEFT JOIN extractions x ON x.message_id = l.message_id AND x.model = ? AND x.prompt_version = ?"
        " WHERE l.source != 'human') ORDER BY turn, kind, genre LIMIT ?",
        (config.EXTRACT_MODEL, config.PROMPT_VERSION, config.LABEL_PAGE_SIZE)).fetchall()
    prov = labels.provenance(conn)
    return templates.TemplateResponse(request, "label.html", {
        "rows": rows, "human": prov.get("human", 0), "total": sum(prov.values()),
        "kinds": config.KINDS, "genres": config.GENRES, "page": "label"})


@app.post("/label")
def label_save(message_id: str = Form(...), kind: str = Form(...), genre: str = Form("")):
    if kind not in config.KINDS:
        raise HTTPException(400, f"Unknown kind: {kind}")
    labels.set_label(get_conn(), message_id, kind, genre or None)
    return RedirectResponse("/label", status_code=303)
