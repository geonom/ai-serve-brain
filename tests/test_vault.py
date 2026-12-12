"""The vault's layout and paths: what agents may read, what they may change (and how), what only the owner changes."""
import pytest

from brain_plugin import pages as P
from brain_plugin import vault as V
from brain_plugin.pages import Refused

D = "2026-12-11"


@pytest.mark.parametrize("ref,path", [
    ("MEMORY", "Memory/MEMORY.md"), ("memory", "Memory/MEMORY.md"), ("daily", f"Memory/daily/{D}.md"),
    ("daily/2026-12-01", "Memory/daily/2026-12-01.md"), ("entities/elena-ruiz", "Wiki/entities/elena-ruiz.md"),
    ("Wiki/concepts/evals.md", "Wiki/concepts/evals.md"), ("index", "Wiki/index.md"), ("SOUL", "Memory/SOUL.md"),
    ("concepts/Agent Memory", "Wiki/concepts/agent-memory.md"),
])
def test_page_refs(ref, path):
    assert V.page_path(ref, D) == path


@pytest.mark.parametrize("ref", ["../x", "/etc/passwd", "Wiki/../../x.md", ".obsidian/app.json", "Wiki/.hidden.md",
                                 "Memory/x.txt", "", "a\\b.md", "Wiki/entities/x.md\0"])
def test_bad_refs(ref):
    with pytest.raises(Refused):
        V.page_path(ref, D)


def test_who_may_change_what():
    assert V.may_set_state("Memory/MEMORY.md") and V.may_set_state("Wiki/entities/x.md")
    assert not V.may_set_state(f"Memory/daily/{D}.md")
    assert V.may_log(f"Memory/daily/{D}.md") and V.may_log("Wiki/concepts/x.md")
    for owner_only in ("Memory/SOUL.md", "Memory/USER.md", "Memory/core-memories.md", "Memory/HEARTBEAT.md",
                       "Wiki/SCHEMA.md", "Wiki/index.md", "Wiki/raw/2026-12-01-x.md", "README.md"):
        assert not V.may_set_state(owner_only) and not V.may_log(owner_only), owner_only


def test_skeleton_files():
    files = V.skeleton("en")
    assert set(files) >= {"Memory/MEMORY.md", "Memory/SOUL.md", "Memory/USER.md", "Memory/core-memories.md",
                          "Wiki/index.md", "Wiki/SCHEMA.md", "Wiki/log.md", "README.md"}
    assert "## Current State" in files["Memory/MEMORY.md"] and "## Log" in files["Memory/MEMORY.md"]
    assert "Wichtig" in V.skeleton("de")["README.md"] or "Ablage" in V.skeleton("de")["README.md"]


def test_index_gets_a_line_under_its_kind():
    idx = V.skeleton("en")["Wiki/index.md"]
    idx = V.add_to_index(idx, "entities", "elena-ruiz", "Elena Ruiz", "Runs the workshops.\nMore text.")
    idx = V.add_to_index(idx, "concepts", "evals", "Evals", "")
    assert "- [[entities/elena-ruiz]] Elena Ruiz -- Runs the workshops." in idx
    assert idx.index("[[entities/elena-ruiz]]") < idx.index("## Concepts") < idx.index("[[concepts/evals]]")
    assert V.add_to_index(idx, "concepts", "evals", "Evals", "") == idx        # once


def _brain():
    f = V.skeleton("en")
    f["Memory/SOUL.md"] = "# Soul\n\nWrite plainly.\n"
    f["Memory/MEMORY.md"] = P.set_state(f["Memory/MEMORY.md"], "Workshop dates", "Dec 15 - 16", "mail", D)
    f["Wiki/entities/elena-ruiz.md"] = P.new_page("Elena Ruiz", "Runs the Northwind workshops. See [[concepts/evals]].")
    f["Wiki/index.md"] = V.add_to_index(f["Wiki/index.md"], "entities", "elena-ruiz", "Elena Ruiz", "Runs workshops")
    f[f"Memory/daily/{D}.md"] = P.append_log(V.daily_page(D), "Talked about the workshop", None, D)
    return f


def test_briefing_order_and_budget():
    b = V.briefing(_brain(), D, 20000)
    assert b.index("Write plainly.") < b.index("**Workshop dates**") < b.index("[[entities/elena-ruiz]]") \
        < b.index("Talked about the workshop")
    small = V.briefing(_brain(), D, 600)
    assert len(small) <= 600 and "**Workshop dates**" in small     # the current state is the last thing to go


def test_search():
    hits = V.search(_brain(), "northwind WORKSHOPS", 10)
    assert [h["page"] for h in hits] == ["Wiki/entities/elena-ruiz.md"]
    assert "Northwind" in hits[0]["lines"][0]
    assert V.search(_brain(), "northwind nothere", 10) == []


def test_lint():
    f = _brain()
    f["Wiki/concepts/orphan.md"] = P.new_page("Orphan", "")
    f["Wiki/concepts/dupes.md"] = P.new_page("Dupes", "").replace(
        "## Current State\n", "## Current State\n- **A** (2026-12-01): x\n- **a** (2026-12-02): y\n- undated line\n")
    kinds = {(x["kind"], x["page"]) for x in V.lint(f)}
    assert ("broken_link", "Wiki/entities/elena-ruiz.md") in kinds          # [[concepts/evals]] doesn't exist
    assert ("not_in_index", "Wiki/concepts/orphan.md") in kinds
    assert ("two_values_for_one_key", "Wiki/concepts/dupes.md") in kinds
    assert ("undated_state_line", "Wiki/concepts/dupes.md") in kinds


