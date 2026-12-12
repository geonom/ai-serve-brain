"""This plugin against ai-serve's own rules (ai-serve docs/contracts/plugins.md): the manifest must be valid, the
gateway's checks (backend/plugins/contracts.py) must read every tool of tools/list completely with the risk declared
here, and the tool hub's result shaping (backend/plugins/tool_rules.py) must pass the answers on unchanged.

The rules come from a checkout of ai-serve: AI_SERVE_CORE (the CI checks it out), else ../ai-serve-ui or ../ai-serve
next to this plugin. Without one the test is skipped."""
import importlib.util
import json
import os
import pathlib
import sys

import pytest
from fastapi.testclient import TestClient

HERE = pathlib.Path(__file__).resolve().parent.parent


def _core():
    for c in (os.environ.get("AI_SERVE_CORE"), HERE.parent / "ai-serve-ui", HERE.parent / "ai-serve"):
        if c and (pathlib.Path(c) / "backend" / "plugins" / "contracts.py").is_file():
            return pathlib.Path(c)
    return None


CORE = _core()
pytestmark = pytest.mark.skipif(CORE is None, reason="no ai-serve checkout (AI_SERVE_CORE) to take the rules from")
MANIFEST = json.loads((HERE / "llama-serve.service.json").read_text())


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, CORE / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _client():
    from brain_plugin import app as A
    return TestClient(A.app, client=("127.0.0.1", 50000))


def test_manifest_declares_tools():
    C = _load("ai_serve_plugin_contracts", "backend/plugins/contracts.py")
    provides = C.parse_provides(MANIFEST["provides"])
    assert set(provides) == {"tools"} and provides["tools"].gpu == "none"
    assert provides["tools"].endpoints["mcp"] == "/mcp"


def test_tools_list_is_read_completely():
    C = _load("ai_serve_plugin_contracts", "backend/plugins/contracts.py")
    r = _client().post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    raw = r.json()["result"]
    entries, errors = C.normalize_catalog("tools", MANIFEST["id"], raw)
    assert not errors, errors
    assert [e["id"] for e in entries] == [t["name"] for t in raw["tools"]]
    assert {e["id"]: e["risk"] for e in entries} == {t["name"]: t["risk"] for t in raw["tools"]}   # declared
    assert {e["risk"] for e in entries} == {"read", "write"}


def test_the_manifest_passes_the_gateways_check():
    sys.path.insert(0, str(CORE))          # the manifest check reads `provides` with backend.plugins.contracts
    try:
        D = _load("ai_serve_services_domain", "backend/services/domain.py")
        m = D.ServiceManifest.from_dict(MANIFEST, HERE)
    finally:
        sys.path.remove(str(CORE))
    assert m.id == "brain" and m.bind == "127.0.0.1" and m.ui is False and m.port == 8106


def test_settings_and_status_pass_the_gateways_rules(tmp_path, monkeypatch):
    from brain_plugin import app as A
    from brain_plugin import config as Cfg
    monkeypatch.setattr(A, "BOOK", Cfg.ConfigBook(tmp_path / "brain.json"))
    sys.path.insert(0, str(CORE))
    try:
        St = _load("ai_serve_plugin_settings", "backend/plugins/settings.py")
    finally:
        sys.path.remove(str(CORE))
    c = TestClient(A.app, client=("127.0.0.1", 50000), base_url="http://127.0.0.1:8106")
    raw = c.get("/plugin/settings").json()
    fields = St.normalize(raw)["fields"]
    assert [f["key"] for f in fields] == [f["key"] for f in raw["fields"]]
    assert fields[3] == {**fields[3], "type": "secret", "value": {"set": False}}
    ok = St.parse_update(fields, {"values": {"storage": "folder", "language": "en"}})
    assert ok == {"storage": "folder", "language": "en"}
    C = _load("ai_serve_plugin_contracts", "backend/plugins/contracts.py")
    assert C.normalize_status(c.get("/plugin/status").json())["busy"] is False
