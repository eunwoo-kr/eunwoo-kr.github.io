#!/usr/bin/env python3
"""Notion -> content/notion.json and content/media/.

Reads the page named in site.config.json ("notion_page_id"), every block on it, every
inline database on it (and each row's own page), and any sub-page. Every image, video
and file is downloaded, because Notion's file links expire after an hour.

The token comes from the NOTION_TOKEN environment variable or from a .env file next to
site.config.json. Signed file links are never printed and never written to disk.

If anything fails, nothing is written and the exit code is 1, so the site that is
already online stays as it was."""

import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CONTENT, ROOT, load_config, norm_id, plain, walk_blocks  # noqa: E402
from notion_api import USER_AGENT, Notion, NotionError, ssl_context  # noqa: E402

MEDIA_BLOCKS = ("image", "video", "audio", "file", "pdf")
DIRECT_MEDIA = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".avif",
                ".mp4", ".webm", ".mov", ".m4v", ".mp3", ".m4a", ".wav", ".pdf"}
RESIZABLE = {".png", ".jpg", ".jpeg", ".webp"}
MAX_IMAGE_WIDTH = 2000
TYPE_EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp",
            "image/svg+xml": ".svg", "video/mp4": ".mp4", "video/webm": ".webm",
            "video/quicktime": ".mov", "application/pdf": ".pdf", "audio/mpeg": ".mp3"}


def read_token():
    token = os.environ.get("NOTION_TOKEN", "").strip()
    env = ROOT / ".env"
    if not token and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "NOTION_TOKEN":
                token = value.strip().strip("'\"")
    return token


# --------------------------------------------------------------------------- media
class Media:
    """Downloads each file once into content/media/<hash><ext>.

    The name is a hash of the file's stable address (for Notion-hosted files, the path
    without the signature), so unchanged files keep the same name between syncs."""

    def __init__(self, folder):
        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=True)
        self.ctx = ssl_context()
        self.used = {}
        self.fetched = 0

    def get(self, url, hosted, name_hint=""):
        parts = urllib.parse.urlsplit(url)
        identity = parts.netloc + parts.path if hosted else url
        key = hashlib.sha1(identity.encode("utf-8")).hexdigest()[:16]
        ext = _ext(urllib.parse.unquote(parts.path)) or _ext(name_hint)
        existing = next((p for p in self.folder.glob(key + ".*") if not p.name.endswith(".part")), None)
        if existing is None:
            existing = self._download(url, key, ext)
        rel = "media/" + existing.name
        if rel not in self.used:
            make_poster(existing)  # also for a file kept from an earlier run
            self.used[rel] = _describe(existing)
        return rel

    def _download(self, url, key, ext):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        part = self.folder / (key + ".part")
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=180, context=self.ctx) as r, open(part, "wb") as f:
                    shutil.copyfileobj(r, f)
                    ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                break
            except Exception as e:  # network hiccup: retry, then give up without leaking the URL
                if attempt == 3:
                    part.unlink(missing_ok=True)
                    raise NotionError(f"could not download a media file ({type(e).__name__})") from None
                time.sleep(2 ** attempt)
        dest = self.folder / (key + (ext or TYPE_EXT.get(ctype, "")))
        part.replace(dest)
        dest = optimize(dest)
        dest = web_video(dest)
        self.fetched += 1
        print(f"  media  {dest.name}  {dest.stat().st_size / 1e6:.1f} MB")
        return dest

    def prune(self):
        keep = {Path(p).name for p in self.used}
        keep |= {Path(i["poster"]).name for i in self.used.values() if i.get("poster")}
        for p in self.folder.iterdir():
            if p.is_file() and p.name not in keep:
                p.unlink()


def _ext(name):
    suffix = Path(name or "").suffix.lower()
    return suffix if 1 < len(suffix) <= 6 else ""


PRIVATE_INFO = ("exif", "xmp", "XML:com.adobe.xmp", "comment")


def _has_private_info(im):
    """Phone photos carry EXIF (where and when, which phone) that must not reach the web."""
    return (any(im.info.get(k) for k in PRIVATE_INFO) or bool(getattr(im, "text", None))
            or len(im.getexif()) > 0)


