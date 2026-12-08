"""Notion blocks and rich text -> HTML.

Covers the block types a portfolio page uses; anything unknown is skipped quietly so a
new Notion feature never breaks the build."""

import re
import urllib.parse

from common import anchor, esc, norm_id, plain, safe_url

COLORS = {"gray", "brown", "orange", "yellow", "green", "blue", "purple", "pink", "red"}


class Ctx:
    """What the renderer needs to know about the page being written."""

    def __init__(self, prefix, media, links, local=False):
        self.prefix = prefix      # '' at the top level, '../../' two folders down
        self.media = media        # {'media/x.png': {'w':…, 'h':…}}
        self.links = links        # {notion id: site path ('projects/x/')}
        self.local = local        # link to …/index.html so the files open from disk

    def href(self, path):
        if self.local and (path == "" or path.endswith("/")):
            path += "index.html"
        return self.prefix + path

    def asset(self, rel):
        return self.prefix + rel

    def resolve(self, url):
        """Links to Notion pages that are on the site point to the site instead."""
        if not url:
            return ""
        if url.startswith("/") and norm_id(url):
            url = "https://www.notion.so" + url
        nid = norm_id(url) if ("notion.so" in url or "notion.site" in url or "notion.com" in url) else ""
        if nid and nid in self.links:
            frag = urllib.parse.urlsplit(url).fragment
            target = self.href(self.links[nid])
            return target + ("#" + frag if frag else "")
        if nid:
            return ""  # a private Notion page: keep the words, drop the dead link
        return safe_url(url)


# --------------------------------------------------------------------------- rich text
def rich(items, ctx, drop_bold=False):
    out = []
    for t in items or []:
        a = t.get("annotations") or {}
        if t.get("type") == "equation":
            s = f'<code class="math">{esc((t.get("equation") or {}).get("expression", ""))}</code>'
        elif t.get("type") == "mention":
            s = _mention(t, ctx)
        else:
            s = esc(t.get("plain_text", (t.get("text") or {}).get("content", ""))).replace("\n", "<br>")
        if not s:
            continue
        if a.get("code"):
            s = f"<code>{s}</code>"
        if a.get("bold") and not drop_bold:
            s = f"<strong>{s}</strong>"
        if a.get("italic"):
            s = f"<em>{s}</em>"
        if a.get("strikethrough"):
            s = f"<s>{s}</s>"
        if a.get("underline"):
            s = f"<u>{s}</u>"
        color = a.get("color", "default")
        if color and color != "default":
            base = color.replace("_background", "")
            if base in COLORS:
                kind = "bg" if color.endswith("_background") else "fg"
                s = f'<span class="{kind}-{base}">{s}</span>'
        href = t.get("href") or ((t.get("text") or {}).get("link") or {}).get("url")
        if href and t.get("type") != "mention":
            target = ctx.resolve(href)
            if target:
                external = target.startswith(("http://", "https://"))
                extra = ' target="_blank" rel="noopener"' if external else ""
                s = f'<a href="{esc(target)}"{extra}>{s}</a>'
        out.append(s)
    return "".join(out)


def _mention(t, ctx):
    m = t.get("mention") or {}
    text = esc(t.get("plain_text", ""))
    kind = m.get("type")
    if kind in ("page", "database"):
        nid = norm_id((m.get(kind) or {}).get("id"))
        if nid in ctx.links:
            return f'<a href="{esc(ctx.href(ctx.links[nid]))}">{text}</a>'
        return text
    if kind == "link_preview":
        url = safe_url((m.get("link_preview") or {}).get("url", ""))
        if not url:
            return text
        return f'<a href="{esc(url)}" target="_blank" rel="noopener">{text or esc(url)}</a>'
    return text


def all_bold(items):
    texts = [t for t in items or [] if t.get("plain_text", "").strip()]
    return bool(texts) and all((t.get("annotations") or {}).get("bold") for t in texts)


# --------------------------------------------------------------------------- media
def media_src(obj):
    """Local copy if sync downloaded one, else the external address (YouTube etc.)."""
    if not obj:
        return ""
    if obj.get("local"):
        return obj["local"]
    if obj.get("type") == "external":
        return safe_url((obj.get("external") or {}).get("url", ""))
    return ""


def img_tag(src_rel, ctx, alt="", cls="", lazy=True, sizes=None):
    info = ctx.media.get(src_rel, {})
    dims = f' width="{info["w"]}" height="{info["h"]}"' if info.get("w") else ""
    src = ctx.asset(src_rel) if src_rel.startswith("media/") else src_rel
    load = ' loading="lazy"' if lazy else ' fetchpriority="high"'
    klass = f' class="{cls}"' if cls else ""
    return f'<img src="{esc(src)}" alt="{esc(alt)}"{dims}{load} decoding="async"{klass}>'


