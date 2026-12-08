"""IMAP fetch into the emails table. Read-only: never changes mailbox flags."""
import email
import hashlib
import imaplib
import os
import re
from datetime import datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime
from pathlib import Path

from bs4 import BeautifulSoup
from dotenv import load_dotenv

from . import config

BATCH = 50


def html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()
    return _tidy(soup.get_text("\n"))


def _tidy(text: str) -> str:
    text = re.sub(r"[ \t ​-‏͏⁠﻿]+", " ", text)
    lines = [ln.strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def clean_plain(text: str) -> str:
    """Some senders put an HTML document in the text/plain part."""
    looks_html = re.match(r"\s*(<!doctype html|<html)", text, re.I)
    return html_to_text(text) if looks_html else _tidy(text)


def _header(msg, name: str) -> str:
    try:
        return str(make_header(decode_header(msg.get(name, "")))).strip()
    except Exception:
        return str(msg.get(name, "")).strip()


def _body(msg) -> str:
    plain = html = None
    for part in msg.walk():
        if part.get_content_maintype() != "text" or part.get_filename():
            continue
        try:
            text = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
        except Exception:
            continue
        if part.get_content_subtype() == "plain" and plain is None:
            plain = text
        elif part.get_content_subtype() == "html" and html is None:
            html = text
    if plain and plain.strip():
        return clean_plain(plain)
    return html_to_text(html) if html else ""


def _date(msg) -> str:
    try:
        return parsedate_to_datetime(msg["Date"]).astimezone(timezone.utc).isoformat()
    except Exception:
        return datetime.now(timezone.utc).isoformat()


def parse_message(raw: bytes) -> dict:
    msg = email.message_from_bytes(raw)
    return {
        "message_id": _header(msg, "Message-ID") or "sha1:" + hashlib.sha1(raw).hexdigest(),
        "sender": _header(msg, "From"),
        "subject": _header(msg, "Subject"),
        "date": _date(msg),
        "list_unsubscribe": int(bool(msg.get("List-Unsubscribe"))),
        "body": _body(msg),
    }


def store(conn, emails: list[dict]) -> int:
    before = conn.total_changes
    conn.executemany(
        "INSERT OR IGNORE INTO emails (message_id, sender, subject, date, list_unsubscribe, body)"
        " VALUES (:message_id, :sender, :subject, :date, :list_unsubscribe, :body)",
        emails,
    )
    conn.commit()
    return conn.total_changes - before


def load_file(conn, path) -> int:
    """Store emails from a JSON list (message_id, sender, subject, date, body[, list_unsubscribe])."""
    import json
    rows = json.loads(Path(path).read_text())
    return store(conn, [{**r, "list_unsubscribe": int(r.get("list_unsubscribe", 0)), "body": clean_plain(r["body"])}
                        for r in rows])


def _fetch_parts(mail, ids: list[bytes], what: str) -> list[bytes]:
    out = []
    for i in range(0, len(ids), BATCH):
        _, data = mail.fetch(b",".join(ids[i:i + BATCH]), what)
        out.extend(part[1] for part in data if isinstance(part, tuple))
    return out


def fetch_new(conn, days: int) -> list[dict]:
    """Fetch emails from the last `days` days that are not stored yet."""
    load_dotenv(config.ROOT / ".env")
    if not os.getenv("EMAIL_ADDRESS") or not os.getenv("EMAIL_PASSWORD"):
        raise SystemExit("Set EMAIL_ADDRESS and EMAIL_PASSWORD (a Gmail app password) in .env")
    mail = imaplib.IMAP4_SSL(config.IMAP_HOST, config.IMAP_PORT)
    try:
        mail.login(os.environ["EMAIL_ADDRESS"], os.environ["EMAIL_PASSWORD"])
    except imaplib.IMAP4.error as e:
        raise SystemExit(f"Gmail refused the login ({e}). Check EMAIL_ADDRESS, and that "
                         "EMAIL_PASSWORD is an app password, not your account password.") from None
    try:
        mail.select("inbox", readonly=True)
        since = (datetime.now() - timedelta(days=days)).strftime("%d-%b-%Y")
        ids = mail.search(None, f'SINCE "{since}"')[1][0].split()
        known = {r[0] for r in conn.execute("SELECT message_id FROM emails")}
        headers = _fetch_parts(mail, ids, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")
        # ponytail: assumes one header part per id in order; true for Gmail
        new_ids = [i for i, h in zip(ids, headers)
                   if _header(email.message_from_bytes(h), "Message-ID") not in known]
        return [parse_message(raw) for raw in _fetch_parts(mail, new_ids, "(BODY.PEEK[])")]
    finally:
        mail.logout()


def run(conn, days: int = config.INGEST_DAYS) -> int:
    return store(conn, fetch_new(conn, days))
