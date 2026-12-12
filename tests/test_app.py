"""The plugin's HTTP surface: MCP tools on a local folder and on a stand-in Nextcloud, settings from the dashboard
(checked, the login tried before saving, the app password never shown), status without address or user name."""
import json

import pytest
from fastapi.testclient import TestClient

from brain_plugin import app as A
from brain_plugin import config as Cfg
from tests.fakedav import PASSWORD, USER, FakeDav

BASE = "http://127.0.0.1:8106"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "BOOK", Cfg.ConfigBook(tmp_path / "brain.json"))
    monkeypatch.setitem(A._state, "brain", None)
    monkeypatch.setattr(A, "HOME", tmp_path / "home" / "me")
    return TestClient(A.app, client=("127.0.0.1", 50000), base_url=BASE)


def call(c, tool, **args):
    r = c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": tool, "arguments": args}})
    return r.json()["result"]


def test_not_set_up(client):
    res = call(client, "brain_briefing")
    assert res["isError"] and "dashboard" in res["content"][0]["text"]
    assert {"label": "Brain", "value": "not set up"} in client.get("/plugin/status").json()["facts"]


def test_tools_are_personal_and_declared(client):
    tools = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).json()["result"]["tools"]
    assert len(tools) == 10 and all(t["personal"] for t in tools)
    assert {t["name"] for t in tools if t["risk"] == "write"} == {"brain_set_state", "brain_log", "brain_new_page",
                                                                  "brain_save_source", "brain_suggest", "brain_setup"}
    assert [t["name"] for t in tools if t.get("confirm") == "always"] == ["brain_suggest", "brain_setup"]


def test_a_local_folder(client, tmp_path):
    folder = tmp_path / "home" / "me" / "Nextcloud" / "brain"
    folder.mkdir(parents=True)
    r = client.put("/plugin/settings", json={"values": {"storage": "folder", "local_folder": str(folder)}})
    assert r.status_code == 200, r.text
    assert (folder / "Memory" / "MEMORY.md").is_file() and (folder / "README.md").read_text().startswith("# Zweites")
    assert call(client, "brain_set_state", page="MEMORY", key="Next step", value="test the brain",
                source="the owner said")["isError"] is False
    brief = call(client, "brain_briefing")["structuredContent"]["briefing"]
    assert "test the brain" in brief
    res = call(client, "brain_log", page="SOUL", event="x")
    assert res["isError"] and "owner" in res["content"][0]["text"]


def test_a_system_folder_is_refused(client):
    r = client.put("/plugin/settings", json={"values": {"storage": "folder", "local_folder": "/etc"}})
    assert r.status_code == 400 and "local_folder" in r.json()["errors"]
    assert "Systemordner" in r.json()["errors_i18n"]["de"]["local_folder"]


def test_nextcloud_login_is_tried_before_saving(client):
    with FakeDav() as dav:
        bad = {"storage": "nextcloud", "url": dav.url, "user": USER, "app_password": "wrong", "folder": "brain"}
        r = client.put("/plugin/settings", json={"values": bad})
        assert r.status_code == 400 and "app_password" in r.json()["errors"]
        assert "abgelehnt" in r.json()["errors_i18n"]["de"]["app_password"]
        assert client.get("/plugin/settings").json()["fields"][0]["value"] is None        # nothing saved
        r = client.put("/plugin/settings", json={"values": {**bad, "app_password": PASSWORD}})
        assert r.status_code == 200, r.text
        fields = {f["key"]: f for f in r.json()["fields"]}
        assert fields["app_password"]["value"] == {"set": True} and PASSWORD not in json.dumps(r.json())
        assert "brain/Memory/MEMORY.md" in dav.state.files
        assert call(client, "brain_new_page", kind="entities", name="Test Person",
                    summary="Made by a test.")["isError"] is False
        assert "brain/Wiki/entities/test-person.md" in dav.state.files
        facts = client.get("/plugin/status").json()["facts"]
        assert {"label": "Brain", "value": "Nextcloud, folder brain"} in facts
        assert USER not in json.dumps(facts) and "127.0.0.1" not in json.dumps(facts)
        # changing the folder keeps the password (an empty secret is left out by ai-serve)
        r = client.put("/plugin/settings", json={"values": {"folder": "brain2"}})
        assert r.status_code == 200 and "brain2/README.md" in dav.state.files


def test_http_only_for_this_computer(client):
    r = client.put("/plugin/settings", json={"values": {"storage": "nextcloud", "url": "http://cloud.example.org",
                                                         "user": "u", "app_password": "p"}})
    assert r.status_code == 400 and "url" in r.json()["errors"]


def test_settings_only_from_this_machine(client):
    assert client.get("/plugin/settings", headers={"Origin": "http://evil.example"}).status_code == 403
    far = TestClient(A.app, client=("192.168.1.9", 50000), base_url=BASE)
    assert far.get("/plugin/settings").status_code == 403
    assert far.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 403


def test_routines_in_the_settings(client, tmp_path):
    folder = tmp_path / "home" / "me" / "brain"
    folder.mkdir(parents=True)
    r = client.put("/plugin/settings", json={"values": {"storage": "folder", "local_folder": str(folder),
                                                         "morning": True, "morning_at": "Mo 25:00"}})
    assert r.status_code == 400 and "morning_at" in r.json()["errors"]
    r = client.put("/plugin/settings", json={"values": {"storage": "folder", "local_folder": str(folder),
                                                         "morning": True, "own_routines": ["Mo-Fr 12:00 | Mittag"]}})
    assert r.status_code == 200, r.text
    fields = {f["key"]: f for f in r.json()["fields"]}
    assert fields["morning"]["value"] is True and fields["morning_at"]["value"] == "Mo-Fr 07:30"
    assert fields["evening"]["value"] is False and fields["own_routines"]["value"] == ["Mo-Fr 12:00 | Mittag"]
    facts = {f["label"]: f["value"] for f in client.get("/plugin/status").json()["facts"]}
    assert facts["Next routine"].split(",")[0] in ("Morgen-Check-in", "Mittag")
    r = client.put("/plugin/settings", json={"values": {"own_routines": ["kaputt"]}})
    assert r.status_code == 400 and "own_routines" in r.json()["errors"]