def test_lint_similar_old_and_half_pages():
    f = _brain()
    t = P.set_state(P.new_page("Rel", ""), "Release v0.18", "tagged", "git", "2026-10-01")
    f["Wiki/entities/rel.md"] = P.set_state(t, "Release v0.18 status", "out", "git", D)
    f["Wiki/index.md"] = V.add_to_index(f["Wiki/index.md"], "entities", "rel", "Rel", "")
    f["Wiki/concepts/half.md"] = "# Half\n\n## Log\n"
    f["Wiki/index.md"] = V.add_to_index(f["Wiki/index.md"], "concepts", "half", "Half", "")
    found = {(x["kind"], x["page"]): x["detail"] for x in V.lint(f, D)}
    assert found[("similar_keys", "Wiki/entities/rel.md")] == "Release v0.18 / Release v0.18 status"
    assert "71 days" in found[("old_state", "Wiki/entities/rel.md")]
    assert found[("missing_section", "Wiki/concepts/half.md")] == "## Current State"
    assert ("old_state", "Wiki/entities/rel.md") not in {(x["kind"], x["page"]) for x in V.lint(f)}   # no date: no age


@pytest.mark.parametrize("language", ["de", "en"])
def test_a_new_brain_asks_for_a_setup_dialog_first(language):
    # owner 2026-12-12: make a sensible start easy -- the briefing of a new brain (USER.md still the template) suggests
    # a short setup dialog; USER.md stays the owner's own page: only a suggested text for them to paste
    files = V.skeleton(language)
    b = V.briefing(files, D, 12000)
    assert b.startswith("=== This brain is new ===")
    assert "brain_setup" in b and "USER.md" in b and "asks the owner" in b
    small = V.briefing(files, D, 1000)
    assert small.startswith("=== This brain is new ===")       # kept even when the budget is tight


def test_once_the_owner_wrote_about_themselves_no_setup_hint():
    files = V.skeleton("de")
    files["Memory/USER.md"] = "# Über mich\n\nIch heiße Kim und leite Projekte bei Nordlicht."
    assert "This brain is new" not in V.briefing(files, D, 12000)


def test_an_accepted_suggestion_replaces_only_a_template_and_otherwise_adds():
    # owner 2026-12-12: suggestions for the owner's own pages, taken over by the owner's click (the hub's yes)
    tpl = V.skeleton("de")["Memory/USER.md"]
    assert V.accept_suggestion(tpl, tpl, "# Über mich\n\nIch bin Kim.", D) == "# Über mich\n\nIch bin Kim.\n"
    own = "# Über mich\n\nIch leite Projekte.\n"
    after = V.accept_suggestion(own, tpl, "Antworten bitte kurz, per du.", D)
    assert after.startswith(own) and f"## Added {D}" in after and after.endswith("Antworten bitte kurz, per du.\n")
    with pytest.raises(Refused):
        V.accept_suggestion(own, tpl, "   ", D)
    assert V.suggestion_path("user") == "Memory/USER.md" and V.suggestion_path("HEARTBEAT") == "Memory/HEARTBEAT.md"
    for ref in ("index", "MEMORY", "README.md", "Wiki/SCHEMA.md", "entities/elena-ruiz"):
        with pytest.raises(Refused):
            V.suggestion_path(ref)


def test_keys_that_name_the_same_thing_are_found_across_spellings_and_languages():
    # found in the assistant's evals 2026-12-12: "Workshop Dates", "Workshop Datum", "Workshop_Termin" written next to
    # the page's "Workshop-Termin" -- or on MEMORY while Elena's page had it
    f = V.skeleton("de")
    f["Wiki/entities/elena-ruiz.md"] = P.set_state(P.new_page("Elena Ruiz", "Workshops."), "Workshop-Termin",
                                                   "9.-10. Dezember", "Mail", D)
    for key in ("Workshop Dates", "Workshop Datum", "workshop_termin", "Workshoptermine"):
        hits = V.similar_keys(f, "Wiki/entities/elena-ruiz.md", key)
        assert [(h["page"], h["key"]) for h in hits] == [("Wiki/entities/elena-ruiz.md", "Workshop-Termin")], key
    assert V.similar_keys(f, "Wiki/entities/elena-ruiz.md", "Workshop-Termin") == []       # the same key: replaced
    assert V.similar_keys(f, "Wiki/entities/elena-ruiz.md", "Telefon") == []
    # on MEMORY: a wiki page's key (even the very same) is named, so the fact goes to its page
    assert [h["page"] for h in V.similar_keys(f, "Memory/MEMORY.md", "Workshop-Termin")] == \
        ["Wiki/entities/elena-ruiz.md"]
    # another wiki page doesn't count (every project may have its own "Status")
    assert V.similar_keys(f, "Wiki/entities/jonas-berg.md", "Workshop-Termin") == []


def test_the_briefing_shows_the_wiki_pages_current_facts_with_page_and_key():
    # found in the assistant's evals 2026-12-12: with only the index line the models wrote a changed date on MEMORY or
    # under a new key -- the briefing names where each fact lives and its exact key
    f = _brain()
    f["Memory/USER.md"] = "# About me\n\nKim."
    f["Wiki/entities/elena-ruiz.md"] = P.set_state(f["Wiki/entities/elena-ruiz.md"], "Workshop room", "B 2.14",
                                                   "mail", D)
    b = V.briefing(f, D, 20000)
    assert "=== Current facts on wiki pages" in b
    assert "- entities/elena-ruiz: **Workshop room**: B 2.14" in b
    assert b.index("[[entities/elena-ruiz]]") < b.index("- entities/elena-ruiz: **Workshop room**")
