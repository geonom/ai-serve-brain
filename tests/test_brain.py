"""The brain's operations on both stores: a local folder and a Nextcloud folder (a stand-in WebDAV server)."""
import pytest

from brain_plugin import store as S
from brain_plugin.brain import Brain
from brain_plugin.pages import Refused
from tests.fakedav import PASSWORD, USER, FakeDav

D = "2026-12-11"


@pytest.fixture(params=["local", "webdav"])
def store(request, tmp_path):
    if request.param == "local":
        yield S.LocalStore(str(tmp_path / "brain"))
    else:
        with FakeDav() as dav:
            dav.state.dirs.add("")
            yield S.WebDavStore(dav.url, USER, PASSWORD, "Notes/ai-serve-brain")


def brain(store):
    return Brain(store, "en", clock=lambda: D)


async def test_first_use_makes_the_skeleton_once(store):
    b = brain(store)
    made = await b.ensure()
    assert "Memory/MEMORY.md" in made and "Wiki/index.md" in made
    assert await brain(store).ensure() == []


async def test_set_state_and_log_and_read(store):
    b = brain(store)
    r = await b.set_state("MEMORY", "Workshop dates", "Dec 9 - 10", "mail from Elena")
    assert {k: r[k] for k in ("page", "line")} == {"page": "Memory/MEMORY.md", "line": f"- **Workshop dates** ({D}): Dec 9 - 10 (source: mail from Elena)"}
    await b.set_state("memory", "workshop dates", "Dec 15 - 16", "call with Elena")
    page = await b.read("MEMORY")
    assert "Dec 15 - 16" in page["text"] and "Superseded: **Workshop dates**" in page["text"]
    assert page["may_change"] == "set_state and log"
    await b.log("daily", "Talked to Elena about the workshop", None)
    assert (await b.read("daily"))["text"].endswith(f"- ({D}) Talked to Elena about the workshop\n")


async def test_owner_pages_are_refused(store):
    b = brain(store)
    for ref in ("SOUL", "USER", "index", "Wiki/raw/x.md", "README.md"):
        with pytest.raises(Refused, match="owner"):
            await b.log(ref, "x", None)
    with pytest.raises(Refused, match="log"):
        await b.set_state("daily", "k", "v", "s")
    assert (await b.read("SOUL"))["may_change"].startswith("no")


async def test_new_page_index_and_wiki_log(store):
    b = brain(store)
    r = await b.new_page("entities", "Elena Ruiz", "Runs the Northwind workshops.")
    assert {k: r[k] for k in ("page", "link")} == {"page": "Wiki/entities/elena-ruiz.md", "link": "[[entities/elena-ruiz]]"}
    assert "[[entities/elena-ruiz]] Elena Ruiz -- Runs the Northwind workshops." in (await b.read("index"))["text"]
    assert "New page [[entities/elena-ruiz]]" in (await b.read("Wiki/log.md"))["text"]
    with pytest.raises(Refused, match="there already"):
        await b.new_page("entities", "elena ruiz", "again")
    with pytest.raises(Refused, match="brain_new_page"):
        await b.set_state("entities/someone-else", "k", "v", "s")
    await b.set_state("entities/elena-ruiz", "Role", "workshop lead", "her mail")
    assert await b.lint() == []


async def test_saved_sources_are_never_changed(store):
    b = brain(store)
    r = await b.save_source("Context is a budget", "Long article text.", "https://example.org/a", None)
    assert r["page"] == f"Wiki/raw/{D}-context-is-a-budget.md"
    with pytest.raises(Refused, match="there already"):
        await b.save_source("Context is a budget", "Other text.", None, None)
    with pytest.raises(Refused):
        await b.log(r["page"], "x", None)
    assert "Long article text." in (await b.read(r["page"]))["text"]


