"""Exercise the full offline API repeatedly with isolated SQLite storage."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from fastapi.testclient import TestClient

from backend import api
from backend.store import Store


def checked(response, code=200):
    if response.status_code != code:
        raise AssertionError(
            f"Expected {code}, received {response.status_code}: {response.text[:300]}"
        )
    return response.json()


def cycle(client: TestClient, counts: dict) -> None:
    samples = checked(client.get("/api/samples"))
    assert len(samples) == 18
    for item in samples:
        case_id = item["id"]
        sample = checked(client.get(f"/api/samples/{case_id}"))
        trip = checked(
            client.post(
                "/api/trips",
                json={
                    "case": sample["case"],
                    "bookings": sample["extraction"]["bookings"],
                    "source_extraction": sample["extraction"],
                },
            )
        )
        decision = trip["decision"]
        path = f"/api/trips/{trip['id']}"
        state = decision["state"]
        counts["states"][state] = counts["states"].get(state, 0) + 1
        if state == "replace":
            selected = decision["rank"]["balanced"]
        elif state == "keep":
            selected = decision["keep_plan"]["id"]
        else:
            selected = "invalid-option"
        confirmation = {
            "revision": trip["revision"],
            "preferred_id": selected,
            "confirmed": True,
        }
        saved = None
        if state in ("replace", "keep"):
            guide = checked(
                client.post(
                    path + "/explain",
                    json={
                        "revision": trip["revision"],
                        "preferred_id": selected,
                        "live": False,
                    },
                )
            )
            assert guide["mode"] == "offline"
            saved = checked(client.post(path + "/confirm", json=confirmation))
            assert checked(client.post(path + "/confirm", json=confirmation)) == saved
            counts["confirmed"] += 1
        else:
            checked(client.post(path + "/confirm", json=confirmation), 422)
        # A newer disruption invalidates previous selection tokens.
        request = trip["request"]
        event = request["case"]["event"]
        event["as_of"] = (
            datetime.fromisoformat(event["as_of"]) + timedelta(minutes=1)
        ).isoformat(timespec="minutes")
        event["type"] = "cancelled"
        event["new_arrival"] = None
        updated = checked(
            client.put(path, json={"revision": trip["revision"], "request": request})
        )
        assert updated["decision"]["state"] == "cancelled"
        assert updated["decision"]["viable"] == []
        checked(client.post(path + "/confirm", json=confirmation), 409)
        if saved:
            snapshot = checked(client.get(f"/api/plans/{saved['plan_id']}/export"))
            assert snapshot == saved
        counts["cases"] += 1
    with api.store.connect() as database:
        assert database.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    plans = checked(client.get("/api/plans"))
    assert len(plans) == counts["confirmed"]
    counts["cycles"] += 1


def run(duration_minutes: float, interval_seconds: float, output: Path) -> None:
    started = datetime.now(timezone.utc)
    deadline = monotonic() + duration_minutes * 60
    counts = {"cycles": 0, "cases": 0, "confirmed": 0, "states": {}}
    output.parent.mkdir(parents=True, exist_ok=True)

    def report(status: str, error=None):
        data = {
            "status": status,
            "started_at": started.isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "requested_minutes": duration_minutes,
            **counts,
        }
        if error:
            data["error"] = str(error)
        output.write_text(json.dumps(data, indent=2), encoding="utf-8")
        print(json.dumps(data), flush=True)

    original_store = api.store
    try:
        with TemporaryDirectory(prefix="travelrescue-soak-") as directory:
            api.store = Store(Path(directory) / "soak.sqlite3")
            with TestClient(api.app, base_url="http://127.0.0.1:8000") as client:
                while True:
                    cycle(client, counts)
                    if monotonic() >= deadline:
                        report("passed")
                        break
                    report("running")
                    sleep(min(interval_seconds, max(0, deadline - monotonic())))
    except Exception as exc:
        report("failed", exc)
        raise
    finally:
        api.store = original_store


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration-minutes", type=float, default=0)
    parser.add_argument("--interval-seconds", type=float, default=60)
    parser.add_argument("--output", type=Path, default=Path("runtime/soak_report.json"))
    args = parser.parse_args()
    if args.duration_minutes < 0 or args.interval_seconds <= 0:
        parser.error("Duration must be nonnegative and interval must be positive.")
    run(args.duration_minutes, args.interval_seconds, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