def _youtube(url):
    m = re.search(r"(?:youtube\.com/(?:watch\?v=|embed/|shorts/)|youtu\.be/)([\w-]{6,})", url or "")
    return m.group(1) if m else ""


def _vimeo(url):
    m = re.search(r"vimeo\.com/(?:video/)?(\d+)", url or "")
    return m.group(1) if m else ""


def figure(block, ctx, cls="media"):
    kind = block["type"]
    obj = block.get(kind) or {}
    caption_html = rich(obj.get("caption"), ctx)
    caption_txt = plain(obj.get("caption"))
    src = media_src(obj)
    if not src:
        return ""
    cap = f"<figcaption>{caption_html}</figcaption>" if caption_html else ""
    if kind == "image":
        body = img_tag(src, ctx, alt=caption_txt)
    elif kind == "video":
        yt, vm = _youtube(src), _vimeo(src)
        if yt:
            body = (f'<div class="embed"><iframe src="https://www.youtube-nocookie.com/embed/{esc(yt)}" '
                    f'title="{esc(caption_txt or "video")}" loading="lazy" allowfullscreen '
                    f'allow="accelerometer; encrypted-media; gyroscope; picture-in-picture"></iframe></div>')
        elif vm:
            body = (f'<div class="embed"><iframe src="https://player.vimeo.com/video/{esc(vm)}" '
                    f'title="{esc(caption_txt or "video")}" loading="lazy" allowfullscreen></iframe></div>')
        elif src.startswith("media/") or re.search(r"\.(mp4|webm|mov|m4v)(\?|$)", src, re.I):
            url = ctx.asset(src) if src.startswith("media/") else src
            info = ctx.media.get(src, {})
            extra = f' width="{info["w"]}" height="{info["h"]}"' if info.get("w") else ""
            if info.get("poster"):
                extra += f' poster="{esc(ctx.asset(info["poster"]))}"'
            body = f'<video src="{esc(url)}" controls playsinline preload="metadata"{extra}></video>'
        else:
            body = f'<p><a href="{esc(src)}" target="_blank" rel="noopener">{esc(caption_txt or src)}</a></p>'
    elif kind == "audio":
        url = ctx.asset(src) if src.startswith("media/") else src
        body = f'<audio src="{esc(url)}" controls preload="none"></audio>'
    else:  # file, pdf
        url = ctx.asset(src) if src.startswith("media/") else src
        name = obj.get("name") or caption_txt or "파일"
        return f'<p class="file-link"><a href="{esc(url)}" target="_blank" rel="noopener">{esc(name)} ↗</a></p>'
    return f'<figure class="{cls} {kind}">{body}{cap}</figure>'


# --------------------------------------------------------------------------- blocks
LIST_TAGS = {"bulleted_list_item": "ul", "numbered_list_item": "ol", "to_do": "ul"}


def render(blocks, ctx, heading_shift=0):
    """Render a list of sibling blocks; neighbouring list items share one <ul>/<ol>."""
    html, i, blocks = [], 0, blocks or []
    while i < len(blocks):
        kind = blocks[i].get("type")
        if kind in LIST_TAGS:
            items = []
            while i < len(blocks) and blocks[i].get("type") == kind:
                items.append(_list_item(blocks[i], ctx, heading_shift))
                i += 1
            tag = LIST_TAGS[kind]
            klass = ' class="todo"' if kind == "to_do" else ""
            html.append(f"<{tag}{klass}>{''.join(items)}</{tag}>")
            continue
        html.append(block(blocks[i], ctx, heading_shift))
        i += 1
    return "\n".join(h for h in html if h)


def _list_item(b, ctx, shift):
    kind = b["type"]
    obj = b.get(kind) or {}
    text = rich(obj.get("rich_text"), ctx)
    if kind == "to_do":
        mark = "☑" if obj.get("checked") else "☐"
        text = f'<span class="check" aria-hidden="true">{mark}</span> {text}'
    kids = render(b.get("children"), ctx, shift) if b.get("children") else ""
    return f"<li>{text}{kids}</li>"