def optimize(path):
    """With Pillow installed: scale images wider than MAX_IMAGE_WIDTH down, store PNG/JPEG
    as WebP when that is clearly smaller, and always drop EXIF/XMP (GPS position, camera,
    time). Returns the path of the file that was kept."""
    if path.suffix not in RESIZABLE:
        return path
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return path
    try:
        with Image.open(path) as src:
            if getattr(src, "is_animated", False):
                return path
            private = _has_private_info(src)
            im = ImageOps.exif_transpose(src)
            for key in PRIVATE_INFO:
                im.info.pop(key, None)
            resized = im.width > MAX_IMAGE_WIDTH
            if resized:
                im = im.copy()
                im.thumbnail((MAX_IMAGE_WIDTH, MAX_IMAGE_WIDTH * 8), Image.LANCZOS)
            if im.mode not in ("RGB", "RGBA"):
                im = im.convert("RGBA" if "transparency" in im.info or "A" in im.getbands() else "RGB")
            if path.suffix == ".webp":
                if resized or private:
                    im.save(path, "WEBP", quality=86, method=6, exif=b"")
                return path
            webp = path.with_suffix(".webp")
            im.save(webp, "WEBP", quality=86, method=6, exif=b"")
            if webp.stat().st_size < path.stat().st_size * 0.9:
                path.unlink()
                return webp
            webp.unlink()
            if resized or private:
                if path.suffix == ".png":
                    im.save(path, "PNG", optimize=True)
                else:
                    im.convert("RGB").save(path, "JPEG", quality=90, progressive=True, exif=b"")
            return path
    except Exception as e:
        print(f"  note: kept {path.name} as it was ({type(e).__name__})")
        return path


VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm"}
# Which moment of a video becomes its still picture: {"<media file name without extension>": seconds}.
# Filled from "poster_at" in site.config.json; videos it does not list use 0.5 s.
POSTER_AT = {}


def _probe(path):
    """(codec, width, height) of the first video stream, or None without ffprobe."""
    if not shutil.which("ffprobe"):
        return None
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=codec_name,width,height:stream_side_data=rotation", "-of", "json", str(path)],
                             capture_output=True, text=True, timeout=60, check=True).stdout
        s = (json.loads(out).get("streams") or [{}])[0]
        w, h = int(s.get("width") or 0), int(s.get("height") or 0)
        rot = next((abs(int(d.get("rotation", 0))) for d in s.get("side_data_list") or [] if "rotation" in d), 0)
        if rot in (90, 270):
            w, h = h, w
        return s.get("codec_name", ""), w, h
    except (subprocess.SubprocessError, ValueError, OSError):
        return None


def _strip_video_metadata(path):
    """Copy the picture and sound into a new file without metadata (place, time, phone model)
    and without extra data tracks. Nothing is re-encoded, so quality stays the same."""
    tmp = path.with_name(path.stem + "-clean" + path.suffix)
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(path), "-map", "0:v:0", "-map", "0:a:0?",
           "-c", "copy", "-map_metadata", "-1", "-map_chapters", "-1"]
    if path.suffix == ".mp4":
        cmd += ["-movflags", "+faststart"]
    try:
        subprocess.run(cmd + [str(tmp)], check=True, timeout=600, capture_output=True)
        tmp.replace(path)
    except (subprocess.SubprocessError, OSError) as e:
        tmp.unlink(missing_ok=True)
        print(f"  WARNING: could not remove metadata from {path.name} ({type(e).__name__})")
    return path


def web_video(path):
    """Browsers other than Safari often cannot play HEVC (iPhone) video: with ffmpeg
    installed, re-encode such files as H.264 MP4 and save a poster frame."""
    if path.suffix not in VIDEO_EXT or not shutil.which("ffmpeg"):
        return path
    probe = _probe(path)
    if not probe:
        return path
    codec = probe[0]
    target = path.with_suffix(".mp4")
    if (codec == "h264" and path.suffix == ".mp4") or (codec in ("vp8", "vp9", "av1") and path.suffix == ".webm"):
        path = _strip_video_metadata(path)
    else:
        tmp = path.with_name(path.stem + "-h264.mp4")
        # -map_metadata -1: phones store where and when a video was shot; leave all of it out.
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(path), "-map", "0:v:0", "-map", "0:a:0?",
               "-map_metadata", "-1", "-map_chapters", "-1",
               "-c:v", "libx264", "-preset", "medium", "-crf", "22", "-pix_fmt", "yuv420p",
               "-vf", "scale='min(1920,iw)':-2", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
               str(tmp)]
        try:
            subprocess.run(cmd, check=True, timeout=1800, capture_output=True)
            path.unlink()
            tmp.replace(target)
            path = target
            print(f"  video  {target.name}: {codec} -> h264")
        except (subprocess.SubprocessError, OSError) as e:
            tmp.unlink(missing_ok=True)
            print(f"  note: could not convert {path.name} ({type(e).__name__}); kept the original")
    make_poster(path)
    return path


