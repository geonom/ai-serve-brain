"""The brain's operations: the rules of pages.py and vault.py applied to a store (store.py). Every change reads the
page, applies a pure rule, and writes back only if nobody changed the file meanwhile (else it reads again and
retries). Tests: tests/test_brain.py."""
from __future__ import annotations

import datetime as dt
from typing import Any, Callable, Dict, List, Optional, Tuple

from brain_plugin import pages as P
from brain_plugin import vault as V
from brain_plugin.pages import Refused
from brain_plugin.store import Conflict

RETRIES = 4
MAX_SOURCE_TEXT = 200_000


def today() -> str:
    return dt.date.today().isoformat()


MAX_SETUP_ITEMS = 30
SETUP_SOURCE = "the owner said (setup dialog)"
SETUP_NEXT = ("This brain is new (USER.md still the template): if these are the owner's answers to the setup dialog, "
              "put ALL of them -- USER.md text, people, projects with goal and deadline -- into one brain_setup call "
              "(pages already made are added to).")
# read by the assistant as its tool's own check: it asks once more before "done", then shows it under the answer
SETUP_PROBLEM = {
    "problems": ["the brain is new: USER.md is still the template -- after the setup dialog, brain_setup with all the "
                 "owner's answers (USER.md text, people, projects) is still missing"],
    "problems_i18n": {"de": ["Das Brain ist neu: USER.md ist noch die Vorlage (Einrichtung mit brain_setup fehlt)"],
                      "en": ["The brain is new: USER.md is still the template (setup with brain_setup missing)"]}}


