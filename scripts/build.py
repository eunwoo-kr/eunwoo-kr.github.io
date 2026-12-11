#!/usr/bin/env python3
"""content/notion.json -> dist/ : the whole static site.

  python3 scripts/build.py            # for hosting (links like projects/x/)
  python3 scripts/build.py --local    # links end in index.html, so dist/ opens from disk

Layout follows the Notion page: the text before the first heading becomes the
introduction, every heading starts a section, and each inline database is drawn by the
style site.config.json gives it (projects / groups / contact / list)."""

import argparse
import base64
import hashlib
import json
import re
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from blocks import Ctx, all_bold, figure, img_tag, media_src, render, rich  # noqa: E402
from common import (ASSETS, CONTENT, DIST, anchor, ascii_slug, esc, load_config,  # noqa: E402
                    norm_id, plain)

KST = timezone(timedelta(hours=9))
FONT_CSS = ("https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/"
            "pretendardvariable-dynamic-subset.min.css")
# Fingerprint of that exact file: browsers refuse it if the CDN ever serves something else.
FONT_SRI = "sha384-GIdEBaqGN9mNkDkMkzMHW8EKUqtpPIe/sLj1X7DIrnc9uPtLROJgmuDlh+3rBw0j"

# The only inline script; the security policy below allows exactly this text and nothing else.
INLINE_JS = "document.documentElement.classList.add('js')"
_INLINE_JS_HASH = "sha256-" + base64.b64encode(hashlib.sha256(INLINE_JS.encode()).digest()).decode()
# Content Security Policy for the published site: scripts only from this site, fonts and the
# font stylesheet from jsDelivr, video players only from YouTube / Vimeo, no plugins or forms.
CSP = ("default-src 'self'; "
       f"script-src 'self' '{_INLINE_JS_HASH}'; "
       "style-src 'self' https://cdn.jsdelivr.net; "
       "font-src 'self' https://cdn.jsdelivr.net; "
       "img-src 'self' data: https:; "
       "media-src 'self' https:; "
       "frame-src https://www.youtube-nocookie.com https://player.vimeo.com; "
       "connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'none'")


# =============================================================================== properties
def prop(page, name):
    return (page.get("properties") or {}).get(name) or {}


def title_rich(page):
    for p in (page.get("properties") or {}).values():
        if p.get("type") == "title":
            return p.get("title") or []
    return []


def prop_rich(page, name):
    p = prop(page, name)
    kind = p.get("type")
    if kind in ("title", "rich_text"):
        return p.get(kind) or []
    return []


def prop_text(page, name):
    p = prop(page, name)
    kind = p.get("type")
    if kind in ("title", "rich_text"):
        return plain(p.get(kind)).strip()
    if kind in ("select", "status"):
        return ((p.get(kind) or {}).get("name") or "").strip()
    if kind == "multi_select":
        return ", ".join(o.get("name", "") for o in p.get("multi_select") or [])
    if kind in ("url", "email", "phone_number"):
        return (p.get(kind) or "").strip()
    if kind == "number":
        return "" if p.get("number") is None else str(p["number"])
    if kind == "date":
        d = p.get("date") or {}
        return fmt_date(d.get("start"), d.get("end"))
    if kind == "formula":
        f = p.get("formula") or {}
        return str(f.get(f.get("type"), "") or "")
    return ""


def prop_multi(page, name):
    return [o.get("name", "") for o in prop(page, name).get("multi_select") or [] if o.get("name")]


def prop_date(page, name):
    d = prop(page, name).get("date") or {}
    return d.get("start") or "", d.get("end") or ""


def prop_files(page, name):
    return [f for f in prop(page, name).get("files") or [] if media_src(f)]


def fmt_date(start, end):
    if not start:
        return ""
    y1, m1, d1 = start[:10].split("-")
    if not end or end[:10] == start[:10]:
        return f"{y1}.{m1}.{d1}"
    y2, m2, d2 = end[:10].split("-")
    return f"{y1}.{m1}.{d1} – {m2}.{d2}" if y1 == y2 else f"{y1}.{m1}.{d1} – {y2}.{m2}.{d2}"


def first_sentence(text):
    text = " ".join((text or "").split())
    m = re.match(r"(.+?[.!?。])(?:\s|$)", text)
    return m.group(1) if m else text


def strip_emoji(text):
    return re.sub(r"^[^\w가-힣(]+", "", text or "").strip()


# =============================================================================== page structure
def is_heading(b, levels=("heading_1", "heading_2")):
    return b.get("type") in levels


