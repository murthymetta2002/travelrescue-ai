from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from backend.store import Conflict, Store


def test_parallel_edits_and_retry_confirmation(tmp_path):
    store = Store(tmp_path / "parallel.sqlite3")
    original = {"case": {"case_id": "T01", "budget_inr": 5000}}
    identity, revision = store.create(original)
    gate = Barrier(8)

    def edit(index):
        gate.wait()
        try:
            return store.update(
                identity,
                revision,
                {"case": {"case_id": "T01", "budget_inr": 1000 + index}},
            )
        except Conflict:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(edit, range(8)))

    assert outcomes.count(2) == 1
    assert outcomes.count(None) == 7
    current_revision, body = store.read(identity)
    assert current_revision == 2
    assert len(store.history(identity, current_revision)) == 2

    gate = Barrier(8)

    def save(_index):
        gate.wait()
        return store.confirm(
            identity,
            current_revision,
            {
                "revision": current_revision,
                "request": body,
                "selected": {"id": "T01-Q1", "cash_inr": 1200},
                "saved_at": "2026-12-21T12:00:00+00:00",
            },
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        snapshots = list(pool.map(save, range(8)))
    assert len({snapshot["plan_id"] for snapshot in snapshots}) == 1
    assert all(snapshot == snapshots[0] for snapshot in snapshots)
    assert len(store.list_plans()) == 1


def test_edit_and_confirmation_compete_atomically(tmp_path):
    store = Store(tmp_path / "mixed.sqlite3")
    original = {"case": {"case_id": "T01", "budget_inr": 5000}}
    identity, revision = store.create(original)
    gate = Barrier(2)

    def edit():
        gate.wait()
        return store.update(
            identity, revision, {"case": {"case_id": "T01", "budget_inr": 0}}
        )

    def save():
        gate.wait()
        try:
            return store.confirm(
                identity,
                revision,
                {
                    "revision": revision,
                    "request": original,
                    "selected": {"id": "T01-Q1", "cash_inr": 1200},
                    "saved_at": "2026-12-21T12:00:00+00:00",
                },
            )
        except Conflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        edit_result = pool.submit(edit)
        save_result = pool.submit(save)
        assert edit_result.result() == 2
        plan = save_result.result()

    assert store.read(identity)[0] == 2
    if plan is None:
        assert not store.list_plans()
    else:
        assert plan["revision"] == 1
        assert plan["request"] == original
        assert len(plan["revision_history"]) == 1
        assert store.export(plan["plan_id"]) == plan
