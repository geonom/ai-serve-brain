# ai-serve-brain

A second brain for [ai-serve](https://github.com/geonom/ai-serve)'s agents: Markdown notes in a folder of your
Nextcloud (or a folder on this computer) that the assistant ([ai-serve-assistant](https://github.com/geonom/ai-serve-assistant))
and other agents using ai-serve's tool hub read and keep up to date. AGPL-3.0, alpha.

The folder layout and the "state or event" rule follow
[coleam00/claude-code-second-brain](https://github.com/coleam00/claude-code-second-brain) (MIT), which builds on
Karpathy's LLM-wiki idea. Here the rules are kept by the plugin itself rather than by the model, because smaller local
models follow written rules less reliably.

## What is in the folder

```
README.md                 what this folder is
Memory/MEMORY.md          what is true now and what is due -- agents read it first
Memory/SOUL.md            how agents behave and write            (only you change it)
Memory/USER.md            about you                               (only you change it)
Memory/core-memories.md   things to keep in mind for good         (only you change it)
Memory/HEARTBEAT.md       what the morning check-in looks at      (only you change it)
Memory/daily/<date>.md    one log per day
Wiki/index.md             every wiki page, one line each
Wiki/entities/ concepts/ comparisons/ sources/   one page per person, project, idea, comparison, read source
Wiki/raw/                 sources saved exactly as read, never changed
```

Every page has a short summary, then `## Current State` (one dated line per thing that has one value, with where it
came from) and `## Log` (what happened). An agent changes a page in two ways only:

- **a current fact** replaces its line under `## Current State`; the old line moves to `## Log` by itself:

  ```
  ## Current State
  - **Workshop dates** (2026-12-04): Dec 15 - Dec 16 (source: call with Elena)

  ## Log
  - (2026-12-04) Superseded: **Workshop dates** (2026-12-01): Dec 9 - Dec 10 (source: mail from Elena)
  ```

- **something that happened** is added to `## Log` (or to today's log).

Agents never delete, rename or rewrite a page, and never change the pages marked "only you" on their own: they may
suggest a text for one (`brain_suggest`), which ai-serve shows you to accept with a click or decline -- written only on
your yes, replacing the page only while it is still the empty template, else added at its end. Every change is written
back only if nobody changed the file meanwhile, so what you type in Nextcloud or Obsidian is not overwritten. You can
change anything yourself.

## Tools

| Tool | What it does |
|---|---|
| `brain_briefing` | what an agent reads first: SOUL, the current state, USER, the index, today's log (within a length) |
| `brain_read`, `brain_search` | one page (in parts for long ones); pages containing all given words |
| `brain_check` | links to missing pages, pages missing from the index or a section, two current values for one key, keys that look alike, undated lines, facts not confirmed for 30 days -- reported, never fixed on its own |
| `brain_set_state`, `brain_log` | a current fact (with its source); a line about something that happened |
| `brain_new_page`, `brain_save_source` | a wiki page, listed in the index; a source saved as read |
| `brain_suggest` | a text for one of your own pages (USER, SOUL, core memories, HEARTBEAT) -- always asks you first |
| `brain_setup` | a new brain from your answers to the setup dialog in one go: a page per person and project with their facts, and your USER.md -- always asks you first, only while USER.md is still the template |

A new brain's briefing (while `Memory/USER.md` is still the template) asks the agent to offer a short setup dialog: a
few questions about your work, people, projects and how you like answers, then pages for the people and projects and
a suggested text for `USER.md` for you to accept.

All are marked as your personal data: ai-serve offers them to its own assistant and apps once you switch them on,
and to outside agents through MCP only if you allow that too. No GPU, no model: the plugin only keeps files.

## Routines

The plugin can start assistant jobs on a timer (ai-serve's `/v1/assistant/jobs`, so it needs
[ai-serve-assistant](https://github.com/geonom/ai-serve-assistant) and a language model when they run). Set in the
plugin's settings in the dashboard, never from a note in the folder: a routine starts jobs that use tools, so a text
slipped into a page must not be able to make one. All are off until you switch them on:

| Routine | Default time | What it asks the assistant to do |
|---|---|---|
| Morning check-in | Mo-Fr 07:30 | look at what `Memory/HEARTBEAT.md` asks for (new mail, today's events ...) and note what changes |
| Carry the day over | daily 21:00 | turn today's log into current facts, using the keys the pages already have |
| Weekly look back | Fr 16:00 | read the week's logs, run the check, write a short look back into MEMORY's log |

Your own: one per line, `Mo-Fr 12:00 | what to do`. Days as `Mo-Fr`, `Sa,So`, `täglich` / `daily`. Every routine
begins with the briefing, sends and deletes nothing, and notes its start and its result in the day's log. A routine
runs at most once a day, within an hour of its time; one missed (computer off) is not made up later. The plugin has
to be running for them: switch on its autostart in *Apps & Services*.

## Install

In the ai-serve dashboard: *Apps & Services → Plugins → Second brain → Install*, then *Run setup*. Or in your ai-serve
folder:

```sh
./ai-serve plugin add https://github.com/geonom/ai-serve-brain
```

Then, in the plugin's settings in the dashboard, choose where the brain lives:

- **A folder in your Nextcloud:** the address, your user name and an app password (Nextcloud: Settings → Security →
  Create new app password), and the folder's name (made if it isn't there). The login is tried before it is saved.
- **A folder on this computer:** its full path, for example one the Nextcloud desktop app syncs.

The first files are written where none are yet, in German or English. Then switch the tools on under *Access & API →
Tools for agents*.

## Tests

```sh
.venv/bin/python -m pytest -q
```

They use a stand-in WebDAV server on this computer, never a real Nextcloud.