def split_sections(blocks):
    """(blocks before the first H1/H2, [(heading text, heading rich, blocks), …])."""
    intro, sections = [], []
    for b in blocks or []:
        if is_heading(b):
            obj = b[b["type"]]
            sections.append((plain(obj.get("rich_text")).strip(), obj.get("rich_text") or [], []))
            if b.get("children"):  # a toggle heading keeps its content inside
                sections[-1][2].extend(b["children"])
        elif sections:
            sections[-1][2].append(b)
        else:
            intro.append(b)
    return intro, sections


class Project:
    def __init__(self, row, cfg, slug):
        self.row = row
        self.id = norm_id(row.get("id"))
        positions = {norm_id(k): v for k, v in (cfg.get("cover_position") or {}).items()}
        self.cover_position = positions.get(self.id, "")
        self.slug = slug
        self.path = f"projects/{slug}/"
        self.title_rich = title_rich(row)
        self.title = plain(self.title_rich).strip()
        self.category = prop_text(row, cfg.get("category", ""))
        self.start, self.end = prop_date(row, cfg.get("date", ""))
        self.date = fmt_date(self.start, self.end)
        self.award = prop_text(row, cfg.get("award", ""))
        self.role = prop_text(row, cfg.get("role", ""))
        self.tags = prop_multi(row, cfg.get("tags", ""))
        covers = prop_files(row, cfg.get("cover", ""))
        self.cover = media_src(covers[0]) if covers else ""

        intro, sections = split_sections(row.get("blocks"))
        leads = {h.lower() for h in cfg.get("lead_headings", [])}
        if sections and sections[0][0].lower() in leads:
            intro = intro + sections[0][2]
            sections = sections[1:]
        self.sections = sections
        self.lead, self.hero, self.intro_rest = None, None, []
        for b in intro:
            kind = b.get("type")
            if self.lead is None and kind == "paragraph" and plain(b["paragraph"].get("rich_text")).strip():
                self.lead = b
            elif self.hero is None and kind in ("image", "video") and media_src(b.get(kind)):
                self.hero = b
            else:
                self.intro_rest.append(b)
        self.summary = first_sentence(plain(self.lead["paragraph"]["rich_text"])) if self.lead else ""

        # Card pictures: the 커버 first, then the write-up's first pictures. With "cover_last" in
        # site.config.json the write-up's pictures lead and the 커버 closes the row.
        shots, seen = [], ({self.cover} if self.cover else set())
        for b in walk(row.get("blocks")):
            if b.get("type") == "image":
                src = media_src(b["image"])
                if src and src not in seen:
                    seen.add(src)
                    shots.append((src, plain(b["image"].get("caption"))))
        cover = [(self.cover, "")] if self.cover else []
        self.frames = (shots[:2] + cover) if (cover and cfg.get("cover_last")) else (cover + shots)[:3]


def walk(blocks):
    for b in blocks or []:
        yield b
        yield from walk(b.get("children"))