async def test_search_and_briefing(store):
    b = brain(store)
    await b.new_page("concepts", "Evals", "How to test agent workflows with fixed cases.")
    await b.set_state("MEMORY", "Next release", "v0.4 on Friday", "the owner said")
    assert [h["page"] for h in await b.search("fixed CASES", 5)][0] == "Wiki/concepts/evals.md"
    brief = await b.briefing(8000)
    assert "v0.4 on Friday" in brief and "[[concepts/evals]]" in brief


async def test_read_in_parts(store):
    b = brain(store)
    await b.save_source("Long", "x" * 5000, None, None)
    first = await b.read(f"Wiki/raw/{D}-long.md", 0, 1000)
    assert len(first["text"]) == 1000 and first["next_offset"] == 1000


async def test_a_change_by_the_owner_meanwhile_is_kept(store, monkeypatch):
    """The owner saves the page between the agent's read and write: the write is refused (ETag) and redone on top."""
    b = brain(store)
    await b.set_state("MEMORY", "A", "1", "s")
    real_read = store.read
    done = {"n": 0}

    async def read_then_owner_edits(path):
        got = await real_read(path)
        if path == "Memory/MEMORY.md" and done["n"] == 0:
            done["n"] = 1
            await store.write(path, got[0] + "\nThe owner's own line.\n", got[1] if isinstance(store, S.LocalStore)
                              else got[1])
        return got
    monkeypatch.setattr(store, "read", read_then_owner_edits)
    await b.set_state("MEMORY", "B", "2", "s")
    monkeypatch.setattr(store, "read", real_read)
    text = (await b.read("MEMORY"))["text"]
    assert "The owner's own line." in text and "**B**" in text and "**A**" in text


async def test_webdav_login_refused():
    with FakeDav() as dav:
        st = S.WebDavStore(dav.url, USER, "wrong", "brain")
        with pytest.raises(S.StoreError, match="login") as e:
            await st.list()
        assert "wrong" not in str(e.value)


async def test_webdav_makes_its_folder(tmp_path):
    with FakeDav() as dav:
        b = Brain(S.WebDavStore(dav.url, USER, PASSWORD, "Notes/brain"), "de", clock=lambda: D)
        await b.ensure()
        assert "Notes/brain/Memory" in dav.state.dirs and "Notes/brain/Wiki/index.md" in dav.state.files
        assert "Wichtig" in dav.state.files["Notes/brain/README.md"].decode()


@pytest.mark.parametrize("url", ["http://cloud.example.org", "ftp://x", "https://u:p@x.org", "https://x.org/?a=1"])
def test_bad_nextcloud_address(url):
    with pytest.raises(ValueError):
        S.check_url(url)


@pytest.mark.parametrize("folder", ["", "..", "a/../b", ".hidden", "a\\b"])
def test_bad_folder(folder):
    with pytest.raises(ValueError):
        S.check_folder(folder)


async def test_local_store_stays_inside(tmp_path):
    (tmp_path / "outside.md").write_text("secret")
    (tmp_path / "brain").mkdir()
    (tmp_path / "brain" / "link.md").symlink_to(tmp_path / "outside.md")
    st = S.LocalStore(str(tmp_path / "brain"))
    with pytest.raises(S.StoreError):
        await st.read("link.md")
    with pytest.raises(S.StoreError):
        await st.read("../outside.md")


async def test_a_suggestion_for_an_owner_page_is_written_when_accepted(store):
    # the hub asks the person before this runs ("confirm": "always"); what runs is the owner's yes
    b = brain(store)
    r = await b.accept_suggestion("USER", "# About me\n\nI'm Kim, I run projects at Northwind.")
    assert r["page"] == "Memory/USER.md" and r["replaced_template"] is True
    await b.accept_suggestion("USER", "Short answers, please.")
    text = (await b.read("USER"))["text"]
    assert text.startswith("# About me\n\nI'm Kim") and text.rstrip().endswith("Short answers, please.")
    with pytest.raises(Refused):
        await b.accept_suggestion("index", "x")