class Brain:
    def __init__(self, store, language: str = "en", clock: Callable[[], str] = today):
        self.store, self.language, self.clock = store, language, clock
        self._cache: Dict[str, Tuple[str, str]] = {}          # path -> (etag from the listing, text)
        self._ready = False

    async def ensure(self) -> List[str]:
        """The first files, only where nothing is yet. Returns what was made."""
        made = []
        have = await self.store.list()
        for path, text in V.skeleton(self.language).items():
            if path not in have:
                try:
                    await self.store.write(path, text, None)
                    made.append(path)
                except Conflict:
                    pass
        self._ready = True
        return made

    async def _ensure_once(self) -> None:
        if not self._ready:
            await self.ensure()

    async def files(self) -> Dict[str, str]:
        """Every page's text (unchanged files from the cache, by their listing's ETag)."""
        await self._ensure_once()
        listing = await self.store.list()
        out = {}
        for path, etag in listing.items():
            hit = self._cache.get(path)
            if hit and etag and hit[0] == etag:
                out[path] = hit[1]
                continue
            got = await self.store.read(path)
            if got is not None:
                out[path] = got[0]
                self._cache[path] = (etag, got[0])
        for gone in set(self._cache) - set(listing):
            del self._cache[gone]
        return out

    async def _change(self, path: str, rule: Callable[[Optional[str]], str]) -> str:
        await self._ensure_once()
        for _ in range(RETRIES):
            got = await self.store.read(path)
            old, etag = (got if got else (None, None))
            new = rule(old)
            if old is not None and not P.log_kept(old, new):
                raise Refused("internal: a Log line would change")       # pages.py never does; a last guard
            try:
                await self.store.write(path, new, etag)
                return new
            except Conflict:
                continue
        raise Refused("the page keeps changing right now -- try again in a moment")

    # ------------------------------------------------------------------ reading

    async def read(self, ref: str, offset: int = 0, max_chars: int = 20000) -> Dict[str, Any]:
        await self._ensure_once()
        path = V.page_path(ref, self.clock())
        got = await self.store.read(path)
        if got is None:
            raise Refused(f"no page {path} -- brain_search finds pages, the index lists them (brain_read index)")
        text = got[0]
        part = text[offset:offset + max_chars]
        out: Dict[str, Any] = {"page": path, "text": part, "chars": len(text)}
        if offset + max_chars < len(text):
            out["next_offset"] = offset + max_chars
        out["may_change"] = ("set_state and log" if V.may_set_state(path) else "log only" if V.may_log(path)
                             else "no -- only the owner changes this page")
        return out

    async def briefing(self, budget: int) -> str:
        return V.briefing(await self.files(), self.clock(), budget)

    async def search(self, words: str, max_results: int) -> List[Dict[str, Any]]:
        return V.search(await self.files(), words, max_results)

    async def lint(self) -> List[Dict[str, str]]:
        return V.lint(await self.files(), self.clock())

    # ------------------------------------------------------------------ changing

    async def accept_suggestion(self, ref: str, text: str) -> Dict[str, Any]:
        """A suggestion for one of the owner's pages, run only after the owner's yes (the tool always asks)."""
        path = V.suggestion_path(ref)
        templates = [V.skeleton(lang)[path] for lang in (self.language, "de", "en")]
        replaced = {}

        def rule(old: Optional[str]) -> str:
            tpl = next((t for t in templates if old is not None and old.strip() == t.strip()), templates[0])
            replaced["template"] = old is None or old.strip() == tpl.strip()
            return V.accept_suggestion(old, tpl, text, self.clock())
        await self._change(path, rule)
        return {"page": path, "replaced_template": replaced["template"]}

    async def set_state(self, ref: str, key: str, value: str, source: str, new_key: bool = False) -> Dict[str, Any]:
        date = self.clock()
        path = V.page_path(ref, date)
        if not V.may_set_state(path):
            raise Refused(f"{path}: current state lines live on Memory/MEMORY.md and the wiki's pages "
                          "(entities, concepts, comparisons, sources); this one " +
                          ("takes only log lines (brain_log)" if V.may_log(path) else
                           "only the owner changes: suggest its text with brain_suggest (the owner accepts it with a "
                           "click); in a new brain, the setup dialog's answers go into one brain_setup call"))
        # a key copied with the page's bold marks is the key (found in the evals 2026-12-12)
        key = (key or "").strip().strip("*").strip()
        if not new_key:
            alike = V.similar_keys(await self.files(), path, key)
            if alike:
                first = alike[0]
                where = first["page"][5:-3] if first["page"].startswith("Wiki/") else first["page"]
                raise Refused(
                    f"not written: '{first['key']}' on {where} ({first['page']}) may be the same thing -- now: "
                    f"{first['line'][2:]}. To change it, call again with page '{where}' and key '{first['key']}' "
                    "exactly (its old line moves to the Log). Only if it is really something else: new_key true." +
                    (f" Also alike: {', '.join(repr(a['key']) + ' on ' + a['page'] for a in alike[1:4])}."
                     if len(alike) > 1 else ""))

        def rule(old: Optional[str]) -> str:
            if old is None:
                if path == "Memory/MEMORY.md":
                    old = V.skeleton(self.language)[path]
                else:
                    raise Refused(f"no page {path} yet -- make it with brain_new_page first")
            return P.set_state(old, key, value, source, date)
        new = await self._change(path, rule)
        line = next(s.line for s in P.state_lines(new) if P._norm_key(s.key) == P._norm_key(key))
        out = {"page": path, "line": line}
        if V.is_new(await self.files()):
            out.update(next=SETUP_NEXT, **SETUP_PROBLEM)
        return out

    async def log(self, ref: str, event: str, source: Optional[str]) -> Dict[str, Any]:
        date = self.clock()
        path = V.page_path(ref, date)
        if not V.may_log(path):
            raise Refused(f"{path}: only the owner changes this page")

        def rule(old: Optional[str]) -> str:
            if old is None:
                if path.startswith("Memory/daily/"):
                    old = V.daily_page(path[13:-3])
                elif path == "Memory/MEMORY.md":
                    old = V.skeleton(self.language)[path]
                else:
                    raise Refused(f"no page {path} yet -- make it with brain_new_page first")
            return P.append_log(old, event, source, date)
        new = await self._change(path, rule)
        return {"page": path, "line": P.log_lines(new)[-1]}

    async def new_page(self, kind: str, name: str, summary: str) -> Dict[str, Any]:
        if kind not in V.KINDS:
            raise Refused(f"kind: one of {', '.join(V.KINDS)}")
        if kind == "sources" and "[[raw/" not in (summary or ""):
            raise Refused("a page of kind sources summarizes a saved text and links it ([[raw/...]]): save the text "
                          "as read with brain_save_source and give your summary there (summary) -- that makes this "
                          "page too")
        await self._ensure_once()
        slug = P.slug(name)
        path = f"Wiki/{kind}/{slug}.md"
        text = P.new_page(name, summary)
        try:
            await self.store.write(path, text, None)
        except Conflict:
            raise Refused(f"{path} is there already -- read it (brain_read) and add to it with brain_set_state or "
                          "brain_log") from None
        date = self.clock()
        await self._change("Wiki/index.md", lambda old: V.add_to_index(
            old if old is not None else V.skeleton(self.language)["Wiki/index.md"], kind, slug, name.strip(), summary))
        await self._append_wiki_log(f"New page [[{kind}/{slug}]]", date)
        nxt = V.after_new_page(kind, f"{kind}/{slug}", self.language)
        if V.is_new(await self.files()):
            nxt = SETUP_NEXT + " Otherwise: " + nxt
        out = {"page": path, "link": f"[[{kind}/{slug}]]", "next": nxt}
        if V.is_new(await self.files()):
            out.update(SETUP_PROBLEM)
        return out

    async def setup(self, text: str, people: Any, projects: Any) -> Dict[str, Any]:
        """A new brain from the owner's answers to the setup dialog, in one call: a page per person and project with
        their current facts, and USER.md. Runs only after the person's yes (the tool always asks). Found in the
        assistant's evals 2026-12-12: step by step, the job made one page and said "done" (Gemma 4 12B 0/10)."""
        if not V.is_new(await self.files()):
            raise Refused("the brain is set up already (USER.md has the owner's text): add to it with brain_new_page, "
                          "brain_set_state and brain_suggest")
        if not isinstance(text, str) or not text.strip():
            raise Refused("text: required -- USER.md from what the owner said, starting with its heading")
        k = V.KEYS.get(self.language, V.KEYS["en"])
        fields = {"people": [("role", k["people"][0]), ("organisation", k["people"][1]), ("contact", k["people"][2])],
                  "projects": [("goal", k["projects"][0]), ("deadline", k["projects"][1]), ("status", k["projects"][2]),
                               ("next_step", k["projects"][3]), ("people", k["projects"][4])]}
        plan = []                                                  # everything checked before anything is written
        for group, items in (("people", people or []), ("projects", projects or [])):
            if not isinstance(items, list) or len(items) > MAX_SETUP_ITEMS:
                raise Refused(f"{group}: a list of at most {MAX_SETUP_ITEMS}")
            for item in items:
                if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"].strip():
                    raise Refused(f"{group}: each one needs a name")
                facts = []
                for arg, key in fields[group]:
                    v = item.get(arg)
                    if v in (None, ""):
                        continue
                    if not isinstance(v, str):
                        raise Refused(f"{group}: {arg} is a text")
                    facts.append((key, P._one_line(arg, v, 300)))
                summary = item.get("summary") or next((v for a, v in facts), "") or item["name"]
                plan.append((group, P._one_line("name", item["name"], 120), str(summary), facts))
        links = {name.lower(): f"[[entities/{P.slug(name)}]]" for g, name, _, _ in plan if g == "people"}
        files = await self.files()
        pages = []
        for group, name, summary, facts in plan:
            path = f"Wiki/entities/{P.slug(name)}.md"
            if path not in files:
                await self.new_page("entities", name, summary)
            for key, value in facts:
                if group == "projects" and key == k["projects"][4]:
                    value = ", ".join(links.get(n.strip().lower(), n.strip()) for n in value.split(","))
                await self.set_state(f"entities/{P.slug(name)}", key, value, SETUP_SOURCE, new_key=True)
            pages.append(path)
        user = await self.accept_suggestion("USER", text)
        return {"pages": pages, "user": user["page"],
                "next": "Tell the owner what was written; add more later with brain_set_state / brain_new_page."}

    async def save_source(self, title: str, text: str, url: Optional[str], source: Optional[str],
                          summary: Optional[str] = None) -> Dict[str, Any]:
        """A source exactly as read (an article, notes, a transcript) -- never changed afterwards; with `summary`, its
        page of kind sources too, linking the text (one call: found in the evals 2026-12-12, models skipped a step)."""
        await self._ensure_once()
        title = P._one_line("title", title, 200)
        body = (text or "").strip()
        if not body:
            raise Refused("text: required")
        if len(body) > MAX_SOURCE_TEXT:
            raise Refused(f"text: at most {MAX_SOURCE_TEXT} characters")
        url = P._one_line("url", url, 2000, required=False)
        if url and not url.startswith(("https://", "http://")):
            raise Refused("url: an http(s) address")
        source = P._one_line("source", source, 200, required=False)
        date = self.clock()
        path = f"Wiki/raw/{date}-{P.slug(title)}.md"
        head = f"# {title}\n\n- Saved: {date}\n" + (f"- From: {url}\n" if url else "") + \
            (f"- Source: {source}\n" if source else "")
        try:
            await self.store.write(path, f"{head}\n---\n\n{body}\n", None)
        except Conflict:
            raise Refused(f"{path} is there already (saved sources are never changed)") from None
        link = f"[[raw/{path[9:-3]}]]"
        await self._append_wiki_log(f"Saved source {link}", date)
        if summary and summary.strip():
            made = await self.new_page("sources", title, f"{summary.strip()}\n\nSaved as read: {link}")
            return {"page": path, "link": link, "summary_page": made["page"], "summary_link": made["link"],
                    "next": "Add what it says to the pages it concerns (brain_set_state / brain_log)."}
        return {"page": path, "link": link,
                "next": "Summarize it on a page of kind sources (brain_new_page) linking this saved text, and add "
                        "what it says to the pages it concerns."}

    async def _append_wiki_log(self, event: str, date: str) -> None:
        def rule(old: Optional[str]) -> str:
            base = old if old is not None else V.skeleton(self.language)["Wiki/log.md"]
            return base.rstrip("\n") + f"\n- ({date}) {event}\n"
        await self._change("Wiki/log.md", rule)