# =============================================================================== site model
class Site:
    def __init__(self, cfg, content, local):
        self.cfg = cfg
        self.content = content
        self.local = local
        self.root = content["root"]
        self.media = content.get("media") or {}
        self.labels = cfg.get("labels", {})
        self.db_cfg = {norm_id(k): v for k, v in (cfg.get("databases") or {}).items()}
        self.root_title = plain(title_rich(self.root)).strip() or "Portfolio"
        site = cfg.get("site", {})
        m = re.search(r"I[’']m\s+(.+)$", self.root_title)
        self.brand = site.get("brand") or (m.group(1).strip() if m else self.root_title)
        self.intro, self.sections = split_sections(self.root.get("blocks"))

        # projects, their pages and every link target
        self.projects = []
        self.links = {norm_id(self.root.get("id")): ""}
        for dbid, db in (content.get("databases") or {}).items():
            dcfg = self.db_style(dbid, db)
            if dcfg.get("style") != "projects":
                continue
            slugs = {norm_id(k): v for k, v in (dcfg.get("slugs") or {}).items()}
            used = {p.slug for p in self.projects}
            rows = [r for r in db.get("rows", []) if plain(title_rich(r)).strip()]
            for row in rows:
                rid = norm_id(row.get("id"))
                slug = slugs.get(rid) or _prop_slug(row) or ascii_slug(plain(title_rich(row))) or rid[:8]
                while slug in used:
                    slug = f"{slug}-{rid[:4]}"
                used.add(slug)
                p = Project(row, dcfg, slug)
                p.db = dbid
                self.projects.append(p)
                self.links[rid] = p.path
            order = dcfg.get("sort", "date_desc")
            if order == "date_desc":
                self.projects.sort(key=lambda p: p.start or "", reverse=True)
        self.subpages = []
        for pid, page in (content.get("pages") or {}).items():
            t = plain(title_rich(page)).strip()
            slug = ascii_slug(t) or pid[:8]
            self.links[pid] = f"p/{slug}/"
            self.subpages.append((pid, page, slug, t))

        self.email = self._find_email()
        synced = content.get("synced_at")
        try:
            self.updated = datetime.fromisoformat(synced).astimezone(KST).strftime("%Y.%m.%d")
        except (TypeError, ValueError):
            self.updated = ""

    # -- helpers -------------------------------------------------------------------------
    def db_style(self, dbid, db):
        dcfg = dict(self.db_cfg.get(norm_id(dbid), {}))
        if "style" not in dcfg:
            dcfg["style"] = _guess_style(db)
        return dcfg

    def label(self, key, default):
        return self.labels.get(key, default)

    def ctx(self, depth):
        return Ctx("../" * depth, self.media, self.links, self.local)

    def _find_email(self):
        for db in (self.content.get("databases") or {}).values():
            for row in db.get("rows", []):
                for p in (row.get("properties") or {}).values():
                    if p.get("type") == "email" and p.get("email"):
                        return p["email"]
                    if p.get("type") == "rich_text":
                        m = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", plain(p.get("rich_text")))
                        if m:
                            return m.group(0)
        return ""

    def nav_items(self):
        items = []
        for text, _, blocks in self.sections:
            if not text:
                continue
            items.append((self.cfg.get("nav_labels", {}).get(text, text), anchor(text)))
        return items


def _prop_slug(row):
    for name in ("slug", "Slug", "URL slug"):
        p = prop(row, name)
        if p.get("type") == "rich_text":
            s = ascii_slug(plain(p.get("rich_text")))
            if s:
                return s
    return ""


def _guess_style(db):
    rows = db.get("rows") or []
    types = {}
    for r in rows:
        for name, p in (r.get("properties") or {}).items():
            types[name] = p.get("type")
    has_body = any(r.get("blocks") for r in rows)
    if "files" in types.values() and has_body:
        return "projects"
    return "list"


# =============================================================================== html shell
def email_entities(addr):
    return "".join(f"&#{ord(c)};" for c in addr)


def page_shell(site, depth, title, description, body, page_class="", path=""):
    ctx = site.ctx(depth)
    icon = site.root.get("icon") or {}
    favicon = ""
    if icon.get("type") == "emoji":
        svg = (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>"
               f"<text y='.9em' font-size='90'>{icon['emoji']}</text></svg>")
        favicon = f'<link rel="icon" href="data:image/svg+xml,{esc(svg)}">'
    elif icon.get("local"):
        favicon = f'<link rel="icon" href="{esc(ctx.asset(icon["local"]))}">'
    site_cfg = site.cfg.get("site", {})
    canonical = ""
    if site_cfg.get("url"):
        canonical = f'<link rel="canonical" href="{esc(site_cfg["url"].rstrip("/") + "/" + path)}">\n'
    # Link previews (KakaoTalk, Slack, LinkedIn ...): the address, the site name and one picture.
    og_extra = ""
    if site_cfg.get("url"):
        base = site_cfg["url"].rstrip("/") + "/"
        og_extra += (f'\n<meta property="og:url" content="{esc(base + path)}">'
                     f'\n<meta property="og:site_name" content="{esc(site.brand)}">')
        if site_cfg.get("og_image"):
            w, h = (list(site_cfg.get("og_image_size") or []) + [1200, 630])[:2]
            og_extra += (f'\n<meta property="og:image" content="{esc(base + site_cfg["og_image"])}">'
                         f'\n<meta property="og:image:width" content="{int(w)}">'
                         f'\n<meta property="og:image:height" content="{int(h)}">'
                         f'\n<meta property="og:image:alt" content="{esc(site_cfg.get("og_image_alt") or title)}">'
                         '\n<meta name="twitter:card" content="summary_large_image">')
    # Not for --local: browsers give files opened from disk no origin, so 'self' would block them.
    csp = "" if ctx.local else f'<meta http-equiv="Content-Security-Policy" content="{CSP}">\n'
    return f"""<!DOCTYPE html>
<html lang="{esc(site_cfg.get('lang', 'ko'))}">
<head>
<meta charset="utf-8">
{csp}<meta name="referrer" content="strict-origin-when-cross-origin">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:type" content="website">{og_extra}
{canonical}{favicon}
<link rel="preconnect" href="https://cdn.jsdelivr.net" crossorigin>
<link rel="stylesheet" href="{FONT_CSS}" integrity="{FONT_SRI}" crossorigin="anonymous">
<link rel="stylesheet" href="{ctx.asset('assets/style.css')}?v={ASSET_VERSION}">
<script>{INLINE_JS}</script>
</head>
<body class="{page_class}">
<a class="skip-link" href="#main">본문 바로가기</a>
{header(site, ctx)}
<main id="main">
{body}
</main>
{footer(site, ctx)}
<script src="{ctx.asset('assets/site.js')}?v={ASSET_VERSION}" defer></script>
</body>
</html>
"""


