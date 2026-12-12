"""The routine runner against a stand-in gateway: a due routine becomes one assistant job, its start and result land
in the day's log, a failed start is retried only after a pause and only within the grace time."""
import datetime as dt
import json

import httpx

from brain_plugin import routines as R
from brain_plugin import runner as RN
from brain_plugin import store as S
from brain_plugin.brain import Brain


class Gateway:
    def __init__(self, answer=202):
        self.answer, self.posted, self.status = answer, [], "running"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1/assistant/jobs":
            self.posted.append(json.loads(request.content))
            if self.answer != 202:
                return httpx.Response(self.answer, json={"detail": "no assistant plugin is installed"})
            return httpx.Response(202, json={"id": "assistant.j1", "status": "queued"})
        if request.method == "GET" and request.url.path == "/v1/assistant/jobs/assistant.j1":
            body = {"id": "assistant.j1", "status": self.status}
            if self.status == "done":
                body["result"] = {"text": "Zwei neue Mails, ein Termin um 10 Uhr.\nMehr Text."}
            return httpx.Response(200, json=body)
        return httpx.Response(404)


def setup(tmp_path, gw, now):
    b = Brain(S.LocalStore(str(tmp_path / "brain")), "de", clock=lambda: now[0].date().isoformat())
    routine = R.from_settings({"morning": True}, "de")
    clock = lambda: now[0]
    run = RN.Runner(lambda: routine, "http://gw", RN.RunBook(tmp_path / "runs.json"),
                    lambda line: b.log("daily", line, None), transport=httpx.MockTransport(gw), clock=clock)
    return b, run


async def test_a_due_routine_runs_once_and_its_result_is_logged(tmp_path):
    gw, now = Gateway(), [dt.datetime(2026, 12, 11, 7, 30, 5)]
    b, run = setup(tmp_path, gw, now)
    await run.tick()
    await run.tick()
    assert len(gw.posted) == 1 and "HEARTBEAT" in gw.posted[0]["goal"]
    gw.status = "done"
    now[0] += dt.timedelta(minutes=3)
    await run.tick()
    log = (await b.read("daily"))["text"]
    assert "Routine 'Morgen-Check-in' gestartet (Auftrag assistant.j1)" in log
    assert "Routine 'Morgen-Check-in' fertig: Zwei neue Mails, ein Termin um 10 Uhr. Mehr Text." in log
    await run.tick()
    assert log.count("fertig") == (await b.read("daily"))["text"].count("fertig")      # noted once


async def test_not_due_at_other_times(tmp_path):
    gw, now = Gateway(), [dt.datetime(2026, 12, 12, 7, 30)]        # Saturday
    _, run = setup(tmp_path, gw, now)
    await run.tick()
    now[0] = dt.datetime(2026, 12, 11, 9, 0)                        # Friday, past the grace time
    await run.tick()
    assert gw.posted == []


async def test_a_failed_start_is_retried_after_a_pause(tmp_path):
    gw, now = Gateway(answer=503), [dt.datetime(2026, 12, 11, 7, 30)]
    b, run = setup(tmp_path, gw, now)
    await run.tick()
    now[0] += dt.timedelta(seconds=60)
    await run.tick()
    assert len(gw.posted) == 1                                      # not before RETRY_S
    gw.answer = 202
    now[0] += dt.timedelta(seconds=RN.RETRY_S)
    await run.tick()
    assert len(gw.posted) == 2
    log = (await b.read("daily"))["text"]
    assert log.count("konnte nicht starten") == 1 and "no assistant plugin" in log and "gestartet" in log
