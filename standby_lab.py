import argparse
import json
import os
import secrets
import select
import subprocess
import sys
import tempfile
from contextlib import ExitStack, closing
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlencode


class Desk:
    def __init__(self, db, role, key):
        self.db = db
        self.env = dict(os.environ, STANDBY_ROLE=role, STANDBY_SHARED_KEY=key)
        self.proc = None
        self.port = 0

    def start(self):
        self.proc = subprocess.Popen(
            [sys.executable, "-B", "-m", "rounds.http_service", "--db", str(self.db),
             "--port", str(self.port)], env=self.env, stdout=subprocess.PIPE, text=True,
        )
        try:
            if not select.select([self.proc.stdout], [], [], 8)[0]:
                raise RuntimeError("service startup timed out")
            prefix = "Listening on 127.0.0.1:"
            ready = self.proc.stdout.readline().strip()
            if not ready.startswith(prefix):
                raise RuntimeError(f"unexpected startup response: {ready!r}")
            self.port = int(ready[len(prefix):])
        except BaseException:
            self.stop()
            raise

    def stop(self):
        if self.proc is None:
            return
        proc, self.proc = self.proc, None
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=4)
        finally:
            proc.stdout.close()

    def request(self, path, body=None, *, status=200, drop=False, **query):
        method = "GET" if body is None else "POST"
        target = "/" + path + ("?" + urlencode(query) if query else "")
        payload = None if body is None else json.dumps(body).encode()
        headers = {} if body is None else {"Content-Type": "application/json"}
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=5)) as conn:
            conn.request(method, target, body=payload, headers=headers)
            response = conn.getresponse()
            raw = response.read()
        if response.status != status:
            raise AssertionError(f"{method} {target}: expected {status}, got {response.status}: {raw!r}")
        return None if drop else json.loads(raw)


S = {"session_id": "relay"}
R1 = dict(S, turn_id="R1")
R2 = dict(S, turn_id="R2")
G = {"grant_id": "relay-1"}
GRANT = dict(R1, **G)
TICK = dict(G, beat=2)


def register(main, session, turn_ids):
    main.request("register_session", dict(session, turns=[
        {"turn_id": turn, "speaker": f"Speaker {turn}", "quota": 1} for turn in turn_ids
    ]))


def capture(main, seat, beat):
    return main.request("hand_back_facts", dict(R1, seat=seat, beat=beat))["delivery"]


def prepare(main, split=False):
    register(main, S, ("R1", "R2"))
    opening = main.request("open_round", dict(R1, request_id="open-1"))["opening"]
    main.request("clock", dict(S, beat=1, seal=False))
    if split:
        main.request("pause_action", dict(R1, seat="judge", action="pause", operation_id="j1"))
    main.request("clock", dict(S, beat=1, seal=True))
    judge = capture(main, "judge", 1)
    main.request("clock", dict(S, beat=2, seal=False))
    if split:
        main.request("pause_action", dict(R1, seat="judge", action="resume", operation_id="j2"))
        main.request("clock", dict(S, beat=2, seal=True))
        main.request("receive_evidence", capture(main, "judge", 2))
        return opening, capture(main, "host", 2), judge
    main.request("receive_evidence", judge)
    return opening, capture(main, "host", 1), judge


def probe(main, spare):
    opening, host, _ = prepare(main)
    pending = main.request("tick", dict(R1, beat=2))
    assert (pending["mic_open"], pending["status"], pending["cutoff"]) == (True, "pending", None)
    spare.request("receive_evidence", host, status=404)
    main.request("receive_evidence", host, drop=True)
    main.stop()
    main.start()
    final = main.request("tick", dict(R1, beat=3))
    assert (final["business_end_beat"], final["cutoff"]["beat"]) == (1, 3)
    assert main.request("floor_history", **R1)["actions"] == [opening, final["cutoff"]]
    print(json.dumps({"ordinary_missing_fact": pending["status"], "ordinary_report": main.request("round_report", **R1)}))


def rejected_packets(main, spare):
    other = {"session_id": "other"}
    other_round = dict(other, turn_id="R1")
    register(main, other, ("R1",))
    opening = main.request("open_round", dict(other_round, request_id="other-open"))["opening"]
    main.request("clock", dict(other, beat=1, seal=True))
    wrong = main.request("hand_back_facts", dict(other_round, seat="host", beat=1))["delivery"]
    main.request("clock", dict(S, beat=2, seal=True))
    outside = capture(main, "host", 2)
    for delivery in (wrong, outside):
        fact = main.request("standby_fact", delivery)["fact"]
        spare.request("standby_facts", dict(G, fact=fact), status=409)
    return opening