ASSET_VERSION = "1"


def header(site, ctx):
    home = ctx.href("")
    links = [f'<a href="{esc(home)}#{esc(aid)}">{esc(label)}</a>' for label, aid in site.nav_items()]
    if site.email:
        links.append(f'<a class="nav-cta" href="&#109;&#97;&#105;&#108;&#116;&#111;&#58;{email_entities(site.email)}">'
                     f'{esc(site.label("email", "Email"))}</a>')
    return (f'<header class="site-header wrap"><a class="brand" href="{esc(home)}">{esc(site.brand)}</a>'
            f'<nav class="site-nav" aria-label="Primary">{"".join(links)}</nav></header>')


def footer(site, ctx):
    home = ctx.href("")
    parts = []
    if site.email:
        parts.append(f'<a href="&#109;&#97;&#105;&#108;&#116;&#111;&#58;{email_entities(site.email)}">'
                     f'{email_entities(site.email)}</a>')
    links = "".join(f'<a href="{esc(home)}#{esc(aid)}">{esc(label)}</a>' for label, aid in site.nav_items())
    year = datetime.now(KST).year
    updated = f" · {esc(site.label('updated', 'Updated'))} {esc(site.updated)}" if site.updated else ""
    return (f'<footer class="site-footer"><div class="wrap footer-row">{"".join(parts)}'
            f'<div class="footer-links">{links}</div>'
            f'<span class="footer-note">© {year} {esc(site.brand)}{updated}</span></div></footer>')


# =============================================================================== home page
def build_home(site):
    ctx = site.ctx(0)
    out = []
    cover = site.root.get("cover") or {}
    src = media_src(cover)
    if src:
        out.append(f'<div class="cover">{img_tag(src, ctx, alt="", lazy=False)}</div>')

    intro_html = []
    for b in site.intro:
        if b.get("type") == "paragraph":
            rt = b["paragraph"].get("rich_text") or []
            if plain(rt).strip():
                intro_html.append(f"<p>{rich(rt, ctx, drop_bold=all_bold(rt))}</p>")
        else:
            intro_html.append(render([b], ctx))
    facts = hero_facts(site, ctx)
    # An intro written in another language than the page is marked, so screen readers pronounce it right.
    intro_text = " ".join(plain(b["paragraph"].get("rich_text")) for b in site.intro if b.get("type") == "paragraph")
    page_lang = site.cfg.get("site", {}).get("lang", "ko")
    intro_lang = ' lang="en"' if page_lang == "ko" and intro_text.strip() and not re.search("[가-힣]", intro_text) else ""
    project_dbs = {p.db for p in site.projects}
    first_projects = next((anchor(t) for t, _, bl in site.sections
                           if any(norm_id(x.get("id")) in project_dbs for x in bl)), "")
    button = (f'<a class="button" href="#{esc(first_projects)}">{esc(site.label("view_projects", "View projects"))}</a>'
              if first_projects else "")
    out.append(f"""<section class="hero wrap" aria-label="Introduction">
<h1>{esc(site.root_title)}</h1>
<div class="hero-grid">
<div class="hero-statement"{intro_lang}>{''.join(intro_html)}</div>
{facts}
{button}
</div>
</section>""")

    for text, heading_rich, blocks in site.sections:
        out.append(home_section(site, ctx, text, heading_rich, blocks))
    description = first_sentence(" ".join(plain(b["paragraph"].get("rich_text"))
                                          for b in site.intro if b.get("type") == "paragraph"))
    title = site.cfg.get("site", {}).get("title") or site.root_title
    return page_shell(site, 0, title, description, "\n".join(out), "home")


