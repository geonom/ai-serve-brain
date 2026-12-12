"""Where the brain lives, set in ai-serve's dashboard: a Nextcloud folder (address, user name, an app password, the
folder) or a folder on this computer; and the language of its first files. Kept in brain.json next to the plugin
(0600, never in git); the app password is never shown again. Tests: tests/test_app.py."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Dict, Optional

from brain_plugin import policy
from brain_plugin import routines as RT
from brain_plugin import store as S
from brain_plugin.pages import Refused as Refused_


ROUTINE_KEYS = tuple(k for rid in RT.PRESET_IDS for k in (rid, f"{rid}_at")) + ("own_routines",)


class Refused(ValueError):
    def __init__(self, key: str, message: str):
        super().__init__(message)
        self.key = key


@dataclass(frozen=True)
class Config:
    storage: str = ""              # "nextcloud" | "folder" | "" (not set up)
    url: str = ""
    user: str = ""
    app_password: str = ""
    folder: str = "ai-serve-brain"
    local_folder: str = ""
    language: str = "de"
    routines: Dict[str, Any] = field(default_factory=dict)     # the routine fields of the settings (routines.py)

    def ready(self) -> bool:
        if self.storage == "nextcloud":
            return bool(self.url and self.user and self.app_password and self.folder)
        return self.storage == "folder" and bool(self.local_folder)

    def store(self, transport=None):
        if self.storage == "nextcloud":
            return S.WebDavStore(self.url, self.user, self.app_password, self.folder, transport=transport)
        return S.LocalStore(self.local_folder)

    def where(self) -> str:
        """For the status: no address, no user name."""
        if not self.ready():
            return "not set up"
        return f"Nextcloud, folder {self.folder}" if self.storage == "nextcloud" else f"folder {self.local_folder}"


class ConfigBook:
    def __init__(self, file: Path):
        self.file = Path(file)

    def get(self) -> Config:
        if not self.file.exists():
            return Config()
        d = json.loads(self.file.read_text(encoding="utf-8"))
        kept = {k: v for k, v in d.items() if k in Config.__dataclass_fields__ and isinstance(v, str)}
        if isinstance(d.get("routines"), dict):
            kept["routines"] = d["routines"]
        return Config(**kept)

    def save(self, c: Config) -> None:
        tmp = self.file.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(asdict(c), f)
        os.replace(tmp, self.file)


def merged(old: Config, values: Dict[str, Any], home: Optional[Path] = None) -> Config:
    """The settings after a change from the dashboard; checked, else Refused(key, why). An empty app password keeps
    the saved one."""
    v = {k: (x.strip() if isinstance(x, str) else x) for k, x in values.items()}
    c = replace(old, **{k: v[k] for k in ("storage", "url", "user", "folder", "local_folder", "language")
                        if isinstance(v.get(k), str)})
    if isinstance(v.get("app_password"), str) and v["app_password"]:
        c = replace(c, app_password=v["app_password"])
    rv = dict(c.routines)
    for k in ROUTINE_KEYS:
        if k in values:
            rv[k] = values[k]
    try:
        RT.from_settings(rv, c.language)
    except RT.SettingProblem as e:
        raise Refused(e.key, str(e)) from None
    except Refused_ as e:
        raise Refused("own_routines", str(e)) from None
    c = replace(c, routines=rv)
    if c.storage not in ("nextcloud", "folder", ""):
        raise Refused("storage", "choose Nextcloud or a folder on this computer")
    if c.language not in ("de", "en"):
        raise Refused("language", "German or English")
    if c.storage == "nextcloud":
        try:
            c = replace(c, url=S.check_url(c.url))
        except ValueError as e:
            raise Refused("url", str(e)) from None
        if not c.user:
            raise Refused("user", "give your Nextcloud user name")
        if not c.app_password:
            raise Refused("app_password", "give an app password (Nextcloud: Settings -> Security -> Create new app "
                                          "password)")
        try:
            c = replace(c, folder=S.check_folder(c.folder))
        except ValueError as e:
            raise Refused("folder", str(e)) from None
    elif c.storage == "folder":
        try:
            c = replace(c, local_folder=str(policy.check_folder(c.local_folder, home=home)))
        except policy.Refused as e:
            raise Refused("local_folder", str(e)) from None
    return c