def finish_book(main, opening, first_report):
    beat = opening["beat"] + 1
    main.request("clock", dict(S, beat=beat, seal=True))
    for seat in ("judge", "host"):
        issued = main.request("hand_back_facts", dict(R2, seat=seat, beat=beat))
        main.request("receive_evidence", issued["delivery"])
    main.request("tick", dict(R2, beat=beat))
    book = main.request("close_session", S)
    assert [entry["turn_id"] for entry in book["rounds"]] == ["R1", "R2"]
    assert book["rounds"][0] == first_report
    main.stop()
    main.start()
    assert main.request("close_session", S) == book
    return book


def trial(main, spare, mode):
    opening, host, judge = prepare(main, split=mode == "pending")
    fact = main.request("standby_fact", host)["fact"]
    main.request("standby_fact", dict(host, fact_id=host["fact_id"] + 1000), status=404)
    grant = main.request("standby_grants", GRANT)
    assert main.request("standby_grants", GRANT)["handoff"] == grant["handoff"]
    main.request("standby_grants", dict(R2, **G), status=409)
    install = dict(G, handoff=grant["handoff"])
    spare.request("standby_install", install, drop=mode == "cut")
    assert spare.request("standby_grants", **G)["phase"] == "active"
    other_opening = rejected_packets(main, spare) if mode == "cut" else None
    main.stop()
    spare.request("standby_tick", TICK, status=202)
    spare.request("standby_facts", dict(G, fact=fact))
    if mode == "return":
        spare.request("standby_return", G, drop=True)
        spare.stop()
        spare.start()
        spare.request("standby_tick", TICK, status=409)
    else:
        spare.request("standby_tick", TICK, drop=True)
        spare.stop()
        spare.start()
    outcome = spare.request("standby_return", G)
    if mode == "return":
        assert outcome["phase"] == "returned" and outcome["cutoff"] is None
    else:
        cut = outcome["cutoff"]
        assert outcome["phase"] == "cut" and cut["kind"] == "cut" and cut["beat"] == 2
        assert spare.request("standby_tick", TICK)["cutoff"] == cut
    main.start()
    if mode == "cut":
        main.request("receive_evidence", host)
    main.request("tick", dict(R1, beat=3), status=202)
    assert main.request("floor_history", **R1)["actions"] == [opening]
    main.request("open_round", dict(R2, request_id="open-2"), status=409)
    back = dict(G, outcome=outcome["outcome"])
    main.request("standby_reconcile", back, drop=True)
    main.stop()
    main.start()
    assert main.request("standby_reconcile", back)["phase"] == outcome["phase"]
    if mode == "return":
        resumed = main.request("tick", dict(R1, beat=3))
        cut = resumed["cutoff"]
        assert (resumed["business_end_beat"], cut["beat"]) == (1, 3)
    assert main.request("floor_history", **R1)["actions"] == [opening, cut]
    assert main.request("floor_event", **R1, action_id=cut["action_id"]) == cut
    if other_opening is not None:
        actual = main.request("floor_event", session_id="other", turn_id="R1",
                              action_id=other_opening["action_id"])
        assert actual == other_opening
    second = main.request("open_round", dict(R2, request_id="open-2"))["opening"]
    assert second["beat"] >= cut["beat"]
    if mode == "pending":
        assert main.request("round_report", **R1)["status"] == "in_progress"
        main.request("receive_evidence", judge)
        main.request("tick", dict(R1, beat=3))
    report = main.request("round_report", **R1)
    assert report["status"] == "final" and report["cutoff"] == cut
    assert report["business_end_beat"] == (2 if mode == "pending" else 1)
    assert report["actual_cut_beat"] == (3 if mode == "return" else 2)
    book = finish_book(main, second, report)
    print(json.dumps({"case": mode, "standby": outcome["phase"], "session_book": book}))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("probe", "cut", "return", "pending", "feature"))
    mode = parser.parse_args().mode
    for case in (("cut", "return", "pending") if mode == "feature" else (mode,)):
        with ExitStack() as stack:
            root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="debate-relay-")))
            key = secrets.token_hex(32)
            spare = Desk(root / "standby.db", "standby", key)
            stack.callback(spare.stop)
            spare.start()
            primary = Desk(root / "primary.db", "main", key)
            primary.env["STANDBY_PEER"] = f"http://127.0.0.1:{spare.port}"
            stack.callback(primary.stop)
            primary.start()
            if case == "probe":
                probe(primary, spare)
            else:
                trial(primary, spare, case)


if __name__ == "__main__":
    main()
