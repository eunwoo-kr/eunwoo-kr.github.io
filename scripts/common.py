"""Shared helpers for sync.py and build.py: paths, config, Notion ids, text."""

import html
import json
import re
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"
DIST = ROOT / "dist"
ASSETS = ROOT / "assets"

_ID = re.compile(
    r"[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}"
)


def load_config():
    with open(ROOT / "site.config.json", encoding="utf-8") as f:
        return json.load(f)


def norm_id(value):
    """Notion ids come dashed, undashed or inside URLs; reduce any of them to 32 lowercase hex."""
    if not value:
        return ""
    found = _ID.findall(str(value))
    return found[-1].replace("-", "").lower() if found else ""


def esc(text):
    return html.escape(str(text or ""), quote=True)


SAFE_SCHEMES = {"http", "https", "mailto", "tel"}


def safe_url(url):
    """Keep web, mail and phone links and addresses on this site. Drop anything else
    (javascript:, data:, vbscript:, file: …) so that no link copied from Notion can run code here."""
    url = str(url or "").strip()
    probe = re.sub(r"[\x00-\x20\x7f]", "", url).lower()  # browsers ignore these inside a scheme
    scheme = re.match(r"([a-z][a-z0-9+.\-]*):", probe)
    return "" if scheme and scheme.group(1) not in SAFE_SCHEMES else url


def ascii_slug(text):
    """'GDGoC Dev Hackathon 2026' -> 'gdgoc-dev-hackathon-2026' (non-Latin letters are dropped)."""
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def anchor(text):
    """Readable fragment id that keeps Hangul: '문제 해결 사례' -> '문제-해결-사례'."""
    text = unicodedata.normalize("NFC", str(text or "")).strip().lower()
    text = re.sub(r"[^\w\s-]", "", text)
    return re.sub(r"[\s_]+", "-", text).strip("-") or "section"


def plain(rich):
    """Plain text of a Notion rich-text array."""
    out = []
    for t in rich or []:
        if t.get("plain_text") is not None:
            out.append(t["plain_text"])
        elif t.get("type") == "text":
            out.append((t.get("text") or {}).get("content", ""))
        elif t.get("type") == "equation":
            out.append((t.get("equation") or {}).get("expression", ""))
    return "".join(out)


def walk_blocks(blocks):
    """Every block in a tree, depth first (children live under block['children'])."""
    for b in blocks or []:
        yield b
        yield from walk_blocks(b.get("children"))
