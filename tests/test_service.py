"""These integration tests use isolated campaigns and the same database code as the CLI."""

import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from dotenv import load_dotenv
from langgraph.types import Command

from repair.cli import config, engine, run_call
from repair.intelligence import Extraction, Intelligence
from repair.store import ROOT, WINDOWS, Store


@pytest.fixture
def store():
    load_dotenv(ROOT / ".env")
    s = Store("repair_test_" + uuid4().hex[:10])
    s.seed()
    yield s
    s.client.close()


def test_examples():
    rows = [
        json.loads(line)
        for line in (ROOT / "data/training.jsonl")
        .read_text(encoding="utf8")
        .splitlines()
    ]
    assert len(rows) == 10
    assert {Extraction(**r["output"]).language for r in rows} == {"en", "hi"}


def test_atomic_race_and_replay(store):
    # Both moves target the same last available 14:00 slot, with distinct originals.
    def move(v):
        s = {
            "visit": v,
            "attempt": f"race-{v}",
            "eid": f"evt-{v}",
            "raw": WINDOWS[2],
            "fields": {"window": WINDOWS[2]},
        }
        store.record(s)
        first = store.apply(
            s, "move", "Customer accepted afternoon.", "Booked.", "done"
        )
        assert (
            store.apply(s, "move", "Customer accepted afternoon.", "Booked.", "done")
            == first
        )
        return v, first["action"]

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = dict(workers.map(move, [1, 2]))
    assert sorted(results.values()) == ["full", "move"]
    for visit, result in results.items():
        assert store.current(visit) == (
            WINDOWS[2] if result == "move" else WINDOWS[visit - 1]
        )
    assert store.rows("SELECT count(*) AS n FROM final_schedule")[0]["n"] == 10


def test_resume_and_suppression(store):
    with engine(store) as g:
        run = run_call(store, g, 8, ["Do not call me again"])
        assert run["history"][-1]["action"] == "opt_out"
        assert not store.permitted(8)
    with engine(store) as g:
        cfg = config(store, 8)
        assert g.get_state(cfg).interrupts
        g.invoke(Command(resume="retain"), cfg)
        assert not g.get_state(cfg).interrupts
        with pytest.raises(ValueError, match="suppressed"):
            run_call(store, g, 8, ["1"])
    assert store.current(8) == WINDOWS[3]
    assert store.docs.find_one({"visit": 8})["handoffs"]


def test_timeout_preserves_reservation(store):
    class Broken:
        def extract(self, *args):
            raise TimeoutError("simulated timeout")

    with engine(store, Broken()) as g:
        run = run_call(store, g, 4, ["1", "Washer leaks"])
    assert run["history"][-1]["action"] == "failure"
    assert store.current(4) == WINDOWS[3]


def test_bilingual_rag():
    model = Intelligence()
    for question, lang in [
        ("What is the inspection fee?", "en"),
        ("जाँच का शुल्क कितना है?", "hi"),
    ]:
        answer, evidence = model.answer(question, lang)
        assert "250" in answer and evidence[0]["id"] == "inspection"
    assert model.answer("How much will the repair cost?", "en")[0] is None


def test_audit_delivery_recovers_after_outage(store, monkeypatch):
    from pymongo.errors import AutoReconnect

    def unavailable(*args, **kwargs):
        raise AutoReconnect("simulated outage")

    with monkeypatch.context() as m:
        m.setattr(type(store.docs), "replace_one", unavailable)
        with engine(store) as g:
            run = run_call(store, g, 10, ["2"])
        assert run["history"][-1]["action"] == "cancel"
        assert store.current(10) is None
        assert not store.rows("SELECT delivered FROM audit_outbox")[0]["delivered"]
    assert store.flush()
    assert store.flush()
    assert store.docs.count_documents({"visit": 10}) == 1
    assert store.docs.find_one({"visit": 10})["turns"][0]["input"] == "2"
