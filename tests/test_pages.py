"""The page rules: "State or Event" kept by the code, not by the model -- one Current State line per key, replaced with
the old line moved verbatim to the Log; the Log only grows; every fact names its source."""
import pytest

from brain_plugin import pages as P
from brain_plugin.pages import Refused

D = "2026-12-11"


def test_new_page_has_both_sections():
    text = P.new_page("Elena Ruiz", "Runs the workshops at Northwind.")
    assert text.startswith("# Elena Ruiz\n\nRuns the workshops at Northwind.\n")
    assert "\n## Current State\n" in text and "\n## Log\n" in text


def test_set_state_adds_then_replaces_and_logs_the_old_line():
    t = P.new_page("Workshop", "")
    t = P.set_state(t, "Workshop dates", "Dec 9 - Dec 10", "mail from Elena", "2026-12-01")
    assert "- **Workshop dates** (2026-12-01): Dec 9 - Dec 10 (source: mail from Elena)" in t
    t = P.set_state(t, "workshop  DATES", "Dec 15 - Dec 16", "call with Elena", "2026-12-04")
    state = P.state_lines(t)
    assert [(s.key, s.date, s.value) for s in state] == [("Workshop dates", "2026-12-04", "Dec 15 - Dec 16")]
    log = P.log_lines(t)
    assert log == ["- (2026-12-04) Superseded: **Workshop dates** (2026-12-01): Dec 9 - Dec 10 (source: mail from Elena)"]


def test_same_value_only_redates():
    t = P.set_state(P.new_page("X", ""), "Owner", "Ana", "notes", "2026-12-01")
    t2 = P.set_state(t, "Owner", "Ana", "notes", D)
    assert P.state_lines(t2)[0].date == D and P.log_lines(t2) == []


def test_similar_keys_are_not_merged():
    t = P.set_state(P.new_page("X", ""), "Release v0.18", "tagged", "git", D)
    t = P.set_state(t, "Release v0.18 status", "out", "git", D)
    assert len(P.state_lines(t)) == 2


def test_log_only_appends_and_keeps_old_lines():
    t = P.new_page("X", "")
    t = P.append_log(t, "call 1 of 4 done", "calendar", "2026-12-01")
    t = P.append_log(t, "call 2 of 4 done", None, D)
    assert P.log_lines(t) == ["- (2026-12-01) call 1 of 4 done (source: calendar)", f"- ({D}) call 2 of 4 done"]


@pytest.mark.parametrize("key,value", [("a\nb", "v"), ("k", "line\nbreak"), ("**k**", "v"), ("", "v"), ("k", ""),
                                       ("k" * 121, "v"), ("k", "v" * 1001)])
def test_bad_state_is_refused(key, value):
    with pytest.raises(Refused):
        P.set_state(P.new_page("X", ""), key, value, "s", D)


def test_a_source_is_required_for_state():
    with pytest.raises(Refused, match="source"):
        P.set_state(P.new_page("X", ""), "k", "v", " ", D)


def test_a_page_without_sections_gets_them():
    t = "# Old note\n\nSomething the owner wrote by hand.\n"
    t = P.set_state(t, "k", "v", "s", D)
    assert t.startswith("# Old note\n\nSomething the owner wrote by hand.\n")
    assert P.state_lines(t)[0].value == "v"
    t = P.append_log(t, "happened", None, D)
    assert P.log_lines(t) == [f"- ({D}) happened"]


def test_owner_text_in_sections_is_kept():
    t = P.new_page("X", "")
    t = t.replace("## Current State\n", "## Current State\nA note of the owner.\n")
    t = P.set_state(t, "k", "v", "s", D)
    assert "A note of the owner." in t and P.state_lines(t)[0].key == "k"


def test_log_lines_unchanged_check():
    old = P.append_log(P.new_page("X", ""), "a", None, D)
    assert P.log_kept(old, P.append_log(old, "b", None, D))
    assert not P.log_kept(old, old.replace("- (2026-12-11) a", "- (2026-12-11) changed"))


@pytest.mark.parametrize("name,slug", [("Elena Ruiz", "elena-ruiz"), ("Müller & Söhne GmbH", "mueller-soehne-gmbh"),
                                       ("  v0.18 Release! ", "v0-18-release"), ("Straße", "strasse")])
def test_slug(name, slug):
    assert P.slug(name) == slug


@pytest.mark.parametrize("name", ["", "!!!", "x" * 200])
def test_bad_slug(name):
    with pytest.raises(Refused):
        P.slug(name)


def test_links():
    assert P.links("see [[elena-ruiz]] and [[concepts/evals|evals]] and [[x#part]]") == ["elena-ruiz", "concepts/evals", "x"]