def _poster_for(path):
    """(file, seconds): where a video's still picture is kept and which moment it shows.
    A moment set in "poster_at" gets its own file name, so changing it makes a new picture."""
    at = POSTER_AT.get(path.stem)
    if at is None:
        return path.with_name(path.stem + "-poster.jpg"), 0.5
    return path.with_name(f"{path.stem}-poster-{str(at).replace('.', '_')}s.jpg"), at


def make_poster(path):
    if path.suffix not in VIDEO_EXT or not shutil.which("ffmpeg"):
        return
    poster, at = _poster_for(path)
    if poster.exists():
        return
    try:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(at), "-i", str(path), "-frames:v", "1",
                        "-vf", "scale='min(1600,iw)':-2", "-q:v", "3", str(poster)],
                       check=True, timeout=120, capture_output=True)
    except (subprocess.SubprocessError, OSError):
        poster.unlink(missing_ok=True)


def _describe(path):
    info = {"bytes": path.stat().st_size}
    if path.suffix in VIDEO_EXT:
        probe = _probe(path)
        if probe and probe[1]:
            info["w"], info["h"] = probe[1], probe[2]
        poster = _poster_for(path)[0]
        if poster.exists():
            info["poster"] = "media/" + poster.name
        return info
    size = image_size(path)
    if size:
        info["w"], info["h"] = size
    return info


def image_size(path):
    """(width, height) from the file header, for PNG, GIF, JPEG, WebP and SVG."""
    try:
        with open(path, "rb") as f:
            head = f.read(64 * 1024)
    except OSError:
        return None
    try:
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", head[16:24])
        if head[:6] in (b"GIF87a", b"GIF89a"):
            return struct.unpack("<HH", head[6:10])
        if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            chunk = head[12:16]
            if chunk == b"VP8X":
                w = int.from_bytes(head[24:27], "little") + 1
                h = int.from_bytes(head[27:30], "little") + 1
                return w, h
            if chunk == b"VP8 ":
                w, h = struct.unpack("<HH", head[26:30])
                return w & 0x3FFF, h & 0x3FFF
            if chunk == b"VP8L":
                b = head[21:25]
                w = 1 + (((b[1] & 0x3F) << 8) | b[0])
                h = 1 + (((b[3] & 0x0F) << 10) | (b[2] << 2) | ((b[1] & 0xC0) >> 6))
                return w, h
        if head[:2] == b"\xff\xd8":
            i = 2
            while i + 9 < len(head):
                if head[i] != 0xFF:
                    i += 1
                    continue
                marker = head[i + 1]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", head[i + 5:i + 9])
                    return w, h
                i += 2 + struct.unpack(">H", head[i + 2:i + 4])[0]
        if path.suffix == ".svg":
            import re
            text = head.decode("utf-8", "ignore")
            tag = re.search(r"<svg\b[^>]*>", text)
            if tag:
                attrs = dict(re.findall(r'(\w+)="([^"]*)"', tag.group(0)))
                box = attrs.get("viewBox", "").replace(",", " ").split()
                if len(box) == 4:
                    return round(float(box[2])), round(float(box[3]))
                w, h = attrs.get("width", ""), attrs.get("height", "")
                if w.replace(".", "").isdigit() and h.replace(".", "").isdigit():
                    return round(float(w)), round(float(h))
    except (struct.error, ValueError, IndexError):
        return None
    return None


