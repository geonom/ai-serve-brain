"""Routines (pure, no I/O): assistant jobs the brain starts on a timer -- the "cadence" part of a second brain. Tests:
tests/test_routines.py.

- Set only in ai-serve's dashboard (the plugin's settings, the owner at home), never from a note in the brain: a
  routine starts jobs that use tools, so a text slipped into a page must not be able to make one.
- Three presets, all off: a morning check-in (Memory/HEARTBEAT.md says what to look at), the evening's carrying over
  (today's log -> current facts; "reflect" in coleam00/claude-code-second-brain) and a weekly look back (brain_check).
  Plus the owner's own: "Mo-Fr 12:00 | what to do".
- Due once a day at most, from its time on for GRACE_MIN minutes; one missed (computer off, gateway down) is not made
  up later -- a morning check-in at three in the afternoon helps nobody.
- Every goal says: begin with brain_briefing, send and delete nothing, note the result in today's log."""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from brain_plugin.pages import Refused

GRACE_MIN = 60
MAX_GOAL = 5000
MAX_OWN = 20
_DAYS = {"mo": 0, "mon": 0, "di": 1, "tue": 1, "mi": 2, "wed": 2, "do": 3, "thu": 3, "fr": 4, "fri": 4,
         "sa": 5, "sat": 5, "so": 6, "sun": 6}
_EVERY = ("täglich", "taeglich", "daily", "jeden tag", "every day", "")
_TIME = re.compile(r"^(\d{1,2}):(\d{2})$")


class SettingProblem(ValueError):
    def __init__(self, key: str, message: str):
        super().__init__(message)
        self.key = key


@dataclass(frozen=True)
class When:
    days: Tuple[int, ...]
    hour: int
    minute: int


@dataclass(frozen=True)
class Routine:
    id: str
    name: str
    when: When
    goal: str


def parse_when(spec: str) -> When:
    """"Mo-Fr 07:30", "Sa,So 09:00", "täglich 21:00" / "daily 21:00", "07:30" (every day)."""
    s = " ".join((spec or "").strip().split())
    head, _, time = s.rpartition(" ")
    m = _TIME.match(time)
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise Refused("when: days and a time, e.g. 'Mo-Fr 07:30', 'Sa,So 09:00' or 'täglich 21:00'")
    days: List[int] = []
    if head.lower() in _EVERY:
        days = list(range(7))
    else:
        for part in head.lower().replace(" ", "").split(","):
            a, sep, b = part.partition("-")
            if a not in _DAYS or (sep and b not in _DAYS):
                raise Refused("when: days and a time, e.g. 'Mo-Fr 07:30', 'Sa,So 09:00' or 'täglich 21:00'")
            if not sep:
                days.append(_DAYS[a])
                continue
            d = _DAYS[a]
            while True:
                days.append(d)
                if d == _DAYS[b]:
                    break
                d = (d + 1) % 7
    return When(tuple(dict.fromkeys(days)), int(m.group(1)), int(m.group(2)))


def due(w: When, now: dt.datetime, last_run_date: Optional[str]) -> bool:
    if now.weekday() not in w.days or last_run_date == now.date().isoformat():
        return False
    start = now.replace(hour=w.hour, minute=w.minute, second=0, microsecond=0)
    return start <= now < start + dt.timedelta(minutes=GRACE_MIN)


def next_time(w: When, now: dt.datetime) -> dt.datetime:
    for add in range(8):
        day = (now + dt.timedelta(days=add)).replace(hour=w.hour, minute=w.minute, second=0, microsecond=0)
        if day.weekday() in w.days and day >= now.replace(second=0, microsecond=0):
            return day
    raise AssertionError("a When has at least one day")


