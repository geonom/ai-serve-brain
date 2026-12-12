"""Where the brain's files live: a Nextcloud folder (WebDAV, with an app password) or a folder on this computer (for
example one the Nextcloud desktop app syncs). Tests: tests/test_store.py (a stand-in WebDAV server on loopback).

Every change is "read, change, write back only if nobody changed it meanwhile" (ETag + If-Match; a new file with
If-None-Match: *), so an agent never overwrites what the owner just typed in Nextcloud. Nothing here deletes, moves
or renames anything."""
from __future__ import annotations

import asyncio
import hashlib
import os
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote, unquote, urlparse

import httpx

MAX_FILE = 2 * 1024 * 1024
MAX_FILES = 5000
MAX_DEPTH = 6


class Conflict(Exception):
    """Someone changed (or made) the file since it was read."""


class StoreError(Exception):
    """The storage can't be reached or refuses; the text is safe to show (never the password)."""


def _visible(rel: str) -> bool:
    return not any(p.startswith(".") for p in rel.split("/"))


def check_url(url: str) -> str:
    u = urlparse((url or "").strip())
    local = u.hostname in ("localhost", "127.0.0.1", "::1")
    if u.scheme not in ("https", "http") or not u.hostname or (u.scheme == "http" and not local):
        raise ValueError("give your Nextcloud's address starting with https:// (http only for this computer)")
    if u.username or u.password or u.query or u.fragment:
        raise ValueError("only the address, without user name, password or ?...")
    return f"{u.scheme}://{u.netloc}{u.path.rstrip('/')}"


def check_folder(folder: str) -> str:
    parts = [p for p in (folder or "").strip().strip("/").split("/") if p]
    if not parts or any(p in (".", "..") or p.startswith(".") or "\\" in p or len(p) > 120 for p in parts):
        raise ValueError("a folder name like ai-serve-brain or Notes/brain (no hidden folders, no ..)")
    return "/".join(parts)


class LocalStore:
    def __init__(self, root: str):
        self.root = Path(root).expanduser()
        self._lock = asyncio.Lock()

    def describe(self) -> str:
        return f"folder {self.root}"

    def _path(self, rel: str) -> Path:
        p = (self.root / rel)
        real_root = os.path.realpath(self.root)
        real = os.path.realpath(p)
        if os.path.commonpath([real_root, real]) != real_root or not _visible(rel):
            raise StoreError("outside the brain's folder")
        return p

    async def list(self) -> Dict[str, str]:
        if not self.root.is_dir():
            return {}
        out: Dict[str, str] = {}
        for dirpath, dirs, names in os.walk(self.root):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for n in names:
                if n.endswith(".md") and not n.startswith("."):
                    rel = os.path.relpath(os.path.join(dirpath, n), self.root).replace(os.sep, "/")
                    st = os.stat(os.path.join(dirpath, n))
                    out[rel] = f"{st.st_mtime_ns}-{st.st_size}"
                    if len(out) >= MAX_FILES:
                        return out
        return out

    async def read(self, rel: str) -> Optional[Tuple[str, str]]:
        p = self._path(rel)
        if not p.is_file():
            return None
        data = p.read_bytes()
        if len(data) > MAX_FILE:
            raise StoreError(f"{rel} is larger than 2 MB")
        return data.decode("utf-8", errors="replace"), hashlib.sha256(data).hexdigest()

    async def write(self, rel: str, text: str, etag: Optional[str]) -> None:
        p = self._path(rel)
        async with self._lock:
            now = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
            if now != etag:
                raise Conflict(rel)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_name(f".{p.name}.tmp")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, p)


_DAV = "{DAV:}"