def localize_file(obj, media, name_hint=""):
    """Swap a Notion file object's address for a downloaded copy ('local')."""
    kind = obj.get("type")
    if kind not in ("file", "external", "file_upload"):
        return
    inner = obj.get(kind) or {}
    url = inner.get("url")
    if not url:
        return
    hosted = kind != "external"
    if not hosted and _ext(urllib.parse.urlsplit(url).path) not in DIRECT_MEDIA:
        return  # e.g. a YouTube link: the site embeds it instead of copying it
    obj["local"] = media.get(url, hosted, name_hint or obj.get("name", ""))
    if hosted:
        inner["url"] = ""  # signed and short-lived: never stored
        inner.pop("expiry_time", None)


def localize_page(page, media):
    if page.get("cover"):
        localize_file(page["cover"], media)
    if (page.get("icon") or {}).get("type") in ("file", "external", "file_upload"):
        localize_file(page["icon"], media)
    for prop in (page.get("properties") or {}).values():
        if prop.get("type") == "files":
            for item in prop.get("files") or []:
                localize_file(item, media, item.get("name", ""))
    for block in walk_blocks(page.get("blocks")):
        kind = block.get("type")
        if kind in MEDIA_BLOCKS:
            localize_file(block[kind], media, plain((block[kind] or {}).get("caption")))


# --------------------------------------------------------------------------- main
def sync():
    cfg = load_config()
    for name, seconds in (cfg.get("poster_at") or {}).items():
        try:
            POSTER_AT[str(name)] = float(seconds)
        except (TypeError, ValueError):
            print(f"  note: poster_at for {name} is not a number; ignored")
    root_id = norm_id(cfg.get("notion_page_id"))
    if not root_id:
        raise NotionError("site.config.json: notion_page_id is missing")
    api = Notion(read_token())

    print("Reading the main page …")
    root = api.page(root_id)
    root["blocks"] = api.block_tree(root_id)

    databases, pages, seen_pages = {}, {}, {root_id}

    def collect(blocks, depth):
        for block in walk_blocks(blocks):
            kind = block.get("type")
            bid = norm_id(block.get("id"))
            if kind == "child_database" and bid not in databases:
                print(f"Reading database: {block['child_database'].get('title') or bid}")
                db, rows = api.database_rows(block["id"])
                rows = [r for r in rows if not r.get("in_trash") and not r.get("archived")]
                for row in rows:
                    row["blocks"] = api.block_tree(row["id"])
                    seen_pages.add(norm_id(row["id"]))
                databases[bid] = {"id": bid, "title": db.get("title") or [], "rows": rows}
                if depth < 2:
                    for row in rows:
                        collect(row["blocks"], depth + 1)
            elif kind == "child_page" and bid not in seen_pages and depth < 2:
                seen_pages.add(bid)
                print(f"Reading sub-page: {block['child_page'].get('title') or bid}")
                sub = api.page(block["id"])
                sub["blocks"] = api.block_tree(block["id"])
                pages[bid] = sub
                collect(sub["blocks"], depth + 1)

    collect(root["blocks"], 0)

    print("Downloading images and videos …")
    media = Media(CONTENT / "media")
    localize_page(root, media)
    for db in databases.values():
        for row in db["rows"]:
            localize_page(row, media)
    for sub in pages.values():
        localize_page(sub, media)

    content = {
        "synced_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "notion-api",
        "root": root,
        "databases": databases,
        "pages": pages,
        "media": media.used,
    }
    CONTENT.mkdir(parents=True, exist_ok=True)
    tmp = CONTENT / "notion.json.part"
    tmp.write_text(json.dumps(content, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(CONTENT / "notion.json")
    media.prune()
    rows = sum(len(d["rows"]) for d in databases.values())
    print(f"Done: {len(databases)} databases, {rows} rows, {len(pages)} sub-pages, "
          f"{len(media.used)} media files ({media.fetched} new), {api.calls} API calls.")


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)  # show progress live in logs, too
    try:
        sync()
    except NotionError as e:
        print(f"Sync failed: {e}", file=sys.stderr)
        msg = str(e)
        if "401" in msg or "unauthorized" in msg:
            print("-> The token is wrong or was revoked. Make a new one at "
                  "https://www.notion.so/profile/integrations", file=sys.stderr)
        elif "404" in msg or "object_not_found" in msg:
            print("-> The integration cannot see the page. In Notion, open the page, "
                  "click ••• → Connections, and add your integration.", file=sys.stderr)
        sys.exit(1)