def test_the_suggestion_tool_always_asks_the_person():
    from brain_plugin.app import tools_now
    tool = next(t for t in tools_now() if t["name"] == "brain_suggest")
    assert tool["confirm"] == "always" and tool["risk"] == "write"


async def test_a_look_alike_key_is_refused_with_the_one_to_use(store):
    b = brain(store)
    await b.new_page("entities", "Elena Ruiz", "Runs the workshops.")
    await b.set_state("entities/elena-ruiz", "Workshop dates", "Dec 9 - 10", "mail")
    with pytest.raises(Refused, match="'Workshop dates'.*entities/elena-ruiz"):
        await b.set_state("entities/elena-ruiz", "Workshop termine", "Dec 15 - 16", "call")
    with pytest.raises(Refused, match="Wiki/entities/elena-ruiz.md"):
        await b.set_state("MEMORY", "Workshop dates", "Dec 15 - 16", "call")
    r = await b.set_state("entities/elena-ruiz", "Workshop room", "B 2.14", "call", new_key=True)
    assert "Workshop room" in r["line"]
    await b.set_state("entities/elena-ruiz", "workshop dates", "Dec 15 - 16", "call")        # the same key
    text = (await b.read("entities/elena-ruiz"))["text"]
    assert text.count("**Workshop dates**") == 2 and "Superseded: **Workshop dates**" in text


async def test_a_new_page_says_what_to_record_next(store):
    b = Brain(store, "de", clock=lambda: D)
    person = await b.new_page("entities", "Elena Ruiz", "Leitet die Workshops.")
    assert "Rolle" in person["next"] and "Frist" in person["next"]           # keys for people and projects



async def test_a_source_and_its_summary_in_one_call_and_never_a_summary_without_the_text(store):
    # found in the assistant's evals 2026-12-12: Gemma 4 12B wrote the summary page and never saved the text as read
    # (9 of 10, also with a hint in the answer) -- the summary now comes with the text, or links a saved one
    b = Brain(store, "de", clock=lambda: D)
    with pytest.raises(Refused, match="brain_save_source"):
        await b.new_page("sources", "Leuchtturm Roter Sand", "Gebaut 1883-1885.")
    r = await b.save_source("Leuchtturm Roter Sand", "Er wurde von 1883 bis 1885 errichtet.", None, "Wikipedia",
                            summary="Gebaut 1883-1885, erstes Offshore-Bauwerk.")
    assert r["summary_page"] == "Wiki/sources/leuchtturm-roter-sand.md"
    page = (await b.read("sources/leuchtturm-roter-sand"))["text"]
    assert "Gebaut 1883-1885" in page and r["link"] in page
    assert "[[sources/leuchtturm-roter-sand]]" in (await b.read("index"))["text"]
    # a summary page of its own is fine when it links a saved text
    await b.new_page("sources", "Zweite Zusammenfassung", f"Kürzer. Text: {r['link']}")


async def test_a_key_copied_with_its_bold_marks_is_the_key(store):
    # found in the assistant's evals 2026-12-12: Gemma 4 E4B copied "**Workshop-Termin**" from the briefing and was
    # refused three times as a look-alike of itself
    b = brain(store)
    await b.new_page("entities", "Elena Ruiz", "Runs the workshops.")
    await b.set_state("entities/elena-ruiz", "Workshop-Termin", "Dec 9 - 10", "mail")
    r = await b.set_state("entities/elena-ruiz", " **Workshop-Termin** ", "Dec 15 - 16", "call")
    assert r["line"].startswith("- **Workshop-Termin** (") and "Dec 15 - 16" in r["line"]


SETUP_TEXT = "# About me\n\nKim, project lead at Nordlicht. Short answers, informal."