def hero_facts(site, ctx):
    hero_cfg = site.cfg.get("hero", {})
    lines = []
    for item in hero_cfg.get("facts", ["education", "awards"]):
        if item == "education":
            for dbid, db in (site.content.get("databases") or {}).items():
                dcfg = site.db_style(dbid, db)
                if dcfg.get("style") != "groups":
                    continue
                group_prop = dcfg.get("group_by")
                for row in sorted_rows(db, dcfg):
                    if prop_text(row, group_prop) == hero_cfg.get("education_group", "Education"):
                        name = plain(title_rich(row)).strip()
                        if name:
                            lines.append(f'<li class="fact-main">{esc(name)}</li>')
                        break
        elif item == "awards":
            for p in site.projects:
                if p.award:
                    lines.append(f'<li><a href="{esc(ctx.href(p.path))}">{esc(p.title)} '
                                 f'<span class="fact-award">{esc(strip_emoji(p.award))}</span></a></li>')
    return f'<ul class="hero-facts">{"".join(lines)}</ul>' if lines else "<div></div>"


def _row_order(row):
    return row.get("created_time") or ""


def sorted_rows(db, dcfg):
    """Rows in the order the Notion page shows them.

    The official API does not expose the order rows were dragged into on a view, so
    `row_order` in the config pins it by page id. Rows it does not list (ones added
    later) follow, oldest first, the way Notion puts a new row at the bottom."""
    pinned = {}
    for i, entry in enumerate(dcfg.get("row_order") or []):
        if norm_id(entry):
            pinned.setdefault(norm_id(entry), i)
    rest = len(pinned)
    return sorted(db.get("rows", []),
                  key=lambda r: (pinned.get(norm_id(r.get("id")), rest), _row_order(r)))


def home_section(site, ctx, text, heading_rich, blocks):
    sid = anchor(text)
    dbs = [b for b in blocks if b.get("type") == "child_database"]
    others = [b for b in blocks if b.get("type") != "child_database"]
    prose = render(others, ctx, heading_shift=1)
    heading = rich(heading_rich, ctx)
    if not dbs:
        return (f'<section class="wrap split-section" id="{esc(sid)}"><h2>{heading}</h2>'
                f'<div class="prose">{prose}</div></section>')
    parts = []
    for b in dbs:
        dbid = norm_id(b.get("id"))
        db = (site.content.get("databases") or {}).get(dbid)
        if not db:
            continue
        dcfg = site.db_style(dbid, db)
        style = dcfg.get("style")
        if style == "projects":
            return projects_section(site, ctx, sid, heading, prose, dbid)
        if style == "groups":
            parts.append(groups_block(site, ctx, db, dcfg))
        elif style == "contact":
            return contact_section(site, ctx, sid, heading, prose, db, dcfg)
        else:
            parts.append(list_block(site, ctx, db, dcfg))
    return (f'<section class="wrap rows-section" id="{esc(sid)}"><div class="section-head"><h2>{heading}</h2></div>'
            f'{f"<div class=prose>{prose}</div>" if prose else ""}{"".join(parts)}</section>')


def projects_section(site, ctx, sid, heading, prose, dbid):
    projects = [p for p in site.projects if p.db == dbid]
    cats = []
    for p in projects:
        if p.category and p.category not in cats:
            cats.append(p.category)
    filters = ""
    if len(cats) > 1:
        buttons = [f'<button type="button" data-filter="" aria-pressed="true">{esc(site.label("all", "All"))}</button>']
        buttons += [f'<button type="button" data-filter="{esc(c)}" aria-pressed="false">{esc(c)}</button>' for c in cats]
        filters = f'<nav class="rail-filters" aria-label="Filter projects">{"".join(buttons)}</nav>'
    runs = []
    for p in projects:
        href = esc(ctx.href(p.path))
        meta = []
        if p.date:
            meta.append(f"<span>{esc(p.date)}</span>")
        if p.category:
            meta.append(f"<span>{esc(p.category)}</span>")
        if p.award:
            meta.append(f'<span class="award">{esc(strip_emoji(p.award))}</span>')
        frames = []
        for i, (src, cap) in enumerate(p.frames):
            klass = "frame"
            if p.cover and src == p.cover:
                # The 커버 picture fills its frame like a Notion gallery card (page images stay
                # whole). Posters (taller than wide) keep their top, where the event name is,
                # unless site.config.json sets "cover_position" for the project:
                # "top" | "center" | "bottom", optionally followed by " zoom" (10 % closer).
                info = ctx.media.get(src, {})
                tall = info.get("h", 0) > info.get("w", 1) * 1.02
                words = (p.cover_position or ("top" if tall else "center")).split()
                klass = "frame is-cover" + "".join(
                    f" pos-{w}" if w in ("top", "center", "bottom") else " zoom" if w == "zoom" else ""
                    for w in words)
            frames.append(f'<a class="{klass}" href="{href}" tabindex="-1">'
                          f'<span class="frame-img">{img_tag(src, ctx, alt=cap or p.title, lazy=True)}</span>'
                          f'<span class="frame-cap">{esc(cap)}</span></a>')
        frames_html = f'<div class="frames n{len(frames)}">{"".join(frames)}</div>' if frames else ""
        runs.append(f"""<article class="run" data-cat="{esc(p.category)}">
<div class="run-head">
<div><h3><a href="{href}">{esc(p.title)}</a></h3><p class="run-meta">{''.join(meta)}</p></div>
<div><p class="run-desc">{esc(p.summary)}</p><a class="run-link" href="{href}">{esc(site.label('view_project', 'View project'))} <span aria-hidden="true">→</span></a></div>
</div>
{frames_html}
</article>""")
    extra = f'<div class="prose">{prose}</div>' if prose else ""
    return f"""<section class="wrap sheet" id="{esc(sid)}">
<div class="rail"><h2>{heading}</h2>{filters}</div>
<div class="runs">{extra}{''.join(runs)}</div>
</section>"""