_END = {
    "de": ("\n\nRegeln: Beginne mit brain_briefing. Sende nichts, lösche nichts, schreibe niemandem. Erfinde "
           "nichts, auch keine Quellen; nenne bei Fakten aus Mails, Seiten oder Notizen, woher sie stammen. Halte am Ende in einer Zeile fest, was du getan hast "
           "(brain_log, page daily). Antworte mit einer kurzen Übersicht."),
    "en": ("\n\nRules: begin with brain_briefing. Send nothing, delete nothing, contact nobody. Make nothing up, "
           "sources neither; for facts from mails, pages or notes, say where they come from. At the end, note in one line what you did (brain_log, page daily). Answer with a "
           "short overview."),
}
_PRESETS = {
    "morning": {
        "at": "Mo-Fr 07:30",
        "de": ("Morgen-Check-in", "Routine Morgen-Check-in: Lies Memory/HEARTBEAT.md (brain_read HEARTBEAT) und sieh "
                                  "mit den Werkzeugen, die du hast, nach, was dort verlangt ist (z. B. neue Mails, "
                                  "die Termine heute). Was sich daraus ändert, hältst du fest: aktuelle Fakten mit "
                                  "brain_set_state, Ereignisse mit brain_log. Antwortentwürfe nur als Entwurf."),
        "en": ("Morning check-in", "Routine morning check-in: read Memory/HEARTBEAT.md (brain_read HEARTBEAT) and look, "
                                   "with the tools you have, at what it asks for (e.g. new mail, today's events). "
                                   "Record what changes: current facts with brain_set_state, events with brain_log. "
                                   "Replies only as drafts."),
    },
    "evening": {
        "at": "täglich 21:00",
        "de": ("Abends übernehmen", "Routine Abends übernehmen: Lies das heutige Protokoll (brain_read daily). Was "
                                    "sich heute geändert hat, trägst du als aktuellen Fakt ein (brain_set_state auf "
                                    "MEMORY oder der passenden Wiki-Seite, Quelle 'Tagesprotokoll <Datum>'); suche "
                                    "zuerst (brain_search), ob es die Seite und den Schlüssel schon gibt, und nimm "
                                    "denselben Schlüssel. Eine neue Seite (brain_new_page) nur für eine Person oder "
                                    "ein Projekt, das öfter vorkommt."),
        "en": ("Carry the day over", "Routine carry the day over: read today's log (brain_read daily). What changed "
                                     "today goes in as a current fact (brain_set_state on MEMORY or the fitting wiki "
                                     "page, source 'daily log <date>'); search first (brain_search) whether the page "
                                     "and the key exist, and use the same key. A new page (brain_new_page) only for a "
                                     "person or project that comes up more often."),
    },
    "weekly": {
        "at": "Fr 16:00",
        "de": ("Wochenrückblick", "Routine Wochenrückblick: Lies die Tagesprotokolle der letzten sieben Tage "
                                  "(brain_read daily/<Datum>) und führe brain_check aus. Schreibe einen kurzen "
                                  "Rückblick (was erledigt ist, was offen ist, was veraltet aussieht, was "
                                  "brain_check fand) als eine Zeile ins Log von MEMORY (brain_log page MEMORY). "
                                  "Ändere selbst nichts an den gefundenen Problemen."),
        "en": ("Weekly look back", "Routine weekly look back: read the daily logs of the last seven days (brain_read "
                                   "daily/<date>) and run brain_check. Write a short look back (what is done, what "
                                   "is open, what looks stale, what brain_check found) as one line in MEMORY's log "
                                   "(brain_log page MEMORY). Fix none of the problems yourself."),
    },
}
PRESET_IDS = tuple(_PRESETS)


def preset_default(rid: str) -> str:
    return _PRESETS[rid]["at"]


def preset_name(rid: str, language: str) -> str:
    return _PRESETS[rid][language if language in ("de", "en") else "en"][0]


def parse_own(line: str, i: int, language: str = "de") -> Routine:
    when_s, sep, goal = (line or "").partition("|")
    goal = goal.strip()
    if not sep or not goal:
        raise Refused("own routine: 'Mo-Fr 12:00 | what to do'")
    if len(goal) > MAX_GOAL:
        raise Refused(f"own routine: at most {MAX_GOAL} characters")
    w = parse_when(when_s)
    end = _END.get(language, _END["en"])
    return Routine(f"own-{i}", goal[:60], w, goal + end)


def from_settings(values: Dict[str, Any], language: str) -> List[Routine]:
    """The routines switched on, from the plugin's settings; a bad one -> SettingProblem naming its field."""
    lang = language if language in ("de", "en") else "en"
    out: List[Routine] = []
    for rid in PRESET_IDS:
        if values.get(rid) is not True:
            continue
        spec = values.get(f"{rid}_at") or preset_default(rid)
        try:
            w = parse_when(spec)
        except Refused as e:
            raise SettingProblem(f"{rid}_at", str(e)) from None
        name, goal = _PRESETS[rid][lang]
        out.append(Routine(rid, name, w, goal + _END[lang]))
    own = values.get("own_routines") or []
    if len(own) > MAX_OWN:
        raise SettingProblem("own_routines", f"at most {MAX_OWN} routines")
    for i, line in enumerate(own):
        if not str(line).strip():
            continue
        try:
            out.append(parse_own(str(line), i, lang))
        except Refused as e:
            raise SettingProblem("own_routines", f"line {i + 1}: {e}") from None
    return out
