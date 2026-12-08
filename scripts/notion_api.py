"""A small client for Notion's official REST API (https://developers.notion.com), stdlib only.

Only reads. Waits between calls to stay under Notion's limit of about three requests a
second, and retries on 429 / 5xx / network errors."""

import json
import os
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

# Try IPv4 addresses before IPv6 ones. On networks whose IPv6 route is broken, Python
# (unlike browsers) waits out the full timeout on every IPv6 address before trying IPv4,
# so each request took minutes. The order within each family is kept.
_getaddrinfo = socket.getaddrinfo


def _ipv4_first(*args, **kwargs):
    return sorted(_getaddrinfo(*args, **kwargs), key=lambda info: info[0] != socket.AF_INET)


socket.getaddrinfo = _ipv4_first

API_BASE = os.environ.get("NOTION_API_BASE", "https://api.notion.com/v1")
VERSION_DATA_SOURCES = "2025-09-03"  # databases hold data sources
VERSION_LEGACY = "2022-06-28"        # databases are queried directly
USER_AGENT = "notion-site-builder/1.0"


class NotionError(Exception):
    pass


def ssl_context():
    """macOS Pythons from python.org / MacPorts may ship without CA certificates."""
    for cafile in (os.environ.get("SSL_CERT_FILE"), "/etc/ssl/cert.pem"):
        if cafile and os.path.exists(cafile):
            try:
                return ssl.create_default_context(cafile=cafile)
            except (ssl.SSLError, OSError):
                pass
    return ssl.create_default_context()


class Notion:
    def __init__(self, token, min_interval=0.35):
        if not token:
            raise NotionError("NOTION_TOKEN is empty")
        self.token = token
        self.min_interval = min_interval
        self.calls = 0
        self._last = 0.0
        self._ctx = ssl_context()

    # -- transport -------------------------------------------------------------------
    def request(self, method, path, body=None, version=VERSION_DATA_SOURCES):
        url = API_BASE + path
        data = json.dumps(body).encode("utf-8") if body is not None else None
        last_error = None
        for attempt in range(6):
            pause = self.min_interval - (time.monotonic() - self._last)
            if pause > 0:
                time.sleep(pause)
            req = urllib.request.Request(url, data=data, method=method, headers={
                "Authorization": "Bearer " + self.token,
                "Notion-Version": version,
                "Content-Type": "application/json",
                "User-Agent": USER_AGENT,
            })
            self._last = time.monotonic()
            self.calls += 1
            try:
                with urllib.request.urlopen(req, timeout=60, context=self._ctx) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                detail = _error_detail(e)
                if e.code == 429 or e.code >= 500:
                    last_error = f"HTTP {e.code} {detail}"
                    retry_after = e.headers.get("Retry-After")
                    time.sleep(min(float(retry_after) if retry_after else 2 ** attempt, 30))
                    continue
                raise NotionError(f"{method} {path} -> HTTP {e.code} {detail}") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                last_error = str(e)
                time.sleep(2 ** attempt)
        raise NotionError(f"{method} {path} failed after retries: {last_error}")

    def paginate(self, method, path, body=None, version=VERSION_DATA_SOURCES):
        results, cursor = [], None
        while True:
            if method == "GET":
                query = {"page_size": 100}
                if cursor:
                    query["start_cursor"] = cursor
                sep = "&" if "?" in path else "?"
                page = self.request("GET", path + sep + urllib.parse.urlencode(query), version=version)
            else:
                payload = dict(body or {}, page_size=100)
                if cursor:
                    payload["start_cursor"] = cursor
                page = self.request("POST", path, payload, version=version)
            results.extend(page.get("results") or [])
            if not page.get("has_more") or not page.get("next_cursor"):
                return results
            cursor = page["next_cursor"]

    # -- objects ---------------------------------------------------------------------
    def page(self, page_id):
        return self.request("GET", f"/pages/{page_id}")

    def children(self, block_id):
        return self.paginate("GET", f"/blocks/{block_id}/children")

    def block_tree(self, block_id, depth=0):
        """All blocks under a page or block, children nested under block['children'].

        Pages and databases inside the tree are left for the caller (they are separate
        documents), and synced-block copies are filled from their original."""
        blocks = self.children(block_id)
        for b in blocks:
            kind = b.get("type")
            if kind in ("child_page", "child_database") or depth >= 12:
                continue
            source = b["id"]
            if kind == "synced_block":
                origin = ((b.get("synced_block") or {}).get("synced_from") or {}).get("block_id")
                if origin:
                    source = origin
            if b.get("has_children") or source != b["id"]:
                b["children"] = self.block_tree(source, depth + 1)
        return blocks

    def database_rows(self, database_id):
        """(database object, rows) for a database, on either generation of the API."""
        try:
            db = self.request("GET", f"/databases/{database_id}", version=VERSION_DATA_SOURCES)
        except NotionError:
            db = None
        if db and db.get("data_sources"):
            rows = []
            for source in db["data_sources"]:
                rows += self.paginate("POST", f"/data_sources/{source['id']}/query", {},
                                      version=VERSION_DATA_SOURCES)
            return db, rows
        db = self.request("GET", f"/databases/{database_id}", version=VERSION_LEGACY)
        rows = self.paginate("POST", f"/databases/{database_id}/query", {}, version=VERSION_LEGACY)
        return db, rows


def _error_detail(err):
    try:
        payload = json.loads(err.read().decode("utf-8", "replace"))
        return f"{payload.get('code', '')}: {payload.get('message', '')}".strip(": ")
    except Exception:
        return ""
