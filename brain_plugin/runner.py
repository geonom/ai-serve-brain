"""Runs the routines (routines.py): every TICK_S seconds it starts the due ones as assistant jobs through ai-serve
(POST /v1/assistant/jobs -- the assistant plugin answers), follows them, and notes start and result in the brain's
log of the day. What ran when is kept in runs.json next to the plugin. Tests: tests/test_runner.py (a stand-in
gateway).

A routine that couldn't start (no assistant plugin, gateway away) is tried again RETRY_S later while its grace time
lasts; then it waits for its next day. A job is followed for FOLLOW_S at most."""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import httpx

from brain_plugin import routines as R

TICK_S = 30
RETRY_S = 300
FOLLOW_S = 3 * 3600
ENDED = ("done", "failed", "cancelled")


class RunBook:
    """{routine id: {date, job, state, started, error, tried, result}} in a small JSON file."""

    def __init__(self, file: Path):
        self.file = Path(file)

    def all(self) -> Dict[str, Dict[str, Any]]:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def get(self, rid: str) -> Dict[str, Any]:
        return self.all().get(rid, {})

    def put(self, rid: str, **fields) -> None:
        d = self.all()
        d[rid] = {**d.get(rid, {}), **fields}
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.file)


class Runner:
    def __init__(self, routines: Callable[[], List[R.Routine]], gateway: str, book: RunBook,
                 note: Callable[[str], Any], transport=None, clock: Callable[[], dt.datetime] = dt.datetime.now,
                 language: Callable[[], str] = lambda: "de"):
        self.routines, self.gateway, self.book, self.note = routines, gateway.rstrip("/"), book, note
        self.transport, self.clock, self.language = transport, clock, language

    def _client(self) -> httpx.AsyncClient:
        kw = {"transport": self.transport} if self.transport else {}
        return httpx.AsyncClient(timeout=30, **kw)

    def _t(self, de: str, en: str) -> str:
        return de if self.language() == "de" else en

    async def _note(self, line: str) -> None:
        try:
            await self.note(line)
        except Exception:          # the brain may be away; the run book still has it
            pass

    async def tick(self) -> None:
        now = self.clock()
        try:
            routines = self.routines()
        except R.SettingProblem:
            routines = []
        for r in routines:
            rec = self.book.get(r.id)
            done_today = rec.get("date") if rec.get("job") else None
            if not R.due(r.when, now, done_today):
                continue
            tried = rec.get("tried")
            if tried and rec.get("date") == now.date().isoformat() and now.timestamp() - tried < RETRY_S:
                continue
            await self._start(r, now)
        await self._follow(now)

    async def _start(self, r: R.Routine, now: dt.datetime) -> None:
        today = now.date().isoformat()
        try:
            async with self._client() as c:
                resp = await c.post(f"{self.gateway}/v1/assistant/jobs", json={"goal": r.goal})
            if resp.status_code != 202:
                detail = resp.json().get("detail") if "json" in resp.headers.get("content-type", "") else None
                raise RuntimeError(f"{resp.status_code} {detail or ''}".strip())
            job = resp.json()["id"]
        except (httpx.HTTPError, RuntimeError, ValueError, KeyError) as e:
            first = self.book.get(r.id).get("date") != today
            self.book.put(r.id, date=today, job=None, state="not started", tried=now.timestamp(),
                          error=str(e)[:300] or type(e).__name__)
            if first:
                await self._note(self._t(f"Routine '{r.name}' konnte nicht starten ({str(e)[:200]})",
                                         f"Routine '{r.name}' couldn't start ({str(e)[:200]})"))
            return
        self.book.put(r.id, date=today, job=job, state="queued", started=now.timestamp(), error=None, result=None,
                      name=r.name)
        await self._note(self._t(f"Routine '{r.name}' gestartet (Auftrag {job})",
                                 f"Routine '{r.name}' started (job {job})"))

    async def _follow(self, now: dt.datetime) -> None:
        for rid, rec in self.book.all().items():
            job = rec.get("job")
            if not job or rec.get("state") in ENDED + ("lost",):
                continue
            if now.timestamp() - (rec.get("started") or 0) > FOLLOW_S:
                self.book.put(rid, state="lost")
                continue
            try:
                async with self._client() as c:
                    resp = await c.get(f"{self.gateway}/v1/assistant/jobs/{job}")
                if resp.status_code != 200:
                    continue
                st = resp.json()
            except (httpx.HTTPError, ValueError):
                continue
            status = st.get("status")
            if status not in ENDED:
                self.book.put(rid, state=status or rec.get("state"))
                continue
            text = ((st.get("result") or {}).get("text") or st.get("error") or "").strip()
            short = " ".join(text.split())[:300]
            self.book.put(rid, state=status, result=short)
            name = rec.get("name") or rid
            word = {"done": self._t("fertig", "done"), "failed": self._t("fehlgeschlagen", "failed"),
                    "cancelled": self._t("abgebrochen", "cancelled")}[status]
            await self._note(f"Routine '{name}' {word}" + (f": {short}" if short else ""))