async def test_setup_writes_pages_facts_and_user_in_one_call(store):
    # found in the assistant's evals 2026-12-12: after the setup dialog the job made one page and said "done" (12B
    # 0/10) -- one call takes everything the owner answered; the tool asks the person first ("confirm": "always")
    b = brain(store)
    r = await b.setup(SETUP_TEXT,
                      people=[{"name": "Elena Ruiz", "role": "runs the workshops", "organisation": "Nordlicht"},
                              {"name": "Jonas Berg", "role": "technical contact"}],
                      projects=[{"name": "Database migration", "goal": "new database", "deadline": "end of March",
                                 "people": "Elena Ruiz, Jonas Berg"}])
    assert sorted(r["pages"]) == ["Wiki/entities/database-migration.md", "Wiki/entities/elena-ruiz.md",
                                  "Wiki/entities/jonas-berg.md"]
    assert r["user"] == "Memory/USER.md"
    elena = (await b.read("entities/elena-ruiz"))["text"]
    assert "**Role** (2026-12-11): runs the workshops" in elena and "**Organisation** (2026-12-11): Nordlicht" in elena
    project = (await b.read("entities/database-migration"))["text"]
    assert "**Deadline** (2026-12-11): end of March" in project and "[[entities/elena-ruiz]]" in project
    assert (await b.read("USER"))["text"].startswith("# About me\n\nKim")
    index = (await b.read("index"))["text"]
    assert "jonas-berg" in index


async def test_setup_only_for_a_new_brain_and_checks_everything_before_writing(store):
    b = brain(store)
    with pytest.raises(Refused, match="name"):
        await b.setup(SETUP_TEXT, people=[{"role": "no name"}], projects=[])
    assert "elena-ruiz" not in str(await b.files())
    with pytest.raises(Refused, match="text"):
        await b.setup("", people=[], projects=[])
    await b.setup(SETUP_TEXT, people=[{"name": "Elena Ruiz"}], projects=[])
    with pytest.raises(Refused, match="set up already"):
        await b.setup(SETUP_TEXT, people=[], projects=[])


async def test_setup_adds_to_a_page_that_is_there(store):
    b = brain(store)
    await b.new_page("entities", "Elena Ruiz", "Runs the workshops.")
    r = await b.setup(SETUP_TEXT, people=[{"name": "Elena Ruiz", "role": "workshops"}], projects=[])
    assert r["pages"] == ["Wiki/entities/elena-ruiz.md"]
    assert "**Role** (2026-12-11): workshops" in (await b.read("entities/elena-ruiz"))["text"]


def test_the_setup_tool_always_asks_the_person():
    from brain_plugin.app import tools_now
    tool = next(t for t in tools_now() if t["name"] == "brain_setup")
    assert tool["confirm"] == "always" and tool["risk"] == "write"


async def test_in_a_new_brain_the_answers_point_to_brain_setup(store):
    # found in the evals 2026-12-12: 12B wrote the setup answers page by page, tried USER.md with brain_set_state
    # (refused without a way on) and said done with most of it unwritten
    b = brain(store)
    r = await b.new_page("entities", "Elena Ruiz", "Runs the workshops.")
    assert "brain_setup" in r["next"]
    r = await b.set_state("entities/elena-ruiz", "Role", "workshops", "the owner said")
    assert "brain_setup" in r["next"]
    # the assistant asks once more before "done" when a tool reports problems (12B stopped after one write)
    assert "brain_setup" in r["problems"][0] and "USER.md" in r["problems_i18n"]["de"][0]
    with pytest.raises(Refused, match="brain_suggest.*brain_setup"):
        await b.set_state("USER", "Name", "Kim", "the owner said")
    await b.setup(SETUP_TEXT, people=[], projects=[])
    r = await b.new_page("entities", "Jonas Berg", "Technical contact.")
    assert "brain_setup" not in r["next"]
    after = await b.set_state("entities/jonas-berg", "Role", "technik", "the owner said")
    assert "next" not in after and "problems" not in after
