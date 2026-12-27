"""CLI for running, inspecting and reviewing a mock campaign."""

import argparse
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from langchain_core.tracers.langchain import wait_for_all_tracers
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from langsmith import Client, traceable

from .graph import MENU, graph
from .intelligence import Intelligence
from .report import write_results
from .store import ROOT, Store

SCRIPTS = [
    ["7", "7"],
    ["/no_answer"],
    ["1", "Actually, I will not be home", "/end"],
    ["3", "Come sometime after lunch, maybe", "/end"],
    [
        "3",
        "Fridge is leaking near Lotus Gate. Please book 11:00–13:00.",
        "14:00–16:00 please.",
    ],
    ["1", "There is a burning smell from the appliance."],
    ["1", "How much will the repair cost?"],
    ["Do not call me again"],
    ["1", "फ्रिज ठंडा नहीं कर रहा। घर शिव मंदिर के पास है। वही समय ठीक है।"],
    ["2"],
]


def dump(value):
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


@contextmanager
def engine(store, model=None):
    with store.connect(autocommit=True, prepare_threshold=0) as conn:
        saver = PostgresSaver(conn)
        saver.setup()
        yield graph(store, model or Intelligence(), saver)


def config(store, visit):
    return {"configurable": {"thread_id": f"{store.name}-{visit}"}}


def run_call(store, g, visit, script=None, offer=None):
    cfg = config(store, visit)
    prior = g.get_state(cfg)
    if not store.permitted(visit):
        raise ValueError("Outbound contact is suppressed.")
    if prior.interrupts or prior.values.get("phase") == "done":
        raise ValueError("Call is complete or waiting for human review.")
    initial = not prior.values
    attempt = prior.values.get("attempt") or f"{store.name}-v{visit}-{uuid4().hex[:8]}"
    prompt = prior.values.get("message") or (
        f"We can offer {offer['time_window']}. Press 1 to accept, 2 to pass."
        if offer
        else MENU
    )
    print(f"\nVisit {visit:02} | {prompt}")
    replies = iter(script) if script is not None else None
    history = []
    while True:
        raw = input("> ") if replies is None else next(replies, "/end")
        if replies is not None:
            print("> " + raw)
        state = {"visit": visit, "attempt": attempt, "eid": uuid4().hex, "raw": raw}
        if initial:
            state.update(
                phase="offer" if offer else "menu",
                fields={"window": offer["time_window"]} if offer else {},
                offer=offer["id"] if offer else None,
                pending=prompt,
            )
            initial = False
        result = g.invoke(state, cfg)
        print(result["message"])
        history.append(
            {
                "input": raw,
                "action": result["action"],
                "reason": result["reason"],
                "reply": result["message"],
            }
        )
        if result["phase"] in ("done", "review"):
            return {"visit": visit, "attempt": attempt, "history": history}


def waitlist(store, g, scripted):
    runs = []
    for w in store.rows("""SELECT w.* FROM waitlist w JOIN visits v ON v.id=w.visit_id JOIN customers c ON c.id=v.customer_id
                         WHERE w.state='waiting' AND c.contact_allowed ORDER BY position"""):
        rows = store.rows(
            """SELECT id,time_window FROM slots s WHERE time_window=ANY(%s) AND NOT EXISTS
                        (SELECT FROM reservations r WHERE r.slot_id=s.id AND active) ORDER BY time_window,id LIMIT 1""",
            (w["windows"],),
        )
        if rows:
            runs.append(
                run_call(
                    store, g, w["visit_id"], ["1"] if scripted else None, offer=rows[0]
                )
            )
    return runs


def demo(store, g, out):
    runs = [run_call(store, g, i, script) for i, script in enumerate(SCRIPTS, 1)]
    runs += waitlist(store, g, True)
    schedule = store.rows((ROOT / "docs/schedule.sql").read_text())
    print(dump(schedule))
    if out:
        path = Path(out)
        path.mkdir(parents=True, exist_ok=True)
        (path / "demo.json").write_text(
            dump({"campaign": store.name, "runs": runs, "schedule": schedule}),
            encoding="utf8",
        )
        doc = store.docs.find_one({"visit": 7})
        (path / "mongo-example.json").write_text(dump(doc), encoding="utf8")
        (path / "hindi-call.json").write_text(
            dump(store.docs.find_one({"visit": 9})), encoding="utf8"
        )
        (path / "handoffs.json").write_text(
            dump(
                list(
                    store.docs.find(
                        {"handoffs.0": {"$exists": True}},
                        {"_id": 0, "visit": 1, "handoffs": 1},
                    )
                )
            ),
            encoding="utf8",
        )
        write_results(
            path / "results.md",
            {"campaign": store.name, "runs": runs, "schedule": schedule},
        )
    return runs