def _columns(db, dcfg, group):
    cols = (dcfg.get("columns") or {}).get(group)
    if cols:
        return cols
    names = []
    for r in db.get("rows", []):
        for name, p in (r.get("properties") or {}).items():
            if name not in names and p.get("type") in ("title", "rich_text", "select", "date", "url", "email"):
                names.append(name)
    title = next((n for r in db.get("rows", []) for n, p in (r.get("properties") or {}).items()
                  if p.get("type") == "title"), None)
    rest = [n for n in names if n not in (title, dcfg.get("group_by"))]
    return ([title] if title else []) + rest[:2]


def _cell(row, name, ctx):
    p = prop(row, name)
    if p.get("type") in ("title", "rich_text"):
        return rich(p.get(p["type"]), ctx)
    return esc(prop_text(row, name))


def groups_block(site, ctx, db, dcfg):
    group_prop = dcfg.get("group_by")
    rows = sorted_rows(db, dcfg)
    order = list(dcfg.get("order") or [])
    for r in rows:
        g = prop_text(r, group_prop)
        if g and g not in order:
            order.append(g)
    date_cols = set(dcfg.get("date_columns", []))
    out = []
    for g in order:
        members = [r for r in rows if prop_text(r, group_prop) == g and plain(title_rich(r)).strip()]
        if not members:
            continue
        cols = _columns(db, dcfg, g)
        lines = []
        for r in members:
            cells = []
            for i, c in enumerate(cols):
                val = _cell(r, c, ctx)
                klass = "r-main" if i == 0 else ("r-date" if c in date_cols else "r-sub")
                cells.append(f'<span class="{klass}">{val}</span>')
            lines.append(f'<div class="row cols{len(cols)}">{"".join(cells)}</div>')
        label = (dcfg.get("labels") or {}).get(g, g)
        out.append(f'<div class="group"><h3 class="group-label">{esc(label)}</h3>'
                   f'<div class="group-rows">{"".join(lines)}</div></div>')
    return "".join(out)


def list_block(site, ctx, db, dcfg):
    rows = [r for r in sorted_rows(db, dcfg) if plain(title_rich(r)).strip()]
    if not rows:
        return ""
    cols = _columns(db, dcfg, None)
    lines = []
    for r in rows:
        cells = [f'<span class="{"r-main" if i == 0 else "r-sub"}">{_cell(r, c, ctx)}</span>' for i, c in enumerate(cols)]
        lines.append(f'<div class="row cols{len(cols)}">{"".join(cells)}</div>')
    title = plain(db.get("title")).strip()
    label = f'<h3 class="group-label">{esc(title)}</h3>' if title and dcfg.get("show_title") else '<span></span>'
    return f'<div class="group">{label}<div class="group-rows">{"".join(lines)}</div></div>'


def _contact_link(value):
    v = value.strip()
    if re.fullmatch(r"[\w.+-]+@[\w-]+\.[\w.-]+", v):
        return f'<a class="big-link" href="&#109;&#97;&#105;&#108;&#116;&#111;&#58;{email_entities(v)}">{email_entities(v)}</a>'
    if re.match(r"https?://", v):
        shown = re.sub(r"^https?://(www\.)?", "", v).rstrip("/")
        return f'<a class="big-link" href="{esc(v)}" target="_blank" rel="noopener">{esc(shown)} ↗</a>'
    if re.fullmatch(r"\+?[\d\s()-]{7,}", v):
        return f'<a class="big-link" href="tel:{esc(re.sub(r"[^\d+]", "", v))}">{esc(v)}</a>'
    return f'<span class="big-link">{esc(v)}</span>'


