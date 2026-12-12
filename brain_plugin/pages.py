"""One page of the brain (pure, no I/O): "State or Event", kept by this code rather than by the model's discipline.
Tests: tests/test_pages.py.

    # Title

    What the page is about (the owner's or the agent's prose; never touched by the rules below).

    ## Current State
    - **Workshop dates** (2026-12-04): Dec 15 - Dec 16 (source: call with Elena)

    ## Log
    - (2026-12-04) Superseded: **Workshop dates** (2026-12-01): Dec 9 - Dec 10 (source: mail from Elena)

- State: one line per key, dated with the evidence's date, REPLACED when it changes; the old line goes verbatim to the
  Log. Keys are compared ignoring case and spacing only -- similar keys are never merged (the owner decides).
- Event: appended to the Log. Existing Log lines are never changed (`log_kept` lets a caller prove it).
- Every state line names its source: what an agent read in a mail or on a page is someone else's claim.

The idea and the page format follow coleam00/claude-code-second-brain (MIT), after Karpathy's "LLM wiki"."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import List, Optional, Tuple

STATE = "## Current State"
LOG = "## Log"
MAX_KEY = 120
MAX_VALUE = 1000
MAX_SOURCE = 200
MAX_EVENT = 2000
_STATE_RE = re.compile(r"^- \*\*(?P<key>.+?)\*\* \((?P<date>\d{4}-\d{2}-\d{2})\): (?P<rest>.*)$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")


class Refused(ValueError):
    """A request the rules don't allow; its text goes back to the agent."""


@dataclass(frozen=True)
class State:
    key: str
    date: str
    value: str
    source: Optional[str]
    line: str


def _norm_key(key: str) -> str:
    return " ".join(key.split()).casefold()


def _one_line(what: str, text: Optional[str], limit: int, required: bool = True) -> str:
    t = (text or "").strip()
    if not t:
        if required:
            raise Refused(f"{what}: required")
        return ""
    if "\n" in t or "\r" in t:
        raise Refused(f"{what}: one line, no line breaks")
    if len(t) > limit:
        raise Refused(f"{what}: at most {limit} characters")
    return t


def _check_date(date: str) -> str:
    if not _DATE_RE.match(date or ""):
        raise Refused("date: YYYY-MM-DD")
    return date


def _split_source(rest: str) -> Tuple[str, Optional[str]]:
    i = rest.rfind(" (source: ")
    if i >= 0 and rest.endswith(")"):
        return rest[:i], rest[i + len(" (source: "):-1]
    return rest, None


def _section(lines: List[str], heading: str) -> Optional[Tuple[int, int]]:
    """(index of the heading, index after the section's last line) or None."""
    start = next((i for i, l in enumerate(lines) if l.strip().casefold() == heading.casefold()), None)
    if start is None:
        return None
    end = next((j for j in range(start + 1, len(lines)) if lines[j].startswith("## ") or lines[j].startswith("# ")),
               len(lines))
    return start, end


def _ensure_sections(text: str) -> List[str]:
    lines = text.rstrip("\n").split("\n") if text.strip() else []
    if _section(lines, STATE) is None:
        log = _section(lines, LOG)
        block = [STATE, ""]
        if log is None:
            lines += ["", *block]
        else:
            lines[log[0]:log[0]] = [*block]
    if _section(lines, LOG) is None:
        lines += ["", LOG, ""]
    return lines


def _join(lines: List[str]) -> str:
    out, blank = [], False
    for l in lines:                   # at most one blank line in a row
        if not l.strip():
            if blank:
                continue
            blank = True
        else:
            blank = False
        out.append(l.rstrip())
    return "\n".join(out).strip("\n") + "\n"


def new_page(title: str, summary: str) -> str:
    title = _one_line("title", title, 200)
    summary = (summary or "").strip()
    if len(summary) > 4000:
        raise Refused("summary: at most 4000 characters")
    head = f"# {title}\n\n" + (f"{summary}\n\n" if summary else "")
    return head + f"{STATE}\n\n{LOG}\n"


def state_lines(text: str) -> List[State]:
    lines = text.split("\n")
    sec = _section(lines, STATE)
    if sec is None:
        return []
    out = []
    for l in lines[sec[0] + 1:sec[1]]:
        m = _STATE_RE.match(l.strip())
        if m:
            value, source = _split_source(m.group("rest"))
            out.append(State(m.group("key"), m.group("date"), value, source, l.strip()))
    return out


def log_lines(text: str) -> List[str]:
    lines = text.split("\n")
    sec = _section(lines, LOG)
    if sec is None:
        return []
    return [l.strip() for l in lines[sec[0] + 1:sec[1]] if l.strip().startswith("- ")]


def log_kept(old: str, new: str) -> bool:
    """Every Log line of `old` is still in `new`, unchanged and in order (new ones may follow)."""
    a, b = log_lines(old), log_lines(new)
    return b[:len(a)] == a


def set_state(text: str, key: str, value: str, source: str, date: str) -> str:
    key = _one_line("key", key, MAX_KEY)
    if "**" in key:
        raise Refused("key: no ** in it")
    value = _one_line("value", value, MAX_VALUE)
    source = _one_line("source (where this comes from, e.g. 'mail from Elena' or 'the owner said')", source, MAX_SOURCE)
    date = _check_date(date)
    line = f"- **{key}** ({date}): {value} (source: {source})"
    lines = _ensure_sections(text)
    start, end = _section(lines, STATE)
    old_i = None
    for i in range(start + 1, end):
        m = _STATE_RE.match(lines[i].strip())
        if m and _norm_key(m.group("key")) == _norm_key(key):
            old_i = i
            break
    if old_i is None:
        last = max((i for i in range(start + 1, end) if _STATE_RE.match(lines[i].strip())), default=start)
        lines.insert(last + 1, line)
        if last == start:
            lines.insert(last + 1, "")
        return _join(lines)
    old = lines[old_i].strip()
    m = _STATE_RE.match(old)
    old_value, _ = _split_source(m.group("rest"))
    lines[old_i] = f"- **{m.group('key')}** ({date}): {value} (source: {source})"    # the key keeps its spelling
    if old_value.strip() == value:
        return _join(lines)
    return append_log(_join(lines), f"Superseded: {old[2:]}", None, date)


def append_log(text: str, event: str, source: Optional[str], date: str) -> str:
    event = _one_line("event", event, MAX_EVENT)
    source = _one_line("source", source, MAX_SOURCE, required=False)
    date = _check_date(date)
    line = f"- ({date}) {event}" + (f" (source: {source})" if source else "")
    lines = _ensure_sections(text)
    start, end = _section(lines, LOG)
    last = max((i for i in range(start + 1, end) if lines[i].strip()), default=start)
    lines.insert(last + 1, line)
    if last == start:
        lines.insert(last + 1, "")
    return _join(lines)


_TRANSLIT = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "Ä": "ae", "Ö": "oe", "Ü": "ue"}


def slug(name: str) -> str:
    s = "".join(_TRANSLIT.get(c, c) for c in (name or ""))
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    if not s:
        raise Refused("name: needs letters or digits")
    if len(s) > 80:
        raise Refused("name: at most 80 characters")
    return s


def links(text: str) -> List[str]:
    """[[name]], [[name|label]], [[name#part]] -- not inside `code`."""
    return [m.group(1).strip() for m in _LINK_RE.finditer(re.sub(r"`[^`\n]*`", "", text or ""))]