def block(b, ctx, shift=0):
    kind = b.get("type")
    obj = b.get(kind) or {}
    kids = b.get("children") or []
    if kind == "paragraph":
        text = rich(obj.get("rich_text"), ctx)
        inner = render(kids, ctx, shift) if kids else ""
        if not text and not inner:
            return ""
        return (f"<p>{text}</p>" if text else "") + (f'<div class="indent">{inner}</div>' if inner else "")
    if kind in ("heading_1", "heading_2", "heading_3", "heading_4"):
        level = min(6, int(kind[-1]) + shift)
        text = rich(obj.get("rich_text"), ctx)
        hid = anchor(plain(obj.get("rich_text")))
        if obj.get("is_toggleable"):
            return (f'<details class="toggle heading"><summary><h{level} id="{esc(hid)}">{text}</h{level}></summary>'
                    f'<div class="toggle-body">{render(kids, ctx, shift)}</div></details>')
        return f'<h{level} id="{esc(hid)}">{text}</h{level}>'
    if kind == "toggle":
        return (f'<details class="toggle"><summary>{rich(obj.get("rich_text"), ctx)}</summary>'
                f'<div class="toggle-body">{render(kids, ctx, shift)}</div></details>')
    if kind == "quote":
        inner = render(kids, ctx, shift) if kids else ""
        return f"<blockquote><p>{rich(obj.get('rich_text'), ctx)}</p>{inner}</blockquote>"
    if kind == "callout":
        icon = obj.get("icon") or {}
        mark = esc(icon.get("emoji", "")) if icon.get("type") == "emoji" else ""
        icon_html = f'<span class="callout-icon" aria-hidden="true">{mark}</span>' if mark else ""
        inner = render(kids, ctx, shift) if kids else ""
        return (f'<aside class="callout">{icon_html}<div><p>{rich(obj.get("rich_text"), ctx)}</p>'
                f"{inner}</div></aside>")
    if kind == "code":
        lang = esc(obj.get("language", ""))
        code = esc(plain(obj.get("rich_text")))
        cap = rich(obj.get("caption"), ctx)
        cap_html = f"<figcaption>{cap}</figcaption>" if cap else ""
        return f'<figure class="code"><pre><code data-lang="{lang}">{code}</code></pre>{cap_html}</figure>'
    if kind == "equation":
        return f'<pre class="math">{esc(obj.get("expression", ""))}</pre>'
    if kind in ("image", "video", "audio", "file", "pdf"):
        return figure(b, ctx)
    if kind in ("bookmark", "embed", "link_preview"):
        url = safe_url(obj.get("url", ""))
        yt = _youtube(url)
        if yt:
            return (f'<figure class="media video"><div class="embed"><iframe '
                    f'src="https://www.youtube-nocookie.com/embed/{esc(yt)}" loading="lazy" allowfullscreen '
                    f'title="video"></iframe></div></figure>')
        cap = rich(obj.get("caption"), ctx) or esc(re.sub(r"^https?://(www\.)?", "", url).rstrip("/"))
        return f'<p class="bookmark"><a href="{esc(url)}" target="_blank" rel="noopener">{cap} ↗</a></p>' if url else ""
    if kind == "divider":
        return "<hr>"
    if kind == "column_list":
        cols = [f'<div class="column">{render(c.get("children"), ctx, shift)}</div>' for c in kids]
        return f'<div class="columns" style="--cols:{max(1, len(cols))}">{"".join(cols)}</div>'
    if kind == "column":
        return render(kids, ctx, shift)
    if kind == "table":
        return _table(b, ctx)
    if kind == "synced_block":
        return render(kids, ctx, shift)
    if kind == "child_page":
        nid = norm_id(b.get("id"))
        title = esc(obj.get("title", ""))
        if nid in ctx.links:
            return f'<p class="page-link"><a href="{esc(ctx.href(ctx.links[nid]))}">{title} →</a></p>'
        return ""
    if kind == "link_to_page":
        nid = norm_id(obj.get("page_id") or obj.get("database_id"))
        if nid in ctx.links:
            return f'<p class="page-link"><a href="{esc(ctx.href(ctx.links[nid]))}">→</a></p>'
        return ""
    return ""  # table_of_contents, breadcrumb, child_database (handled by the page), unsupported


def _table(b, ctx):
    obj = b.get("table") or {}
    rows = b.get("children") or []
    head_row = obj.get("has_column_header")
    head_col = obj.get("has_row_header")
    out = []
    for r_i, row in enumerate(rows):
        cells = (row.get("table_row") or {}).get("cells") or []
        tds = []
        for c_i, cell in enumerate(cells):
            tag = "th" if (head_row and r_i == 0) or (head_col and c_i == 0) else "td"
            tds.append(f"<{tag}>{rich(cell, ctx)}</{tag}>")
        out.append(f"<tr>{''.join(tds)}</tr>")
    if head_row and out:
        return f'<div class="table"><table><thead>{out[0]}</thead><tbody>{"".join(out[1:])}</tbody></table></div>'
    return f'<div class="table"><table><tbody>{"".join(out)}</tbody></table></div>'