def contact_section(site, ctx, sid, heading, prose, db, dcfg):
    group_prop = dcfg.get("group_by", "Type")
    value_props = dcfg.get("value", ["Contact details", "Description"])
    rows = sorted_rows(db, dcfg)
    contact_group = dcfg.get("contact_group", "Contact")
    contacts, groups = [], {}
    for r in rows:
        name = plain(title_rich(r)).strip()
        if not name:
            continue
        g = prop_text(r, group_prop)
        if g == contact_group:
            value = next((prop_text(r, v) for v in value_props if prop_text(r, v)), "")
            if value:
                contacts.append(f'<div class="contact-item"><p class="label">{esc(name)}</p>{_contact_link(value)}</div>')
        else:
            desc = next((prop_text(r, v) for v in reversed(value_props) if prop_text(r, v)), "")
            groups.setdefault(g, []).append(
                f'<li><strong>{esc(name)}</strong>{f"<span>{esc(desc)}</span>" if desc else ""}</li>')
    order = [g for g in (dcfg.get("order") or []) if g in groups] + [g for g in groups if g not in (dcfg.get("order") or [])]
    side = "".join(f'<div class="contact-group"><p class="label">{esc((dcfg.get("labels") or {}).get(g, g))}</p>'
                   f'<ul class="interests">{"".join(groups[g])}</ul></div>' for g in order)
    extra = f'<div class="prose">{prose}</div>' if prose else ""
    return f"""<section class="wrap contact" id="{esc(sid)}">
<h2>{heading}</h2>{extra}
<div class="contact-grid"><div class="contact-main">{''.join(contacts)}</div><div class="contact-side">{side}</div></div>
</section>"""


# =============================================================================== project pages
def build_project(site, p, i):
    ctx = site.ctx(2)
    home = ctx.href("")
    projects_anchor = next((anchor(t) for t, _, bl in site.sections
                            if any(norm_id(x.get("id")) == p.db for x in bl)), "")
    crumbs = (f'<nav class="crumbs" aria-label="Breadcrumb"><a href="{esc(home)}">{esc(site.label("home", "Home"))}</a>'
              f'<span aria-hidden="true">/</span><a href="{esc(home)}#{esc(projects_anchor)}">'
              f'{esc(site.label("projects", "Projects"))}</a><span aria-hidden="true">/</span>'
              f'<span aria-current="page">{esc(p.title)}</span></nav>')
    lead = f'<p class="lead">{rich(p.lead["paragraph"]["rich_text"], ctx)}</p>' if p.lead else ""
    context = " · ".join(x for x in (p.date, p.category) if x)
    facts = []
    if p.award:
        facts.append((site.label("award", "Award"), f'<span class="award">{esc(strip_emoji(p.award))}</span>'))
    if p.role:
        facts.append((site.label("role", "Role"), esc(p.role)))
    if p.tags:
        facts.append((site.label("stack", "Stack"), " · ".join(esc(t) for t in p.tags)))
    facts_html = "".join(f"<div><dt>{esc(k)}</dt><dd>{v}</dd></div>" for k, v in facts)
    hero = figure(p.hero, ctx, cls="project-hero") if p.hero else ""
    rest = render(p.intro_rest, ctx, heading_shift=1)
    jumps = "".join(f'<a href="#{esc(anchor(t))}">{esc(t)}</a>' for t, _, _ in p.sections if t)
    sections = []
    for t, hr, blocks in p.sections:
        body = render(blocks, ctx)
        sections.append(f'<section class="psec" id="{esc(anchor(t))}"><h2>{rich(hr, ctx)}</h2>'
                        f'<div class="psec-body">{body}</div></section>')
    prev_p = site.projects[i - 1] if i > 0 else None
    next_p = site.projects[i + 1] if i + 1 < len(site.projects) else None
    pager = []
    if prev_p:
        pager.append(f'<a class="pager-prev" href="{esc(ctx.href(prev_p.path))}"><span>{esc(site.label("previous", "Previous"))}</span>{esc(prev_p.title)}</a>')
    if next_p:
        pager.append(f'<a class="pager-next" href="{esc(ctx.href(next_p.path))}"><span>{esc(site.label("next", "Next project"))}</span>{esc(next_p.title)}</a>')
    body = f"""<article class="project">
<div class="wrap">
{crumbs}
<header class="project-intro">
<h1>{esc(p.title)}</h1>
{lead}
{f'<p class="project-context">{esc(context)}</p>' if context else ''}
</header>
{f'<dl class="facts">{facts_html}</dl>' if facts_html else ''}
</div>
{f'<div class="wrap">{hero}</div>' if hero else ''}
{f'<div class="wrap intro-rest"><div class="psec-body">{rest}</div></div>' if rest else ''}
{f'<nav class="jump wrap" aria-label="On this page"><p>{esc(site.label("on_this_page", "On this page"))}</p><div>{jumps}</div></nav>' if jumps else ''}
<div class="wrap">{''.join(sections)}</div>
{f'<nav class="pager wrap">{"".join(pager)}</nav>' if pager else ''}
</article>"""
    title = f"{p.title} — {site.brand}"
    return page_shell(site, 2, title, p.summary, body, "project-page", p.path)


