"""Routines: when they are due (once a day at most, within a grace time -- a missed one is not made up later), how the
owner writes them, what the presets ask the assistant to do."""
import datetime as dt

import pytest

from brain_plugin import routines as R
from brain_plugin.pages import Refused


@pytest.mark.parametrize("spec,days,hm", [
    ("Mo-Fr 07:30", {0, 1, 2, 3, 4}, (7, 30)), ("täglich 21:00", set(range(7)), (21, 0)),
    ("daily 6:05", set(range(7)), (6, 5)), ("Fr 16:00", {4}, (16, 0)), ("Sa,So 09:00", {5, 6}, (9, 0)),
    ("Mon-Wed 12:00", {0, 1, 2}, (12, 0)), ("jeden Tag 08:00", set(range(7)), (8, 0)),
    ("Fr-Mo 10:00", {4, 5, 6, 0}, (10, 0)), ("07:30", set(range(7)), (7, 30)),
])
def test_when(spec, days, hm):
    w = R.parse_when(spec)
    assert set(w.days) == days and (w.hour, w.minute) == hm


@pytest.mark.parametrize("spec", ["", "Mo", "Mo 25:00", "Xy 07:00", "Mo 7", "Mo-Fr 07:30 extra", "Mo 07:60"])
def test_bad_when(spec):
    with pytest.raises(Refused):
        R.parse_when(spec)


def test_own_routine_line():
    r = R.parse_own("Mo-Fr 12:00 | Sieh nach, ob neue Rechnungen da sind.", 0)
    assert r.when.hour == 12 and r.goal.startswith("Sieh nach, ob neue Rechnungen da sind.\n\nRegeln:") and r.id == "own-0"
    for bad in ("Mo-Fr 12:00", "| nur Auftrag", "Mo 12:00 | " + "x" * 5001):
        with pytest.raises(Refused):
            R.parse_own(bad, 0)


def _at(y, m, d, H, M):
    return dt.datetime(y, m, d, H, M)


def test_due_once_a_day_within_grace():
    w = R.parse_when("Mo-Fr 07:30")
    fri = (2026, 12, 11)
    assert not R.due(w, _at(*fri, 7, 29), None)
    assert R.due(w, _at(*fri, 7, 30), None)
    assert R.due(w, _at(*fri, 8, 15), None)                       # within the grace time
    assert not R.due(w, _at(*fri, 9, 0), None)                    # missed: not made up
    assert not R.due(w, _at(*fri, 7, 40), "2026-12-11")           # ran today already
    assert R.due(w, _at(2026, 12, 14, 7, 31), "2026-12-11")       # Monday
    assert not R.due(w, _at(2026, 12, 12, 7, 31), None)           # Saturday


def test_next_time():
    w = R.parse_when("Mo-Fr 07:30")
    assert R.next_time(w, _at(2026, 12, 11, 8, 0)) == _at(2026, 12, 14, 7, 30)
    assert R.next_time(w, _at(2026, 12, 11, 7, 0)) == _at(2026, 12, 11, 7, 30)


def test_presets_and_their_goals():
    rs = R.from_settings({"morning": True, "morning_at": "Mo-Fr 07:30", "evening": False, "weekly": True,
                          "weekly_at": "Fr 16:00", "own_routines": ["täglich 12:00 | Mittagsblick"]}, "de")
    assert [r.id for r in rs] == ["morning", "weekly", "own-0"]
    morning = rs[0].goal
    assert "brain_briefing" in morning and "HEARTBEAT" in morning and "brain_log" in morning
    assert "nichts" in morning.lower()                            # sends nothing, deletes nothing
    assert "brain_check" in rs[1].goal
    assert rs[2].goal.startswith("Mittagsblick")
    assert "brain_log" in rs[2].goal                              # every routine notes its result
    en = R.from_settings({"evening": True}, "en")[0]
    assert en.id == "evening" and "brain_set_state" in en.goal and en.when.hour == 21


def test_settings_problems_name_the_field():
    with pytest.raises(R.SettingProblem) as e:
        R.from_settings({"morning": True, "morning_at": "Mo 25:00"}, "de")
    assert e.value.key == "morning_at"
    with pytest.raises(R.SettingProblem) as e:
        R.from_settings({"own_routines": ["ok 12:00 | x"]}, "de")
    assert e.value.key == "own_routines"