class WebDavStore:
    """A folder in a Nextcloud: https://<host>/remote.php/dav/files/<user>/<folder>/ with an app password."""

    def __init__(self, url: str, user: str, app_password: str, folder: str, transport=None):
        self.url, self.user, self.folder = check_url(url), user, check_folder(folder)
        self.base = f"{self.url}/remote.php/dav/files/{quote(user, safe='')}/" + \
            "/".join(quote(p, safe="") for p in self.folder.split("/")) + "/"
        self._auth = (user, app_password)
        self._transport = transport

    def describe(self) -> str:
        return f"Nextcloud folder {self.folder}"

    def _client(self) -> httpx.AsyncClient:
        kw = {"transport": self._transport} if self._transport else {}
        return httpx.AsyncClient(auth=self._auth, timeout=30, follow_redirects=False, **kw)

    def _href(self, rel: str) -> str:
        if not _visible(rel) or any(p in ("", ".", "..") for p in rel.split("/")):
            raise StoreError("outside the brain's folder")
        return self.base + "/".join(quote(p, safe="") for p in rel.split("/"))

    @staticmethod
    def _check(r: httpx.Response, what: str) -> None:
        if r.status_code == 401:
            raise StoreError("Nextcloud refused the login (user name or app password)")
        if r.status_code >= 500 or r.status_code in (403, 405, 423, 429):
            raise StoreError(f"Nextcloud answered {r.status_code} to {what}")

    async def _request(self, c: httpx.AsyncClient, method: str, url: str, **kw) -> httpx.Response:
        try:
            return await c.request(method, url, **kw)
        except httpx.HTTPError as e:
            raise StoreError(f"Nextcloud can't be reached ({type(e).__name__})") from None

    async def _propfind(self, c: httpx.AsyncClient, url: str) -> List[Tuple[str, bool, str]]:
        body = ('<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/><d:getetag/>'
                '</d:prop></d:propfind>')
        r = await self._request(c, "PROPFIND", url, headers={"Depth": "1", "Content-Type": "application/xml"},
                                content=body)
        if r.status_code == 404:
            return []
        self._check(r, "a listing")
        if r.status_code != 207:
            raise StoreError(f"Nextcloud answered {r.status_code} to a listing")
        out = []
        base_path = urlparse(self.base).path
        for resp in ET.fromstring(r.content).iter(f"{_DAV}response"):
            href = unquote(urlparse(resp.findtext(f"{_DAV}href") or "").path)
            if not href.startswith(base_path):
                continue
            rel = href[len(base_path):].strip("/")
            is_dir = resp.find(f".//{_DAV}resourcetype/{_DAV}collection") is not None
            out.append((rel, is_dir, resp.findtext(f".//{_DAV}getetag") or ""))
        return out

    async def list(self) -> Dict[str, str]:
        out: Dict[str, str] = {}
        async with self._client() as c:
            todo, seen = [("", 0)], set()
            while todo:
                rel_dir, depth = todo.pop()
                url = self.base + "/".join(quote(p, safe="") for p in rel_dir.split("/") if p)
                for rel, is_dir, etag in await self._propfind(c, url + ("/" if rel_dir else "")):
                    if rel == rel_dir or rel in seen or not rel or not _visible(rel):
                        continue
                    seen.add(rel)
                    if is_dir and depth < MAX_DEPTH:
                        todo.append((rel, depth + 1))
                    elif not is_dir and rel.endswith(".md"):
                        out[rel] = etag
                        if len(out) >= MAX_FILES:
                            return out
        return out

    async def read(self, rel: str) -> Optional[Tuple[str, str]]:
        async with self._client() as c:
            r = await self._request(c, "GET", self._href(rel))
        if r.status_code == 404:
            return None
        self._check(r, "reading a page")
        if r.status_code != 200:
            raise StoreError(f"Nextcloud answered {r.status_code} to reading a page")
        if len(r.content) > MAX_FILE:
            raise StoreError(f"{rel} is larger than 2 MB")
        return r.content.decode("utf-8", errors="replace"), r.headers.get("ETag", "")

    async def _mkdirs(self, c: httpx.AsyncClient, rel: str) -> None:
        parts = (self.folder.split("/") + rel.split("/")[:-1])
        url = f"{self.url}/remote.php/dav/files/{quote(self.user, safe='')}"
        for p in parts:
            url += "/" + quote(p, safe="")
            r = await self._request(c, "MKCOL", url + "/")
            if r.status_code not in (201, 405):          # 405: it is there already
                self._check(r, "making a folder")

    async def write(self, rel: str, text: str, etag: Optional[str]) -> None:
        headers = {"Content-Type": "text/markdown; charset=utf-8"}
        headers.update({"If-Match": etag} if etag is not None else {"If-None-Match": "*"})
        async with self._client() as c:
            for attempt in (0, 1):
                r = await self._request(c, "PUT", self._href(rel), headers=headers, content=text.encode("utf-8"))
                if r.status_code in (404, 409) and attempt == 0:      # a folder on the way is missing
                    await self._mkdirs(c, rel)
                    continue
                break
        if r.status_code == 412:
            raise Conflict(rel)
        self._check(r, "saving a page")
        if r.status_code not in (200, 201, 204):
            raise StoreError(f"Nextcloud answered {r.status_code} to saving a page")