def build_subpage(site, page, title):
    ctx = site.ctx(2)
    intro, sections = split_sections(page.get("blocks"))
    parts = [f'<div class="wrap"><header class="project-intro"><h1>{esc(title)}</h1></header>']
    if intro:
        parts.append(f'<div class="prose wide">{render(intro, ctx, heading_shift=1)}</div>')
    for t, hr, blocks in sections:
        parts.append(f'<section class="psec" id="{esc(anchor(t))}"><h2>{rich(hr, ctx)}</h2>'
                     f'<div class="psec-body">{render(blocks, ctx)}</div></section>')
    parts.append("</div>")
    return page_shell(site, 2, f"{title} — {site.brand}", title, f'<article class="project">{"".join(parts)}</article>', "sub-page")


def build_404(site):
    ctx = site.ctx(0)
    body = (f'<section class="wrap notfound"><h1>404</h1><p>{esc(site.label("not_found", "찾는 페이지가 없어요."))}</p>'
            f'<a class="button" href="{esc(ctx.href(""))}">{esc(site.label("home", "Home"))}</a></section>')
    return page_shell(site, 0, f"404 — {site.brand}", "", body, "notfound-page")


# =============================================================================== main
def main():
    global ASSET_VERSION
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--local", action="store_true", help="link to index.html files so dist/ opens from disk")
    ap.add_argument("--content", default=str(CONTENT / "notion.json"))
    ap.add_argument("--out", default=str(DIST))
    args = ap.parse_args()

    cfg = load_config()
    content_path = Path(args.content)
    if not content_path.exists():
        sys.exit("content/notion.json is missing: run scripts/sync.py first")
    content = json.loads(content_path.read_text(encoding="utf-8"))
    site = Site(cfg, content, args.local)

    h = hashlib.sha1()
    for f in sorted(ASSETS.rglob("*")):
        if f.is_file():
            h.update(f.read_bytes())
    ASSET_VERSION = h.hexdigest()[:8]

    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    (out / "media").mkdir(parents=True)
    shutil.copytree(ASSETS, out / "assets")

    def write(rel, html):
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(html, encoding="utf-8")

    write("index.html", build_home(site))
    for i, p in enumerate(site.projects):
        write(p.path + "index.html", build_project(site, p, i))
    for pid, page, slug, title in site.subpages:
        write(f"p/{slug}/index.html", build_subpage(site, page, title))
    write("404.html", build_404(site))

    used = set()
    for html_file in out.rglob("*.html"):
        used.update(re.findall(r"media/[0-9a-zA-Z_.-]+", html_file.read_text(encoding="utf-8")))
    media_dir = content_path.parent / "media"
    for rel in sorted(used):
        src = media_dir / Path(rel).name
        if src.exists():
            shutil.copy2(src, out / rel)
        else:
            print(f"warning: {rel} is referenced but missing from content/media")
    (out / ".nojekyll").write_text("", encoding="utf-8")

    url = (cfg.get("site") or {}).get("url", "").rstrip("/")
    if url:
        pages = [""] + [p.path for p in site.projects] + [f"p/{s}/" for _, _, s, _ in site.subpages]
        locs = "".join(f"<url><loc>{esc(url + '/' + pth)}</loc></url>" for pth in pages)
        write("sitemap.xml", f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{locs}</urlset>')
        write("robots.txt", f"User-agent: *\nAllow: /\nSitemap: {url}/sitemap.xml\n")

    total = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    print(f"Built {1 + len(site.projects) + len(site.subpages)} pages, {len(used)} media files, "
          f"{total / 1e6:.1f} MB -> {out}")


if __name__ == "__main__":
    main()