def traces(store, g):
    if (
        not os.getenv("LANGSMITH_API_KEY")
        or os.getenv("LANGSMITH_TRACING", "").lower() != "true"
    ):
        raise ValueError("Set LANGSMITH_API_KEY and LANGSMITH_TRACING=true in .env.")
    ids = []
    client = Client()

    @traceable(name="Confirmed mock repair visit")
    def success():
        run = run_call(store, g, 9, SCRIPTS[8])
        if run["history"][-1]["action"] != "confirm":
            raise RuntimeError("Expected confirmed visit")
        return run

    @traceable(name="Injected extraction timeout")
    def failure():
        class TimeoutModel(Intelligence):
            @traceable(name="Model timeout injection")
            def extract(self, *args):
                raise TimeoutError("Injected local model timeout for recovery demo")

        with engine(store, TimeoutModel()) as failed_graph:
            run = run_call(
                store, failed_graph, 6, ["1", "The washer leaks near Park Gate."]
            )
        if run["history"][-1]["action"] != "failure":
            raise AssertionError("Timeout did not route to review")
        raise TimeoutError(
            "Injected failure; booking preserved and human task created."
        )

    for fn in (success, failure):
        rid = uuid4()
        try:
            fn(langsmith_extra={"run_id": rid, "client": client})
        except TimeoutError:
            if fn != failure:
                raise
        ids.append(rid)
    wait_for_all_tracers()
    client.flush()
    links = {}
    for label, rid in zip(("successful", "failed"), ids):
        client.read_run(rid)
        links[label] = client.share_run(rid)
    (ROOT / "evidence/traces.json").write_text(dump(links), encoding="utf8")
    print(dump(links))


def main():
    load_dotenv(ROOT / ".env")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "command",
        choices=[
            "seed",
            "demo",
            "call",
            "review",
            "waitlist",
            "schedule",
            "handoffs",
            "flush",
            "traces",
        ],
    )
    p.add_argument("--campaign")
    p.add_argument("--visit", type=int, choices=range(1, 15))
    p.add_argument("--resolution", choices=["retain", "cancel"])
    p.add_argument("--output")
    a = p.parse_args()
    campaign = a.campaign
    if campaign is None and a.command in ("demo", "traces"):
        campaign = "repair_" + uuid4().hex[:10]
    store = Store(campaign or "repair_demo")
    try:
        print("Campaign:", store.name, flush=True)
        if a.command in ("seed", "demo", "traces"):
            store.seed()
        if a.command == "seed":
            return
        if a.command == "schedule":
            print(dump(store.rows((ROOT / "docs/schedule.sql").read_text())))
            return
        if a.command == "handoffs":
            print(
                dump(
                    list(
                        store.docs.find({"handoffs.0": {"$exists": True}}, {"turns": 0})
                    )
                )
            )
            return
        if a.command == "flush":
            print(
                "Delivered"
                if store.flush()
                else "MongoDB unavailable; delivery remains pending"
            )
            return
        with engine(store) as g:
            if a.command == "demo":
                demo(store, g, a.output)
            elif a.command == "call":
                if not a.visit or a.visit > 10:
                    p.error("call requires --visit 1..10")
                run_call(store, g, a.visit)
            elif a.command == "review":
                if not a.visit or not a.resolution:
                    p.error("review requires --visit and --resolution")
                cfg = config(store, a.visit)
                if not g.get_state(cfg).interrupts:
                    p.error("Visit has no pending review")
                print(g.invoke(Command(resume=a.resolution), cfg)["message"])
            elif a.command == "waitlist":
                waitlist(store, g, False)
            else:
                traces(store, g)
    finally:
        store.client.close()


if __name__ == "__main__":
    main()
