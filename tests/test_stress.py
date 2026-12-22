from evaluation.stress import run


def test_seeded_recovery_invariants():
    result = run(iterations=250, seed=20261221)
    assert sum(result["state_counts"].values()) == 250
    assert set(result["state_counts"]) == {
        "keep",
        "replace",
        "escalate",
        "clarify",
        "cancelled",
    }
